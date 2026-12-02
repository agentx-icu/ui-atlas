"""Read the previous atlas without treating it as fresh capture output."""
import json
import re
from collections import Counter

from .model import capture_path

HISTORICAL = "staging/ui-refresh-2026-11-26"
PREFIXES = {"toxee": "toxee", "morse": "morsecq", "dit": "ditmesh"}


def historical_layer(source):
    if re.search(r"simctl screenshot|系统简体中文|系统原生截图|真实系统界面|模拟器屏幕", source, re.I):
        return "system-screen"
    if re.search(r"内容层|Flutter.*(?:RepaintBoundary|图层)", source, re.I):
        return "flutter-content"
    return "unknown"


def archive(directory, check_images=False):
    raw = (directory / "actual-frames.js").read_text(encoding="utf-8")
    content, _ = json.JSONDecoder().raw_decode(raw[raw.index("{"):])
    titles = {}
    for app, prefix in ((name, p) for p, name in PREFIXES.items()):
        files = [directory / f"{app}-expanded.js", directory / "catalog-data.js", directory / "catalog-core-extras.js"]
        for file in files:
            if not file.is_file():
                continue
            script = file.read_text(encoding="utf-8")
            for name, title in re.findall(r"(?:mock|scene)\('([a-z0-9-]+)',\s*'([^']+)'", script):
                titles.setdefault(prefix + "-" + name, title)
            for name, title in re.findall(r"id:\s*'([a-z0-9-]+)',\s*app:\s*'[^']+',\s*title:\s*'([^']+)'", script):
                titles.setdefault(name, title)
    result = []
    for scene, platforms in content.items():
        app = PREFIXES[scene.split("-", 1)[0]]
        for device, main in platforms.items():
            platform = "macos" if device == "desktop" else "ios"
            if scene == "morse-privacy-consent":
                platform = "android"
            for index, frame in enumerate([main, *main.get("additional", [])]):
                relative = frame["image"]
                image = capture_path(directory, relative)
                if check_images and not image.is_file():
                    raise ValueError(f"历史原图缺失 {relative}")
                result.append(dict(app=app, scene=scene, platform=platform, locale="zh-Hans",
                                   frame="main" if not index else image.stem, title=titles.get(scene, scene),
                                   theme="dark" if "暗色" in frame.get("source", "") or "dark" in scene else "unknown",
                                   image=relative, size=[frame["w"], frame["h"]],
                                   entry=frame.get("entry", ""), caption=frame.get("result", ""),
                                   label=frame.get("label", ""), layer=historical_layer(frame.get("source", "")),
                                   historical_source=frame.get("source", ""), historical_build=frame.get("build", ""),
                                   disposition="out-of-scope" if platform == "android" else "unmapped"))
    return result


def archive_counts(rows):
    return {
        app: {"scenes": len({row["scene"] for row in group}),
              "details": len({(row["scene"], row["platform"]) for row in group}),
              "frames": len(group), "dispositions": dict(Counter(row["disposition"] for row in group))}
        for app in PREFIXES.values() if (group := [row for row in rows if row["app"] == app])
    }
