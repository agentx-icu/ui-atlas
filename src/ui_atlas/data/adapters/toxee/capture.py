"""Drive the installed debug app through its real first-run backup wizard."""

import base64
from contextlib import contextmanager, nullcontext
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import uuid

HERE = Path(__file__).resolve().parent
WIZARD_EXPORT = "firstRunBackupWizard.exportButton"
NICKNAME = "图册演示"
PASSWORD = "Atlas-Fixture-8352"
SAVE_LABELS = ("存储", "储存", "保存", "Save")
CANCEL_LABELS = ("取消", "Cancel")
VM_LINE = re.compile(r"Dart VM service is listening on (http://127\.0\.0\.1:\d+(?:/[a-zA-Z0-9_=-]+)?/)")


def command(*args, cwd=None, env=None, timeout=60):
    result = subprocess.run(args, cwd=cwd, env=env, timeout=timeout, check=True, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return result.stdout.strip()


def build_step(args, source, log, env=None):
    with log.open("w") as output:
        subprocess.run(args, cwd=source, env=env, stdout=output, stderr=subprocess.STDOUT,
                       timeout=2400, check=True)


def wait_for(check, label, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(.30)
    raise RuntimeError(f"Timed out waiting for {label}")


def inspect_saved_export(destination):
    """Recognize a new encrypted export only inside the explicitly selected folder."""
    for candidate in destination.glob("*.tox"):
        if candidate.is_symlink() or not candidate.is_file():
            continue
        payload = candidate.read_bytes()
        if payload.startswith(b"toxEsave") and len(payload) > 80:
            return {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload),
                    "format": "toxEsave", "destination": "isolated test folder"}
    return None


def size_of(png):
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError("Capture returned a non-PNG image")
    return list(struct.unpack(">II", png[16:24]))


class Flutter:
    def __init__(self, base):
        self.base = base
        self.isolate = wait_for(self.main_isolate, "Dart main isolate", 70)

    def call(self, method, **params):
        url = self.base + method + "?" + urllib.parse.urlencode(params)
        with urllib.request.urlopen(url, timeout=35) as response:
            rpc = json.load(response)
        if "error" in rpc:
            raise RuntimeError(f"VM service failed: {method} {rpc['error'].get('message', '')}")
        return rpc["result"]

    def main_isolate(self):
        for isolate in self.call("getVM").get("isolates", []):
            if isolate["name"] == "main":
                return isolate["id"]
        return None

    def skill(self, method, **arguments):
        return self.call(f"ext.flutter.flutter_skill.{method}", isolateId=self.isolate, **arguments)

    def wait_skill(self):
        url = self.base + "getIsolate?" + urllib.parse.urlencode({"isolateId": self.isolate})
        def registered():
            with urllib.request.urlopen(url, timeout=10) as response:
                data = json.load(response)
            return "ext.flutter.flutter_skill.tap" in data.get("result", {}).get("extensionRPCs", [])
        wait_for(registered, "Flutter automation extension", 90)

    def l3(self, method, **params):
        result = self.call(f"ext.mcp.toolkit.{method}", isolateId=self.isolate, **params)
        if result.get("ok") is not True:
            raise RuntimeError(f"Toxee toolkit failed: {method} ({result.get('error', 'unknown')})")
        return result

    def state(self):
        return self.call("ext.mcp.toolkit.l3_dump_state", isolateId=self.isolate)

    def setting(self, key, value):
        result = self.call("ext.mcp.toolkit.l3_set_setting", isolateId=self.isolate, key=key, value=value)
        if result.get("ok") is not True:
            raise RuntimeError(f"Could not set fixture preference {key}")

    def visible(self, **selector):
        result = self.skill("waitForElement", timeout=350, **selector)
        return result.get("found") is True

    def contains_text(self, text):
        result = self.skill("getTextContent")
        return text in json.dumps(result, ensure_ascii=False)

    def button_disabled(self, key):
        controls = self.skill("inspectInteractive").get("data", {}).get("elements", [])
        matches = [item for item in controls if item.get("key") == key and item.get("visible")]
        return len(matches) == 1 and matches[0].get("enabled") is False

    def require(self, seconds=22, **selector):
        wait_for(lambda: self.visible(**selector), f"widget {selector}", seconds)

    def tap(self, **selector):
        self.require(**selector)
        result = self.skill("tap", **selector)
        if result.get("success") is not True:
            raise RuntimeError(f"Flutter tap failed on {selector}")
        time.sleep(.35)

    def enter(self, key, value):
        self.require(key=key)
        result = self.skill("enterText", key=key, text=value)
        if result.get("success") is not True:
            raise RuntimeError(f"Flutter text entry failed on {key}")
        actual = self.skill("getTextValue", key=key).get("value")
        if actual != value:
            raise RuntimeError(f"Flutter text did not reach {key}")

    def tap_at_key(self, key, *, onstage=False):
        if onstage:
            point = self.l3("ui_key_center", key=key)
            if (point.get("onstage") is not True or not 0 <= point["x"] < point["viewWidth"]
                    or not 0 <= point["y"] < point["viewHeight"]):
                raise RuntimeError(f"Could not locate onstage key {key}")
            x, y = point["x"], point["y"]
        else:
            item = self.skill("getWidgetProperties", key=key).get("properties")
            if not item or not item.get("visible"):
                raise RuntimeError(f"Could not locate onstage key {key}")
            position, size = item["position"], item["size"]
            x, y = position["x"] + size["width"]/2, position["y"] + size["height"]/2
        result = self.skill("tapAt", x=x, y=y)
        if result.get("success") is not True:
            raise RuntimeError(f"Flutter coordinate tap failed on {key}")
        time.sleep(.5)

    def hide_keyboard(self):
        state = self.call("ext.mcp.toolkit.ui_hide_keyboard", isolateId=self.isolate)
        if state.get("ok") is not True:
            raise RuntimeError("Could not dismiss the soft keyboard before tapping")
        time.sleep(.55)

    def png(self):
        return base64.b64decode(self.skill("screenshot")["image"], validate=True)

    def stable_png(self):
        previous = None
        for _ in range(12):
            frame = self.png()
            if frame == previous:
                return frame
            previous = frame
            time.sleep(.45)
        raise RuntimeError("Flutter view did not settle before capture")


class Native:
    def __init__(self, executable, target, scratch, udid=None):
        self.executable = executable
        self.target = str(target)
        self.scratch = scratch
        self.udid = udid
        self.simulator_ready = False

    def prepare_simulator_window(self):
        if not self.udid or self.simulator_ready:
            return
        simulator = command("xcode-select", "-p") + "/Applications/Simulator.app"
        command("open", "-a", simulator, "--args", "-CurrentDeviceUDID", self.udid)

        def owned_window():
            try:
                return command(self.executable, "bounds", self.target, timeout=5)
            except subprocess.CalledProcessError as exc:
                if "permissions" in (exc.stderr or ""):
                    raise RuntimeError(exc.stderr.strip()) from exc
                return None

        wait_for(owned_window, "owned Simulator window " + self.target, 25)
        self.simulator_ready = True

    def host_png(self):
        self.prepare_simulator_window()
        path = self.scratch / "window.png"
        bounds = json.loads(command(self.executable, "bounds", self.target))
        if self.udid:
            command("xcrun", "simctl", "io", self.udid, "screenshot", "--type=png", path)
        else:
            if command(self.executable, "sheet", self.target) != "present":
                raise RuntimeError("Toxee has no attached native save sheet")
            window_id = command(self.executable, "window-id", self.target)
            if not window_id.isdecimal():
                raise RuntimeError("Toxee could not identify the owned macOS window")
            command(self.executable, "capture-window", self.target, window_id, path, timeout=30)
        return path, bounds[2:]

    def labels(self, path):
        return json.loads(command(self.executable, "ocr", path))

    def button(self, labels, names, right=False, top=False):
        candidates = [row for row in labels if row["label"].strip() in names
                      and (not right or row["x"] >= .50) and (not top or row["y"] < .42)]
        if not candidates:
            return None
        return max(candidates, key=lambda row: row["x"]) if right else candidates[0]

    def locate(self, names, **where):
        def find():
            path, _ = self.host_png()
            return self.button(self.labels(path), names, **where)
        return wait_for(find, "native control " + "/".join(names), 25)

    def click(self, button):
        self.prepare_simulator_window()
        command(self.executable, "click", self.target, str(button["x"]), str(button["y"]))
        time.sleep(.55)

    def folder(self, destination):
        command(self.executable, "folder", self.target, destination)
        time.sleep(.65)
        def selected():
            if command(self.executable, "sheet-value", self.target, destination.name) == "present":
                return True
            path, _ = self.host_png()
            return self.button(self.labels(path), (destination.name, "↪" + destination.name))
        wait_for(selected, f"native selected folder {destination.name}", 15)

    def wait_macos_sheet(self):
        wait_for(lambda: command(self.executable, "sheet", self.target) == "present",
                 "Toxee native save sheet", 12)

    def dismiss_ios_sheet(self):
        path, _ = self.host_png()
        labels = self.labels(path)
        if any("Toxee使用相机" in row["label"].replace(" ", "") for row in labels):
            deny = self.button(labels, ("不允许", "Don’t Allow", "Don't Allow"))
            if not deny:
                raise RuntimeError("The isolated Toxee camera permission prompt has no identifiable Deny button")
            self.click(deny)
            path, _ = self.host_png()
            labels = self.labels(path)
        cancel = self.button(labels, CANCEL_LABELS, top=True)
        if cancel:
            self.click(cancel)
            return
        if not self.button(labels, SAVE_LABELS, right=True, top=True):
            raise RuntimeError("iOS document picker is absent before swipe dismissal")
        command(self.executable, "dismiss-sheet", self.target)
        time.sleep(.65)

    def deny_camera(self):
        path, _ = self.host_png()
        labels = self.labels(path)
        if not any("Toxee使用相机" in row["label"].replace(" ", "") for row in labels):
            return
        if not (deny := self.button(labels, ("不允许", "Don’t Allow", "Don't Allow"))):
            raise RuntimeError("The isolated Toxee camera prompt has no identifiable Deny button")
        self.click(deny)


@contextmanager
def native_focus(request):
    path = Path(request.get("focus_lock") or Path(tempfile.gettempdir()) / f"ui-atlas-macos-{os.getuid()}.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def vm_url(text):
    match = VM_LINE.search(text)
    return match[1] if match else None


def compile_native(source, scratch):
    executable = scratch / "native"
    command("xcrun", "swiftc", HERE / "native.swift", "-o", executable, cwd=source, timeout=120)
    return executable


def configure_bundle(source, bundle_id):
    config = source / "macos/Runner/Configs/AppInfo.xcconfig"
    original = config.read_text()
    replacement = re.sub(r"(?m)^PRODUCT_BUNDLE_IDENTIFIER = \S+$",
                         f"PRODUCT_BUNDLE_IDENTIFIER = {bundle_id}", original)
    if replacement == original:
        raise RuntimeError("Toxee's desktop bundle identifier layout changed")
    config.write_text(replacement)
    return config, original


def bootstrap_dependencies(source, diagnostics):
    env = dict(os.environ)
    if command("git", "-C", source, "remote", "get-url", "origin").startswith("git@github.com:"):
        index = int(env.get("GIT_CONFIG_COUNT", 0))
        env[f"GIT_CONFIG_KEY_{index}"] = "url.git@github.com:.insteadOf"
        env[f"GIT_CONFIG_VALUE_{index}"] = "https://github.com/"
        env["GIT_CONFIG_COUNT"] = str(index + 1)
    build_step(["dart", "tool/bootstrap_deps.dart"], source, diagnostics / "bootstrap.log", env)
    return env


def build(source, platform, bundle_id, diagnostics, *, bootstrapped_env=None):
    revision = command("git", "-C", source, "rev-parse", "HEAD")
    env = bootstrap_dependencies(source, diagnostics) if bootstrapped_env is None else dict(bootstrapped_env)
    build_step(["flutter", "pub", "get", "--enforce-lockfile"], source, diagnostics / "pub.log")
    if platform == "ios":
        build_step(["bash", "tool/build_ios_sim_ffi.sh"], source, diagnostics / "ios-ffi.log",
                   dict(env, ARCHS="arm64" if os.uname().machine == "arm64" else "x86_64"))
        build_step(["flutter", "build", "ios", "--simulator", "--debug", "--no-pub",
                    "--dart-define=FLUTTER_BUILD_MODE=debug", "--dart-define=MCP_BINDING=skill",
                    "--dart-define=TOXEE_L3_TEST=true", "--dart-define=TOXEE_DISABLE_NOTIFICATION_PERMISSION_PROMPT=true",
                    "--dart-define=TOXEE_DISABLE_CALL_PERMISSION_PREWARM=true"],
                   source, diagnostics / "ios-build.log")
        app = source / "build/ios/iphonesimulator/Runner.app"
        ffi = source / "third_party/tim2tox/build/ios/tim2tox_ffi.framework"
        target = app / "Frameworks" / ffi.name
        shutil.copytree(ffi, target, dirs_exist_ok=True, symlinks=True)
        command("codesign", "--force", "--sign", "-", target)
        metadata = app / "Info.plist"
        binary = target / "tim2tox_ffi"
    else:
        env["SDKROOT"] = command("xcrun", "--sdk", "macosx", "--show-sdk-path")
        config, original = configure_bundle(source, bundle_id)
        try:
            build_step(["bash", "run_toxee.sh", "--skip-bootstrap", "--skip-pub-get"], source,
                       diagnostics / "macos-build.log", dict(env, MCP_BINDING="skill", TOXEE_BUILD_ONLY="1"))
        finally:
            config.write_text(original)
        app = source / "build/macos/Build/Products/Debug/Toxee.app"
        metadata = app / "Contents/Info.plist"
        binary = app / "Contents/MacOS/libtim2tox_ffi.dylib"
    with metadata.open("rb") as file:
        info = plistlib.load(file)
    if platform == "macos" and info["CFBundleIdentifier"] != bundle_id:
        raise RuntimeError("Toxee build failed to isolate the desktop bundle ID")
    version = f"{info['CFBundleShortVersionString']}+{info['CFBundleVersion']}"
    engine = json.loads(command("flutter", "--version", "--machine", timeout=120))
    assets = app / ("Frameworks/App.framework/flutter_assets/kernel_blob.bin" if platform == "ios" else
                    "Contents/Frameworks/App.framework/Resources/flutter_assets/kernel_blob.bin")
    source_hashes = {p: command("git", "-C", source / "third_party" / p, "rev-parse", "HEAD")
                     for p in ("chat-uikit-flutter", "tim2tox")}
    with binary.open("rb") as native_binary, assets.open("rb") as kernel:
        native_digest = hashlib.file_digest(native_binary, "sha256").hexdigest()
        kernel_digest = hashlib.file_digest(kernel, "sha256").hexdigest()
    build_facts = {"commit": revision, "submodules": source_hashes,
                   "flutter": engine["frameworkVersion"], "engine": engine["engineRevision"],
                   "pubspec_lock_sha256": hashlib.sha256((source / "pubspec.lock").read_bytes()).hexdigest(),
                   "podfile_lock_sha256": hashlib.sha256((source / platform / "Podfile.lock").read_bytes()).hexdigest(),
                   "native_sha256": native_digest, "ui_kernel_sha256": kernel_digest}
    return app, info["CFBundleIdentifier"], version, build_facts


@contextmanager
def test_overlay(source, variants):
    functions = {
        "chat_locations": "registerAtlasChatLocations",
        "nearby": "configureAtlasNearby",
        "nearby_share": "registerAtlasNearbyShare",
        "camera_ready": "registerAtlasCameraReady",
        "call": "registerAtlasCallFixture",
        "video": "registerAtlasVideoFixture",
    }
    entry = source / "lib/main.dart"
    original = entry.read_text()
    hook = "Future<void> main() async {"
    if original.count(hook) != 1:
        raise RuntimeError("Toxee main entry no longer matches the fixture registration point")
    targets = []
    hashes = {}
    imports = []
    activation = []
    try:
        for variant in sorted(variants):
            fixture = HERE / f"{variant}_fixture.dart"
            target = entry.with_name(f"atlas_{variant}_fixture.dart")
            data = fixture.read_bytes()
            with target.open("xb") as stream:
                targets.append(target)
                stream.write(data)
            hashes[variant] = hashlib.sha256(data).hexdigest()
            imports.append(f"import '{target.name}';\n")
            activation.append(f"\n  if (kDebugMode) {functions[variant]}();")
        entry.write_text("".join(imports) + original.replace(hook, hook + "".join(activation)))
        yield hashes
    finally:
        entry.write_text(original)
        for target in targets:
            target.unlink(missing_ok=True)


def native_transport_overrides(tcp_only, relay_port, udp_port, *, child_prefix=""):
    overrides = {}
    if tcp_only or relay_port is not None or udp_port is not None:
        overrides[f"{child_prefix}TOX_FORCE_TCP_ONLY"] = "1" if tcp_only else "0"
    if relay_port is not None:
        overrides[f"{child_prefix}TOX_TCP_RELAY_PORT"] = str(relay_port)
    if udp_port is not None:
        overrides[f"{child_prefix}TOX_UDP_START_PORT"] = str(udp_port)
    return overrides


@contextmanager
def ios_app(request, app, bundle, scratch, *, tcp_only=False, relay_port=None,
            udp_port=None, before_launch=None):
    udid = request.get("device")
    if not udid:
        raise RuntimeError("Toxee iOS capture needs a run-owned dedicated simulator")
    devices = json.loads(command("xcrun", "simctl", "list", "devices", "booted", "-j"))["devices"]
    runtime, device = next(((runtime, row) for runtime, rows in devices.items()
                            for row in rows if row["udid"] == udid), (None, None))
    if device is None or not device["name"].lower().replace(" ", "-").startswith("ui-atlas"):
        raise RuntimeError("Toxee refuses to install into an unowned iOS simulator")
    origin = subprocess.run(["xcrun", "simctl", "get_app_container", udid, bundle, "app"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    if origin.returncode == 0:
        raise RuntimeError("Destination simulator already contains a Toxee installation")
    command("xcrun", "simctl", "spawn", udid, "defaults", "write", "NSGlobalDomain",
            "AppleLanguages", "-array", "zh-Hans", "en-US")
    command("xcrun", "simctl", "spawn", udid, "defaults", "write", "NSGlobalDomain", "AppleLocale", "zh_CN")
    command("xcrun", "simctl", "ui", udid, "appearance", "light")
    command("xcrun", "simctl", "install", udid, app)
    try:
        command("xcrun", "simctl", "status_bar", udid, "override", "--time", "9:41",
                "--dataNetwork", "wifi", "--wifiMode", "active", "--wifiBars", "3",
                "--cellularMode", "active", "--cellularBars", "4", "--batteryState", "charged",
                "--batteryLevel", "100")
        data = Path(command("xcrun", "simctl", "get_app_container", udid, bundle, "data"))
        if before_launch is not None:
            before_launch(data)
        overrides = native_transport_overrides(tcp_only, relay_port, udp_port,
                                                child_prefix="SIMCTL_CHILD_")
        env = dict(os.environ, **overrides) if overrides else None
        launched = command("xcrun", "simctl", "launch", udid, bundle,
                           "-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN", env=env)
        pid = int(launched.rsplit(": ", 1)[-1])
        destination = data / "Documents" / "AtlasBackup"
        destination.mkdir(parents=True, exist_ok=False)
        def discover_vm():
            lines = command("xcrun", "simctl", "spawn", udid, "log", "show", "--last", "2m", "--style", "compact",
                            "--predicate", f'processIdentifier == {pid} AND eventMessage BEGINSWITH "flutter: The Dart VM service"')
            return vm_url(lines)
        url = wait_for(discover_vm, "Toxee iOS VM service", 45)
        yield Flutter(url), device["name"], "iOS " + runtime.rsplit(".iOS-", 1)[-1].replace("-", "."), destination
    finally:
        for args in (("status_bar", udid, "clear"), ("terminate", udid, bundle), ("uninstall", udid, bundle)):
            subprocess.run(["xcrun", "simctl", *args], capture_output=True, timeout=30)


@contextmanager
def macos_app(app, bundle, scratch, *, tcp_only=False, relay_port=None, udp_port=None):
    exe = app / "Contents/MacOS/Toxee"
    container = Path.home() / "Library/Containers" / bundle
    if container.exists():
        raise RuntimeError("The isolated Toxee container already exists")
    destination = scratch / "AtlasBackup"
    destination.mkdir()
    env = dict(os.environ, TOXEE_DISABLE_NOTIFICATION_PERMISSION_PROMPT="true",
               TOXEE_DISABLE_CALL_PERMISSION_PREWARM="true", FLUTTER_ENGINE_SWITCHES="1",
               FLUTTER_ENGINE_SWITCH_1="vm-service-port=0")
    env.update(native_transport_overrides(tcp_only, relay_port, udp_port))
    log = scratch / "macos-stdout.log"
    with log.open("w") as stdout:
        process = subprocess.Popen([exe, "-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN",
                                    "-AppleInterfaceStyle", "Light", "-NSRequiresAquaSystemAppearance", "YES"],
                                   cwd=exe.parent, env=env, stdout=stdout, stderr=subprocess.STDOUT)
    try:
        url = wait_for(lambda: vm_url(log.read_text(errors="replace")), "Toxee desktop VM service", 45)
        yield Flutter(url), process.pid, "macOS " + command("sw_vers", "-productVersion"), destination
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        if container.exists():
            shutil.rmtree(container)


def open_encrypted_backup(ui, stage):
    try:
        ui.require(key=WIZARD_EXPORT)
        ui.tap_at_key(WIZARD_EXPORT)
        ui.enter("settings_export_password_field", PASSWORD)
        ui.enter("settings_export_password_confirm_field", PASSWORD)
        ui.hide_keyboard()
        ui.require(key="settings_export_password_ok_button")
        ui.tap_at_key("settings_export_password_ok_button")
    except RuntimeError as error:
        raise RuntimeError(f"{stage}: {error}") from error


def capture_backup_sections(capture_auth, jobs, focus, backup):
    # Close the preview-only app before the native save and restore producer.
    # Preview dialogs and their dismissal cannot affect the actual save flow.
    preview = [job for job in jobs if job.get("phase") is not None]
    save = [job for job in jobs if job.get("phase") is None]
    if preview:
        capture_auth(preview, "auth-preview", focus())
    if save or backup is not None:
        capture_auth(save, "auth", focus(), restore_input=backup)


PLAINTEXT_RESULTS = {
    "plaintext-kept": ("保留副本", "已保留", "staged-copy-kept"),
    "plaintext-deleted": ("删除本次副本", "已删除本次生成", "staged-copy-deleted"),
    "plaintext-changed": ("删除本次副本", "已变动或无法确认", "changed-copy-preserved"),
    "plaintext-missing": ("删除本次副本", "原位置已找不到", "staged-copy-missing"),
    "plaintext-delete-failed": ("删除本次副本", "未能删除", "staged-copy-delete-rejected"),
}


def capture_plaintext(ui, native, destination, jobs, record):
    downloads = destination.parent / "Downloads"
    downloads.mkdir(exist_ok=True)
    witness = downloads / "fixture-witness.bin"
    witness.write_bytes(b"independent backup witness")
    scene = "toxee-first-backup-save-cancelled"
    for frame, (button, message, observation) in PLAINTEXT_RESULTS.items():
        if (scene, frame) not in jobs:
            continue
        before = set(downloads.glob("*.tox"))
        ui.tap(key=WIZARD_EXPORT)
        ui.tap_at_key("settings_export_password_plaintext_button")
        ui.tap_at_key("settings_export_unencrypted_confirm_button")
        native.locate(SAVE_LABELS, right=True, top=True)
        native.dismiss_ios_sheet()
        ui.require(key="firstRunBackupWizard.deleteCancelledCopy")
        stage_files = set(downloads.glob("*.tox")) - before
        if len(stage_files) != 1:
            raise RuntimeError("Cancellation did not leave exactly one new plaintext staging file")
        stage = stage_files.pop()
        original = stage.read_bytes()
        if original.startswith(b"toxEsave") or len(original) < 80:
            raise RuntimeError("Cancellation did not produce a valid-sized plaintext staging file")
        changed = False
        try:
            if frame == "plaintext-changed":
                stage.write_bytes(original + b"fixture change")
            elif frame == "plaintext-missing":
                stage.rename(downloads / "fixture-moved.tox.hold")
            elif frame == "plaintext-delete-failed":
                os.chflags(stage, stat.UF_IMMUTABLE)
                changed = True
            ui.tap(text=button)
            wait_for(lambda: ui.contains_text(message), "plaintext decision status " + message, 15)
            if witness.read_bytes() != b"independent backup witness":
                raise RuntimeError("The unrelated witness changed")
            if frame in ("plaintext-deleted", "plaintext-missing"):
                if stage.exists():
                    raise RuntimeError("Staging file is unexpectedly still present")
            elif stage.read_bytes() != original + (b"fixture change" if frame == "plaintext-changed" else b""):
                raise RuntimeError("The expected staging file contents changed")
            png = ui.stable_png()
            record(scene, frame, "flutter-content",
                   f"取消了真实 iOS 系统保存，随后选择「{button}」。应用显示「{message}」对应状态，已核对本次文件及独立样本。",
                   ["system-picker-dismissed", observation, "unrelated-file-unchanged"],
                   ["从首次备份选择不加密导出", "取消 iOS 系统保存", jobs[scene, frame]["fixture"],
                    f"点击{button}", "核对应用状态和文件系统"],
                   png, size_of(png), tested_file_condition=jobs[scene, frame]["fixture"])
        finally:
            if changed and stage.is_file():
                os.chflags(stage, 0)


def choose_ios_destination(native):
    def inspect():
        path, _ = native.host_png()
        labels = native.labels(path)
        save = native.button(labels, SAVE_LABELS, right=True, top=True)
        return labels, save
    for _ in range(12):
        labels, save = inspect()
        header = [r for r in labels if r["y"] < .19]
        if any("atlasbackup" in r["label"].replace(" ", "").lower() for r in header) and save:
            return
        folder = next((r for r in labels if r["y"] >= .19 and
                       "atlasbackup" in r["label"].replace(" ", "").lower()), None)
        if folder and save:
            native.click({"x": folder["x"], "y": folder["y"] - .05})
        elif save and any("downloa" in r["label"].lower() or "搜索" in r["label"] for r in labels):
            native.click({"x": .093, "y": save["y"]})
        else:
            time.sleep(.5)
    raise RuntimeError("Could not verify the iOS picker selected the isolated AtlasBackup folder")


def capture_kept_backup_retry(ui, native, destination, jobs, record):
    downloads = destination.parent / "Downloads"
    before = set(downloads.glob("*.tox"))
    kept = {("toxee-first-backup-save-cancelled", "plaintext-kept"):
            {"fixture": "保留本轮未加密的隔离暂存副本"}}
    capture_plaintext(ui, native, destination, kept, lambda *_args, **_extra: None)
    retained = set(downloads.glob("*.tox")) - before
    if len(retained) != 1:
        raise RuntimeError("The retained plaintext backup must be unique")
    original = retained.pop()
    digest = hashlib.sha256(original.read_bytes()).hexdigest()

    ui.tap(key=WIZARD_EXPORT)
    ui.require(text="设置导出密码")
    wait_for(lambda: ui.contains_text("你保留的未加密副本"), "retained copy warning in reopened password form", 12)
    ui.require(key="settings_export_password_field")
    ui.require(key="settings_export_password_confirm_field")
    png = ui.stable_png()
    record("toxee-first-backup-password", "keep-copy-retry", "flutter-content",
           "保留未加密的临时文件后重新打开导出面板。真实页面提醒重新导出会创建新文件，原副本仍在原处。",
           ["plaintext-copy-kept", "retry-password-prompt"],
           ["取消系统保存", "保留未加密副本", "重新打开并核对密码提醒"], png, size_of(png))
    if ("toxee-first-backup-save", "new-encrypted-target") not in jobs:
        return

    ui.enter("settings_export_password_field", PASSWORD)
    ui.enter("settings_export_password_confirm_field", PASSWORD)
    ui.hide_keyboard()
    ui.tap_at_key("settings_export_password_ok_button")
    choose_ios_destination(native)
    native.locate(SAVE_LABELS, right=True, top=True)
    picker, _ = native.host_png()
    picker_png = picker.read_bytes()
    if not native.button(native.labels(picker), SAVE_LABELS, right=True, top=True) or list(destination.iterdir()):
        raise RuntimeError("Encrypted retry did not stop at a verified empty target")
    if hashlib.sha256(original.read_bytes()).hexdigest() != digest:
        raise RuntimeError("New export changed the retained plaintext fixture")
    record("toxee-first-backup-save", "new-encrypted-target", "system-screen",
           "保留原副本后发起加密导出。系统保存器显示选定的独立 AtlasBackup 测试目录，确认前仍为空，原暂存副本的字节不变。",
           ["native-encrypted-retry-picker", "separate-target-empty", "plaintext-copy-preserved"],
           ["重试并填写新的导出密码", "打开系统保存器", "核对隔离目标目录和原副本"],
           picker_png, size_of(png))


def capture_pilot(request, ui, native, runtime, destination, output, platform, build_id, build_facts,
                  rows=None, restore_input=None):
    jobs = {(item["scene"], item["frame"]): item for item in request["jobs"]}
    cancelled_scene = "toxee-first-backup-save-cancelled"
    saved_scene = "toxee-first-backup-save"
    native_layer = "system-screen" if platform == "ios" else "native-window"
    rows = [] if rows is None else rows
    desktop = platform == "macos"
    conditions = ["合成演示身份，独立账号和目标目录；正式注册入口与原生保存组件",
                  "Flutter 调试驱动操作应用内控件；系统按钮按原生窗口可见文本操作",
                  "测试编译关闭通知请求和通话权限预热"]
    if desktop:
        conditions.append("专用 macOS 沙盒 Bundle ID；系统面板语言跟随本机")
    else:
        conditions.append("iOS 专用模拟器；测试目标为 Toxee 文档内的 AtlasBackup 文件夹")

    def record(scene, frame, layer, caption, observed, steps, png, logical_size, **extra):
        job = jobs.get((scene, frame))
        if not job:
            return
        image = Path("images/toxee") / platform / scene / f"{frame}.png"
        path = output / image
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".png.tmp")
        temp.write_bytes(png)
        temp.replace(path)
        rows.append({"key": job["key"], "image": image.as_posix(), "layer": layer, "caption": caption,
                     "observed": observed, "conditions": conditions, "steps": steps,
                     "device": "macOS 原生窗口" if desktop else native.target,
                     "runtime": runtime, "logical_size": logical_size, "build": build_id,
                     "build_inputs": build_facts, **extra})
        write_evidence(output, platform, rows)

    ui.wait_skill()
    if desktop:
        ui.call("ext.mcp.toolkit.l3_window_state", isolateId=ui.isolate, state="bounds", width=1280, height=800)

    def auth_frame(scene, caption, steps):
        job = jobs.get((scene, "main"))
        if not job:
            return
        assert_route(ui, job["checks"], {})
        png = ui.stable_png()
        record(scene, "main", "flutter-content", caption, ["route-state-verified"], steps, png,
               size_of(png), route_checks=job["checks"])

    ui.tap(text="注册新账号")
    auth_frame("toxee-create-identity", "正式注册表单已打开，尚未提交或创建账号。", ["从真实欢迎页点注册新账号", "核对昵称表单"])
    if restore_input is None and all(item.get("phase") == "auth-register" for item in jobs.values()):
        return rows
    ui.enter("register_page_nickname_field", NICKNAME)
    ui.hide_keyboard()
    ui.tap(key="register_page_register_button")
    ui.require(text="保存你的账户文件")
    auth_frame("toxee-first-backup", "注册完成后进入首次备份向导，尚未导出文件。", ["注册合成账号", "核对首次备份向导"])
    if ("toxee-first-backup-password", "main") in jobs or ("toxee-first-backup-unencrypted", "main") in jobs:
        ui.tap(key=WIZARD_EXPORT)
        auth_frame("toxee-first-backup-password", "输入两次本次导出的密码。截图时尚未提交或写入。", ["点立即导出", "确认两个导出密码字段在场"])
        if ("toxee-first-backup-unencrypted", "main") in jobs:
            ui.tap_at_key("settings_export_password_plaintext_button")
            auth_frame(
                "toxee-first-backup-unencrypted", "未加密导出的私钥风险确认。截图时保留该确认，尚未提交。",
                ["留空导出密码", "点不加密导出", "核对风险确认控件"],
            )
            ui.skill("goBack")
            time.sleep(.55)
        ui.tap(key="settings_export_password_cancel_button")
    if ("toxee-first-backup-later", "main") in jobs:
        ui.tap(key="firstRunBackupWizard.laterButton")
        auth_frame("toxee-first-backup-later", "提醒跳过备份后丢失本机的账号恢复风险，截图时未确认跳过。", ["点稍后再说", "核对跳过确认控件"])
        ui.skill("goBack")
        time.sleep(.55)
    if not desktop and any(job.get("phase") == "auth-plaintext" for job in jobs.values()):
        capture_plaintext(ui, native, destination, jobs, record)
    if not desktop and any(job.get("phase") == "backup-recheck" for job in jobs.values()):
        capture_kept_backup_retry(ui, native, destination, jobs, record)
    if restore_input is None and not any(job.get("phase") is None for job in jobs.values()):
        return rows
    open_encrypted_backup(ui, "initial encrypted export")
    if desktop:
        native.wait_macos_sheet()
        native.locate(CANCEL_LABELS)
        native.folder(destination)
    else:
        choose_ios_destination(native)
    if desktop:
        native.click(native.locate(CANCEL_LABELS))
    else:
        native.dismiss_ios_sheet()
    ui.require(text="重新保存")
    if list(destination.iterdir()):
        raise RuntimeError("Cancel left a file at the explicitly selected destination")
    cancel_png = ui.stable_png()
    cancel_state = ["system-picker-dismissed", "backup-page-visible", "selected-destination-empty"]
    clip = "从系统面板取消后回到首次备份。已选目的地为空，可以重新保存。"
    if not desktop:
        stage = inspect_saved_export(destination.parent / "Downloads")
        if stage is None:
            raise RuntimeError("iOS cancellation message lacked the Files-visible encrypted staging copy")
        cancel_state.append("staged-copy-retained")
        clip = "从 iOS 文件保存取消后返回首次备份。选定文件夹为空，Toxee → Downloads 中仍有加密副本，可以重新保存。"
    open_encrypted_backup(ui, "reopen encrypted export after cancellation")
    if desktop:
        native.wait_macos_sheet()
        native.locate(CANCEL_LABELS)
        native.folder(destination)
    else:
        choose_ios_destination(native)
    save_button = native.locate(SAVE_LABELS, right=True, top=not desktop)
    record(cancelled_scene, "after-dismiss", "flutter-content", clip, cancel_state,
           ["注册演示账号", "设置独立的导出密码", "打开实际系统保存面板并取消", "确认目的地仍为空", "点重新保存并确认系统面板再次打开"],
           cancel_png, size_of(cancel_png), next_action_checked="reopen-picker")
    if list(destination.iterdir()):
        raise RuntimeError("Capturing a save panel after a previous write would misrepresent its state")
    if desktop:
        native_path, native_size = native.host_png()
    else:
        native_path = native.scratch / "device-raw.png"
        command("xcrun", "simctl", "io", request["device"], "screenshot", "--type=png", native_path)
        native_size = size_of(cancel_png)
    if not native.button(native.labels(native_path), SAVE_LABELS, right=True, top=not desktop):
        raise RuntimeError("The captured native window does not show the expected Save action")
    record(saved_scene, "picker", native_layer, "重新打开的系统保存面板，等待确认写入测试位置。",
           ["system-picker-visible", "selected-destination-empty"], ["重新保存", "输入并确认导出密码", "选中测试位置", "核对写入前的系统按钮"],
           native_path.read_bytes(), native_size)
    native.click(save_button)
    controlled_retry = False
    saved_folder = destination
    if desktop:
        def write_or_error():
            actual = inspect_saved_export(destination)
            if actual:
                return actual
            if ui.contains_text("无法保存账户文件") and ui.visible(key=WIZARD_EXPORT):
                return "error"
            return None
        result = wait_for(write_or_error, "external backup write or app error", 25)
        if result == "error":
            if list(destination.iterdir()):
                raise RuntimeError("External save error has unexpected destination contents")
            fail_png = ui.stable_png()
            sandbox = Path.home() / "Library/Containers" / request["macos_test_bundle"] / "Data/Documents/AtlasInside"
            sandbox.mkdir(parents=True, exist_ok=False)
            open_encrypted_backup(ui, "retry encrypted export in the app sandbox")
            native.wait_macos_sheet()
            native.folder(sandbox)
            native.click(native.locate(SAVE_LABELS, right=True))
            written = wait_for(lambda: inspect_saved_export(sandbox), "encrypted file at sandbox retry destination", 25)
            saved_folder = sandbox
            record(saved_scene, "external-save-failed", "flutter-content",
                   "系统保存面板已选应用沙盒外的隔离目录。点击保存后，应用提示无法创建账户文件，选定目录仍为空。改选沙盒内测试文件夹后可写入。",
                   ["external-save-rejected", "selected-destination-empty", "backup-page-visible"],
                   ["核对系统面板显示外部选定目录", "实际点击保存", "核对应用错误和空目录", "改选沙盒内测试文件夹并核对写入"],
                   fail_png, size_of(fail_png), next_action_checked="retry-sandbox-destination")
            controlled_retry = True
        else:
            written = result
    else:
        written = wait_for(lambda: inspect_saved_export(destination), "encrypted file at selected destination", 30)
    wait_for(lambda: ui.call("ext.mcp.toolkit.l3_dump_state", isolateId=ui.isolate).get("homeShellTab"),
             "post-backup home shell", 50)
    home_png = ui.stable_png()
    if restore_input is not None:
        for path in saved_folder.glob("*.tox"):
            if path.is_symlink():
                continue
            payload = path.read_bytes()
            if hashlib.sha256(payload).hexdigest() == written["sha256"]:
                state = ui.state()
                identity = state["currentAccountToxId"]
                restore_input.update(data=base64.b64encode(payload).decode("ascii"),
                                     sha256=written["sha256"], identity=identity)
                break
        if not restore_input:
            raise RuntimeError("Could not verify which encrypted export to use for round-trip restore")
    location = "沙盒内重试的隔离文件夹" if controlled_retry else "指定测试文件夹"
    record(saved_scene, "after-save", "flutter-content",
           f"点击系统保存后进入首页。已在{location}查到带 toxEsave 加密标识的 .tox 文件，恢复尚待验证。",
           ["encrypted-file-written", "home-visible"], ["实际点击系统保存按钮", "在指定位置核对非空 .tox 文件与加密标识", "核对首页壳层已加载"],
           home_png, size_of(home_png), verified_export=written)
    return rows


def write_evidence(output, platform, rows):
    evidence = output / "evidence" / f"toxee-{platform}.json"
    evidence.parent.mkdir(parents=True, exist_ok=True)
    temp = evidence.with_suffix(".tmp")
    temp.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    temp.replace(evidence)


def restore_export(jobs, context, payload, output, platform, build_id, facts, rows, *, cleanup_ids=None):
    planned = {job["scene"]: job for job in jobs}
    conditions = ["上一步用原生保存组件写入的真实加密 .tox，文件字节以 SHA-256 核对。",
                  "隔离的第二个应用实例。调试文件选择入口提供同一备份，后续密码校验、身份确认和登录使用实际产品流程。"]
    password_scene = "toxee-first-backup-restore-password"
    review_scene = "toxee-import-tox-review"
    complete_scene = "toxee-first-backup-restore-complete"

    with context as (ui, target, runtime, _):
        def frame(scene, assertions, caption, steps, checked=None):
            if scene not in planned:
                return
            job = planned[scene]
            png = ui.stable_png()
            image = Path("images/toxee") / platform / scene / (job["frame"] + ".png")
            path = output / image
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_bytes(png)
            temp.replace(path)
            row = {"key": job["key"], "image": image.as_posix(), "layer": "flutter-content",
                   "observed": assertions, "caption": caption, "steps": steps, "conditions": conditions,
                   "device": str(target) if platform == "ios" else "macOS 原生窗口",
                   "runtime": runtime, "logical_size": size_of(png), "build": build_id, "build_inputs": facts,
                   "backup_sha256": payload["sha256"]}
            if checked:
                row["next_action_checked"] = checked
            rows.append(row)
            write_evidence(output, platform, rows)

        ui.wait_skill()
        ui.require(key="login_page_restore_from_tox_file")
        if ui.state().get("savedAccountToxIds"):
            raise RuntimeError("Restore verification needs an empty test account store")
        ui.l3("l3_set_account_import_pick_path", contentB64=payload["data"], fileName="atlas-backup.tox")
        ui.tap(key="login_page_restore_from_tox_file")
        ui.require(key="login_quick_password_field")
        ui.hide_keyboard()
        frame(password_scene, ["encrypted-backup-password-prompt"],
              "打开加密备份后要求输入导出密码，身份尚未写入。",
              ["进入从 .tox 文件恢复", "提供上一步保存的加密文件", "核对密码提示"])
        ui.enter("login_quick_password_field", PASSWORD)
        ui.hide_keyboard()
        ui.tap_at_key("password_prompt_ok_button")
        ui.require(text="核对待导入身份")
        if not ui.contains_text(payload["identity"][:64]):
            selectable = ui.skill("findByType", type="SelectableText").get("elements", [])
            if not selectable:
                raise RuntimeError("Import review did not expose an identity")
        frame(review_scene, ["backup-decrypted", "import-review-visible"],
              "用正确导出密码解锁后，实际导入页面显示待确认的身份信息。本帧尚未确认导入。",
              ["输入导出密码", "解密真实 .tox", "核对身份预览"])
        buttons = [item for item in ui.skill("findByType", type="FilledButton").get("elements", [])
                   if item["type"] == "FilledButton" and item.get("coordinatesReliable")]
        if len(buttons) != 1:
            raise RuntimeError("Could not uniquely identify the import-confirmation button")
        position, size = buttons[0]["position"], buttons[0]["size"]
        ui.skill("tapAt", x=position["x"] + size["width"] / 2, y=position["y"] + size["height"] / 2)
        expected_public_key = payload["identity"][:64].casefold()
        def stored_identity():
            state = ui.state()
            return next((value for value in state.get("savedAccountToxIds", [])
                         if value[:64].casefold() == expected_public_key), None)
        saved_identity = wait_for(stored_identity, "matching saved account public key", 35)
        if cleanup_ids is not None:
            cleanup_ids.add(saved_identity)
        key = "login_page_account_card:" + saved_identity
        ui.require(key=key, seconds=35)
        ui.tap_at_key(key)
        if ui.visible(key="login_quick_password_field"):
            ui.enter("login_quick_password_field", PASSWORD)
            ui.hide_keyboard()
            ui.tap_at_key("password_prompt_ok_button")
        wait_for(lambda: str(ui.state().get("currentAccountToxId") or "")[:64].casefold() == expected_public_key and
                         bool(ui.skill("findByType", type="HomePage").get("elements")), "restored identity at home", 40)
        if cleanup_ids is not None:
            active_identity = str(ui.state().get("currentAccountToxId") or "")
            if active_identity[:64].casefold() == expected_public_key:
                cleanup_ids.add(active_identity)
        frame(complete_scene, ["identity-matched", "restore-login-confirmed"],
              "从真实加密备份恢复的同一个演示身份已通过账户入口登录。此 .tox 验证仅覆盖身份。",
              ["确认导入身份", "核对保存账号与导出身份相同", "点击恢复后的账号", "确认已登录同一身份"],
              checked="login-restored-account")


def assert_route(ui, checks, fixture):
    for check in checks:
        if "key" in check:
            ui.require(key=check["key"].format_map(fixture))
        elif "text" in check:
            wait_for(lambda: ui.contains_text(check["text"]), f"route text {check['text']}", 10)
        elif "state" in check:
            value = check["equals"].format_map(fixture)
            def current_value():
                observed = ui.state()
                for field in check["state"].split("."):
                    observed = observed.get(field) if isinstance(observed, dict) else None
                return str(observed).casefold() == value.casefold()
            wait_for(current_value, f"active route state {check['state']}", 10)
        elif "value_key" in check:
            actual = ui.skill("getTextValue", key=check["value_key"]).get("value")
            if actual != check["equals"].format_map(fixture):
                raise RuntimeError(f"Field state did not match: {check['value_key']}")
        elif "disabled_key" in check:
            key = check["disabled_key"].format_map(fixture)
            wait_for(lambda: ui.button_disabled(key), f"unique disabled button {key}", 12)
        else:
            wait_for(lambda: ui.skill("findByType", type=check["type"]).get("elements"),
                     f"route widget {check['type']}", 10)


def provision_seed(ui, source, platform, scratch):
    ui.wait_skill()
    ui.require(text="注册新账号", seconds=45)
    account = ui.l3("l3_register_account", nickname="林小雨", statusMessage="图册演示")
    wait_for(lambda: ui.call("ext.mcp.toolkit.l3_dump_state", isolateId=ui.isolate).get("homeShellTab"),
             "seeded app home", 50)
    if platform == "macos":
        ui.l3("l3_window_state", state="bounds", width=1280, height=800)
    driver = scratch / "seed.dart"
    driver.write_text((HERE / "seed.dart").read_text().replace("ATLAS_SOURCE", source.as_uri()))
    result = scratch / "seed.json"
    args = ["dart", f"--packages={source / '.dart_tool/package_config.json'}", driver, result]
    request = {"vm": ui.base.replace("http:", "ws:", 1) + "ws", "isolate": ui.isolate,
               "platform": "desktop" if platform == "macos" else "ios", "toxId": account["toxId"]}
    process = subprocess.run(args, cwd=source, input=json.dumps(request), capture_output=True, text=True, timeout=120)
    if process.returncode != 0:
        safe = re.sub(r"[A-Fa-f0-9]{12,}|wss?://\S+", "[fixture token]", process.stderr)
        raise RuntimeError("Toxee synthetic chat seed failed: " + safe[-1200:])
    ui.l3("l3_set_connection", connected="true")
    ui.setting("languageCode", "zh-Hans")
    ui.setting("themeMode", "light")
    fixture = json.loads(result.read_text())
    address = bytes.fromhex(fixture["peer"]) + b"\0" * 4
    checksum = [0, 0]
    for index, byte in enumerate(address):
        checksum[index % 2] ^= byte
    fixture["peer_address"] = (address + bytes(checksum)).hex().upper()
    return fixture


def seeded_route(ui, platform, fixture, route):
    desktop = platform == "macos"
    for action in route:
        if "root" in action:
            ui.l3("l3_force_home_root", tab="chats")
            tab = action["root"]
            name = ("sidebar_" if desktop else "bottom_nav_") + tab + "_tab"
            if tab != "chats":
                ui.tap(key=name)
                if ui.state().get("homeShellTab") != tab:
                    ui.l3("l3_force_home_root", tab=tab)
            wait_for(lambda: ui.state().get("homeShellTab") == tab, f"foreground tab {tab}", 12)
        elif "tap" in action:
            ui.tap(key=action["tap"].format_map(fixture))
        elif "tap_at" in action:
            ui.tap_at_key(action["tap_at"].format_map(fixture), onstage=True)
        elif "tap_text" in action:
            ui.tap(text=action["tap_text"])
        elif "scroll" in action:
            response = ui.skill("scroll", key=action["scroll"])
            if response.get("success") is not True:
                raise RuntimeError(f"Could not scroll to {action['scroll']}")
            time.sleep(.35)
        elif "call_fixture" in action:
            result = ui.call("ext.ui_atlas.callFixture", isolateId=ui.isolate, mode=action["call_fixture"], peer=fixture["peer"])
            if result.get("ok") is not True:
                raise RuntimeError(f"Call fixture failed: {action['call_fixture']}")
            time.sleep(.55)
        elif "video_fixture" in action:
            mode = action["video_fixture"]
            result = ui.call("ext.ui_atlas.videoFixture", isolateId=ui.isolate, mode=mode, peer=fixture["peer"])
            if result.get("ok") is not True:
                raise RuntimeError(f"Video fixture failed: {mode}")
            time.sleep(.55)
        elif "open" in action:
            peer = action["open"] == "peer"
            identifier = fixture[action["open"]]
            if not identifier:
                raise RuntimeError("Synthetic chat fixture is absent")
            if desktop:
                ui.l3("l3_open_chat", **{"userId" if peer else "groupId": identifier})
            else:
                name = "conversation_list_item:" + ("c2c_" if peer else "group_") + identifier
                ui.tap(key=name)
                if not ui.skill("findByType", type="TencentCloudChatMessage").get("elements") and ui.visible(key=name):
                    ui.tap_at_key(name)
            ui.hide_keyboard()
        elif "enter" in action:
            key, value = action["enter"]
            ui.enter(key, value.format_map(fixture))
            ui.hide_keyboard()
        elif "search" in action:
            keyword = action["search"]
            ui.enter("message_search_field", keyword)
            ui.require(key="search_result_group:" + fixture["group"], seconds=14)
            ui.hide_keyboard()
        elif "l3" in action:
            ui.l3(action["l3"], **action["args"])
        else:
            raise RuntimeError("Unrecognized Toxee catalog route step")


def require_capture_text(png, fragments, scratch, confidence=0.35):
    candidate = scratch / "candidate.png"
    candidate.write_bytes(png)
    request = scratch / "screen-text.json"
    request.write_text(json.dumps({"candidate": str(candidate)}))
    result = json.loads(command("xcrun", "swift", HERE.parents[1] / "ocr.swift", request, str(confidence), timeout=75))
    recognized = " ".join(result["candidate"]["lines"])
    if not all(text in recognized for text in fragments):
        raise RuntimeError("Current pixels did not corroborate the required foreground text")


def capture_seeded(jobs, context, source, output, platform, build_id, facts, scratch, rows,
                   native_helper=None, request=None):
    failed = []
    with context as (ui, target, runtime, _):
        fixture = provision_seed(ui, source, platform, scratch)
        for job in jobs:
            try:
                seeded_route(ui, platform, fixture, job["route"])
                if job.get("camera_denied"):
                    if platform != "ios" or native_helper is None or request is None:
                        raise RuntimeError("Camera denial requires native handling on the dedicated iOS device")
                    with native_focus(request):
                        Native(native_helper, target, scratch, request["device"]).deny_camera()
                assert_route(ui, job["checks"], fixture)
                if job.get("motion"):
                    time.sleep(.9)
                    assert_route(ui, job["checks"], fixture)
                    png = ui.png()
                else:
                    png = ui.stable_png()
                if job.get("screen_text"):
                    require_capture_text(png, job["screen_text"], scratch, job.get("ocr_min_confidence", 0.35))
                suffix = "" if job["theme"] == "light" else "-" + job["theme"]
                image = Path("images/toxee") / platform / job["scene"] / (job["frame"] + suffix + ".png")
                target_png = output / image
                target_png.parent.mkdir(parents=True, exist_ok=True)
                temp = target_png.with_suffix(".tmp")
                temp.write_bytes(png)
                temp.replace(target_png)
                rows.append({"key": job["key"], "image": image.as_posix(), "layer": "flutter-content",
                             "caption": job.get("caption", f"{job['title']}。核对该页的控件和状态后采集 Flutter 内容。"),
                             "observed": ["route-state-verified"], "route_checks": job["checks"],
                             "conditions": ["应用内用合成账号与历史，沿用 Toxee 产品截图种子。",
                                            "调试驱动控制根导航与控件，生成的历史和在线状态用于界面演示。",
                                            *job.get("conditions", [])],
                             "steps": job["entry"].split(" → "),
                             "device": str(target) if platform == "ios" else "macOS 原生窗口",
                             "runtime": runtime, "logical_size": size_of(png), "build": build_id,
                             "build_inputs": facts})
                write_evidence(output, platform, rows)
            except (KeyError, OSError, RuntimeError, ValueError) as exc:
                failed.append(job["key"])
                safe = re.sub(r"\b[A-Fa-f0-9]{12,}\b", "[fixture]", str(exc))
                print(f"Toxee {job['key']}: {safe}", file=sys.stderr, flush=True)
    if failed:
        raise RuntimeError(f"{len(failed)} mapped Toxee catalog routes failed")


def main():
    request = json.loads(Path(sys.argv[1]).read_text())
    source, output = Path(request["source"]), Path(request["output"])
    jobs = request["jobs"]
    if not jobs:
        return
    platform = jobs[0]["platform"]
    if platform not in ("ios", "macos") or any(job["platform"] != platform for job in jobs):
        raise RuntimeError("Toxee accepts one iOS or macOS shard per request")
    catalogs = [HERE / "pilot.json", HERE / "scenes-current.json", *sorted(HERE.glob("*-scenes.json"))]
    catalog = [item for catalog_file in catalogs for item in json.loads(catalog_file.read_text())]
    definitions = {(item["scene"], item["platform"], item["frame"]): item for item in catalog}
    supported = definitions.keys()
    if any((job["scene"], platform, job["frame"]) not in supported for job in jobs):
        raise RuntimeError("Toxee shard contains an unmapped scene")
    jobs = [job | definitions[job["scene"], platform, job["frame"]] for job in jobs]
    diagnostics = output / "diagnostics" / f"toxee-{platform}"
    diagnostics.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ui-atlas-toxee-") as runtime:
        scratch = Path(runtime)
        native_required = any(job.get("phase") in ("restore", "zip", "backup-recheck") or job.get("camera_denied") or
                              job["scene"] in {"toxee-first-backup-save", "toxee-first-backup-save-cancelled", "toxee-import-file"}
                              for job in jobs)
        helper = compile_native(source, scratch) if native_required else None

        def auth_focus():
            return native_focus(request) if native_required else nullcontext()

        extra_phases = ("startup", "group", "media", "media-live", "nearby-share", "camera-ready",
                        "conference", "chat-locations")
        basis = [job for job in jobs if "overlay" not in job and job.get("phase") not in extra_phases]
        overlays = [job for job in jobs if "overlay" in job and job["overlay"] != "video"]
        video = [job for job in jobs if job.get("overlay") == "video"]
        startup = [job for job in jobs if job.get("phase") == "startup"]
        groups = [job for job in jobs if job.get("phase") == "group"]
        media = [job for job in jobs if job.get("phase") == "media"]
        live_media = [job for job in jobs if job.get("phase") == "media-live"]
        rows = []
        failures = []
        if basis:
            bundle_id = "com.toxee.app.uiatlas." + uuid.uuid4().hex
            request["macos_test_bundle"] = bundle_id
            app, bundle, version, facts = build(source, platform, bundle_id, diagnostics)
            build_id = f"Toxee {version} · {facts['commit'][:12]} · kernel {facts['ui_kernel_sha256'][:12]}"

            def launch(workspace, *, tcp_only=False):
                return (ios_app(request, app, bundle, workspace, tcp_only=tcp_only) if platform == "ios" else
                        macos_app(app, bundle, workspace, tcp_only=tcp_only))

            backup = {} if any(job.get("phase") in ("restore", "zip") or job["scene"] == "toxee-import-file"
                               for job in basis) else None

            def capture_auth(batch, name, locked, *, restore_input=None):
                if not batch and restore_input is None:
                    return
                workspace = scratch / name
                workspace.mkdir()
                try:
                    with locked, launch(workspace) as (ui, target, runtime, destination):
                        native = Native(helper, target, workspace, request.get("device") if platform == "ios" else None)
                        capture_pilot(request | {"jobs": batch}, ui, native, runtime, destination, output, platform,
                                      build_id, facts, rows, restore_input)
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                    failures.append(f"{name}: {exc}")

            auth = [job for job in basis if job.get("phase") not in
                    ("seeded", "auth-plaintext", "restore", "zip", "account-recheck", "local-controls", "backup-recheck")]
            restorations = [job for job in basis if job.get("phase") == "restore"]
            archives = [job for job in basis if job.get("phase") == "zip"]
            account_rechecks = [job for job in basis if job.get("phase") == "account-recheck"]
            local_controls = [job for job in basis if job.get("phase") == "local-controls"]
            plaintext = [job for job in basis if job.get("phase") == "auth-plaintext"]
            backup_rechecks = [job for job in basis if job.get("phase") == "backup-recheck"]
            seeded = [job for job in basis if job.get("phase") == "seeded" and not job.get("tcp_only")]
            tcp_only = [job for job in basis if job.get("tcp_only")]
            capture_backup_sections(capture_auth, auth, auth_focus, backup)
            if restorations and backup:
                from zip_restore import remove_mac_verifier

                workspace = scratch / "restore"
                workspace.mkdir()
                cleanup_ids = {backup["identity"], backup["identity"][:64]}
                try:
                    try:
                        restore_export(restorations, launch(workspace), backup, output, platform, build_id, facts, rows,
                                       cleanup_ids=cleanup_ids)
                    finally:
                        if platform == "macos":
                            for address in sorted(cleanup_ids):
                                remove_mac_verifier(address, {})
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                    failures.append(f"restore: {exc}")
            if archives and backup:
                from zip_restore import capture_zip, generate_archive

                workspace = scratch / "zip-restore"
                workspace.mkdir()
                try:
                    archive = generate_archive(source, backup=backup | {"password": PASSWORD})
                    capture_zip(sys.modules[__name__], request | {"platform": platform, "jobs": archives},
                                launch(workspace), archive, build_id, facts, rows)
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                    failures.append(f"zip-restore: {exc}")
            if account_rechecks:
                from account_recheck import capture_account_recheck

                workspace = scratch / "account-recheck"
                workspace.mkdir()
                try:
                    capture_account_recheck(sys.modules[__name__],
                                            request | {"platform": platform, "jobs": account_rechecks},
                                            app, bundle, version, facts, rows, workspace,
                                            backup | {"password": PASSWORD} if backup else None)
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                    failures.append(f"account-recheck: {exc}")
            if local_controls:
                from local_controls import capture_local_controls

                workspace = scratch / "local-controls"
                workspace.mkdir()
                try:
                    capture_local_controls(sys.modules[__name__],
                                           request | {"platform": platform, "jobs": local_controls},
                                           launch, build_id, facts, rows, workspace)
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                    failures.append(f"local-controls: {exc}")
            capture_auth(plaintext, "plaintext", native_focus(request))
            capture_auth(backup_rechecks, "backup-recheck", native_focus(request))
            if seeded:
                workspace = scratch / "seeded"
                workspace.mkdir()
                try:
                    capture_seeded(seeded, launch(workspace), source, output, platform, build_id, facts, workspace,
                                   rows, helper, request)
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                    failures.append(f"seeded: {exc}")
            if tcp_only:
                workspace = scratch / "tcp-only"
                workspace.mkdir()
                try:
                    capture_seeded(tcp_only, launch(workspace, tcp_only=True), source, output, platform,
                                   build_id, facts | {"transport_mode": "TCP only"}, workspace, rows)
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                    failures.append(f"tcp-only: {exc}")
        # The audio and video test fixtures install separate call managers.
        for phase, batch in (("fixture", overlays), ("video-fixture", video)):
            if not batch:
                continue
            bundle_id = "com.toxee.app.uiatlas." + uuid.uuid4().hex
            fixture_logs = diagnostics / phase
            fixture_logs.mkdir(exist_ok=True)
            try:
                with test_overlay(source, {job["overlay"] for job in batch}) as hashes:
                    app, bundle, version, facts = build(source, platform, bundle_id, fixture_logs)
                facts["test_overlay_sha256"] = hashes
                build_id = f"Toxee {version} · {facts['commit'][:12]} · kernel {facts['ui_kernel_sha256'][:12]} · 测试夹具"
                workspace = scratch / phase
                workspace.mkdir()
                context = (ios_app(request, app, bundle, workspace) if platform == "ios" else
                           macos_app(app, bundle, workspace))
                locked = native_focus(request) if phase == "video-fixture" and platform == "macos" else nullcontext()
                with locked:
                    capture_seeded(batch, context, source, output, platform, build_id, facts, workspace, rows)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                failures.append(f"{phase}: {exc}")
        if startup:
            from startup import build_startup

            try:
                build_startup(sys.modules[__name__], request | {"jobs": startup, "platform": platform}, rows)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                failures.append(f"startup: {exc}")
        if groups:
            from group import run_groups

            try:
                run_groups(sys.modules[__name__], request | {"jobs": groups}, rows)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                failures.append(f"group: {exc}")
        if media:
            from media import build_media

            try:
                build_media(sys.modules[__name__], request | {"jobs": media}, rows)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                failures.append(f"media: {exc}")
        if live_media:
            from media_live import build_live

            try:
                build_live(sys.modules[__name__], request | {"jobs": live_media}, rows)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                failures.append(f"media-live: {exc}")
        conference = [job for job in jobs if job.get("phase") == "conference"]
        if conference:
            from conference import run_conference

            try:
                run_conference(sys.modules[__name__], request | {"jobs": conference}, rows)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                failures.append(f"conference: {exc}")
        nearby_share = [job for job in jobs if job.get("phase") == "nearby-share"]
        if nearby_share:
            from nearby_share import run_nearby_share

            try:
                run_nearby_share(sys.modules[__name__], request | {"jobs": nearby_share}, rows)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                failures.append(f"nearby-share: {exc}")
        chat_locations = [job for job in jobs if job.get("phase") == "chat-locations"]
        if chat_locations:
            from chat_locations import run_chat_locations

            try:
                run_chat_locations(sys.modules[__name__], request | {"jobs": chat_locations}, rows)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                failures.append(f"chat-locations: {exc}")
        camera_ready = [job for job in jobs if job.get("phase") == "camera-ready"]
        if camera_ready:
            from camera_ready import run_camera_ready

            try:
                run_camera_ready(sys.modules[__name__], request | {"jobs": camera_ready}, rows)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                failures.append(f"camera-ready: {exc}")
        if failures:
            raise RuntimeError(" · ".join(failures))


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError, KeyError, ValueError) as exc:
        print(f"Toxee capture: {exc}", file=sys.stderr)
        sys.exit(1)
