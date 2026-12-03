"""Execute platform shards and retain independently verifiable frame checkpoints."""
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .catalog import archive_counts
from .config import doctor, expand
from .evidence import inspect_png, same_capture_attempt, validate
from .model import (SCHEMA, action_result_key, capture_path, image_path, now, read_json, sha_file,
                    unverified_capture_shards, write_json, write_text)
from .source import adapter_hash, git, isolated_checkout, lock_source, snapshot_input_files, verify_input_files

MANIFEST = "manifest.json"
DRIVER_OWNER = "UI_ATLAS_DRIVER_OWNER"


@contextmanager
def locked(path, blocking=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError as exc:
            raise ValueError(f"已有运行占用 {path}") from exc
        yield


def run_id():
    return now().replace(":", "").replace("+0000", "Z").replace("-", "") + "-" + uuid4().hex[:8]


def new_manifest(root, config, apps, scenes, source_mode, pilot, platforms, baseline):
    names, jobs, gaps = expand(config, apps, scenes, pilot, platforms)
    root.mkdir(parents=True, exist_ok=False)
    scratch = {"preflight": doctor(config), "config": config, "scope_apps": names,
               "source_mode": source_mode}
    write_json(root / "inputs.json", scratch)
    manifest = dict(schema=SCHEMA, run_id=root.name, created=now(), updated=now(),
                    scope="pilot" if pilot else ("subset" if apps or scenes or platforms else "full"),
                    scope_apps=names, jobs=jobs, gaps=gaps, frames={}, errors=[],
                    sources={}, attempts=[], resources=[], baseline=baseline, version_mode=source_mode,
                    locale=config["locale"], preflight=scratch["preflight"])
    if not pilot:
        archive_rows = []
        for app in names:
            history = Path(config["apps"][app]["adapter"]) / "archive-reconciliation.json"
            if history.is_file():
                archive_rows.extend(read_json(history))
        if archive_rows:
            manifest["archive_counts"] = archive_counts(archive_rows)
            write_json(root / "evidence" / "archive-reconciliation.json", archive_rows)
    write_json(root / MANIFEST, manifest)
    return manifest


def save(root, manifest):
    manifest["updated"] = now()
    write_json(root / MANIFEST, manifest)


def simctl(*args, timeout=180):
    call = subprocess.run(["xcrun", "simctl", *args], capture_output=True,
                          text=True, timeout=timeout, check=False)
    if call.returncode:
        raise ValueError(f'simctl {args[0]}: {call.stderr.strip()}')
    return call.stdout.strip()


def owned_simulators(name):
    groups = json.loads(simctl("list", "devices", "--json"))["devices"]
    return [row["udid"] for rows in groups.values() for row in rows if row["name"] == name]


def provision_sim(root, manifest, config):
    owner = uuid4().hex
    name = f'UI Atlas {manifest["run_id"]} {owner}'
    if owned_simulators(name):
        raise ValueError(f"发现同名模拟器 {name}")
    resource = dict(kind="simulator", name=name, owner_token=owner, status="planned", created=now())
    manifest["resources"].append(resource)
    save(root, manifest)
    udid = simctl("create", name, config["device_type"], config["runtime"])
    resource.update(udid=udid, status="owned")
    save(root, manifest)
    simctl("boot", udid)
    simctl("bootstatus", udid, "-b", timeout=240)
    return udid


def process_identity(pid):
    call = subprocess.run(["ps", "-p", str(pid), "-o", "lstart=", "-o", "command="],
                          capture_output=True, text=True, timeout=10)
    return call.stdout.strip() or None


def signal_group(pid, signum):
    try:
        os.killpg(pid, signum)
    except ProcessLookupError:
        pass


def has_driver_token(pid, token):
    marker = f"{DRIVER_OWNER}={token}".encode()
    if sys.platform == "darwin":
        import ctypes

        # KERN_PROCARGS2 returns argc, the executable path and padding, then
        # NUL-delimited argv and environment. `ps` alone combines those fields.
        libc = ctypes.CDLL(None)
        query = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2, PID
        length = ctypes.c_size_t()
        if libc.sysctl(query, len(query), None, ctypes.byref(length), None, 0) != 0:
            return False
        buffer = ctypes.create_string_buffer(length.value)
        if libc.sysctl(query, len(query), buffer, ctypes.byref(length), None, 0) != 0:
            return False
        data = buffer.raw[:length.value]
        size = ctypes.sizeof(ctypes.c_int)
        count = int.from_bytes(data[:size], sys.byteorder, signed=True)
        _, _, remaining = data[size:].partition(b"\0")
        fields = remaining.lstrip(b"\0").split(b"\0")
        return 0 < count < len(fields) and marker in fields[count:]
    try:
        return marker in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
    except OSError:
        return False


def driver_processes(group, token):
    command = ["ps", "axeww" if token else "-ax", "-o", "pid=", "-o", "pgid=", "-o", "stat="]
    if token:
        command += ["-o", "command="]
    snapshot = subprocess.run(command, capture_output=True, text=True, errors="replace",
                              timeout=10, check=True)
    members, owned = [], []
    marker = f"{DRIVER_OWNER}={token}"
    for line in snapshot.stdout.splitlines():
        fields = line.split(maxsplit=3)
        if len(fields) < 3 or not fields[0].isdecimal() or not fields[1].isdecimal() or fields[2].startswith("Z"):
            continue
        pid, pgid = int(fields[0]), int(fields[1])
        if pgid == group:
            members.append(pid)
        if token and pid > 1 and len(fields) == 4 and marker in fields[3].split() and has_driver_token(pid, token):
            owned.append(pid)
    return members, owned


def release_driver(root, resource):
    group = resource.get("pid")  # The driver was created with start_new_session=True.
    token = resource.get("owner_token")
    if token and (not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token)):
        return "ownership-unverified"
    if not token and (not isinstance(group, int) or group < 2):
        return "ownership-unverified"
    for signum, grace in ((signal.SIGTERM, 20), (signal.SIGKILL, 5)):
        members, owned = driver_processes(group, token)
        if token:
            if not owned:
                return "ownership-unverified" if members else "released"
            for pid in owned:
                if not has_driver_token(pid, token):
                    continue
                try:
                    os.kill(pid, signum)
                except ProcessLookupError:
                    pass
        else:
            if not members:
                return "released"
            identity = resource.get("identity")
            if group not in members or not identity or str(root) not in identity or process_identity(group) != identity:
                return "ownership-unverified" if driver_processes(group, None)[0] else "released"
            signal_group(group, signum)
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline:
            members, owned = driver_processes(group, token)
            if not members and not owned:
                return "released"
            if token and not owned:
                return "ownership-unverified"
            time.sleep(.1)
    members, owned = driver_processes(group, token)
    return "cleanup-failed" if members or owned else "released"


def native_processes(private):
    # LaunchServices can start the app outside the capture driver's process group.
    # Only consider executables inside this run's own disposable build directory.
    command = subprocess.run(["ps", "-ax", "-o", "pid=", "-o", "command="],
                             capture_output=True, text=True, timeout=15, check=True)
    prefix = str(private) + os.sep
    result = []
    for line in command.stdout.splitlines():
        pid, _, argv = line.strip().partition(" ")
        argv = argv.lstrip()
        if argv.startswith(prefix) and ".app/Contents/MacOS/" in argv:
            identity = process_identity(int(pid))
            if identity:
                result.append((int(pid), identity))
    return result


def release_native(private, manifest):
    for pid, identity in native_processes(private):
        row = next((resource for resource in manifest["resources"] if resource["kind"] == "native-app"
                    and resource["pid"] == pid and resource["identity"] == identity), None)
        if row is None:
            row = dict(kind="native-app", pid=pid, status="owned", identity=identity)
            manifest["resources"].append(row)
        for signum in (signal.SIGTERM, signal.SIGKILL):
            if process_identity(pid) != identity:
                break
            try:
                os.kill(pid, signum)
            except ProcessLookupError:
                break
            time.sleep(0.5)
        row.update(status="released" if process_identity(pid) != identity else "cleanup-failed", released=now())


def interrupted_attempts(manifest):
    latest = {(attempt.get("app"), attempt.get("platform")): (index, attempt)
              for index, attempt in enumerate(manifest["attempts"], 1)}
    return [(index, attempt) for index, attempt in sorted(latest.values())
            if attempt["status"] in {"running", "interrupted", "failed"}]


def remove_scratch(directory, keep):
    if not keep:
        shutil.rmtree(directory)
        return
    for child in directory.iterdir():
        if child in keep:
            continue
        if child.is_dir() and not child.is_symlink():
            remove_scratch(child, [path for path in keep if path.is_relative_to(child)])
        else:
            child.unlink()


def cleanup(root, manifest, *, scratch=True, preserve_receipts=False):
    for resource in reversed(manifest["resources"]):
        if resource["status"] == "released":
            continue
        try:
            if resource["kind"] == "simulator":
                legacy_name = "UI Atlas " + manifest["run_id"]
                owner = resource.get("owner_token")
                owned_name = (isinstance(owner, str) and re.fullmatch(r"[a-f0-9]{32}", owner)
                              and resource["name"] == f"{legacy_name} {owner}")
                if not owned_name and (owner is not None or resource["name"] != legacy_name):
                    resource["status"] = "ownership-unverified"
                    continue
                devices = owned_simulators(resource["name"])
                if resource.get("udid"):
                    devices = [udid for udid in devices if udid == resource["udid"]]
                elif devices:
                    if not owned_name or len(devices) != 1:
                        resource["status"] = "ownership-unverified"
                        continue
                    resource.update(udid=devices[0], status="owned")
                    save(root, manifest)
                for udid in devices:
                    try:
                        simctl("shutdown", udid)
                    except ValueError:
                        pass
                    simctl("delete", udid)
            elif resource["kind"] == "driver":
                resource.update(status=release_driver(root, resource))
                if resource["status"] != "released":
                    continue
            elif resource["kind"] == "native-app":
                if process_identity(resource["pid"]) == resource.get("identity"):
                    continue
            else:
                resource["status"] = "ownership-unverified"
                continue
            resource.update(status="released", released=now())
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            resource.update(status="cleanup-failed", problem=str(exc))
    private = root / ".work"
    private_exists = private.is_dir() and not private.is_symlink()
    if private_exists:
        release_native(private, manifest)
    if all(resource["status"] == "released" for resource in manifest["resources"]):
        for attempt in manifest.get("attempts", []):
            if isinstance(log_name := attempt.get("log"), str):
                log = capture_path(root, log_name)
                if log.is_file() and not log.is_symlink():
                    sanitize_diagnostics(log)
        if scratch and private_exists:
            keep = []
            if preserve_receipts:
                for index, attempt in interrupted_attempts(manifest):
                    app, platform = attempt.get("app"), attempt.get("platform")
                    stage = capture_path(private, f"{app}/{platform}")
                    if ((stage / "request.json").is_file()
                            and (stage / "evidence" / f"{app}-{platform}.json").is_file()):
                        collect_diagnostics(root, stage, index)
                        keep.extend(stage / name for name in ("request.json", "images", "evidence"))
                        keep.append(stage.parent / "input-files")
            remove_scratch(private, keep)
    save(root, manifest)


def capture_driver(root, manifest, command, log, timeout):
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("ab") as output:
        token = uuid4().hex
        process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
                                   env={**os.environ, DRIVER_OWNER: token})
        resource = dict(kind="driver", status="owned", pid=process.pid, owner_token=token)
        manifest["resources"].append(resource)
        try:
            save(root, manifest)
            if process.wait(timeout=timeout):
                raise ValueError(f"采集驱动退出 {process.returncode}，详见 {log.relative_to(root)}")
        finally:
            resource["status"] = release_driver(root, resource)
            if resource["status"] == "released":
                resource["released"] = now()
            process.poll()
            save(root, manifest)
            output.flush()
            sanitize_diagnostics(log)


def sanitize_diagnostics(log):
    raw = log.read_text(errors="replace")
    output = re.sub(r"((?:https?|wss?)://(?:127\.0\.0\.1|localhost|\[::1\]):\d+)/[^/\s]+/",
                    r"\1/<redacted>/", raw)
    output = re.sub(r"((?:https?|wss?)://)[^/\s:@]+:[^/\s@]+@", r"\1<redacted>@", output)
    if output != raw:
        write_text(log, output)


def collect_diagnostics(root, staging, attempt_number):
    folder = staging / "diagnostics"
    if not folder.is_dir():
        return
    destination = root / "diagnostics" / f"driver-{attempt_number}"
    for file in folder.rglob("*.log"):
        if file.is_symlink() or not file.is_file():
            continue
        relative = file.relative_to(folder)
        target = destination / relative
        with file.open("rb") as stream:
            limit = 2 * 1024 * 1024
            stream.seek(max(0, file.stat().st_size - limit))
            lines = stream.read(limit).decode(errors="replace")
        write_text(target, lines)
        sanitize_diagnostics(target)
    if staging.parts[-2:] == ("toxee", "ios"):
        for theme in ("light", "dark"):
            relative = Path("toxee-ios/media/rejected") / f"native-chat-{theme}.png"
            if any((folder / parent).is_symlink() for parent in relative.parents):
                continue
            image = folder / relative
            if image.is_symlink() or not image.is_file():
                continue
            try:
                inspect_png(image)
                target = capture_path(destination, relative)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(image, target)
            except (OSError, ValueError):
                continue


def import_shard(root, manifest, jobs, staging, *, attempt, retained=()):
    app, platform = jobs[0]["app"], jobs[0]["platform"]
    evidence = capture_path(staging, f"evidence/{app}-{platform}.json")
    if not evidence.is_file():
        return 0, []
    approved = {job["key"]: job for job in jobs}
    candidates = read_json(evidence)
    if not isinstance(candidates, list):
        raise ValueError("采集驱动须返回由帧记录对象组成的数组")
    keys = Counter(row["key"] for row in candidates if isinstance(row, dict) and isinstance(row.get("key"), str))
    imported = 0
    errors = []
    for index, row in enumerate(candidates, 1):
        key = row.get("key") if isinstance(row, dict) else None
        try:
            if not isinstance(key, str) or key not in approved:
                raise ValueError("记录缺少本批帧标识")
            if keys[key] != 1:
                raise ValueError("帧标识重复")
            job = approved[key]
            identity = {field: job[field] for field in ("app", "scene", "platform", "locale", "theme", "frame")}
            identity.update(input_fingerprint=manifest["sources"][app]["fingerprint"], capture_attempt=attempt)
            for field, expected in identity.items():
                if field in row and row[field] != expected:
                    raise ValueError(f"驱动帧的 {field} 与本轮计划不符")
            commit = manifest["sources"][app].get("commit")
            build_inputs = row.get("build_inputs")
            if commit and isinstance(build_inputs, dict) and "commit" in build_inputs and build_inputs["commit"] != commit:
                raise ValueError("驱动帧的 build_inputs.commit 与本轮锁定提交不符")
            relative = image_path(job)
            if row.get("image") != relative:
                raise ValueError("驱动帧路径与批次计划不符")
            if key in retained:
                continue
            source = capture_path(staging, relative)
            if source.is_symlink() or not source.is_file():
                raise ValueError("原图缺失或不是独立文件")
            destination = capture_path(root, relative)
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_name(f".{destination.name}-{uuid4().hex}.tmp")
            try:
                shutil.copyfile(source, temporary)
                checksum = sha_file(temporary)
                if "sha256" in row and row["sha256"] != checksum:
                    raise ValueError("驱动帧的 sha256 与原图不符")
                os.replace(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
        except (OSError, ValueError) as exc:
            label = key if isinstance(key, str) else f"记录 {index}"
            errors.append(dict(app=app, platform=platform, stage="frame-import", key=label,
                               message=f"{label} · {exc}"))
            continue
        manifest["frames"][key] = row | {
            **identity,
            "captured_at": row.get("captured_at", now()),
            "sha256": checksum,
        }
        imported += 1
        save(root, manifest)
    write_json(root / "evidence" / f"{app}-{platform}.json",
               [row for key, row in manifest["frames"].items() if key.startswith(app + "/")
                and key.split("/")[2] == platform])
    return imported, errors


def recover_staged_shards(root, manifest, frozen):
    """Recover durable adapter receipts before removing an interrupted checkout."""
    retained = validate(root, manifest)["frames"]
    active_jobs = {job["key"]: job for job in manifest["jobs"] if job.get("driver", True)}
    for index, attempt in interrupted_attempts(manifest):
        app, platform = attempt.get("app"), attempt.get("platform")
        if app not in frozen:
            continue
        stage = capture_path(root, f".work/{app}/{platform}")
        request_file = capture_path(stage, "request.json")
        if not request_file.is_file():
            continue
        source, _ = frozen[app]
        try:
            request = read_json(request_file)
            jobs = request["jobs"]
            if (request["run_id"] != manifest["run_id"] or request["app"] != app or request["platform"] != platform
                    or request["schema"] != SCHEMA or request.get("attempt", index) != index
                    or Path(request["output"]).resolve() != stage.resolve()
                    or Path(request["source"]).resolve() != (stage.parent / "source").resolve()
                    or request["source_record"]["fingerprint"] != source["fingerprint"]
                    or not jobs or any(job != active_jobs.get(job["key"]) or job["app"] != app
                                       or job["platform"] != platform for job in jobs)):
                raise ValueError("分片请求与本轮锁定计划不一致")
            collect_diagnostics(root, stage, index)
            if attempt.get("log"):
                log = capture_path(root, attempt["log"])
                if log.is_file():
                    sanitize_diagnostics(log)
            inputs = request.get("input_files", {})
            if (not isinstance(inputs, dict) or set(inputs) != set(source.get("dependency_files", {}))
                    or any(not isinstance(path, str) or not Path(path).resolve().is_relative_to(stage.parent / "input-files")
                           for path in inputs.values())):
                raise ValueError("分片的外部输入副本与本轮锁定计划不一致")
            verify_input_files(source)
            verify_input_files(source, inputs)
            retained_attempt = {key for key, row in retained.items() if row.get("capture_attempt") == index}
            imported, problems = import_shard(root, manifest, jobs, stage, attempt=index, retained=retained_attempt)
            attempt["recovered_frames"] = imported
            if problems:
                attempt["frame_errors"] = problems
            if attempt.get("frame_errors"):
                attempt["status"] = "failed"
            elif attempt["status"] != "failed":
                attempt["status"] = "recovered" if attempt["recovered_frames"] else "interrupted"
        except (TypeError, KeyError, ValueError, OSError) as exc:
            attempt.update(status="failed", recovery_error=str(exc))
        attempt["ended"] = now()
        save(root, manifest)


def freeze(config, names, manifest):
    frozen, errors = {}, []
    for app in names:
        entry = config["apps"][app]
        old = manifest["sources"].get(app)
        try:
            record, inputs = lock_source(Path(entry["path"]), manifest["version_mode"], Path(entry["adapter"]),
                                         entry["input_files"], output=config.get("output"))
            if old and record["fingerprint"] != old["fingerprint"]:
                raise ValueError(f"{app}: 源码、适配器或构建输入已变化，请发起新运行")
            frozen[app] = (old or record, inputs)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            errors.append(dict(app=app, stage="source", message=str(exc)))
    return frozen, errors


def reconcile_platform_gaps(root, manifest, repos=None):
    history_file = root / "evidence" / "archive-reconciliation.json"
    if manifest["scope"] != "full" or not history_file.is_file():
        return
    repos = repos or {}
    unconfirmed = set()
    checked = {}
    for row in read_json(history_file):
        if not row.get("verified_commit") or row.get("disposition") != "out-of-scope":
            continue
        app = row["app"]
        source = manifest["sources"].get(app, {})
        commit = source.get("commit")
        if manifest["version_mode"] != "worktree":
            if commit == row["verified_commit"]:
                continue
            basis_files = row.get("basis_files")
            if source and isinstance(basis_files, dict) and basis_files:
                key = (app, tuple(sorted(basis_files.items())))
                if key not in checked:
                    recorded = source.get("platform_basis", {})
                    actual = recorded.get("objects", {}) if recorded.get("commit") == commit else {}
                    if app in repos:
                        try:
                            actual = actual | {path: git(repos[app], "rev-parse", f"{commit}:{path}")
                                               for path in basis_files}
                            source["platform_basis"] = {"commit": commit, "objects": actual}
                        except (OSError, ValueError, subprocess.SubprocessError):
                            pass
                    checked[key] = all(actual.get(path) == expected for path, expected in basis_files.items())
                if checked[key]:
                    continue
        unconfirmed.add((app, row["basis"]))
    gaps = [gap for gap in manifest["gaps"] if gap.get("kind") != "platform-basis"]
    gaps.extend(dict(app=app, kind="platform-basis", reason=f"需复核此版本的平台例外：{basis}")
                for app, basis in sorted(unconfirmed))
    manifest["gaps"] = gaps


def pending_jobs(jobs, frames):
    active = {job["key"]: job for job in jobs if job.get("driver", True)}
    pending = active.keys() - frames.keys()
    links = []
    for key, job in active.items():
        result = action_result_key(job)
        if result != key and result in active:
            links.append({key, result})
            if key in frames and result in frames and not same_capture_attempt(frames[key], frames[result]):
                pending.add(key)
    previous = None
    while previous != pending:
        previous = pending.copy()
        for pair in links:
            if pair & pending:
                pending.update(pair)
    return [job for key, job in active.items() if key in pending]


def execute(root, manifest, config, *, resume=False):
    if resume:
        cleanup(root, manifest, scratch=False)
    names = manifest["scope_apps"]
    frozen, errors = freeze(config, names, manifest)
    if resume and errors:
        write_json(root / "resume-rejected.json", {"run_id": manifest["run_id"], "time": now(), "errors": errors})
        raise ValueError("；".join(error["message"] for error in errors))
    if resume:
        if any(resource["status"] != "released" for resource in manifest["resources"]):
            raise ValueError("上次运行的资源尚未释放，已保留待恢复证据")
        recover_staged_shards(root, manifest, frozen)
        cleanup(root, manifest)
    manifest["errors"] = errors
    manifest["sources"].update({app: record for app, (record, _) in frozen.items()})
    repos = {app: Path(config["apps"][app]["path"]) for app in frozen}
    reconcile_platform_gaps(root, manifest, repos)
    save(root, manifest)
    checked = validate(root, manifest)["frames"]
    unverified = unverified_capture_shards(manifest)
    retry = {job["key"] for job in manifest["jobs"] if (job["app"], job["platform"]) in unverified}
    checked = {key: row for key, row in checked.items() if key not in retry}
    pending = pending_jobs(manifest["jobs"], checked)
    sim = None
    sim_problem = None
    interrupted = False
    try:
        for app, (source, inputs) in frozen.items():
            jobs = [job for job in pending if job["app"] == app]
            if not jobs:
                continue
            entry = config["apps"][app]
            repo = Path(entry["path"])
            adapter = Path(entry["adapter"])
            if not (adapter / "capture.py").is_file():
                manifest["errors"].append(dict(app=app, stage="driver", message="缺少 capture.py"))
                continue
            print(f'{app} · 准备源码 {source["commit"][:12]}', file=sys.stderr, flush=True)
            checkout = root / ".work" / app / "source"
            checkout.parent.mkdir(parents=True)
            try:
                source["submodules"] = isolated_checkout(repo, checkout, source, inputs)
                input_files = snapshot_input_files(source, checkout.parent / "input-files")
                repos[app] = checkout
                reconcile_platform_gaps(root, manifest, repos)
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                manifest["errors"].append(dict(app=app, stage="checkout", message=str(exc)))
                save(root, manifest)
                continue
            for platform in sorted({job["platform"] for job in jobs}):
                shard = [job for job in jobs if job["platform"] == platform]
                print(f'{app} · {platform} · 开始采集 {len(shard)} 帧', file=sys.stderr, flush=True)
                attempt = dict(app=app, platform=platform, started=now(), status="running")
                manifest["attempts"].append(attempt)
                save(root, manifest)
                try:
                    if platform == "ios" and not sim:
                        if sim_problem:
                            raise ValueError(sim_problem)
                        try:
                            sim = provision_sim(root, manifest, config)
                        except (ValueError, OSError, subprocess.SubprocessError) as exc:
                            sim_problem = str(exc)
                            raise
                    staging = checkout.parent / platform
                    staging.mkdir()
                    request = staging / "request.json"
                    write_json(request, dict(schema=SCHEMA, run_id=manifest["run_id"], app=app, platform=platform,
                                             attempt=len(manifest["attempts"]),
                                             source=str(checkout), source_record=source, output=str(staging),
                                             jobs=shard, device=sim if platform == "ios" else None,
                                             input_files=input_files,
                                             workspace=config["workspace"], locale=config["locale"]))
                    command = [sys.executable, str(adapter / "capture.py"), str(request)]
                    log = root / "diagnostics" / f'{app}-{platform}-{len(manifest["attempts"])}.log'
                    attempt["log"] = str(log.relative_to(root))
                    try:
                        if platform == "macos":
                            lock = Path(tempfile.gettempdir()) / f"ui-atlas-native-driver-{os.getuid()}.lock"
                            with locked(lock):
                                capture_driver(root, manifest, command, log, config["timeout"])
                        else:
                            capture_driver(root, manifest, command, log, config["timeout"])
                    except (ValueError, OSError, subprocess.SubprocessError) as exc:
                        attempt.update(status="failed", driver_status="failed", message=str(exc))
                        save(root, manifest)
                        raise
                    else:
                        attempt["driver_status"] = "succeeded"
                        save(root, manifest)
                    finally:
                        collect_diagnostics(root, staging, len(manifest["attempts"]))
                        if adapter_hash(adapter) != source["adapter_sha256"]:
                            raise ValueError("适配器在采集期间发生变化")
                        verify_input_files(source)
                        verify_input_files(source, input_files)
                        _, problems = import_shard(root, manifest, shard, staging, attempt=len(manifest["attempts"]))
                        if problems:
                            attempt["frame_errors"] = problems
                            manifest["errors"].extend(problems)
                    attempt["status"] = "failed" if problems else "finished"
                except KeyboardInterrupt:
                    if attempt["status"] != "failed":
                        attempt["status"] = "interrupted"
                    raise
                except (ValueError, OSError, subprocess.SubprocessError) as exc:
                    attempt.update(status="failed", message=str(exc))
                    manifest["errors"].append(dict(app=app, platform=platform, stage="capture", message=str(exc)))
                finally:
                    attempt["ended"] = now()
                    save(root, manifest)
    except KeyboardInterrupt:
        interrupted = True
        manifest["errors"].append(dict(stage="capture", message="采集被中断，已保留完成的帧"))
    finally:
        cleanup(root, manifest, preserve_receipts=interrupted)
        for resource in manifest["resources"]:
            if resource["status"] != "released":
                manifest["errors"].append(dict(stage="cleanup", message=f'待清理资源 {resource}'))
        save(root, manifest)
