"""Persistence and stable identities for a capture run."""
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 1
DATA = Path(__file__).parent / "data"
APPS = {"toxee": "Toxee", "morsecq": "MorseCQ", "ditmesh": "DitMesh"}
LAYERS = {"flutter-content", "native-window", "system-screen"}
PLATFORMS = {"ios": "iPhone", "macos": "macOS", "android": "Android"}
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]*\Z")
LOCALE = re.compile(r"[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*\Z")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def frame_key(job):
    return "/".join(job[key] for key in ("app", "scene", "platform", "locale", "theme", "frame"))


def action_result_key(job):
    evidence = job.get("next_action_evidence")
    return frame_key(job | {"frame": evidence}) if evidence else job["key"]


def detail_id(job):
    return "/".join(job[key] for key in ("app", "scene", "platform"))


def image_path(job):
    suffix = "" if job["theme"] == "light" else f'-{job["theme"]}'
    return f'images/{job["app"]}/{job["platform"]}/{job["scene"]}/{job["frame"]}{suffix}.png'


def detail_path(job):
    return "details/" + detail_id(job).replace("/", "--") + ".html"


def anchor(job):
    return f'frame-{job["theme"]}-{job["frame"]}'


def capture_path(root, relative):
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError(f"无效的相对路径 {relative!r}")
    candidate = root / path
    try:
        inside = candidate.resolve().is_relative_to(root.resolve())
    except RuntimeError as exc:
        raise ValueError(f"无法解析符号链接 {relative!r}") from exc
    if not inside:
        raise ValueError(f"路径越出运行目录 {relative!r}")
    return candidate


def sha_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_text(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(value)
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def write_json(path, value):
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def normalized_jobs(app, items, locale="zh-Hans"):
    if not SLUG.fullmatch(app):
        raise ValueError(f"无效的应用 ID {app!r}")
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError(f"{app} 的场景清单须为 JSON 对象数组")
    result = {}
    for item in items:
        job = {"layer": "flutter-content", "required": True, "theme": "light", "locale": locale,
               **item, "app": app}
        for field in ("scene", "platform", "frame", "theme"):
            value = job.get(field)
            if not isinstance(value, str) or not SLUG.fullmatch(value):
                raise ValueError(f'{app} 的 {field} 无效：{value!r}')
        if (job["platform"] not in PLATFORMS or not isinstance(job["layer"], str)
                or job["layer"] not in LAYERS):
            raise ValueError(f'{app} 的平台或层级无效：{job}')
        if not isinstance(job["locale"], str) or not LOCALE.fullmatch(job["locale"]):
            raise ValueError(f'{app} 的 locale 无效：{job["locale"]!r}')
        if any(type(job.get(field, True)) is not bool for field in ("required", "driver")):
            raise ValueError(f"{app} 的 required 和 driver 必须是布尔值")
        if not all(isinstance(job.get(key), str) and job[key].strip() for key in ("title", "entry")):
            raise ValueError(f'{app} 缺少标题或入口：{job}')
        expected = job.get("expected", [])
        if not isinstance(expected, list) or any(not isinstance(x, str) or not x.strip() for x in expected):
            raise ValueError(f"{app} 的断言列表无效")
        if job.get("driver", True) and not expected:
            raise ValueError(f'{app} 的已接入场景须声明状态断言：{job["scene"]}')
        job["key"] = frame_key(job)
        if job["key"] in result:
            raise ValueError(f'重复的帧 ID {job["key"]}')
        result[job["key"]] = job
    paths = {image_path(job) for job in result.values()}
    if len(paths) != len(result):
        raise ValueError(f"{app} 的多帧使用同一个图像路径")
    for job in result.values():
        evidence = job.get("next_action_evidence")
        if evidence is not None and (not isinstance(evidence, str) or not evidence or not job.get("next_action")
                                     or action_result_key(job) not in result):
            raise ValueError(f'缺少已登记的下一步结果帧：{job["key"]}')
    return list(result.values())


def unverified_capture_shards(manifest):
    pending = set()
    for attempt in manifest.get("attempts", []):
        shard = (attempt.get("app"), attempt.get("platform"))
        status = attempt.get("status")
        if status == "failed":
            pending.add(shard)
        elif status == "finished" or attempt.get("driver_status") == "succeeded":
            pending.discard(shard)
        elif status in {"running", "interrupted", "recovered"}:
            pending.add(shard)
    return pending


def publishable(manifest, validation):
    return (manifest["scope"] == "full" and not manifest.get("gaps") and not validation["errors"]
            and not manifest.get("errors") and not unverified_capture_shards(manifest) and bool(manifest["jobs"])
            and any(job["required"] for job in manifest["jobs"])
            and all(source["mode"] == "remote" for source in manifest["sources"].values()))
