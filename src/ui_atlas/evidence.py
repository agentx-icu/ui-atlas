"""Deterministic validation for captures, claims and visual review imports."""
import re
import struct
import sys
import zlib
from collections import Counter, defaultdict

from .model import (APPS, action_result_key, anchor, capture_path, detail_id, detail_path, image_path, sha_file,
                    unverified_capture_shards)

SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
DEPTHS = {0: {1, 2, 4, 8, 16}, 2: {8, 16}, 3: {1, 2, 4, 8}, 4: {8, 16}, 6: {8, 16}}
PASSES = [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
          (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]
CLAIMS = [
    (re.compile(r"备份已保存|备份保存成功|已保存备份|成功存入|backup (?:was )?saved", re.I),
     {"backup-written", "backup-file-verified", "encrypted-file-written"}, "备份保存需要文件实际写盘的证据"),
    (re.compile(r"可恢复备份|备份可恢复|backup (?:can be restored|is restorable)", re.I),
     {"backup-restore-verified"}, "可恢复需要实际恢复验证"),
    (re.compile(r"对端已(?:收到|收妥)|收件人已收到|peer received", re.I),
     {"peer-receipt-verified"}, "对端已收需要对端回执证据"),
]
REVIEW_SCHEMA = 2


def nonempty_text(value):
    return isinstance(value, str) and bool(value.strip())


def text_list(value):
    return isinstance(value, list) and bool(value) and all(map(nonempty_text, value))


def inspect_png(path):
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("PNG 文件超过 64 MiB")
    raw = path.read_bytes()
    if not raw.startswith(SIGNATURE):
        raise ValueError("PNG 签名无效")
    pos = len(SIGNATURE)
    header = None
    packets = []
    end = False
    palette = False
    while pos + 12 <= len(raw):
        length, kind = struct.unpack_from(">I4s", raw, pos)
        stop = pos + 12 + length
        if stop > len(raw):
            raise ValueError("PNG 数据块截断")
        data = raw[pos + 8:stop - 4]
        crc = struct.unpack_from(">I", raw, stop - 4)[0]
        if crc != zlib.crc32(kind + data):
            raise ValueError("PNG 数据块 CRC 无效")
        if header is None and kind != b"IHDR":
            raise ValueError("PNG 缺少起始 IHDR")
        if kind == b"IHDR":
            if header is not None or length != 13:
                raise ValueError("PNG IHDR 无效")
            header = struct.unpack(">IIBBBBB", data)
        elif kind == b"PLTE":
            palette = 0 < length <= 768 and length % 3 == 0
        elif kind == b"IDAT":
            packets.append(data)
        elif kind == b"IEND":
            end = length == 0 and stop == len(raw)
            break
        elif kind[:1].isupper():
            raise ValueError("PNG 包含未知的关键数据块")
        pos = stop
    if not header or not packets or not end:
        raise ValueError("PNG 缺少 IHDR、IDAT 或 IEND")
    width, height, depth, color, compression, filt, interlace = header
    if (width < 1 or height < 1 or width * height > 30_000_000
            or depth not in DEPTHS.get(color, set()) or compression or filt or interlace not in (0, 1)
            or (color == 3 and not palette)):
        raise ValueError("PNG 像素格式或尺寸无效")
    rows = []
    for x, y, dx, dy in PASSES if interlace else [(0, 0, 1, 1)]:
        if width > x and height > y:
            cols = (width - x + dx - 1) // dx
            count = (height - y + dy - 1) // dy
            rows.append((count, 1 + (cols * depth * CHANNELS[color] + 7) // 8))
    expected = sum(count * span for count, span in rows)
    try:
        decoder = zlib.decompressobj()
        pixels = decoder.decompress(b"".join(packets), expected + 1)
    except zlib.error as exc:
        raise ValueError(f"PNG 像素数据无法解压：{exc}") from exc
    if len(pixels) != expected or not decoder.eof or decoder.unused_data:
        raise ValueError("PNG 像素数据长度不符")
    start = 0
    for count, span in rows:
        if any(value > 4 for value in pixels[start:start + count * span:span]):
            raise ValueError("PNG 行过滤器无效")
        start += count * span
    return width, height, color


def validate(root, manifest):
    errors, warnings, valid = [], [], {}
    duplicates = defaultdict(list)
    attempts = Counter((attempt.get("app"), attempt.get("platform"))
                       for attempt in manifest.get("attempts", []) if isinstance(attempt, dict))
    for job in manifest["jobs"]:
        key = job["key"]

        def error(code, message):
            errors.append(dict(key=key, code=code, message=message))

        if key not in manifest["frames"]:
            if job["required"]:
                error("missing-frame", job.get("gap_reason", "缺少采集帧"))
            elif job.get("driver", True):
                warnings.append(dict(key=key, code="missing-supplement", message="补充帧尚未采集"))
            continue
        row = manifest["frames"][key]
        if not isinstance(row, dict):
            error("missing-metadata", "采集帧须为包含元数据的对象")
            continue
        initial_error_count = len(errors)
        if row.get("image") != image_path(job):
            error("invalid-path", "原图路径与计划不符")
            continue
        try:
            image = capture_path(root, row["image"])
            width, height, _ = inspect_png(image)
            checksum = sha_file(image)
        except (OSError, ValueError) as exc:
            error("missing-frame" if isinstance(exc, FileNotFoundError) else "invalid-png", str(exc))
            continue
        if "sha256" in row and row["sha256"] != checksum:
            error("hash-mismatch", "原图和入库时的 SHA-256 不一致")
        source = manifest["sources"].get(job["app"], {})
        if not source or row.get("input_fingerprint") != source.get("fingerprint"):
            error("source-mismatch", "实拍来源和本轮锁定的输入不一致")
        if source.get("commit") and source["commit"][:12] not in str(row.get("build", "")):
            error("build-source-mismatch", "构建记录缺少本轮锁定的源码提交")
        if job.get("pixel_size") and [width, height] != job["pixel_size"]:
            error("dimension-mismatch", f'实际尺寸为 {width}×{height}，预期为 {job["pixel_size"]}')
        logical = row.get("logical_size")
        if (not isinstance(logical, list) or len(logical) != 2
                or any(type(x) not in (int, float) or not 0 < x <= sys.float_info.max for x in logical)):
            error("missing-metadata", "逻辑尺寸缺失或无效")
        else:
            scale_x, scale_y = width / logical[0], height / logical[1]
            if (not 0 < max(scale_x, scale_y) <= sys.float_info.max
                    or abs(scale_x - scale_y) > 0.06):
                error("dimension-mismatch", "逻辑尺寸和原图纵横比不一致")
        if job.get("logical_size") and logical != job["logical_size"]:
            error("dimension-mismatch", f'逻辑尺寸与计划 {job["logical_size"]} 不符')
        if row.get("layer") != job["layer"]:
            error("capture-layer-mismatch", "截图层级和计划不一致")
        for field in ("caption", "device", "build", "runtime"):
            if not nonempty_text(row.get(field)):
                error("missing-metadata", f"缺少或无效的 {field}")
        for field in ("steps", "conditions", "observed"):
            if not text_list(row.get(field)):
                error("missing-metadata", f"缺少或无效的 {field}")
        observed = set(row["observed"]) if text_list(row.get("observed")) else set()
        missing = set(job.get("expected", [])) - observed
        if missing:
            error("assertion-missing", "缺少状态断言 " + "、".join(sorted(missing)))
        if job.get("next_action") and row.get("next_action_checked") != job["next_action"]:
            error("next-action-unverified", f'尚未复验 {job["next_action"]}')
        if nonempty_text(row.get("caption")):
            for pattern, required, message in CLAIMS:
                if pattern.search(row["caption"]) and not required & observed:
                    error("caption-unsupported", message)
        if initial_error_count == len(errors):
            valid[key] = row | {"sha256": checksum, "size": [width, height]}
            if row.get("capture_attempt") is None and attempts[job["app"], job["platform"]] > 1:
                valid[key]["capture_attempt_unverified"] = True
            duplicates[checksum].append(key)
    for keys in duplicates.values():
        if len({key.split("/")[1] for key in keys}) > 1:
            warnings.append(dict(code="duplicate-image", keys=keys, message="多个场景原图相同，核对是否为预期同画面"))
    for job in manifest["jobs"]:
        key, result_key = job["key"], action_result_key(job)
        if key == result_key or key not in valid or result_key not in valid:
            continue
        first, second = valid[key], valid[result_key]
        if not same_capture_attempt(first, second):
            problem = dict(key=key, code="action-attempt-mismatch", message="触发帧和结果帧须在同一批次采集")
            if first.get("capture_attempt") is None and second.get("capture_attempt") is None:
                warnings.append(problem)
            else:
                errors.append(problem)
    return dict(errors=errors, warnings=warnings, frames=valid)


def review_targets(manifest, checked):
    details, frames = {}, {}
    for job in manifest["jobs"]:
        key = job["key"]
        if key in checked["frames"]:
            details[detail_id(job)] = job
            frames[key] = job
    return details, frames


def review_entries(review, name):
    entries = review.get(name, [])
    if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
        raise ValueError(f"审核记录 {name} 须为对象数组")
    return entries


def detail_route_matches(item, job, legacy):
    route = item.get("route")
    path = detail_path(job)
    if not nonempty_text(route) or item.get("path", path) != path:
        return False
    stops = [step.strip() for step in route.split("→")]
    if stops[0] not in ("index.html", f'index.html#{job["app"]}'):
        return False
    stops = stops[1:]
    if legacy and stops[:1] == [APPS.get(job["app"], job["app"])]:
        stops = stops[1:]
    if legacy and stops[-2:] == ["原图 PNG", "返回场景列表"]:
        stops = stops[:-2]
    return stops == [path]


def same_capture_attempt(first, second):
    return (not first.get("capture_attempt_unverified") and not second.get("capture_attempt_unverified")
            and first.get("capture_attempt") == second.get("capture_attempt"))


def review_trace_candidate(job, row, frames=None):
    action = job.get("next_action")
    if not action or row.get("next_action_checked") != action:
        return None
    key = action_result_key(job)
    result = row if key == job["key"] else (frames or {}).get(key)
    if not result or not text_list(result.get("steps")):
        return None
    if key != job["key"] and not same_capture_attempt(row, result):
        return None
    return {"frame": key, "sha256": result["sha256"], "action": action, "steps": list(result["steps"])}


def normalize_trace(item, job, row, frames, legacy):
    key = job["key"]
    trace, state = item.get("trace"), item.get("next_action")
    if not job.get("next_action"):
        if state or trace:
            raise ValueError(f"帧未登记需要复验的下一步 {key!r}")
        return item | {"trace": {}} if "trace" in item else item
    candidate = review_trace_candidate(job, row, frames)
    if state == "verified" and candidate is not None:
        if trace == candidate or (legacy and candidate["frame"] == key and trace == candidate["steps"]):
            return item | {"trace": candidate}
    if (state == "unverified" and isinstance(trace, dict)
            and nonempty_text(trace.get("reason"))):
        return item | {"trace": {"reason": trace["reason"]}}
    if legacy and (trace is None or nonempty_text(trace) or text_list(trace)):
        reason = "旧审核记录缺少可与本轮帧绑定的复验轨迹，须复核后重新提交。"
        if state == "unverified" and trace:
            reason = trace if isinstance(trace, str) else " → ".join(trace)
        return item | {"next_action": "unverified", "trace": {"reason": reason}, "legacy_trace": trace}
    raise ValueError(f"下一步操作复验须引用本轮帧及匹配的动作、图像哈希和步骤，或说明待核实原因 {key!r}")


def validate_review(manifest, checked, review):
    if not isinstance(review, dict):
        raise ValueError("审核记录须为 JSON 对象")
    if review.get("run_id") != manifest["run_id"]:
        raise ValueError("审核记录属于另一轮运行")
    version = review.get("review_schema", 1)
    if type(version) is not int or version not in (1, REVIEW_SCHEMA):
        raise ValueError(f"不支持的审核记录版本 {version!r}")
    legacy = version == 1
    detail_targets, frame_targets = review_targets(manifest, checked)
    details, frames, findings = {}, {}, {}
    legacy_details_pending = []
    seen_details = set()
    for item in review_entries(review, "details"):
        key = item.get("id")
        if (not isinstance(key, str) or key not in detail_targets or key in seen_details
                or not nonempty_text(item.get("notes"))):
            raise ValueError(f"无效或重复的详情访问记录 {key!r}")
        seen_details.add(key)
        if detail_route_matches(item, detail_targets[key], legacy):
            details[key] = item
        elif legacy:
            legacy_details_pending.append(item)
        else:
            raise ValueError(f"详情访问路线未指向本轮对应详情 {key!r}")
    for item in review_entries(review, "frames"):
        key = item.get("key")
        if (not isinstance(key, str) or key not in frame_targets or key in frames
                or not nonempty_text(item.get("notes"))
                or item.get("sha256") != checked["frames"][key]["sha256"]
                or item.get("status") not in ("seen", "issue", "unclear")):
            raise ValueError(f"无效、重复或指纹不符的帧审核 {key!r}")
        job, row = frame_targets[key], checked["frames"][key]
        path = detail_path(job) + "#" + anchor(job)
        if not legacy and (item.get("path", path) != path or item.get("image", row["image"]) != row["image"]):
            raise ValueError(f"帧审核路径未指向本轮对应原图或详情 {key!r}")
        frames[key] = normalize_trace(item, job, row, checked["frames"], legacy)
    for item in review_entries(review, "findings"):
        key = item.get("id")
        refs = item.get("evidence")
        if (not isinstance(key, str) or key in findings or not re.fullmatch(r"[a-z0-9-]+", key)
                or item.get("priority") not in ("P0", "P1", "P2")
                or item.get("status") not in ("confirmed", "unverified")
                or not all(nonempty_text(item.get(field)) for field in ("title", "expected", "observed", "impact", "suggestion"))
                or not text_list(item.get("steps")) or not text_list(refs) or any(ref not in frames for ref in refs)):
            raise ValueError(f"问题缺少本轮已经审核的证据或说明 {key!r}")
        findings[key] = item
    cross_app = review_entries(review, "cross_app")
    compared = set()
    for item in cross_app:
        refs = item.get("evidence")
        if (not nonempty_text(item.get("topic")) or not nonempty_text(item.get("notes"))
                or not text_list(refs) or any(ref not in frames for ref in refs)):
            raise ValueError("跨应用核对缺少已经审核的本轮证据")
        apps = {frame_targets[ref]["app"] for ref in refs}
        if len(apps) < 2:
            raise ValueError("跨应用核对须引用至少两个应用的本轮证据")
        compared.update(apps)
    missing_details = sorted(detail_targets.keys() - details.keys())
    missing_frames = sorted(frame_targets.keys() - frames.keys())
    target_apps = {job["app"] for job in frame_targets.values()}
    missing_cross_app = sorted(target_apps - compared) if len(target_apps) > 1 else []
    problem_refs = {key for finding in findings.values() for key in finding["evidence"]}
    unresolved = sorted(key for key, item in frames.items()
                        if item["status"] == "unclear" or item.get("next_action") == "unverified"
                        or (item["status"] == "issue" and key not in problem_refs))
    complete = (bool(frames) and not missing_details and not missing_frames and not missing_cross_app
                and not unresolved and not checked["errors"] and not manifest.get("errors") and not manifest.get("gaps")
                and not unverified_capture_shards(manifest)
                and not any(item["status"] == "unverified" for item in findings.values()))
    return dict(review_schema=REVIEW_SCHEMA, complete=complete, details=list(details.values()),
                frames=list(frames.values()), findings=list(findings.values()), cross_app=cross_app,
                missing_details=missing_details, missing_frames=missing_frames, missing_cross_app=missing_cross_app,
                unresolved=unresolved, legacy_details_pending=legacy_details_pending)


def validate_saved_review(manifest, checked, review):
    """Retain unaffected decisions if a reshoot invalidated some saved evidence."""
    try:
        return validate_review(manifest, checked, review), None
    except ValueError as stale:
        if not isinstance(review, dict) or review.get("run_id") != manifest["run_id"]:
            raise
        details, targets = review_targets(manifest, checked)
        current = checked["frames"]
        kept = []
        replaced = set()
        adjusted = False
        for item in review_entries(review, "frames"):
            key = item.get("key")
            if isinstance(key, str) and (key not in current or item.get("sha256") != current[key]["sha256"]):
                replaced.add(key)
                continue
            if isinstance(key, str) and item.get("next_action") == "verified" and isinstance(item.get("trace"), dict):
                trace = item["trace"]
                job = targets[key]
                if (job.get("next_action") and trace.get("action") == job["next_action"]
                        and trace.get("frame") == action_result_key(job)
                        and trace != review_trace_candidate(job, current[key], current)):
                    item = item | {"next_action": "unverified", "trace": {"reason": "原复验结果有变化，需核对当前证据。"}}
                    adjusted = True
            kept.append(item)
        saved_details = review_entries(review, "details")
        kept_details = [item for item in saved_details if not isinstance(item.get("id"), str) or item["id"] in details]
        if not replaced and not adjusted and len(kept_details) == len(saved_details):
            raise
        recovered = review | {"frames": kept, "details": kept_details}
        for field in ("findings", "cross_app"):
            recovered[field] = [item for item in review_entries(review, field)
                                if not text_list(item.get("evidence")) or replaced.isdisjoint(item["evidence"])]
        return validate_review(manifest, checked, recovered), str(stale)
