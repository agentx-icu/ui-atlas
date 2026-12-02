"""Capture owned login, profile repair, and system import states in native Toxee."""

import base64
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import time
import zipfile


IDENTITY = "toxee-identity"
RECOVERY = "toxee-recovery"
FOUND = "toxee-recovery-found"
IMPORT = "toxee-import-file"
NAME = "图册演示 · 本机账号"
ACCOUNT_CARD = "login_page_account_card:"
IMPORT_CARD = "login_page_import_account_card"
RECHECK = "account_profile_recheck_button"
CHOOSE = "account_profile_choose_original_button"
TEST_TOX = "AtlasIdentity.tox"
TEST_ZIP = "AtlasAccount.zip"


def owned_profile(container, directory):
    root = Path(container).resolve(strict=True)
    path = Path(directory) / "tox_profile.tox"
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file() or path.is_symlink():
        raise ValueError("Refusing to modify a profile outside the owned native app")
    return resolved


def record_frames(driver, request, ui, target, runtime, build, facts, rows):
    jobs = {(job["scene"], job["frame"]): job for job in request["jobs"]}
    platform = request["platform"]
    output = Path(request["output"])

    def record(scene, frame, checks, *, png=None, logical_size=None, next_action=None):
        job = jobs.get((scene, frame))
        if job is None:
            return
        if set(job["expected"]) - set(checks):
            raise RuntimeError("Target frame does not have all required assertions")
        data = png or ui.stable_png()
        suffix = "" if job["theme"] == "light" else "-" + job["theme"]
        image = Path("images/toxee") / platform / scene / f"{frame}{suffix}.png"
        path = output / image
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_bytes(data)
        temp.replace(path)
        row = {
            **{field: job[field] for field in ("key", "layer", "caption", "conditions")},
            "image": image.as_posix(), "logical_size": logical_size or driver.size_of(data),
            "observed": checks, "steps": job["entry"].split(" → "),
            "device": str(target) if platform == "ios" else "macOS 原生窗口",
            "runtime": runtime, "build": build, "build_inputs": facts,
        }
        if next_action:
            row["next_action_checked"] = next_action
        rows[:] = [old for old in rows if old["key"] != row["key"]]
        rows.append(row)
        driver.write_evidence(output, platform, rows)
        print("captured " + job["key"], flush=True)

    return record


def registered_login(ui, identity):
    ui.require(key=ACCOUNT_CARD + identity, seconds=30)
    ui.require(text="已保存的账号")
    if identity not in ui.state().get("savedAccountToxIds", []):
        raise RuntimeError("Saved account card did not match the registered identity")


def theme_then_logout(driver, ui, identity, mode):
    ui.tap_at_key(ACCOUNT_CARD + identity)
    driver.wait_for(lambda: str(ui.state().get("currentAccountToxId") or "").casefold() == identity.casefold()
                    and ui.skill("findByType", type="HomePage").get("elements"),
                    "isolated identity signs in for the themed fixture", 35)
    ui.setting("themeMode", mode)
    driver.wait_for(lambda: ui.state().get("themeMode") == mode, "persisted appearance fixture", 10)
    log_out(driver, ui)
    driver.wait_for(lambda: ui.state().get("themeMode") == mode, "signed-out appearance fixture", 10)


def log_out(driver, ui):
    driver.wait_for(lambda: ui.state().get("homeShellTab"), "registered fixture home", 30)
    ui.l3("l3_force_home_root", tab="settings")
    if not (ui.skill("getWidgetProperties", key="settings_logout_button").get("properties") or {}).get("visible"):
        ui.tap(key="settings_mobile_account_management_section")
    driver.wait_for(lambda: (ui.skill("getWidgetProperties", key="settings_logout_button").get("properties") or {}).get("visible"),
                    "visible logout action", 20)
    ui.tap_at_key("settings_logout_button")
    ui.tap_at_key("settings_logout_confirm_button")
    ui.require(key=IMPORT_CARD, seconds=38)
    driver.wait_for(lambda: not ui.state().get("currentAccountToxId"), "signed-out state", 25)


def repair_profile(driver, ui, platform, container, job_keys, record):
    if (IDENTITY, "no-identity") in job_keys:
        ui.require(text="注册新账号")
        ui.require(key=IMPORT_CARD)
        ui.require(key="login_page_restore_from_tox_file")
        if ui.state().get("savedAccountToxIds"):
            raise RuntimeError("The skipped account list is not empty")
        record(IDENTITY, "no-identity", ["welcome-actions", "empty-saved-accounts"])
    if not any(scene in {IDENTITY, RECOVERY, FOUND} and frame != "no-identity" for scene, frame in job_keys):
        return

    registered = ui.l3("l3_register_account", nickname=NAME)
    identity = registered["toxId"]
    directory = Path(registered["profileDirectory"])
    if len(identity) != 76 or any(c not in "0123456789abcdefABCDEF" for c in identity):
        raise RuntimeError("The owned registration did not return a complete address")
    profile = owned_profile(container, directory)
    original = profile.read_bytes()
    if len(original) < 80 or original.startswith(b"toxEsave"):
        raise RuntimeError("Expected a regular native unprotected demonstration profile")
    witness = profile.with_name("atlas-witness.bin")
    with witness.open("xb") as marker:
        marker.write(b"independent test resource")
    log_out(driver, ui)
    registered_login(ui, identity)
    driver.wait_for(lambda: ui.contains_text("配置缺失") and ui.contains_text(NAME), "saved account help", 12)
    record(IDENTITY, "main", ["saved-account-visible", "missing-profile-guidance"])
    if (IDENTITY, "dark-recovery") in job_keys:
        theme_then_logout(driver, ui, identity, "dark")
        registered_login(ui, identity)
        driver.wait_for(lambda: ui.contains_text("配置缺失"), "dark recovery guidance", 8)
        record(IDENTITY, "dark-recovery", ["saved-account-visible", "missing-profile-guidance", "login-theme-selected-dark"])
        if any(scene in {RECOVERY, FOUND} for scene, _ in job_keys):
            theme_then_logout(driver, ui, identity, "light")
    if not any(scene in {RECOVERY, FOUND} for scene, _ in job_keys):
        return

    # A second real fixture in a different directory is required for the wrong-identity branch.
    other = None
    if (RECOVERY, "different") in job_keys:
        result = ui.l3("l3_register_account", nickname="图册演示 · 另一个账号")
        foreign_address = result["toxId"]
        if foreign_address[:64].casefold() == identity[:64].casefold():
            raise RuntimeError("Wrong-identity fixture unexpectedly matches original")
        other = owned_profile(container, result["profileDirectory"]).read_bytes()
        log_out(driver, ui)
        registered_login(ui, identity)

    moved = profile.with_name("atlas-original-held.tox")
    if moved.exists():
        raise RuntimeError("The isolated holding path is not empty")
    original = profile.read_bytes()
    profile.rename(moved)
    try:
        ui.tap_at_key(ACCOUNT_CARD + identity)
        ui.require(key="account_profile_missing", seconds=35)
        ui.tap_at_key(RECHECK)
        driver.wait_for(lambda: ui.contains_text("本机账号目录仍没有配置文件"), "local recheck still missing", 12)
        if profile.exists() or sha256(moved.read_bytes()).digest() != sha256(original).digest():
            raise RuntimeError("Local recheck changed the original fixture")
        record(RECOVERY, "main", ["profile-missing-visible", "local-recheck-still-missing"])

        def select_profile(content, filename):
            ui.l3("l3_set_account_import_pick_path", contentB64=base64.b64encode(content).decode("ascii"),
                  fileName=filename)
            ui.tap_at_key(CHOOSE)

        if other is not None:
            select_profile(other, "AtlasOtherIdentity.tox")
            driver.wait_for(lambda: ui.contains_text("这个文件属于另一个身份"), "actual different-identity warning", 20)
            if profile.exists() or witness.read_bytes() != b"independent test resource":
                raise RuntimeError("A different identity modified the account profile directory")
            record(RECOVERY, "different", ["different-identity-rejected", "missing-profile-preserved"])

        if (FOUND, "main") in job_keys:
            select_profile(original, "AtlasOriginalIdentity.tox")
            ui.require(key="account_profile_found", seconds=30)
            if not profile.is_file() or profile.read_bytes() != original:
                raise RuntimeError("The repaired profile bytes differ from the original native profile")
            png = ui.stable_png()
            ui.tap_at_key(RECHECK)
            driver.wait_for(lambda: str(ui.state().get("currentAccountToxId") or "").casefold() == identity.casefold()
                            and ui.skill("findByType", type="HomePage").get("elements"),
                            "same repaired account reopens", 35)
            record(FOUND, "main", ["same-profile-restored", "same-identity-reopened"],
                   png=png, next_action="reopen-matching-account")
    finally:
        if not profile.exists() and moved.exists():
            moved.rename(profile)


def stage_account_picker(directory, fixture):
    directory.mkdir(parents=True, exist_ok=True)
    payload = base64.b64decode(fixture["data"], validate=True)
    if sha256(payload).hexdigest() != fixture["sha256"] or not payload.startswith(b"toxEsave"):
        raise RuntimeError("Unexpected import-picker fixture")
    (directory / TEST_TOX).write_bytes(payload)
    with zipfile.ZipFile(directory / TEST_ZIP, "x", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("metadata.json", json.dumps({"formatVersion": 1, "toxId": fixture["identity"]}))
        archive.writestr("tox_profile.tox", payload)


def files_fixture_items(labels):
    tox = next((r for r in labels if any(
        part.casefold().startswith(("atlasidentity", "atlaslaentity")) for part in r["label"].split()
    )), None)
    archive = next((r for r in labels if any(
        part.casefold().startswith("atlasaccount") for part in r["label"].split()
    )), None)
    if tox is None or archive is None:
        return None
    if tox is archive:
        tox = next((r for r in labels if r["label"] == "TOX"), None)
        archive = next((r for r in labels if r["label"] == "ZIP"), None)
    return (tox, archive) if tox and archive else None


def capture_import_picker(driver, request, ui, native, directory, record, fixture):
    platform = request["platform"]

    def screen():
        if platform == "macos":
            return native.host_png()[0]
        path = native.scratch / "account-file-screen.png"
        driver.command("xcrun", "simctl", "io", request["device"], "screenshot", "--type=png", path)
        return path

    def labels():
        return native.labels(screen())

    def control(names, **options):
        return driver.wait_for(lambda: native.button(labels(), names, **options),
                               "file picker " + "/".join(names), 16)

    ui.require(key=IMPORT_CARD)
    ui.tap(key=IMPORT_CARD)
    if platform == "macos":
        from media import macos_picker_region

        native.wait_macos_sheet()
        native.folder(directory)
        if set(p.name for p in directory.iterdir()) != {TEST_TOX, TEST_ZIP}:
            raise RuntimeError("Native import folder must contain exactly two test files")
        tox_row = control((TEST_TOX, "AtlasIdentity", "Tox profile"))
        control((TEST_ZIP, "AtlasAccount", "ZIP归档", "ZIP 归档", "ZIP Archive"))
        native.click(tox_row)
        png, logical_size = macos_picker_region(driver, native, screen(), native.scratch,
                                                 fixture_name=("AtlasIdentity", TEST_TOX, "Tox profile"))
        native.click(control(("打开", "Open"), right=True))
    else:
        def files_ready():
            found = labels()
            permission = native.button(found, ("Don't Allow", "不允许"))
            if permission and any('Allow "Toxee" to use your' in r["label"] or
                                  "允许“Toxee”使用" in r["label"] for r in found):
                native.click(permission)
                return None
            return found if any(r["label"] in {"浏览", "Browse"} and r["y"] > .85 for r in found) else None

        initial = driver.wait_for(files_ready, "native Files import browser", 18)
        items = files_fixture_items(initial)
        if not items:
            downloads = native.button(initial, ("Downloads", "下载"))
            if downloads is None:
                if not native.button(initial, ("位置", "Locations")):
                    browse = next((r for r in initial if r["label"] in {"浏览", "Browse"} and r["y"] > .85),
                                  None)
                    if browse:
                        native.click({"x": browse["x"], "y": browse["y"] - .024})
                location = driver.wait_for(lambda: next((r for r in labels() if "iphone" in r["label"].casefold()
                                                          and any(x in r["label"].casefold() for x in ("我的", "my"))), None),
                                           "local iPhone Files location", 15)
                native.click(location)
                app_folder = control(("Toxee",))
                native.click({"x": app_folder["x"], "y": app_folder["y"] - .042})
                downloads = control(("Downloads", "下载"))
            native.click({"x": downloads["x"], "y": downloads["y"] - .042})
            items = driver.wait_for(lambda: files_fixture_items(labels()),
                                    "run-owned .tox and ZIP files", 16)
        item, _ = items
        png = screen().read_bytes()
        logical_size = [round(value / 3) for value in driver.size_of(png)]
        native.click({"x": item["x"], "y": item["y"] - (.012 if item["label"] == "TOX" else .042)})
        time.sleep(.65)
        confirm = native.button(labels(), ("打开", "Open"), right=True, top=True)
        if confirm:
            native.click(confirm)
    ui.require(key="login_quick_password_field", seconds=25)
    ui.enter("login_quick_password_field", fixture["password"])
    ui.hide_keyboard()
    ui.tap_at_key("password_prompt_ok_button")
    ui.require(text="核对待导入身份", seconds=28)
    if ui.state().get("savedAccountToxIds"):
        raise RuntimeError("The picker witness should stop before confirming import")
    record(IMPORT, "main", ["native-pick-visible", "isolated-tox-and-zip-visible", "selected-tox-opens-preview"],
           png=png, logical_size=logical_size, next_action="open-selected-tox-preview")


def capture_account_recheck(driver, request, app, bundle, version, facts, rows, scratch, fixture=None):
    platform = request["platform"]
    jobs = {(job["scene"], job["frame"]) for job in request["jobs"]}
    build = f"Toxee {version} · {facts['commit'][:12]} · kernel {facts['ui_kernel_sha256'][:12]}"
    failures = []

    def launch(path, before=None):
        if platform == "ios":
            return driver.ios_app(request, app, bundle, path, before_launch=before)
        return driver.macos_app(app, bundle, path)

    def attempt(label, capture):
        try:
            capture()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            failures.append(label + ": " + str(exc))
            print(label + ": " + str(exc), flush=True)

    if (IMPORT, "main") in jobs:
        def import_picker():
            if fixture is None:
                raise RuntimeError("Native picker needs an isolated encrypted fixture profile")
            work = scratch / "picker"
            work.mkdir()
            directory = work / "AtlasAccountFiles"
            if platform == "macos":
                stage_account_picker(directory, fixture)
            helper = driver.compile_native(Path(request["source"]), work)
            def before_picker(data):
                driver.command("xcrun", "simctl", "privacy", request["device"], "revoke", "location", bundle)
                stage_account_picker(data / "Documents/Downloads", fixture)

            with driver.native_focus(request), launch(work, before_picker) as (
                ui, target, runtime, _
            ):
                ui.wait_skill()
                native = driver.Native(helper, target, work, request.get("device") if platform == "ios" else None)
                if platform == "ios":
                    simulator = driver.command("xcode-select", "-p") + "/Applications/Simulator.app"
                    driver.command("open", "-a", simulator, "--args", "-CurrentDeviceUDID", request["device"])
                record = record_frames(driver, request, ui, target, runtime, build, facts, rows)
                capture_import_picker(driver, request, ui, native, directory, record, fixture)
        attempt("native import picker", import_picker)

    if any(scene != IMPORT for scene, _ in jobs):
        def account():
            work = scratch / "account"
            work.mkdir()
            with launch(work) as (ui, target, runtime, destination):
                ui.wait_skill()
                ui.require(key=IMPORT_CARD)
                root = destination.parent.parent if platform == "ios" else Path.home() / "Library/Containers" / bundle
                record = record_frames(driver, request, ui, target, runtime, build, facts, rows)
                repair_profile(driver, ui, platform, root, jobs, record)
        attempt("local account recovery", account)
    if failures:
        raise RuntimeError(" · ".join(failures))
