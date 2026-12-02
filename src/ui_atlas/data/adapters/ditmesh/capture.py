"""Capture native DitMesh UI states from an isolated, locked checkout."""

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
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ADAPTER = Path(__file__).resolve().parent
BUNDLE = "icu.agentx.ditmesh"
SIMCTL = ["xcrun", "simctl"]


def run(args, cwd=None, *, timeout=120, capture=False, check=True, env=None):
    return subprocess.run(
        args, cwd=cwd, timeout=timeout, check=check, env=env, text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def bootstrap(source, *, worktree=False):
    command = ["dart", "tool/bootstrap_deps.dart"]
    ready = run([*command, "--offline-check-only"], source, check=False)
    if ready.returncode:
        # The locked submodule URL uses HTTPS. If this checkout's remote uses
        # SSH for the same GitHub organization, use that authentication path.
        env = os.environ.copy()
        origin = run(["git", "remote", "get-url", "origin"], source,
                     capture=True, check=False).stdout.strip()
        if origin.startswith("/"):
            origin = run(["git", "remote", "get-url", "origin"], origin,
                         capture=True, check=False).stdout.strip()
        if origin.startswith(("git@github.com:agentx-icu/", "ssh://git@github.com/agentx-icu/")):
            count = int(env.get("GIT_CONFIG_COUNT", "0"))
            env[f"GIT_CONFIG_KEY_{count}"] = "url.git@github.com:agentx-icu/.insteadOf"
            env[f"GIT_CONFIG_VALUE_{count}"] = "https://github.com/agentx-icu/"
            env["GIT_CONFIG_COUNT"] = str(count + 1)
        run(command, source, timeout=360, env=env)
    pin = ":third_party/tim2tox" if worktree else "HEAD:third_party/tim2tox"
    locked = run(["git", "rev-parse", pin],
                 source, capture=True).stdout.strip()
    actual = run(["git", "rev-parse", "HEAD"], source / "third_party/tim2tox",
                 capture=True).stdout.strip()
    if locked != actual:
        raise RuntimeError(f"tim2tox pin mismatch: {actual}; expected {locked}")
    run(["flutter", "pub", "get", "--enforce-lockfile"], source / "apps/ditmesh", timeout=360)


def sim_runtime(udid):
    uuid.UUID(udid)
    devices = json.loads(run([*SIMCTL, "list", "devices", "-j"], capture=True).stdout)
    for runtime, rows in devices["devices"].items():
        for row in rows:
            if row["udid"] != udid:
                continue
            if not row["isAvailable"] or row["state"] != "Booted":
                raise RuntimeError(f"Specified simulator is not available and booted: {udid}")
            if "iPhone" not in row.get("deviceTypeIdentifier", ""):
                raise RuntimeError(f"Specified simulator is not an iPhone: {udid}")
            model = row["deviceTypeIdentifier"].rsplit(".", 1)[-1].replace("-", " ")
            version = runtime.rsplit(".", 1)[-1].removeprefix("iOS-").replace("-", ".")
            return model, f"iOS {version}"
    raise RuntimeError(f"Unknown simulator {udid}")


def sim_app_installed(udid):
    apps = run([*SIMCTL, "listapps", udid], capture=True).stdout
    return re.search(rf'^\s*"?{re.escape(BUNDLE)}"?\s*=', apps, re.MULTILINE) is not None


@contextmanager
def desktop_lock(request):
    path = Path(request.get("focus_lock") or
                Path(tempfile.gettempdir()) / f"ui-atlas-macos-{os.getuid()}.lock")
    with path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def desktop_pids(app):
    process_list = run(["ps", "-axww", "-o", "pid=", "-o", "command="], capture=True).stdout
    executable = str(app / "Contents/MacOS/DitMesh")
    for line in process_list.splitlines():
        parts = line.strip().split(maxsplit=1)
        if len(parts) != 2 or not (parts[1] == executable or parts[1].startswith(executable + " ")):
            continue
        yield int(parts[0])


def activate_desktop(app, done):
    # flutter drive calls open immediately after exec; LaunchServices can
    # reject that call before AppKit registers its window. Reattempt against
    # this exact bundle after its native process is alive.
    while not done.wait(0.5):
        if tuple(desktop_pids(app)) and not done.wait(3):
            result = run(["open", str(app)], timeout=12, capture=True, check=False)
            if result.returncode == 0:
                print("[DitMesh] foregrounded the isolated desktop window", flush=True)
                return


def stop_desktop(app):
    for signum in (signal.SIGTERM, signal.SIGKILL):
        for pid in desktop_pids(app):
            try:
                os.kill(pid, signum)
            except ProcessLookupError:
                continue
        deadline = time.monotonic() + 2
        while tuple(desktop_pids(app)) and time.monotonic() < deadline:
            time.sleep(0.1)
    if tuple(desktop_pids(app)):
        raise RuntimeError(f"Dedicated desktop process still running: {app}")


def app_build(app, platform, commit):
    if platform == "ios":
        plist = app / "Info.plist"
        kernel = app / "Frameworks/App.framework/flutter_assets/kernel_blob.bin"
    else:
        plist = app / "Contents/Info.plist"
        kernel = app / "Contents/Frameworks/App.framework/Versions/A/Resources/flutter_assets/kernel_blob.bin"
    with plist.open("rb") as file:
        info = plistlib.load(file)
    with kernel.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    version = f'{info["CFBundleShortVersionString"]}+{info["CFBundleVersion"]}'
    return f"DitMesh {version} Debug · {commit} · kernel SHA-256 {digest}"


def publish(output, platform, jobs, raw, device, runtime, build, attempt):
    trace_path = raw / "evidence.json"
    if not trace_path.is_file():
        return 0
    trace = json.loads(trace_path.read_text())
    if any(row.get("attempt") != attempt for row in trace):
        raise ValueError("DitMesh frame came from a different build attempt")
    report = {row["name"]: row for row in trace}
    result_path = output / "evidence" / f"ditmesh-{platform}.json"
    existing = json.loads(result_path.read_text()) if result_path.exists() else []
    rows = {row["key"]: row for row in existing}
    published = 0
    for job in jobs:
        capture_id = job.get("capture_id", job["frame"])
        name = f"{platform}/zh/{capture_id}"
        if name not in report:
            continue
        record = dict(report[name])
        del record["name"]
        del record["attempt"]
        if not set(job["expected"]).issubset(record["observed"]):
            raise RuntimeError(f"Missing UI assertion for {job['key']}")
        if job.get("next_action") != record.get("next_action_checked"):
            raise RuntimeError(f"Missing next action proof for {job['key']}")
        suffix = "" if job["theme"] == "light" else f"-{job['theme']}"
        image = Path("images", "ditmesh", platform, job["scene"], f"{job['frame']}{suffix}.png")
        target = output / image
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = target.with_suffix(".png.tmp")
        shutil.copyfile(raw / f"{name}.png", staging)
        staging.replace(target)
        rows[job["key"]] = dict(
            record, key=job["key"], image=image.as_posix(), layer=job["layer"],
            device=device, runtime=runtime, build=build,
        )
        published += 1
    result_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = result_path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(list(rows.values()), indent=2, ensure_ascii=False) + "\n")
    temporary.replace(result_path)
    return published


def capture(request):
    jobs = request["jobs"]
    if not jobs or request["app"] != "ditmesh":
        raise ValueError("Expected a nonempty DitMesh request")
    platform = jobs[0]["platform"]
    if platform not in ("ios", "macos") or any(
        job["platform"] != platform or job["layer"] != "flutter-content"
        for job in jobs
    ):
        raise ValueError("Use one DitMesh platform and Flutter content per shard")
    source = Path(request["source"]).resolve()
    output = Path(request["output"]).resolve()
    workspace = Path(request["workspace"]).resolve()
    if source == workspace / "ditmesh" or source == Path(request.get("repository", workspace / "ditmesh")).resolve():
        raise ValueError("Capture requires an isolated checkout")
    project = source / "apps/ditmesh"
    commit = run(["git", "rev-parse", "HEAD"], source, capture=True).stdout.strip()
    source_record = request.get("source_record", {})
    if source_record.get("commit", commit) != commit:
        raise ValueError("Captured checkout does not match the locked source")

    if platform == "ios":
        udid = request.get("device")
        if udid is None:
            raise ValueError("An explicit, dedicated iPhone simulator UDID is required")
        simulator_model, runtime = sim_runtime(udid)
        if sim_app_installed(udid):
            raise RuntimeError(f"DitMesh is already installed on {udid}; use an empty dedicated simulator")
        device = f"{simulator_model} ({udid})"
        app = project / "build/ios/iphonesimulator/Runner.app"
    else:
        udid = "macos"
        device = "macOS native Flutter window"
        runtime = "macOS " + run(["sw_vers", "-productVersion"], capture=True).stdout.strip()
        app = project / "build/macos/Build/Products/Debug/DitMesh.app"

    bootstrap(source, worktree=source_record.get("mode") == "worktree")
    for test in ADAPTER.glob("atlas_*test.dart"):
        shutil.copyfile(test, project / "integration_test" / test.name)
    for part in ADAPTER.glob("atlas_catalog_*.dart"):
        shutil.copyfile(part, project / "integration_test" / part.name)
    shutil.copyfile(ADAPTER / "atlas_driver.dart", project / "test_driver/atlas_driver.dart")
    output.mkdir(parents=True, exist_ok=True)
    focus = desktop_lock(request) if platform == "macos" else nullcontext()
    phases = {}
    for job in jobs:
        phases.setdefault(job.get("capture_target", "delivery"), []).append(job)
    with focus, tempfile.TemporaryDirectory(prefix=".ditmesh-", dir=output) as scratch:
        config = project / "macos/Runner/Configs/AppInfo.xcconfig"
        config_stock = None
        app_identity = None
        container = None
        missing = []
        try:
            if platform == "macos":
                config_stock = config.read_text()
                app_identity = f"{BUNDLE}.uiatlas{uuid.uuid4().hex[:12]}"
                container = Path.home() / "Library/Containers" / app_identity
                if container.exists():
                    raise RuntimeError(f"Pilot container already exists: {container.name}")
                replaced, count = re.subn(
                    rf"^PRODUCT_BUNDLE_IDENTIFIER\s*=\s*{re.escape(BUNDLE)}\s*$",
                    f"PRODUCT_BUNDLE_IDENTIFIER = {app_identity}",
                    config_stock, count=1, flags=re.MULTILINE,
                )
                if count != 1:
                    raise RuntimeError("Unable to isolate the DitMesh debug bundle identifier")
                config.write_text(replaced)
            for phase, requested in phases.items():
                if phase not in ("catalog", "delivery"):
                    raise ValueError(f"Unsupported DitMesh capture target: {phase}")
                raw = Path(scratch) / phase
                raw.mkdir()
                attempt = uuid.uuid4().hex
                requested_names = ",".join(job.get("capture_id", job["frame"]) for job in requested)
                desktop_done = threading.Event()
                desktop_focus = None
                try:
                    if platform == "macos":
                        desktop_focus = threading.Thread(
                            target=activate_desktop, args=(app, desktop_done), daemon=True,
                        )
                        desktop_focus.start()
                    test = run([
                        "flutter", "drive", "--no-pub", "--no-keep-app-running",
                        f"--timeout={550 if phase == 'catalog' else 180}",
                        "--driver=test_driver/atlas_driver.dart",
                        f"--target=integration_test/atlas_{phase}_test.dart", "-d", udid,
                        "--dart-define=DITMESH_FAKE_BACKEND=true",
                        f"--dart-define=DITMESH_SHOT_PLATFORM={platform}",
                        f"--dart-define=DITMESH_ATLAS_ATTEMPT={attempt}",
                        f"--dart-define=DITMESH_ATLAS_FRAMES={requested_names}",
                    ], project, timeout=1200, check=False, env={
                        **os.environ, "DITMESH_ATLAS_RAW": str(raw),
                        "DITMESH_ALLOW_MISSING_FFI": "1",
                    })
                    saved = 0
                    if (raw / "evidence.json").is_file():
                        build = app_build(app, platform, commit)
                        saved = publish(output, platform, requested, raw, device, runtime, build, attempt)
                    print(f"[DitMesh] {platform}/{phase}: {saved}/{len(requested)} requested frames retained", flush=True)
                    if test.returncode or saved != len(requested):
                        missing.append(f"{platform}/{phase}: captured {saved}/{len(requested)}; exit {test.returncode}")
                finally:
                    if platform == "ios":
                        if sim_app_installed(udid):
                            run([*SIMCTL, "terminate", udid, BUNDLE], capture=True, check=False)
                            run([*SIMCTL, "uninstall", udid, BUNDLE], capture=True)
                        if sim_app_installed(udid):
                            raise RuntimeError(f"DitMesh remained installed on {udid}")
                        print(f"[DitMesh] App absence verified on dedicated simulator {udid}", flush=True)
                    else:
                        desktop_done.set()
                        if desktop_focus is not None:
                            desktop_focus.join(timeout=13)
                        stop_desktop(app)
        finally:
            if platform == "macos":
                if config_stock is not None:
                    config.write_text(config_stock)
                if container is not None and container.exists():
                    shutil.rmtree(container)
                print(f"[DitMesh] ended dedicated desktop bundle {app_identity}", flush=True)
        if missing:
            raise RuntimeError(" / ".join(missing))


if __name__ == "__main__":
    def interrupted(signum, _frame):
        raise KeyboardInterrupt(f"DitMesh capture interrupted by signal {signum}")

    signal.signal(signal.SIGTERM, interrupted)
    capture(json.loads(Path(sys.argv[1]).read_text()))
