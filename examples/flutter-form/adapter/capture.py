"""Example standalone native capture driver for the independent Flutter form."""
import base64
import fcntl
import json
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CAPTIONS = {
    "home": "首页输入框和登记按钮均可见。",
    "invalid": "空名称触发“请输入设备名称”，表单仍打开。",
    "saved": "提交显示“已登记：演示设备”。点击“登记另一台设备”后重新打开空表单。",
}


def main(request):
    source, output = Path(request["source"]), Path(request["output"])
    report_file = output / "native-report.json"
    subprocess.run(["flutter", "pub", "get", "--enforce-lockfile"], cwd=source, check=True)
    lock_path = Path(tempfile.gettempdir()) / f"ui-atlas-macos-{os.getuid()}.lock"
    bundle = "org.uiatlas.example.atlasform." + re.sub(r"[^a-z0-9-]", "", request["run_id"].lower())
    container = Path.home() / "Library" / "Containers" / bundle
    if container.exists():
        raise ValueError(f"测试容器已存在 {bundle}")
    settings = source / "macos" / "Runner" / "Configs" / "AppInfo.xcconfig"
    original = settings.read_text()
    isolated, count = re.subn(r"(?m)^PRODUCT_BUNDLE_IDENTIFIER = \S+$", f"PRODUCT_BUNDLE_IDENTIFIER = {bundle}", original)
    if count != 1:
        raise ValueError("无法隔离示例应用的 bundle ID")
    settings.write_text(isolated)
    try:
        with lock_path.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            subprocess.run(["flutter", "drive", "--no-pub", "-d", "macos",
                            "--driver=test_driver/driver.dart", "--target=integration_test/atlas_test.dart"],
                           cwd=source, check=True, env=os.environ | {"UI_ATLAS_FORM_REPORT": str(report_file)})
    finally:
        settings.write_text(original)
        if container.is_dir() and not container.is_symlink():
            shutil.rmtree(container)
    report = json.loads(report_file.read_text())
    kernel, = (source / "build" / "macos" / "Build" / "Products" / "Debug").glob(
        "*.app/Contents/Frameworks/App.framework/Versions/A/Resources/flutter_assets/kernel_blob.bin")
    with kernel.open("rb") as stream:
        fingerprint = hashlib.file_digest(stream, "sha256").hexdigest()
    evidence = output / "evidence" / "sample-macos.json"
    evidence.parent.mkdir(parents=True, exist_ok=True)
    published = []
    for job in request["jobs"]:
        scene = job["scene"]
        row = report["frames"][scene]
        relative = f"images/sample/macos/{scene}/main.png"
        image = output / relative
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(base64.b64decode(row["png"], validate=True))
        row = {"key": job["key"], "image": relative, "layer": "flutter-content",
               "conditions": ["原生 Flutter 集成测试；合成设备名称；结果保存在当前表单状态"],
               "steps": job["entry"].split(" → "), "caption": CAPTIONS[scene],
               "observed": row["observed"], "logical_size": row["logical_size"],
               "device": "macOS 原生 Flutter 窗口", "runtime": platform.mac_ver()[0],
               "build": f'Flutter Debug · {request["source_record"]["commit"]} · kernel SHA-256 {fingerprint}'}
        if job.get("next_action"):
            row["next_action_checked"] = report["next_action_checked"]
        published.append(row)
        temporary = evidence.with_suffix(".tmp")
        temporary.write_text(json.dumps(published, ensure_ascii=False))
        temporary.replace(evidence)
        if os.environ.get("UI_ATLAS_EXAMPLE_PAUSE") == "1":
            print("checkpoint-ready", flush=True)
            time.sleep(600)


if __name__ == "__main__":
    main(json.loads(Path(sys.argv[1]).read_text()))
