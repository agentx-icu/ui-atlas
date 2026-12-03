"""Exercise local account password guards and group form validation."""

from pathlib import Path
import subprocess
import time

from account_recheck import record_frames
from zip_restore import remove_mac_verifier


PASSWORD = "Atlas-Guard-9401"
GUARD_INPUT = "settings_delete_account_confirm_input"
GUARD_CONFIRM = "settings_delete_account_confirm_button"
GROUP_JOIN = "add_group_join_button"


def enabled(ui, key):
    items = ui.skill("inspectInteractive").get("data", {}).get("elements", [])
    matching = [item for item in items if item.get("key") == key and item.get("visible")]
    if len(matching) != 1 or type(matching[0].get("enabled")) is not bool:
        raise RuntimeError("Could not inspect the visible button state")
    return matching[0]["enabled"]


def account_password_guards(driver, ui, address, record):
    ui.l3("l3_force_home_root", tab="settings")
    ui.tap(key="settings_mobile_account_management_section")
    ui.tap_at_key("settings_set_password_button")
    ui.enter("settings_set_password_new_field", PASSWORD)
    ui.enter("settings_set_password_confirm_field", PASSWORD)
    ui.tap_at_key("settings_set_password_save_button")
    driver.wait_for(lambda: not ui.visible(key="settings_set_password_new_field"), "password dialog closes", 30)
    ui.tap_at_key("settings_delete_account_button")
    ui.require(key=GUARD_INPUT)
    driver.wait_for(lambda: ui.contains_text("输入当前账号密码") or ui.contains_text("账号密码"), "account password gate", 12)
    if enabled(ui, GUARD_CONFIRM):
        raise RuntimeError("Account deletion accepts an empty password")
    record("toxee-account-safety", "password-empty", ["password-gate-visible", "empty-delete-disabled"])
    ui.enter(GUARD_INPUT, "Atlas-invalid-password")
    driver.wait_for(lambda: enabled(ui, GUARD_CONFIRM), "rendered confirmation after password entry", 12)
    ui.tap_at_key(GUARD_CONFIRM)
    driver.wait_for(lambda: (ui.contains_text("密码错误") or ui.contains_text("密码不正确"))
                    and not enabled(ui, GUARD_CONFIRM), "real password rejection and disabled confirmation", 14)
    if ui.state().get("currentAccountToxId") != address:
        raise RuntimeError("Invalid password altered the current identity")
    record("toxee-account-safety", "password-error", ["wrong-password-rejected", "delete-disabled-after-rejection",
                                                           "original-account-active"])
    ui.tap(text="取消")


def group_password_limit(driver, ui, record):
    ui.l3("l3_force_home_root", tab="contacts")
    ui.tap(key="new_entry_menu_button")
    ui.tap(key="new_entry_create_group_item")
    ui.enter("add_group_join_id_input", "4A" * 32)
    ui.enter("add_group_join_password_input", "密" * 11)
    has_inline_guard = ui.visible(key=GROUP_JOIN)
    if not has_inline_guard:
        ui.tap(text="加入群聊")
    driver.wait_for(lambda: ui.contains_text("群密码最多 32 字节"), "UTF-8 group password limit", 12)
    ui.require(key="add_group_join_password_input")
    checks = ["group-password-masked", "utf8-password-too-long", "join-form-remains"]
    if has_inline_guard:
        if enabled(ui, GROUP_JOIN):
            raise RuntimeError("The inline group password guard left Join enabled")
        checks.append("join-disabled-for-invalid-password")
    record("toxee-group-entry", "password-limit", checks)


def bootstrap_unavailable(driver, ui, record):
    ui.l3("l3_force_home_root", tab="settings")
    ui.tap(key="settings_mobile_bootstrap_section")
    ui.tap_at_key("settings_bootstrap_mode_manual")
    driver.wait_for(lambda: ui.state().get("bootstrapNodeMode") == "manual", "manual bootstrap mode", 12)
    if not ui.visible(key="manual_node_host_field"):
        ui.skill("scroll", key="manual_node_input_button")
        ui.tap_at_key("manual_node_input_button")
    for key, value in [
        ("manual_node_host_field", "192.0.2.10"),
        ("manual_node_port_field", "33445"),
        ("manual_node_pubkey_field", "AB" * 32),
    ]:
        ui.skill("scroll", key=key)
        ui.enter(key, value)
    ui.hide_keyboard()
    ui.skill("scroll", key="manual_node_test_button")
    ui.tap_at_key("manual_node_test_button")
    driver.wait_for(lambda: ui.contains_text("使用未经验证的节点") and
                    (ui.contains_text("UDP") or ui.contains_text("仅 TCP")), "non-UDP test verdict", 18)
    record("toxee-bootstrap-unavailable", "main", ["route-state-verified"])


def contact_request_key(driver, ui, source, scratch, record):
    fixture = driver.provision_seed(ui, source, "ios", scratch)
    driver.seeded_route(ui, "ios", fixture, [{"root": "contacts"}])
    key = "contact_application_userid:" + fixture["request"]
    # New Contacts snapshots the current list. The badge can update one poll before the rows.
    for _ in range(3):
        time.sleep(6)
        ui.tap_at_key("contact_new_contacts_tab")
        if ui.visible(key=key):
            break
        ui.skill("goBack")
        ui.require(key="contact_new_contacts_tab")
    else:
        raise RuntimeError("Seeded applicant did not reach the foreground iOS request list")
    ui.tap_at_key(key)
    ui.require(key="friend_request_public_key_dialog")
    driver.wait_for(lambda: ui.contains_text("64 位公钥用于核对好友请求") and
                    ui.contains_text("76 位 Tox 地址"), "public-key scope guidance", 8)
    if not ui.skill("findByType", type="SelectableText").get("elements"):
        raise RuntimeError("No selectable public-key value is present")
    png = ui.stable_png()
    ui.tap(text="关闭")
    driver.wait_for(lambda: not ui.visible(key="friend_request_public_key_dialog") and ui.visible(key=key),
                    "closing the public-key dialog returns to the same applicant", 8)
    record("toxee-request-key", "main", ["pending-applicant-visible", "selectable-public-key",
                                         "full-address-guidance"], png=png, next_action="close-key-dialog")


def capture_local_controls(driver, request, launch, build, facts, rows, scratch):
    platform = request["platform"]
    job_scenes = {job["scene"] for job in request["jobs"]}
    actions = [("credentials", "toxee-account-safety"), ("group validation", "toxee-group-entry"),
               ("node validation", "toxee-bootstrap-unavailable"), ("contact key", "toxee-request-key")]
    failures = []
    for label, scene in actions:
        if scene not in job_scenes:
            continue
        name = label.split()[0]
        work = scratch / name
        work.mkdir()
        address = None
        try:
            with launch(work, tcp_only=scene == "toxee-bootstrap-unavailable") as (ui, target, runtime, _):
                ui.wait_skill()
                record = record_frames(driver, request, ui, target, runtime, build, facts, rows)
                if scene == "toxee-request-key":
                    contact_request_key(driver, ui, Path(request["source"]), work, record)
                    continue
                ui.require(text="注册新账号")
                address = ui.l3("l3_register_account", nickname="图册演示 · 本机设置")["toxId"]
                driver.wait_for(lambda: ui.state().get("homeShellTab"), "fixture home for local controls", 35)
                if scene == "toxee-account-safety":
                    account_password_guards(driver, ui, address, record)
                elif scene == "toxee-group-entry":
                    group_password_limit(driver, ui, record)
                else:
                    bootstrap_unavailable(driver, ui, record)
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
            failures.append(label + ": " + str(exc))
        finally:
            if platform == "macos" and address and scene == "toxee-account-safety":
                remove_mac_verifier(address, {})
    if failures:
        raise RuntimeError(" · ".join(failures))
