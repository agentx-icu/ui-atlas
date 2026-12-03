"""Workspace-independent preset and adapter contracts."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .model import APPS, DATA, LOCALE, SLUG, anchor, detail_id, detail_path, normalized_jobs, read_json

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
    explicit_file = file is not None
    file = Path(file).expanduser().resolve() if explicit_file else workspace / "ui-atlas.json"
    if explicit_file and not file.is_file():
        raise ValueError(f"配置文件不存在或不是文件：{file}")
    user = read_json(file) if file.exists() else {}
    if not isinstance(user, dict):
        raise ValueError(f"项目配置须为 JSON 对象：{file}")
    config = DEFAULTS | user
    if not isinstance(config["apps"], dict):
        raise ValueError("项目配置 apps 须为 JSON 对象")
    if not isinstance(config["locale"], str) or not LOCALE.fullmatch(config["locale"]):
        raise ValueError("项目配置 locale 无效")
    timeout = config["timeout"]
    if type(timeout) not in (int, float) or not 0 < timeout <= sys.float_info.max:
        raise ValueError("项目配置 timeout 须为正数")
    for field in ("output", "runtime", "device_type"):
        if not isinstance(config[field], str) or not config[field].strip():
            raise ValueError(f"项目配置 {field} 须为非空字符串")
    config["workspace"] = str(workspace)
    config["config_file"] = str(file) if file.exists() else None
    config["output"] = str((workspace / Path(output or config["output"]).expanduser()).resolve())
    apps = {}
    for app, entry in config["apps"].items():
        if not SLUG.fullmatch(app):
            raise ValueError(f"无效的应用 ID {app}")
        if not isinstance(entry, dict):
            raise ValueError(f"应用 {app} 的配置须为 JSON 对象")
        for field in ("path", "adapter") if "adapter" in entry else ("path",):
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                raise ValueError(f"应用 {app} 的 {field} 须为非空字符串")
        files = entry.get("input_files", [])
        if not isinstance(files, list) or any(not isinstance(path, str) or not path.strip() for path in files):
            raise ValueError(f"应用 {app} 的 input_files 须为路径数组")
        apps[app] = ({**entry, "path": str((workspace / Path(entry["path"]).expanduser()).resolve()),
                      "adapter": str((file.parent / Path(entry["adapter"]).expanduser()).resolve())
                      if "adapter" in entry else str(DATA / "adapters" / app),
                      "input_files": [os.path.abspath(file.parent / Path(path).expanduser())
                                      for path in files]})
    config["apps"] = apps
    return config


def expand(config, apps, scenes, pilot=False, platforms=None):
    jobs, gaps = [], []
    names = list(dict.fromkeys(apps or config["apps"]))
    for name in names:
        if name not in config["apps"]:
            raise ValueError(f"未知应用 {name}")
        adapter = Path(config["apps"][name]["adapter"])
        if name in APPS and adapter.resolve() == (DATA / "adapters" / name).resolve() and config["locale"] != "zh-Hans":
            raise ValueError(f"{name} 预置适配器只支持简体中文（zh-Hans）")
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
    if scenes or platforms:
        selected = {job["app"] for job in jobs}
        names = [name for name in names if name in selected]
    routes, anchors = {}, set()
    for job in jobs:
        identity, path = detail_id(job), detail_path(job)
        if routes.setdefault(path, identity) != identity:
            raise ValueError(f"多个详情使用相同路径：{path}")
        target = (path, anchor(job))
        if target in anchors:
            raise ValueError(f"多个帧使用相同定位：{path}#{target[1]}")
        anchors.add(target)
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
