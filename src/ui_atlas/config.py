"""Workspace-independent preset and adapter contracts."""
import os
import shutil
import subprocess
from pathlib import Path

from .model import APPS, DATA, SLUG, normalized_jobs, read_json

DEFAULTS = {
    "locale": "zh-Hans",
    "device_type": "com.apple.CoreSimulator.SimDeviceType.iPhone-16-Pro",
    "runtime": "com.apple.CoreSimulator.SimRuntime.iOS-26-4",
    "timeout": 1800,
    "output": "ui-atlas-output",
    "apps": {app: {"path": app, "title": title} for app, title in APPS.items()},
}


def workspace_config(workspace, file=None, output=None):
    workspace = Path(workspace).expanduser().resolve()
    file = Path(file).resolve() if file else workspace / "ui-atlas.json"
    user = read_json(file) if file.exists() else {}
    config = DEFAULTS | user
    config["workspace"] = str(workspace)
    config["config_file"] = str(file) if file.exists() else None
    config["output"] = str((workspace / Path(output or config["output"]).expanduser()).resolve())
    apps = {}
    for app, entry in config["apps"].items():
        if not SLUG.fullmatch(app):
            raise ValueError(f"无效的应用 ID {app}")
        apps[app] = ({**entry, "path": str((workspace / Path(entry["path"]).expanduser()).resolve()),
                      "adapter": str((file.parent / Path(entry["adapter"]).expanduser()).resolve())
                      if "adapter" in entry else str(DATA / "adapters" / app),
                      "input_files": [os.path.abspath(file.parent / Path(path).expanduser())
                                      for path in entry.get("input_files", [])]})
    config["apps"] = apps
    return config


def expand(config, apps, scenes, pilot=False, platforms=None):
    jobs, gaps = [], []
    names = apps or list(config["apps"])
    for name in names:
        if name not in config["apps"]:
            raise ValueError(f"未知应用 {name}")
        adapter = Path(config["apps"][name]["adapter"])
        catalog = adapter / ("pilot.json" if pilot else "scenes.json")
        items = read_json(catalog) if catalog.is_file() else []
        if not items:
            reason = "暂无已登记试点场景" if pilot else "完整场景清单缺失或为空"
            gaps.append(dict(app=name, reason=reason))
        candidates = normalized_jobs(name, items, config["locale"])
        jobs.extend(job for job in candidates if not platforms or job["platform"] in platforms)
    if scenes:
        matched = [job for job in jobs if job["scene"] in scenes]
        missing = set(scenes) - {job["scene"] for job in matched}
        if missing:
            raise ValueError("未登记场景 " + "、".join(sorted(missing)))
        jobs = matched
        gaps = []
    for job in jobs:
        if job.get("gap_reason"):
            gaps.append(dict(app=job["app"], key=job["key"], reason=job["gap_reason"]))
    if not jobs:
        gaps.append(dict(reason="当前选择没有采集任务"))
    return names, jobs, gaps


def doctor(config):
    commands = {name: shutil.which(name) for name in ("git", "flutter", "xcrun", "pod", "swift")}
    runtime = {"requested": config["runtime"], "available": False}
    if commands["xcrun"]:
        try:
            listing = subprocess.run(["xcrun", "simctl", "list", "runtimes", "--json"],
                                     text=True, capture_output=True, timeout=30, check=True)
            import json
            runtime["available"] = any(row["identifier"] == config["runtime"] and row["isAvailable"]
                                       for row in json.loads(listing.stdout)["runtimes"])
        except (ValueError, subprocess.SubprocessError):
            pass
    apps = {app: {"path": entry["path"], "repo_exists": (Path(entry["path"]) / ".git").exists(),
                  "driver_exists": (Path(entry["adapter"]) / "capture.py").is_file()}
            for app, entry in config["apps"].items()}
    root = Path(config["output"])
    volume = next(path for path in [root, *root.parents] if path.exists())
    return dict(platform=os.uname().sysname, locale=config["locale"], commands=commands,
                runtime=runtime, device_type=config["device_type"], apps=apps,
                output=str(root), free_gib=round(shutil.disk_usage(volume).free / 2**30, 1))
