"""Index screenshot text for navigation and follow-up review."""
import json
import subprocess
import tempfile
from pathlib import Path

from .model import DATA, read_json, write_json


def ocr_entry(row):
    return (isinstance(row, dict) and isinstance(row.get("lines"), list)
            and all(isinstance(line, str) for line in row["lines"]))


def screen_text(root, checked, refresh=False):
    index = root / "evidence" / "ocr.json"
    previous = {}
    if not refresh and index.is_file():
        try:
            candidate = read_json(index)
            if isinstance(candidate, dict) and isinstance(candidate.get("frames"), dict):
                previous = candidate["frames"]
        except (OSError, ValueError):
            pass  # The search index can be rebuilt from the validated PNGs.
    frames = checked["frames"]
    saved = {key: entry for key, row in frames.items() if ocr_entry(entry := previous.get(key))
             and entry.get("sha256") == row["sha256"] and not entry.get("error")}
    pending = {key: str(root / row["image"]) for key, row in frames.items() if key not in saved}
    error = None
    if pending:
        try:
            with tempfile.TemporaryDirectory(prefix="ui-atlas-ocr-") as folder:
                request = Path(folder) / "ocr.json"
                write_json(request, pending)
                result = subprocess.run(["xcrun", "swift", str(DATA / "ocr.swift"), str(request)],
                                        capture_output=True, text=True, check=True, timeout=1200)
                data = json.loads(result.stdout)
            if not isinstance(data, dict):
                raise ValueError("OCR 结果须为对象")
            saved.update({key: row | {"sha256": frames[key]["sha256"]} for key, row in data.items()
                          if key in pending and ocr_entry(row)})
            if pending.keys() - saved.keys():
                error = "Vision OCR 缺少部分实拍的有效结果"
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            error = f"Vision OCR 未完成：{exc}"
    if saved or pending:
        write_json(index, {"frames": saved, "error": error})
    return {"frames": saved, "error": error}
