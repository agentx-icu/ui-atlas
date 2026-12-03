"""Local command line for source locking, capture and evidence review."""
import argparse
import json
import signal
import subprocess
import sys
from pathlib import Path

from .catalog import HISTORICAL, archive, archive_counts
from .config import doctor, expand, workspace_config
from .evidence import REVIEW_SCHEMA, review_targets, review_trace_candidate, validate, validate_review
from .model import SCHEMA, SLUG, capture_path, detail_path, publishable, read_json, write_json
from .navigation import check_links
from .render import anchor, publish, render, rendered_manifest_sha256
from .runner import MANIFEST, cleanup, execute, freeze, locked, new_manifest, reconcile_platform_gaps, run_id, save


def output_options(parser):
    parser.add_argument("--workspace", default=".", help="三款仓库共用的工作区")
    parser.add_argument("--config", help="项目配置 JSON")
    parser.add_argument("--output", help="输出根目录，默认 workspace/ui-atlas-output")


def scope_options(parser):
    parser.add_argument("--app", action="append", help="仅采集指定应用，可重复")
    parser.add_argument("--scene", action="append", help="仅采集指定场景，可重复")
    parser.add_argument("--platform", action="append", choices=("ios", "macos", "android"))
    parser.add_argument("--pilot", action="store_true", help="运行各适配器的代表流程")


def parser():
    root = argparse.ArgumentParser(prog="ui-atlas", description="采集 Flutter 实拍，校验并生成图册和审核报告")
    commands = root.add_subparsers(dest="command", required=True)
    for name, description in (
            ("doctor", "检查仓库和原生工具链"), ("inventory", "盘点场景和历史档案"),
            ("run", "冻结源码并采集"), ("resume", "在输入一致时继续运行"),
            ("validate", "重新校验原图与图注"), ("open", "打开运行首页"),
            ("cleanup", "释放指定运行拥有的资源")):
        command = commands.add_parser(name, help=description)
        output_options(command)
        if name in {"resume", "validate", "open", "cleanup"}:
            command.add_argument("run_id")
        if name in {"inventory", "run"}:
            scope_options(command)
        if name == "inventory":
            command.add_argument("--archive", action="store_true", help="核对历史帧并输出对账")
        if name == "run":
            command.add_argument("--source", choices=("remote", "worktree", "offline"), default="remote")
            command.add_argument("--baseline", help="指定旧运行 ID 或 archive")
            command.add_argument("--plan-only", action="store_true", help="生成固定分母，暂停在实际采集之前")
        if name == "open":
            command.add_argument("--path", action="store_true", help="仅打印绝对路径")
    review = commands.add_parser("review", help="导出待审清单或导入逐帧审核")
    actions = review.add_subparsers(dest="review_action", required=True)
    for verb in ("export", "import"):
        action = actions.add_parser(verb)
        action.add_argument("run_id")
        output_options(action)
        if verb == "import":
            action.add_argument("result", type=Path)
    return root


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def root_for(output, identifier):
    if not SLUG.fullmatch(identifier.lower()):
        raise ValueError(f"无效的运行 ID {identifier!r}")
    root = capture_path(output, f"runs/{identifier}")
    if root.is_symlink() or not capture_path(root, MANIFEST).is_file():
        raise ValueError(f"运行不存在 {identifier}")
    return root


def export_review(root, manifest):
    checked = validate(root, manifest)
    details, frames = review_targets(manifest, checked)
    return {
        "schema": SCHEMA,
        "review_schema": REVIEW_SCHEMA,
        "run_id": manifest["run_id"],
        "entry": str(root / "index.html"),
        "details": [{"id": key, "path": detail_path(job), "route": "", "notes": ""}
                    for key, job in details.items()],
        "frames": [{"key": key, "path": detail_path(job) + "#" + anchor(job),
                    "sha256": checked["frames"][key]["sha256"],
                    "image": checked["frames"][key]["image"], "status": "", "notes": "",
                    **({"next_action_prompt": job["next_action"], "next_action": "", "trace": {},
                        "trace_candidate": review_trace_candidate(job, checked["frames"][key], checked["frames"])}
                       if job.get("next_action") else {})} for key, job in frames.items()],
        "missing_captures": checked["errors"],
        "findings": [],
        "cross_app": [],
    }


def finalize(root, manifest, output, workspace):
    checked, review, complete = render(root, manifest, output, workspace)
    if not (root / "navigation.json").exists():
        write_json(root / "navigation.json", {})
    navigation = check_links(root)
    if navigation["errors"] and (complete or review["complete"]):
        checked, review, complete = render(root, manifest, output, workspace, navigation_blocked=True)
    write_json(root / "navigation.json", navigation | {"manifest_sha256": rendered_manifest_sha256(manifest)})
    eligible = complete and publishable(manifest, checked)
    with locked(output / ".publish.lock"):
        latest = publish(root, output, manifest, eligible)
        if (output / "latest-complete.json").exists():
            from shutil import copyfile
            from .model import DATA
            copyfile(DATA / "gallery.css", output / "gallery.css")
    summary = dict(run_id=manifest["run_id"], entry=str(root / "index.html"),
                   capture_complete=complete, latest_complete=latest,
                   review_complete=review["complete"], frames=len(checked["frames"]),
                   reviewed_frames=len(review["frames"]), reviewed_details=len(review["details"]),
                   required_captured=sum(job["required"] and job["key"] in checked["frames"] for job in manifest["jobs"]),
                   required_frames=sum(job["required"] for job in manifest["jobs"]),
                   validation_errors=len(checked["errors"]), navigation_errors=len(navigation["errors"]),
                   capture_errors=len(manifest["errors"]),
                   product_findings=len(review["findings"]), gaps=len(manifest["gaps"]))
    write_json(root / "summary.json", summary)
    return summary


def exit_status(summary):
    if summary["capture_errors"]:
        return 2
    return 0 if summary["capture_complete"] else 3


def interrupt(signum, frame):
    raise KeyboardInterrupt


def main(argv=None):
    args = parser().parse_args(argv)
    signal.signal(signal.SIGTERM, interrupt)
    try:
        config = workspace_config(args.workspace, args.config, args.output)
        output = Path(config["output"])
        workspace = Path(config["workspace"])
        if args.command == "doctor":
            emit(doctor(config))
            return 0
        if args.command == "inventory":
            names, jobs, gaps = expand(config, args.app, args.scene, args.pilot, args.platform)
            result = dict(apps=names, jobs=jobs, gaps=gaps)
            if args.archive:
                rows = archive(workspace / HISTORICAL, check_images=True)
                result["archive_counts"] = archive_counts(rows)
            emit(result)
            return 0
        if args.command == "run":
            if args.baseline and not SLUG.fullmatch(args.baseline.lower()):
                raise ValueError("无效的基线 ID")
            root = capture_path(output, f"runs/{run_id()}")
            manifest = new_manifest(root, config, args.app, args.scene, args.source,
                                    args.pilot, args.platform, args.baseline)
            print(f'运行 {manifest["run_id"]} · {root / "index.html"}', file=sys.stderr, flush=True)
            with locked(root / ".run.lock", blocking=False):
                if args.plan_only:
                    frozen, manifest["errors"] = freeze(config, manifest["scope_apps"], manifest)
                    manifest["sources"] = {app: record for app, (record, _) in frozen.items()}
                    reconcile_platform_gaps(root, manifest)
                    save(root, manifest)
                else:
                    execute(root, manifest, config)
                summary = finalize(root, manifest, output, workspace)
            emit(summary)
            return 0 if args.plan_only and not summary["capture_errors"] else exit_status(summary)
        root = root_for(output, args.run_id)
        if args.command == "open":
            index = capture_path(root, "index.html")
            if not index.is_file():
                raise ValueError("首页尚未生成，可先运行 validate")
            if not args.path:
                subprocess.run(["open", str(index)], check=True)
            print(index)
            return 0
        with locked(root / ".run.lock", blocking=False):
            manifest = read_json(root / MANIFEST)
            if manifest["schema"] != SCHEMA or manifest["run_id"] != root.name:
                raise ValueError("运行清单版本或 ID 无效")
            if args.command == "review" and args.review_action == "export":
                emit(export_review(root, manifest))
                return 0
            if args.command == "review":
                submission = read_json(args.result)
                validate_review(manifest, validate(root, manifest), submission)
                write_json(root / "review" / "submitted.json", submission)
            elif args.command == "resume":
                config = read_json(root / "inputs.json")["config"]
                workspace = Path(config["workspace"])
                execute(root, manifest, config, resume=True)
            elif args.command == "cleanup":
                cleanup(root, manifest, preserve_receipts=True)
                emit(manifest["resources"])
                return 0 if all(resource["status"] == "released" for resource in manifest["resources"]) else 2
            summary = finalize(root, manifest, output, workspace)
            emit(summary)
            return 0 if args.command == "review" else exit_status(summary)
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        return 130
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
