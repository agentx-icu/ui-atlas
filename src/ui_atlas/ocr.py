"""Index screenshot text for navigation and follow-up review."""
import json
import subprocess
import tempfile
from pathlib import Path

from .model import DATA, read_json, write_json


def screen_text(root, checked, refresh=False):
    index = root / "evidence" / "ocr.json"
    previous = {} if refresh or not index.is_file() else read_json(index)["frames"]
    frames = checked["frames"]
    saved = {key: previous[key] for key, row in frames.items()
             if key in previous and previous[key]["sha256"] == row["sha256"]}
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
            saved.update({key: row | {"sha256": frames[key]["sha256"]} for key, row in data.items()})
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            error = f"Vision OCR 未完成：{exc}"
    if saved or pending:
        write_json(index, {"frames": saved, "error": error})
    return {"frames": saved, "error": error}
