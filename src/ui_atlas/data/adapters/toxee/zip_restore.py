"""Verify a full encrypted archive through Toxee's real signed-out import flow."""

import base64
import ctypes
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import zipfile

HERE = Path(__file__).resolve().parent
OUTER_PASSWORD = "Atlas-Archive-9132"
PROFILE_PASSWORD = "Atlas-Profile-7305"
NICKNAME = "归档演示 · 本机身份"
ARCHIVE = "atlas-complete-fixture.zip"
IMPORT = "login_page_import_account_card"
PASSWORD_FIELD = "login_quick_password_field"
CONFIRM = "password_prompt_ok_button"
OUTER_TITLE = "解锁 ZIP 备份"
PROFILE_TITLE = "输入此备份的账号密码"


def generate_native_profile(path):
    """Create and encrypt a throwaway identity with the pinned host toxcore."""
    native = ctypes.CDLL(str(path))
    ptr, size, boolean = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_bool
    int_ptr = ctypes.POINTER(ctypes.c_int)
    signatures = {
        "tox_options_new": (ptr, [int_ptr]),
        "tox_options_free": (None, [ptr]),
        "tox_options_set_udp_enabled": (None, [ptr, boolean]),
        "tox_options_set_local_discovery_enabled": (None, [ptr, boolean]),
        "tox_new": (ptr, [ptr, int_ptr]),
        "tox_kill": (None, [ptr]),
        "tox_address_size": (size, []),
        "tox_self_get_address": (None, [ptr, ptr]),
        "tox_get_savedata_size": (size, [ptr]),
        "tox_get_savedata": (None, [ptr, ptr]),
        "tox_pass_encryption_extra_length": (size, []),
        "tox_pass_encrypt": (boolean, [ptr, size, ptr, size, ptr, int_ptr]),
    }
    for name, (result, args) in signatures.items():
        fn = getattr(native, name)
        fn.restype, fn.argtypes = result, args
    error = ctypes.c_int()
    options = native.tox_options_new(ctypes.byref(error))
    if not options:
        raise RuntimeError("Could not allocate isolated Tox options")
    try:
        native.tox_options_set_udp_enabled(options, False)
        native.tox_options_set_local_discovery_enabled(options, False)
        instance = native.tox_new(options, ctypes.byref(error))
    finally:
        native.tox_options_free(options)
    if not instance:
        raise RuntimeError("Could not create isolated Tox profile")
    try:
        address = ctypes.create_string_buffer(native.tox_address_size())
        length = native.tox_get_savedata_size(instance)
        savedata = ctypes.create_string_buffer(length)
        encrypted = ctypes.create_string_buffer(length + native.tox_pass_encryption_extra_length())
        secret = PROFILE_PASSWORD.encode()
        try:
            native.tox_self_get_address(instance, address)
            native.tox_get_savedata(instance, savedata)
            if not native.tox_pass_encrypt(savedata, length, secret, len(secret), encrypted, ctypes.byref(error)):
                raise RuntimeError("Could not encrypt the throwaway Tox profile")
        finally:
            ctypes.memset(savedata, 0, length)
        return {"data": base64.b64encode(encrypted.raw).decode("ascii"), "identity": address.raw.hex().upper(),
                "sha256": sha256(encrypted.raw).hexdigest(), "password": PROFILE_PASSWORD}
    finally:
        native.tox_kill(instance)


def generate_archive(source, *, backup=None, native_library=None):
    """Wrap a verified encrypted .tox in the product's full-backup envelope."""
    package = Path(source) / ".dart_tool/package_config.json"
    fixture = HERE / "zip_fixture.dart"
    if backup is None:
        if native_library is None:
            raise RuntimeError("Need a verified encrypted .tox or an owned same-pin native fixture library")
        backup = generate_native_profile(native_library)
    data = base64.b64decode(backup["data"], validate=True)
    if sha256(data).hexdigest() != backup["sha256"]:
        raise RuntimeError("ZIP input should be the verified isolated Tox export")
    request = dict(outer_password=OUTER_PASSWORD, nickname=NICKNAME, data=backup["data"], identity=backup["identity"])
    result = subprocess.run(
        ["dart", f"--packages={package}", str(fixture)], cwd=source,
        input=json.dumps(request), capture_output=True, text=True, check=False, timeout=120,
    )
    if result.returncode:
        # Do not persist process input or synthetic identity material in logs.
        raise RuntimeError("Failed to create the isolated full backup: " + result.stderr.strip()[-1000:])
    value = json.loads(result.stdout)
    archive = base64.b64decode(value["zip"], validate=True)
    with zipfile.ZipFile(BytesIO(archive)) as container:
        if set(container.namelist()) != {"metadata.json", "payload.enc"} or container.testzip() is not None:
            raise RuntimeError("Archive encryption structure is invalid")
        if json.loads(container.read("metadata.json"))["formatVersion"] != 2:
            raise RuntimeError("Unexpected encrypted backup format")
    return value | {
        "sha256": sha256(archive).hexdigest(),
        "fixture_sha256": sha256(fixture.read_bytes()).hexdigest(),
        "encrypted_profile_sha256": backup["sha256"],
        "profile_password": backup["password"],
    }


def password(ui, secret):
    ui.enter(PASSWORD_FIELD, secret)
    ui.hide_keyboard()
    ui.tap_at_key(CONFIRM)


def matching_accounts(ui, public_key):
    return [account for account in ui.state().get("savedAccountToxIds", [])
            if account[:64].casefold() == public_key]


def confirm_review(ui):
    buttons = [item for item in ui.skill("findByType", type="FilledButton").get("elements", [])
               if item["type"] == "FilledButton" and item.get("coordinatesReliable")]
    if len(buttons) != 1:
        raise RuntimeError("Could not uniquely identify the ZIP import confirmation")
    position, size = buttons[0]["position"], buttons[0]["size"]
    result = ui.skill("tapAt", x=position["x"] + size["width"] / 2, y=position["y"] + size["height"] / 2)
    if result.get("success") is not True:
        raise RuntimeError("Could not confirm the ZIP account import")


def remove_mac_verifier(address, cleanup):
    """Remove only the two fixture keys from the file-based macOS keychain."""
    if len(address) not in (64, 76) or any(char not in "0123456789abcdefABCDEF" for char in address):
        raise RuntimeError("Unexpected fixture account address format")
    service = "flutter_secure_storage_service"
    removed = 0
    for prefix in ("pwd_", "pwd_salt_"):
        item = ["-s", service, "-a", prefix + address]
        query = ["security", "find-generic-password", *item]
        found = subprocess.run(query, capture_output=True, timeout=12)
        if found.returncode == 0:
            subprocess.run(["security", "delete-generic-password", *item], capture_output=True, check=True, timeout=15)
            removed += 1
        elif found.returncode != 44:
            raise RuntimeError("Could not inspect the isolated ZIP verifier")
        if subprocess.run(query, capture_output=True, timeout=12).returncode != 44:
            raise RuntimeError("Owned ZIP verifier still present after cleanup")
    cleanup["mac_keychain_items_deleted"] = removed
    cleanup["exact_fixture_keychain_verifiers_absent"] = True


@contextmanager
def remove_fixture_account(driver, context, platform, archive, cleanup):
    address = archive["identity"]
    public_key = address[:64].casefold()
    try:
        with context as live:
            ui = live[0]
            try:
                yield live
            finally:
                found = matching_accounts(ui, public_key)
                cleanup["account_created"] = bool(found)
                if platform == "ios" and found:
                    if len(found) != 1:
                        raise RuntimeError("Unexpected duplicate fixture storage before cleanup")
                    card = "login_page_account_card:" + found[0]
                    ui.l3("ui_long_press", key=card)
                    ui.tap(key="login_account_management_delete_option")
                    ui.enter("login_delete_account_confirm_input", archive["profile_password"])
                    ui.hide_keyboard()
                    ui.tap_at_key("login_delete_account_confirm_button")
                    driver.wait_for(lambda: not matching_accounts(ui, public_key), "fixture account and verifier cleanup", 25)
                    cleanup["fixture_account_deleted_in_app"] = True
    finally:
        if platform == "macos":
            remove_mac_verifier(address, cleanup)


def capture_zip(driver, request, context, archive, build_id, facts, rows, cleanup=None):
    jobs = {(item["scene"], item["frame"]): item for item in request["jobs"]}
    output, platform = Path(request["output"]), request["platform"]
    public_key = archive["identity"][:64].casefold()
    cleanup = {} if cleanup is None else cleanup
    with remove_fixture_account(driver, context, platform, archive, cleanup) as (
        ui, target, runtime, _
    ):
        ui.wait_skill()
        ui.require(key=IMPORT)
        if ui.state().get("savedAccountToxIds"):
            raise RuntimeError("ZIP verification needs a fresh logged-out account store")

        def frame(scene, role, caption, assertions, steps, **extra):
            job = jobs.get((scene, role))
            if not job:
                return
            png = ui.stable_png()
            relative = Path("images/toxee") / platform / scene / f"{role}.png"
            image = output / relative
            image.parent.mkdir(parents=True, exist_ok=True)
            temp = image.with_suffix(".tmp")
            temp.write_bytes(png)
            temp.replace(image)
            rows.append({
                "key": job["key"], "image": relative.as_posix(), "layer": "flutter-content",
                "caption": caption, "observed": assertions,
                "conditions": ["外层 ZIP 用生产加密器创建，内层是独立的真实加密 Tox 配置，两层口令不同。",
                               "仅文件选择用应用已有的调试入口提交隔离 ZIP。密码校验、确认与冲突检测都经过正式登录页。"],
                "steps": steps, "device": str(target) if platform == "ios" else "macOS 原生窗口",
                "logical_size": driver.size_of(png), "runtime": runtime, "build": build_id,
                "build_inputs": facts, "fixture_zip_sha256": archive["sha256"],
                "archive_generator_sha256": archive["fixture_sha256"],
                "encrypted_profile_sha256": archive["encrypted_profile_sha256"], **extra,
            })
            driver.write_evidence(output, platform, rows)

        def open_archive():
            ui.l3("l3_set_account_import_pick_path", contentB64=archive["zip"], fileName=ARCHIVE)
            ui.tap(key=IMPORT)
            ui.require(text=OUTER_TITLE)
            ui.require(key=PASSWORD_FIELD)

        def assert_empty_prompt():
            if ui.skill("getTextValue", key=PASSWORD_FIELD).get("value") != "":
                raise RuntimeError("Archive password dialog should start empty")
            driver.wait_for(lambda: ui.button_disabled(CONFIRM), "disabled empty password confirmation", 8)
            ui.hide_keyboard()

        open_archive()
        assert_empty_prompt()
        frame("toxee-import-identity", "main", "外层 ZIP 请求创建备份时设置的导出密码。空字段的确定按钮已禁用。",
              ["archive-password-prompt", "empty-password-disabled"], ["登录页点导入账号", "提供隔离 ZIP", "核对空输入和按钮状态"])

        password(ui, "Atlas-Invalid-Archive")
        driver.wait_for(lambda: ui.contains_text("无法解锁") and ui.contains_text("导出密码"), "wrong archive password rejection", 20)
        ui.require(text="重试")
        if ui.state().get("savedAccountToxIds"):
            raise RuntimeError("Wrong export password unexpectedly created an account")
        frame("toxee-import-identity", "wrong-password", "导出密码错误。页面提示文件无法解锁并提供重试，账号列表没有新增。",
              ["wrong-archive-password-rejected", "retry-visible", "no-account-written"],
              ["提交错误的外层密码", "核对错误文本和重试按钮", "核对账号列表仍为空"])

        ui.tap(text="重试")
        ui.require(text=OUTER_TITLE)
        assert_empty_prompt()
        frame("toxee-import-identity", "password-retry", "点重试后回到同一 ZIP 的空密码框，确定暂不可用。",
              ["archive-password-retried", "empty-password-disabled"],
              ["点原错误中的重试", "核对外层口令弹窗和空字段"])

        password(ui, OUTER_PASSWORD)
        ui.require(text=PROFILE_TITLE, seconds=28)
        assert_empty_prompt()
        frame("toxee-import-legacy-password", "main", "外层 ZIP 已解锁。旧版压缩包内仍有单独加密的账号配置，需要原账号密码。",
              ["archive-unlocked", "legacy-profile-password-prompt"],
              ["提交正确 ZIP 密码", "核对第二层提示标题和禁用的空密码按钮"])

        password(ui, archive["profile_password"])
        ui.require(text="核对待导入身份", seconds=28)
        ui.require(text=NICKNAME)
        ui.require(text=ARCHIVE)
        if not ui.skill("findByType", type="SelectableText").get("elements"):
            raise RuntimeError("ZIP review missing selectable identity")
        if ui.state().get("savedAccountToxIds"):
            raise RuntimeError("ZIP review should precede the account write")
        frame("toxee-import-review", "main", "两层密码均已通过，核对完整备份类型、导入文件和待确认身份。此时账号未创建。",
              ["full-backup-decrypted", "import-review-visible", "no-account-written"],
              ["提交原账号密码", "核对文件名、演示昵称和身份块", "检查确认前没有账号写入"])

        confirm_review(ui)
        found = driver.wait_for(lambda: matching_accounts(ui, public_key), "persisted archive identity", 35)
        if len(found) != 1:
            raise RuntimeError("ZIP import did not create one matching identity")
        ui.require(key="login_page_account_card:" + found[0])
        frame("toxee-import-complete", "main", "确认导入后，已保存的账号出现同一演示身份。已核对真实存储的公钥。",
              ["zip-import-complete", "matching-account-written"],
              ["点确认导入", "核对账号卡", "对照存储账号公钥与隔离档案"])

        before = list(ui.state().get("savedAccountToxIds", []))
        open_archive()
        password(ui, OUTER_PASSWORD)
        ui.require(text=PROFILE_TITLE, seconds=28)
        password(ui, archive["profile_password"])
        driver.wait_for(lambda: ui.contains_text("此备份对应已保存的账号") and
                        ui.contains_text(found[0][-6:]), "same-identity ZIP conflict and tail", 25)
        if list(ui.state().get("savedAccountToxIds", [])) != before:
            raise RuntimeError("Duplicate ZIP altered the saved account registry")
        frame("toxee-import-conflict", "main", "重复导入同一 ZIP 被拒绝。提示给出现有账号和 ID 尾号，账号列表保持原样。",
              ["duplicate-identity-rejected", "saved-account-list-unchanged"],
              ["仍在登录页重新提交同一 ZIP", "输入两层正确密码", "核对现有账号尾号和未变化的账号列表"])
