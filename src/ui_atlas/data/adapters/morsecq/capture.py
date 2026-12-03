"""Build and drive MorseCQ in a frozen checkout, writing the UI Atlas contract."""
import base64
from collections import defaultdict
from contextlib import contextmanager, nullcontext
import fcntl
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import plistlib
import re
import signal
import subprocess
import sys
import tempfile


ADAPTER = Path(__file__).resolve().parent
KNOWN_FRAMES = {
    (row["scene"], row["frame"])
    for row in json.loads((ADAPTER / "pilot.json").read_text())
}


def replace_once(source, old, new, path):
    if source.count(old) != 1:
        raise ValueError(f"MorseCQ {path.name} has a different integration contract")
    return source.replace(old, new)


def prepare_overlay(app, bundle):
    main = app / "lib/main.dart"
    entry = main.read_text()
    entry = replace_once(
        entry,
        "Future<void> main() async {",
        """Future<void> main({
  Widget Function(Widget)? atlasWrap,
  LocalLearningStore? atlasLearningStore,
  KeyValueStore? atlasPreferences,
  void Function(Future<void> Function())? atlasRelease,
}) async {
  void mount(Widget app) => runApp(atlasWrap?.call(app) ?? app);
  Future<MorsecqApp?> openDesktop() => _openDesktopApp(
    atlasLearningStore: atlasLearningStore,
    atlasPreferences: atlasPreferences,
    atlasRelease: atlasRelease,
  );""",
        main,
    )
    entry = replace_once(entry, "final app = await _openDesktopApp();", "final app = await openDesktop();", main)
    entry = replace_once(entry, "open: _openDesktopApp,", "open: openDesktop,", main)
    entry = replace_once(
        entry, "localeStore: await _openSettingsStore(),",
        "localeStore: atlasPreferences ?? await _openSettingsStore(),\n"
        "      learningStore: atlasLearningStore,",
        main,
    )
    entry = replace_once(
        entry, "Future<MorsecqApp?> _openDesktopApp() async {",
        """Future<MorsecqApp?> _openDesktopApp({
  LocalLearningStore? atlasLearningStore,
  KeyValueStore? atlasPreferences,
  void Function(Future<void> Function())? atlasRelease,
}) async {""",
        main,
    )
    entry = replace_once(
        entry, "final settings = await _openPersistentSettingsStore(root);",
        "final settings = atlasPreferences ?? await _openPersistentSettingsStore(root);", main,
    )
    entry = replace_once(
        entry, "instance.onActivate = desktopShell.showWindow;",
        """instance.onActivate = desktopShell.showWindow;
    atlasRelease?.call(() async {
      desktopShell.dispose();
      await instance.close();
    });""", main,
    )
    entry = replace_once(
        entry, "learningStore: LocalLearningStore.inApplicationSupportDirectory(root),",
        "learningStore: atlasLearningStore ?? LocalLearningStore.inApplicationSupportDirectory(root),", main,
    )
    entry = re.sub(r"(?m)^( +)runApp\(", r"\1mount(", entry)
    support = app / "lib/lifecycle/application_support_directory.dart"
    storage = replace_once(
        support.read_text(),
        "Future<Directory> getMorseCqApplicationSupportDirectory({",
        "Directory? atlasSupportDirectory;\n\n"
        "Future<Directory> getMorseCqApplicationSupportDirectory({",
        support,
    )
    storage = replace_once(
        storage,
        "  final directory = await platformDirectory();",
        "  if (atlasSupportDirectory case final isolated?) return isolated;\n"
        "  final directory = await platformDirectory();",
        support,
    )
    config = app / "macos/Runner/Configs/AppInfo.xcconfig"
    bundle_config = replace_once(
        config.read_text(),
        "PRODUCT_BUNDLE_IDENTIFIER = icu.agentx.morsecq\n",
        f"PRODUCT_BUNDLE_IDENTIFIER = {bundle}\n",
        config,
    )
    entitlements = app / "macos/Runner/DebugProfile.entitlements"
    permissions = plistlib.loads(entitlements.read_bytes())
    permissions["com.apple.security.app-sandbox"] = False
    delegate = app / "macos/Runner/AppDelegate.swift"
    activation = replace_once(
        delegate.read_text(),
        "    super.applicationDidFinishLaunching(notification)\n",
        "    super.applicationDidFinishLaunching(notification)\n"
        "    NSApplication.shared.activate(ignoringOtherApps: true)\n",
        delegate,
    )
    changes = {
        main: entry.encode(),
        support: storage.encode(),
        config: bundle_config.encode(),
        entitlements: plistlib.dumps(permissions),
        delegate: activation.encode(),
        app / "integration_test/ui_atlas_capture_test.dart": (
            ADAPTER / "atlas_capture_test.dart"
        ).read_bytes(),
        app / "integration_test/ui_atlas_capture_identity.dart": (
            ADAPTER / "atlas_capture_identity.dart"
        ).read_bytes(),
        app / "integration_test/ui_atlas_receiving.dart": (ADAPTER / "atlas_receiving.dart").read_bytes(),
        app / "test_driver/ui_atlas_driver.dart": (ADAPTER / "atlas_driver.dart").read_bytes(),
    }
    changes.update({app / "integration_test/ui_atlas_catalog" / asset.name: asset.read_bytes()
                    for asset in ADAPTER.glob("atlas_catalog*.dart")})
    return changes


@contextmanager
def overlay(app, bundle):
    changes = prepare_overlay(app, bundle)
    original = {path: path.read_bytes() if path.exists() else None for path in changes}
    try:
        for path, data in changes.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        yield
    finally:
        for path, data in original.items():
            if data is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(data)
        catalog = app / "integration_test/ui_atlas_catalog"
        if catalog.is_dir() and not any(catalog.iterdir()):
            catalog.rmdir()


def checked(*args, **kwargs):
    return subprocess.check_output(args, text=True, timeout=60, **kwargs).strip()


def get_device(device):
    listing = json.loads(checked("xcrun", "simctl", "list", "devices", "--json"))
    for runtime, entries in listing["devices"].items():
        for entry in entries:
            if entry["udid"] == device and entry["state"] == "Booted":
                runtimes = json.loads(checked("xcrun", "simctl", "list", "runtimes", "--json"))
                release = next(row for row in runtimes["runtimes"] if row["identifier"] == runtime)
                device_type = entry.get("deviceTypeIdentifier", "").rsplit(".", 1)[-1]
                device_name = device_type.replace("-", " ") or entry["name"]
                return device_name, f"iOS {release['version']} ({release['buildversion']})"
    raise ValueError("MorseCQ needs an explicitly selected and booted iPhone simulator")


def stop_local_app(app):
    if not app.exists():
        return
    target = str(app)
    entries = checked("ps", "-axo", "pid=,command=").splitlines()
    pids = []
    for entry in entries:
        parts = entry.strip().split(maxsplit=1)
        if len(parts) != 2:
            continue
        pid, command = parts
        if command == target or command.startswith(f"{target} "):
            pids.append(int(pid))
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    staged.replace(path)


def file_sha(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


@contextmanager
def desktop_focus(request):
    lock_path = Path(request.get("focus_lock") or
                     Path(tempfile.gettempdir()) / f"ui-atlas-macos-{os.getuid()}.lock")
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def run_theme(request, app, jobs, platform, theme, device, build, build_inputs, kind):
    if platform == "ios":
        device_name, os_version = get_device(device)
    else:
        version = checked("sw_vers", "-productVersion")
        system_build = checked("sw_vers", "-buildVersion")
        device_name, os_version = "macOS 原生窗口", f"macOS {version} ({system_build})"
    output = Path(request["output"])
    if not output.is_dir():
        output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="atlas-morsecq-", dir=app.parent.parent) as scratch_name:
        scratch = Path(scratch_name)
        report = scratch / "report.json"
        identity = {"attempt": scratch.name, "theme": theme, "platform": platform, "kind": kind}
        frames = ",".join(sorted({job.get("capture", job["frame"]) for job in jobs}))
        # Acquire a fresh synthetic data root for each theme. On iOS the app
        # resolves a private temporary directory within the simulator.
        pub_get = ["flutter", "pub", "get", "--enforce-lockfile"]
        source_mode = request.get("source_record", {}).get("mode", request.get("source_mode"))
        if source_mode == "offline":
            pub_get.append("--offline")
        subprocess.run(pub_get, cwd=app.parent.parent, check=True, timeout=180)
        target = ("integration_test/ui_atlas_capture_test.dart" if kind == "pilot"
                  else "integration_test/ui_atlas_catalog/atlas_catalog_test.dart")
        argv = [
            "flutter", "drive", "--no-pub",
            f"--target={target}",
            "--driver=test_driver/ui_atlas_driver.dart",
            "-d", device,
            f"--dart-define=MORSECQ_SHOT_PLATFORM={platform}",
            "--dart-define=MORSECQ_SHOT_LOCALES=zh",
            f"--dart-define=MORSECQ_SHOT_THEME={theme}",
            f"--dart-define=UI_ATLAS_MORSECQ_ATTEMPT={scratch.name}",
            f"--dart-define=UI_ATLAS_MORSECQ_FRAMES={frames}",
            f"--dart-define=UI_ATLAS_MORSECQ_STORAGE={scratch / 'profile'}",
        ]
        desktop_bundle = app / "build/macos/Build/Products/Debug/MorseCQ.app/Contents"
        executable = desktop_bundle / "MacOS/MorseCQ"
        failed = None
        try:
            subprocess.run(
                argv,
                cwd=app,
                env={**os.environ, "UI_ATLAS_MORSECQ_REPORT": str(report)},
                check=True,
                timeout=1500 if kind == "catalog" else 900,
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            failed = exc
        finally:
            if platform == "ios":
                subprocess.run(
                    ["xcrun", "simctl", "uninstall", device, "icu.agentx.morsecq"],
                    timeout=30, capture_output=True,
                )
            else:
                stop_local_app(executable)
        if not report.is_file():
            if failed:
                raise failed
            raise ValueError("MorseCQ driver did not return a report")
        data = json.loads(report.read_text(encoding="utf-8"))
        # A fresh file can hold a stale VM response. Check the target kernel's
        # identity before copying any evidence from the report.
        if not isinstance(data, dict) or data.get("atlasCapture") != identity:
            raise ValueError("MorseCQ report does not match this capture attempt, theme, platform and target")
        kernel = (desktop_bundle / "Frameworks/App.framework/Resources/flutter_assets/kernel_blob.bin"
                  if platform == "macos"
                  else app / "build/ios/iphonesimulator/Runner.app/Frameworks/App.framework/flutter_assets/kernel_blob.bin")
        inputs = {**build_inputs, "ui_kernel_sha256": file_sha(kernel)}
        captures = {record["name"]: record for record in data.get("morsecqScreenshots", [])}
        rows = []
        for job in jobs:
            frame = job["frame"]
            captured = job.get("capture", frame)
            trace = data.get("atlasEvidence", {}).get(captured)
            frame_data = captures.get(f"{platform}/zh/{captured}")
            if not trace or frame_data is None:
                continue
            theme_suffix = "" if theme == "light" else f"-{theme}"
            path = Path("images", "morsecq", platform, job["scene"], f"{frame}{theme_suffix}.png")
            row = {
                "caption": job["title"] + "。从应用启动后按路线完成操作。",
                **trace,
                "key": job["key"],
                "image": path.as_posix(),
                "layer": "flutter-content",
                "device": device_name,
                "build": build,
                "build_inputs": inputs,
                "runtime": f"{os_version} · Flutter {inputs['flutter']}",
                "image_size": [frame_data["width"], frame_data["height"]],
            }
            if platform == "ios":
                row["simulator_udid"] = device
            destination = output / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            staged = destination.with_suffix(".tmp")
            staged.write_bytes(base64.b64decode(frame_data["png"], validate=True))
            staged.replace(destination)
            rows.append(row)
        return rows, failed


def main(request):
    jobs = request["jobs"]
    platform = jobs[0]["platform"]
    if platform not in {"ios", "macos"} or any(job["platform"] != platform for job in jobs):
        raise ValueError("MorseCQ capture requires one platform per request")
    if request.get("locale", "zh-Hans") != "zh-Hans":
        raise ValueError("MorseCQ adapter currently captures Simplified Chinese (zh-Hans)")
    device = request.get("device") if platform == "ios" else "macos"
    if not device:
        raise ValueError("MorseCQ iOS capture requires a dedicated simulator UDID")
    source = Path(request["source"]).resolve()
    workspace = Path(request["workspace"]).resolve()
    if source == (workspace / "morsecq").resolve():
        raise ValueError("MorseCQ capture requires an isolated source checkout")
    app = source / "apps/morsecq"
    groups = defaultdict(list)
    for job in jobs:
        if job.get("capture", "").startswith("morse-"):
            groups[(job["theme"], "catalog")].append(job)
        elif job.get("capture") or (job["scene"], job["frame"]) in KNOWN_FRAMES:
            groups[(job["theme"], "pilot")].append(job)
    if not groups:
        return

    commit = checked("git", "-C", str(source), "rev-parse", "HEAD")
    flutter = json.loads(checked("flutter", "--version", "--machine"))
    harness = sha256()
    for asset in sorted([ADAPTER / "capture.py", *ADAPTER.glob("*.dart")]):
        harness.update(asset.read_bytes())
    app_version = re.search(r"(?m)^version: ([^\r\n]+)$", (app / "pubspec.yaml").read_text())
    product_version = app_version[1].strip() if app_version else "调试版"
    build_inputs = {
        "commit": commit,
        "flutter": flutter["frameworkVersion"],
        "engine": flutter["engineRevision"],
        "pubspec_lock_sha256": file_sha(source / "pubspec.lock"),
        "atlas_driver_sha256": harness.hexdigest(),
    }
    build = f"MorseCQ {product_version} · {commit[:12]} · atlas {harness.hexdigest()[:12]}"
    run_tag = sha256(str(Path(request["output"]).resolve()).encode()).hexdigest()[:12]
    rows = []
    errors = []
    evidence = Path(request["output"]) / "evidence" / f"morsecq-{platform}.json"
    with overlay(app, f"icu.agentx.morsecq.atlas.r{run_tag}"):
        for (theme, kind), selected in groups.items():
            try:
                focus = desktop_focus(request) if platform == "macos" else nullcontext()
                with focus:
                    captured, error = run_theme(request, app, selected, platform, theme, device, build, build_inputs, kind)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                errors.append(error)
                continue
            rows.extend(captured)
            write_json(evidence, rows)
            if error:
                errors.append(error)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        raise ValueError("MorseCQ one or more native capture groups failed")


def interrupted(signum, _frame):
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    main(json.loads(Path(sys.argv[1]).read_text()))
