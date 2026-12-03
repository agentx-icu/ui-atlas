"""Generate portable static pages from evidence; historical images stay in comparison."""
import html
import os
import shutil
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from .catalog import HISTORICAL, archive
from .evidence import review_targets, validate, validate_review, validate_saved_review
from .ocr import screen_text
from .model import (APPS, DATA, PLATFORMS, SLUG, anchor, capture_path, detail_id, detail_path, digest, publishable,
                    read_json, unverified_capture_shards, write_json, write_text)

LABEL = {"flutter-content": "Flutter 内容层", "native-window": "macOS 原生窗口",
         "system-screen": "系统屏幕", "unknown": "层级未核实"}


def h(text):
    return html.escape(str(text), quote=True)


def link(path, text, **attrs):
    extra = "".join(f' {h(key)}="{h(value)}"' for key, value in attrs.items())
    return f'<a href="{h(path)}"{extra}>{h(text)}</a>'


def listing(items):
    return "<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>"


def fields(items):
    return "<dl>" + "".join(f"<dt>{h(key)}</dt><dd>{h(value)}</dd>"
                            for key, value in items if value is not None and value != "") + "</dl>"


def page(title, main, prefix="", scripts=False):
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{h(title)}</title>'
            f'<link rel="stylesheet" href="{prefix}gallery.css"></head><body><main>{main}</main>'
            + ('<script src="gallery.js"></script>' if scripts else "") + "</body></html>\n")


def nav(*links):
    return '<nav aria-label="图册导航">' + "".join(link(url, label) for url, label in links) + "</nav>"


def frame_link(job, prefix="", raw=False, row=None):
    text = f'{APPS.get(job["app"], job["app"])} · {job["title"]} · {PLATFORMS[job["platform"]]} · {job["frame"]}'
    return link(prefix + row["image"] if raw else prefix + detail_path(job) + "#" + anchor(job), text)


def figure(src, alt):
    return (f'<figure><a href="{h(src)}" title="查看原图"><img src="{h(src)}" loading="lazy" alt="{h(alt)}"></a>'
            f'<figcaption>{link(src, "原图 PNG")}</figcaption></figure>')


def render_detail(root, jobs, errors, checked, review, previous, following):
    first = jobs[0]
    platform = PLATFORMS[first["platform"]]
    app = APPS.get(first["app"], first["app"])
    title = f'{first["title"]} · {platform}'
    links = [("../index.html#" + first["app"], "返回场景列表"), ("../review/report.html", "审核报告"),
             ("../compare/index.html", "前后对照")]
    if previous:
        links.append(("../" + detail_path(previous), "上一详情"))
    if following:
        links.append(("../" + detail_path(following), "下一详情"))
    header = f'<header>{nav(*links)}<p class="muted">{h(app)} · {h(first["scene"])}</p><h1>{h(title)}</h1></header>'
    contents = []
    for job in jobs:
        key = job["key"]
        row = checked["frames"].get(key)
        description = fields([("入口", job["entry"]), ("截图层级", LABEL[job["layer"]]),
                              ("语言与主题", f'{job["locale"]} / {job["theme"]}')])
        frame_title = job.get("label") or job["frame"]
        item = f'<article class="frame" id="{anchor(job)}"><h2>{h(frame_title)}</h2>{description}'
        if not row:
            item += '<p class="fail">本轮缺少通过校验的实拍</p>' + listing(
                [h(problem["message"]) for problem in errors.get(key, [])])
            if job.get("gap_reason") and not errors.get(key):
                item += f'<p>{h(job["gap_reason"])}</p>'
        else:
            item += figure("../" + row["image"], row["caption"]) + f'<p>{h(row["caption"])}</p>'
            item += fields([("设备", row["device"]), ("运行时", row["runtime"]), ("构建", row["build"]),
                            ("原图尺寸", "×".join(map(str, row["size"]))),
                            ("逻辑尺寸", "×".join(map(str, row["logical_size"]))),
                            ("受控条件", "、".join(row["conditions"])),
                            ("状态断言", "、".join(row["observed"])), ("已复验下一步", row.get("next_action_checked"))])
            item += '<details><summary>操作与证据指纹</summary>' + listing(map(h, row["steps"]))
            item += f'<p><code>{h(row["sha256"])}</code></p></details>'
            review_item = next((entry for entry in review["frames"] if entry["key"] == key), None)
            if review_item:
                item += f'<p><b>视觉审核</b>　{h(review_item["notes"])}</p>'
                trace = review_item.get("trace", {})
                if trace.get("steps"):
                    result = checked["frames"][trace["frame"]]
                    item += '<p><b>下一步复验</b>　' + link("../" + result["image"], "结果原图") + '</p>'
                    item += listing(map(h, trace["steps"]))
                elif trace.get("reason"):
                    item += f'<p><b>下一步待核实</b>　{h(trace["reason"])}</p>'
        contents.append(item + "</article>")
    jump = nav(*[("#" + anchor(job), job.get("label", job["frame"])) for job in jobs]) if len(jobs) > 1 else ""
    write_text(root / detail_path(first), page(title, header + jump + "".join(contents), "../"))


def render_review(root, manifest, checked, review, jobs):
    header = ('<header>' + nav(("../index.html", "返回图册"), ("../compare/index.html", "前后对照"),
                               ("coverage.json", "审核清单"), ("findings.json", "问题数据"))
              + "<h1>深入审核</h1>"
              + f'<p>{"本轮实拍已完成逐页审核" if review["complete"] else "深入审核待完成"}</p></header>')
    sections = []
    for item in sorted(review["findings"], key=lambda entry: (entry["priority"], entry["id"])):
        refs = [frame_link(jobs[key], "../") + " · " + link("../" + checked["frames"][key]["image"], "原图")
                for key in item["evidence"]]
        status = "已核实" if item["status"] == "confirmed" else "待验证"
        sections.append(f'<article id="{h(item["id"])}"><h3>{h(item["priority"])} · {h(item["title"])}</h3>'
                        f'<p class="muted">{h(item["id"])} · {status}</p>'
                        + fields([(label, item[key]) for label, key in (("预期", "expected"), ("实见", "observed"),
                                    ("影响", "impact"), ("建议", "suggestion"))])
                        + listing(refs) + '<details><summary>复现步骤</summary>' + listing(map(h, item["steps"]))
                        + '</details></article>')
    detail_targets, frame_targets = review_targets(manifest, checked)
    reviewed = grouping(review["frames"], lambda item: jobs[item["key"]]["app"])
    per_app = ""
    for app, items in reviewed.items():
        per_app += f'<h3>{h(APPS.get(app, app))}</h3>' + listing(
            frame_link(jobs[item["key"]], "../") + f' — {h(item["notes"])}' for item in items)
    missing = [link("../" + detail_path(detail_targets[key]), key) for key in review["missing_details"]]
    missing += [frame_link(frame_targets[key], "../") for key in review["missing_frames"] + review["unresolved"]]
    missing += [h(f'缺少 {APPS.get(app, app)} 的跨应用核对') for app in review["missing_cross_app"]]
    gaps = {gap["key"]: gap["reason"] for gap in manifest["gaps"] if gap.get("key") in jobs}
    capture_problems = {error["key"]: error["message"] for error in checked["errors"]}
    missing += [frame_link(jobs[key], "../") + " · " + h(reason)
                for key, reason in (capture_problems | gaps).items()]
    missing += [h(gap["reason"]) for gap in manifest["gaps"] if gap.get("key") not in jobs]
    body = header + f'<p>{len(review["details"])} / {len(detail_targets)} 个详情已访问，'
    body += f'{len(review["frames"])} / {len(frame_targets)} 张有效实拍已审核。</p>'
    body += "<h2>产品问题</h2>" + ("".join(sections) or "<p>目前没有已提交的产品问题。</p>")
    if review["cross_app"]:
        body += "<h2>跨应用核对</h2>"
        for entry in review["cross_app"]:
            body += f'<article><h3>{h(entry["topic"])}</h3><p>{h(entry["notes"])}</p>'
            body += listing(frame_link(jobs[key], "../") for key in entry["evidence"]) + "</article>"
    if per_app:
        body += "<h2>逐帧审核记录</h2>" + per_app
    if missing:
        body += f'<details open><summary>待验证与覆盖缺口（{len(missing)} 项）</summary>{listing(missing)}</details>'
    write_json(root / "review" / "coverage.json", {key: value for key, value in review.items() if key != "findings"})
    write_json(root / "review" / "findings.json", review["findings"])
    write_text(root / "review" / "report.html", page("深入审核", body, "../"))


def grouping(entries, key):
    result = defaultdict(list)
    for entry in entries:
        result[key(entry)].append(entry)
    return result


def rendered_manifest_sha256(manifest):
    # Cleanup can save the manifest without changing anything rendered in the atlas.
    return digest({key: value for key, value in manifest.items() if key != "updated"})


def navigable_run(root, manifest, checked):
    from .navigation import Links, check_links

    navigation = read_json(capture_path(root, "navigation.json"))
    if navigation.get("errors") != []:
        return False
    if "manifest_sha256" in navigation:
        if navigation["manifest_sha256"] != rendered_manifest_sha256(manifest):
            return False
    else:
        summary = read_json(capture_path(root, "summary.json"))
        if (summary.get("run_id") != manifest["run_id"] or summary.get("capture_complete") is not True
                or summary.get("navigation_errors") != 0 or summary.get("frames") != len(checked["frames"])):
            return False
    pages = {"review/report.html", "compare/index.html"}
    pages.update(detail_path(job) for job in manifest["jobs"])
    if any(not (root / page).is_file() or (root / page).is_symlink() for page in pages | {"index.html"}):
        return False
    index = Links()
    index.feed((root / "index.html").read_text(encoding="utf-8"))
    links = {(root / unquote(urlsplit(link).path)).resolve() for link in index.links}
    return all((root / page).resolve() in links for page in pages) and not check_links(root)["errors"]


def prior_run(root):
    if root.is_symlink() or not SLUG.fullmatch(root.name.lower()):
        return None
    try:
        manifest = read_json(root / "manifest.json")
        if manifest.get("run_id") == root.name and isinstance(manifest.get("created"), str):
            return manifest
    except (AttributeError, OSError, ValueError):
        pass
    return None


def prior_runs(root):
    candidates = []
    for path in root.parent.glob("*/manifest.json"):
        if path.parent != root and (old := prior_run(path.parent)):
            candidates.append((path.parent, old))
    return sorted(candidates, key=lambda pair: (pair[1]["created"], pair[0].name), reverse=True)


def complete_run(root, manifest):
    try:
        checked = validate(root, manifest)
        return publishable(manifest, checked) and navigable_run(root, manifest, checked)
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return False


def choose_baseline(root, manifest, output, workspace):
    requested = manifest.get("baseline")
    if requested and (not isinstance(requested, str) or not SLUG.fullmatch(requested.lower()) or requested == root.name):
        return f"指定基线不可用：{requested}", None, {}, False
    candidates = [(root.parent / requested, prior_run(root.parent / requested))] if requested else prior_runs(root)
    for path, old in candidates:
        if old is None:
            continue
        if not requested and (old["created"] >= manifest["created"]
                              or old.get("locale") != manifest.get("locale")
                              or not set(manifest.get("scope_apps", [])).issubset(old.get("scope_apps", []))):
            continue
        try:
            checked = validate(path, old)
            usable = requested or (publishable(old, checked) and navigable_run(path, old, checked))
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            continue
        if usable:
            rows = {job["key"]: job | checked["frames"][job["key"]]
                    for job in old["jobs"] if job["key"] in checked["frames"]}
            if rows:
                return old["run_id"], path, rows, False
    if requested and requested != "archive":
        return f"指定基线不可用：{requested}", None, {}, False
    archive_dir = workspace / HISTORICAL
    if (archive_dir / "actual-frames.js").is_file():
        historical = {}
        ledger = root / "evidence" / "archive-reconciliation.json"
        archive_rows = read_json(ledger) if ledger.is_file() and manifest["scope"] == "full" else archive(archive_dir)
        for row in archive_rows:
            key = (row["app"], row["scene"], row["platform"], row["locale"], row["frame"])
            historical[key] = row
        return "2026-11-26 图册 · 历史参考，版本未核实", archive_dir, historical, True
    return "首次运行 · 建立基线", None, {}, False


def render_compare(root, manifest, checked, output, workspace):
    label, old_root, old_rows, historical = choose_baseline(root, manifest, output, workspace)
    header = ('<header>' + nav(("../index.html", "返回图册"), ("../review/report.html", "审核报告"))
              + f'<h1>前后对照</h1><p>{h(label)}</p></header>')
    cards, used, data = [], set(), []
    for job in manifest["jobs"]:
        key = job["key"]
        current = checked["frames"].get(key)
        if current is None:
            if job["required"]:
                data.append(dict(key=key, status="missing-current"))
            continue
        identity = key
        if historical:
            identity = tuple(job.get(k) for k in ("app", "scene", "platform", "locale")) + (
                job.get("historical_frame", "main" if job["frame"] == "main" else job["frame"]),)
        before = old_rows.get(identity)
        source = capture_path(old_root, before["image"]) if before else None
        prior = "<p>基线缺少同角色的画面。</p>"
        status = "new" if old_root else "baseline"
        if source and source.is_file():
            used.add(identity)
            comparable = (not historical and before["size"] == current["size"]
                          and before["logical_size"] == current["logical_size"]
                          and before["layer"] == current["layer"]
                          and before["runtime"] == current["runtime"]
                          and set(before["conditions"]) == set(current["conditions"]))
            status = "comparable" if comparable else "reference"
            if comparable:
                status = "same-image" if before["sha256"] == current["sha256"] else "changed-image"
            relative = "compare/prior/" + current["image"].removeprefix("images/")
            dest = root / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
            text = (("同条件 · 原图哈希一致" if status == "same-image" else "同条件 · 原图哈希有变化")
                    if comparable else
                    f'参考对照 · {LABEL.get(before["layer"], before["layer"])} · {"×".join(map(str, before["size"]))}'
                    f' · {before["theme"]}')
            prior = f'<p>{h(text)}</p>' + figure("../" + relative, "基线原图")
            if historical:
                prior += fields([("历史构建", before.get("historical_build")), ("历史图注", before.get("caption"))])
            elif not comparable:
                prior += fields([("基线运行时", before["runtime"]), ("基线条件", "、".join(before["conditions"]))])
        current_markup = fields([("本轮规格", f'{LABEL[current["layer"]]} · {"×".join(map(str, current["size"]))} · {job["theme"]}')])
        if status == "reference" and not historical:
            current_markup += fields([("本轮运行时", current["runtime"]), ("本轮条件", "、".join(current["conditions"]))])
        current_markup += figure("../" + current["image"], current["caption"])
        cards.append(f'<article><h2>{frame_link(job, "../")}</h2><div class="pair"><section>'
                     f'<h3>之前</h3>{prior}</section><section><h3>本轮</h3>{current_markup}</section></div></article>')
        data.append(dict(key=key, status=status, baseline_key=identity if before else None))
    if old_rows:
        unpaired = [row for identity, row in old_rows.items() if identity not in used]
        current_ids = {(job["app"], job["scene"], job["platform"]) for job in manifest["jobs"]}
        unpaired_labels = []
        for row in unpaired:
            is_planned = (row["app"], row["scene"], row["platform"]) in current_ids
            status = "本轮未配对" if is_planned else "本轮范围未登记"
            if row.get("disposition") == "out-of-scope":
                status = row.get("reason", "平台例外")
            unpaired_labels.append(h(f'{row["scene"]} · {PLATFORMS[row["platform"]]} · {row["frame"]} · {status}'))
        header += f'<details><summary>基线中未配对的画面（{len(unpaired)}）</summary>{listing(unpaired_labels)}</details>'
    write_json(root / "compare" / "pairs.json", {"baseline": label, "pairs": data})
    write_text(root / "compare" / "index.html", page("前后对照", header + "".join(cards), "../"))
    return label


def render(root, manifest, output, workspace, *, navigation_blocked=False):
    checked = validate(root, manifest)
    ocr = screen_text(root, checked)
    if ocr["error"]:
        checked["warnings"].append(dict(code="ocr-unavailable", message=ocr["error"]))
    for key, entry in ocr["frames"].items():
        if entry.get("error") or not entry["lines"]:
            checked["warnings"].append(dict(code="ocr-check", keys=[key], message="OCR 未识别出文字，核对原图"))
    candidates = root / "review" / "submitted.json"
    empty_review = {"run_id": manifest["run_id"]}
    try:
        review_input = read_json(candidates) if candidates.is_file() else empty_review
        review, stale = validate_saved_review(manifest, checked, review_input)
        if stale:
            checked["warnings"].append(dict(code="review-stale", message=stale))
    except (OSError, ValueError) as exc:
        review = validate_review(manifest, checked, empty_review)
        checked["warnings"].append(dict(code="review-stale", message=str(exc)))
    if navigation_blocked:
        review["complete"] = False
        checked["warnings"].append(dict(code="navigation-invalid", message="图册链接核验未通过"))
    write_json(root / "validation.json", checked)
    for name in ("gallery.css", "gallery.js"):
        shutil.copyfile(DATA / name, root / name)
    jobs = {job["key"]: job for job in manifest["jobs"]}
    by_detail = grouping(jobs.values(), detail_id)
    details = list(by_detail.values())
    errors = grouping(checked["errors"], lambda error: error["key"])
    for index, group in enumerate(details):
        render_detail(root, group, errors, checked, review,
                      details[index - 1][0] if index else None,
                      details[index + 1][0] if index + 1 < len(details) else None)
    render_review(root, manifest, checked, review, jobs)
    comparison = render_compare(root, manifest, checked, output, workspace)
    total = sum(job["required"] for job in jobs.values())
    obtained = sum(job["required"] and key in checked["frames"] for key, job in jobs.items())
    unverified = unverified_capture_shards(manifest)
    complete = (obtained == total and bool(total) and not checked["errors"] and not manifest["errors"]
                and not manifest["gaps"] and not unverified and not navigation_blocked)
    statuses = (f'<div class="statuses"><div class="metric"><strong>{obtained} / {total} 张必拍</strong>'
                f'{"采集完整" if complete else "采集不完整"} · {len(by_detail)} 个设备详情</div>'
                f'<div class="metric"><strong>{len(review["findings"])} 项问题</strong>'
                f'{"深入审核完成" if review["complete"] else "深入审核待完成"}</div>'
                f'<div class="metric"><strong>{len(manifest["gaps"])} 项覆盖缺口</strong>{h(comparison)}</div></div>')
    header = ('<header>' + nav(("review/report.html", "深入审核"), ("compare/index.html", "前后对照"),
                               ("manifest.json", "运行清单"), ("validation.json", "校验记录"), ("navigation.json", "链接核验"),
                               *([("acceptance.html", "验收与清理")] if (root / "acceptance.html").exists() else []))
              + f'<h1>应用实拍图册</h1><p class="muted">{h(manifest["run_id"])} · {h(manifest["locale"])} · '
              + {"full": "完整范围", "subset": "专项", "pilot": "代表流程"}[manifest["scope"]] + "</p></header>")
    source_table = "".join("<tr>" + "".join("<td>" + h(value) + "</td>" for value in (
        APPS.get(app, app), source["mode"], source["branch"], source["commit"], source["resolved_at"]))
        + "</tr>" for app, source in manifest["sources"].items())
    source_section = ('<details open><summary>锁定源码版本</summary><table><thead>'
                      '<tr><th>应用</th><th>来源</th><th>分支</th><th>提交</th><th>解析时间（UTC）</th></tr>'
                      f'</thead><tbody>{source_table}</tbody></table></details>')
    if (root / "evidence" / "archive-reconciliation.json").exists():
        source_section += '<p>' + link("evidence/archive-reconciliation.json", "历史目录逐帧对账与平台例外") + '</p>'
    issues = []
    for problem in checked["errors"]:
        issues.append(frame_link(jobs[problem["key"]]) + " · " + h(problem["message"]))
    for problem in manifest["errors"]:
        issues.append(h(" · ".join(problem.get(key, "") for key in ("app", "platform", "stage", "message")).strip(" ·")))
    for app, platform in sorted(unverified):
        issues.append(h(f"{app} · {platform} · 采集批次未确认成功，请续跑"))
    for problem in checked["warnings"]:
        issue = h(problem["message"])
        keys = problem.get("keys", [problem["key"]] if "key" in problem else [])
        for key in keys:
            issue += " · " + frame_link(jobs[key])
        issues.append(issue)
    missing = f'<details><summary>采集与校验记录（{len(issues)}）</summary>{listing(issues)}</details>' if issues else ""
    catalog = grouping(details, lambda group: group[0]["app"])
    sections = []
    opts = []
    for app, groups in catalog.items():
        app_title = APPS.get(app, app)
        opts.append(f'<option value="{h(app)}">{h(app_title)}</option>')
        cards = []
        for scene, device_groups in grouping(groups, lambda group: group[0]["scene"]).items():
            links = []
            for group in device_groups:
                has = sum(job["key"] in checked["frames"] for job in group)
                links.append(link(detail_path(group[0]), PLATFORMS[group[0]["platform"]]) + f" ({has}/{len(group)})")
            captions = " ".join(checked["frames"][job["key"]]["caption"] for group in device_groups
                                for job in group if job["key"] in checked["frames"])
            ocr_text = " ".join(text for group in device_groups for job in group
                                for text in ocr["frames"].get(job["key"], {}).get("lines", []))
            cards.append(f'<article class="scene-card" data-app="{h(app)}"><h3>{h(device_groups[0][0]["title"])}</h3>'
                         f'<small>{h(scene)}</small><p class="links">{"".join(links)}</p>'
                         f'<span hidden>{h(captions)} {h(ocr_text)}</span></article>')
        frame_jobs = [job for group in groups for job in group]
        valid_count = sum(job["key"] in checked["frames"] for job in frame_jobs)
        valid_required = sum(job["required"] and job["key"] in checked["frames"] for job in frame_jobs)
        planned = sum(job["required"] for job in frame_jobs)
        viewed = sum(item["key"].startswith(app + "/") for item in review["frames"])
        counts = f'{valid_required} / {planned} 张必拍 · {viewed} / {valid_count} 张有效原图已审核'
        sections.append(f'<section class="app-group" id="{h(app)}"><h2>{h(app_title)}</h2>'
                        f'<p class="muted">{h(counts)}</p><div class="grid">' +
                        "".join(cards) + "</div></section>")
    toolbar = ('<div class="toolbar"><label>应用 <select id="app-filter"><option value="">全部</option>'
               + "".join(opts) + '</select></label><input type="search" id="query" aria-label="查找场景" '
               'placeholder="场景、图注或画面文字"><span id="visible-count" aria-live="polite"></span></div>')
    body = (header + statuses + source_section + missing + toolbar
            + nav(*[("#" + app, APPS.get(app, app)) for app in catalog]) + "".join(sections))
    write_text(root / "index.html", page("应用实拍图册", body, scripts=True))
    return checked, review, complete


def replace_link(path, target):
    if path.is_symlink() and os.readlink(path) == target:
        return
    temporary = path.with_name(f".link-{uuid4().hex}.tmp")
    try:
        temporary.symlink_to(target)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def select_publication(output, release):
    names = ("index.html", "latest-complete.json")
    pointer = output / ".latest-complete"
    if not pointer.is_symlink() and any((output / name).is_file() for name in names):
        # Migrate an existing pair to the same pointer before selecting a new release.
        previous = output / ".latest-legacy"
        for name in names:
            path = output / name
            if path.is_file():
                write_text(previous / name, path.read_text(encoding="utf-8"))
        replace_link(pointer, previous.name)
    for name in names:
        replace_link(output / name, f"{pointer.name}/{name}")
    replace_link(pointer, os.path.relpath(release, output))


def publish(root, output, manifest, eligible):
    selected = (root, manifest) if eligible else None
    for prior_root, prior in prior_runs(root):
        if selected and (prior["created"], prior_root.name) <= (manifest["created"], root.name):
            break
        if complete_run(prior_root, prior):
            selected = prior_root, prior
            break
    if selected is None:
        if (output / "latest-complete.json").is_file() or (output / "index.html").is_file():
            release = output / ".latest-empty"
            write_text(release / "index.html", page("实拍图册", "<h1>实拍图册</h1><p>当前没有通过验证的完整运行。</p>"))
            select_publication(output, release)
        return False
    run, result = selected
    entry = f"runs/{run.name}/index.html"
    release = run / ".latest-entry"
    write_text(release / "index.html", page("最新完整实拍", f'<h1>最新完整实拍</h1>{link(entry, run.name)}'))
    write_json(release / "latest-complete.json", {"run_id": run.name, "created": result["created"], "entry": entry})
    write_text(output / "gallery.css", (DATA / "gallery.css").read_text(encoding="utf-8"))
    select_publication(output, release)
    return run == root
