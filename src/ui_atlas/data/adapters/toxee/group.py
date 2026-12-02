"""Capture Toxee's native group composer using an unshared, invitation-only group."""
from contextlib import nullcontext
import json
from pathlib import Path
import re
import tempfile
import time
import uuid

GROUP = "周末徒步队"
ORIGINAL = "地图和急救包我来带"
DRAFT = "行，那我把路线发到群里。"
FRIEND = "8F4EDB22B8B0A2F536B8BFDBA1E80AAB4B44B7E82D97BBDE1A9BFCE3E1614B5D"
COMPOSER_VIEWS = {"toolbar", "quote-composer", "quote-draft"}


def provision_group(capture, ui, platform):
    ui.wait_skill()
    ui.require(text="注册新账号", seconds=45)
    ui.l3("l3_register_account", nickname="林小雨", statusMessage="图册演示")
    capture.wait_for(lambda: ui.state().get("homeShellTab"), "group fixture home", 50)
    if platform == "macos":
        ui.l3("l3_window_state", state="bounds", width=1280, height=800)
    ui.setting("languageCode", "zh-Hans")
    ui.setting("themeMode", "light")
    ui.l3("l3_set_connection", connected="false")
    state = ui.state()
    address = state.get("currentAccountToxId", "")
    if not re.fullmatch(r"[A-Fa-f0-9]{76}", address):
        raise RuntimeError("The private fixture has no usable self address")
    ui.l3("l3_seed_friend", userId=FRIEND, nickname="陈亮", online="false")
    group = ui.l3("l3_create_group", name=GROUP + " 🏔", type="private")["groupId"]
    now = int(time.time() * 1000)
    for index, (sender, message) in enumerate((
        (state["selfId"], "给周六的徒步建了个群 🏔"),
        (FRIEND, "好！早上 7 点北停车场集合？"),
        (state["selfId"], "7 点可以，天气预报说下午 3 点前都是晴天"),
        (FRIEND, ORIGINAL),
        (state["selfId"], "走到一半在湖边吃午饭？"),
        (FRIEND, "批准 🙌"),
    )):
        ui.l3("l3_inject_group_text", groupId=group, fromUserId=sender,
              text=message, epochMs=now - (6-index) * 75000)
    return {"group": group, "address": address}


def group_rows(ui, fixture):
    state = ui.call("ext.mcp.toolkit.l3_dump_state", isolateId=ui.isolate,
                    conversationId="group_" + fixture["group"])
    return state.get("messages", [])


def open_group(capture, ui, platform, fixture):
    capture.seeded_route(ui, platform, fixture, [{"root": "chats"}, {"open": "group"}])
    capture.wait_for(lambda: ui.contains_text(GROUP) and ui.contains_text(ORIGINAL),
                     "active fixture group and its original message", 12)


def group_toolbar_points(ui, location_enabled):
    sticker = ui.skill("getWidgetProperties", key="sticker_panel_button").get("properties")
    if not sticker:
        raise RuntimeError("The group composer toolbar does not expose its sticker anchor")
    x, y = sticker["position"]["x"], sticker["position"]["y"]
    points = []
    for item in ui.skill("findByType", type="Tooltip").get("elements", []):
        if item["type"] != "Tooltip" or not item.get("coordinatesReliable"):
            continue
        point = item["position"]
        if x < point["x"] < x + 120 and abs(point["y"] - y) <= 10:
            points.append((point["x"] + item["size"]["width"] / 2,
                           point["y"] + item["size"]["height"] / 2))
    points = sorted(set(points))
    # Pinned group toolbar order from desktop_input_options.dart: optional Location, then Card.
    if len(points) != (2 if location_enabled else 1):
        raise RuntimeError(f"Unexpected desktop group composer option count: {len(points)}")
    return points


def tap_group_toolbar(capture, ui, location_enabled):
    points = group_toolbar_points(ui, location_enabled)
    result = ui.skill("tapAt", x=points[0][0], y=points[0][1])
    if not result.get("success"):
        raise RuntimeError("Could not tap the grouped attachment action")


def build_group(capture, request, platform):
    source = Path(request["source"])
    output = Path(request["output"])
    diagnostics = output / "diagnostics" / f"toxee-{platform}" / "group"
    diagnostics.mkdir(parents=True, exist_ok=True)
    bundle_id = "com.toxee.app.uiatlas." + uuid.uuid4().hex
    with capture.test_overlay(source, {"nearby"}) as hashes:
        app, bundle, version, facts = capture.build(source, platform, bundle_id, diagnostics)
    facts["test_overlay_sha256"] = hashes
    return {"app": app, "bundle": bundle, "version": version, "facts": facts}


def capture_group(capture, request, jobs, rows, scratch, *, ready_build=None):
    output = Path(request["output"])
    platform = jobs[0]["platform"]
    if ready_build is None:
        ready_build = build_group(capture, request, platform)
    app, bundle, version, facts = (ready_build[key] for key in ("app", "bundle", "version", "facts"))
    build_id = f"Toxee {version} · {facts['commit'][:12]} · kernel {facts['ui_kernel_sha256'][:12]} · 群聊夹具"
    context = (capture.ios_app(request, Path(app), bundle, scratch) if platform == "ios" else
               capture.macos_app(Path(app), bundle, scratch))
    lock = capture.native_focus(request) if platform == "macos" else nullcontext()
    by_case = {job["group_capture"]: job for job in jobs}
    errors = []

    with lock, context as (ui, target, runtime, _):
        fixture = provision_group(capture, ui, platform)

        def save(case, image, state, *, checked=None):
            job = by_case.get(case)
            if job is None:
                return
            relative = Path("images/toxee") / platform / job["scene"] / (job["frame"] + ".png")
            target_file = output / relative
            target_file.parent.mkdir(parents=True, exist_ok=True)
            temporary = target_file.with_suffix(".tmp")
            temporary.write_bytes(image)
            temporary.replace(target_file)
            conditions = ["账号和聊天记录为合成数据，群为仅邀请加入的隔离测试群。"]
            if case == "irc-not-installed":
                conditions = ["通过应用测试偏好保持 IRC 未安装，未访问 IRC 服务器。"]
            elif case.startswith("location-"):
                conditions.append("群位置使用固定合成坐标和应用权限夹具。截图和应用队列仅证明本机待发。")
            elif case.startswith("card-"):
                conditions.append("地址属于隔离合成账号，确认后核对本机群队列。")
            row = {
                "key": job["key"], "image": relative.as_posix(), "layer": "flutter-content",
                "caption": job["caption"], "observed": job["expected"], "route_checks": state,
                "conditions": conditions,
                "steps": job["entry"].split(" → "),
                "device": str(target) if platform == "ios" else "macOS 原生窗口",
                "runtime": runtime, "logical_size": capture.size_of(image), "build": build_id,
                "build_inputs": facts,
            }
            if checked:
                row["next_action_checked"] = checked
            rows.append(row)
            capture.write_evidence(output, platform, rows)

        def card():
            open_group(capture, ui, platform, fixture)
            tap_group_toolbar(capture, ui, False)
            capture.assert_route(ui, [
                {"type": "AlertDialog"}, {"text": "要在这个群里分享你的地址吗？"},
                {"text": "这个群的所有成员都可以看到并复制你的完整 Tox 地址。"},
                {"key": "group_card_confirm_send"},
            ], fixture)
            assert_dialog_address = [node for node in ui.skill("findByType", type="SelectableText").get("elements", [])
                                     if node["type"] == "SelectableText" and node.get("coordinatesReliable")
                                     and 370 < node["position"]["x"] < 430 and 390 < node["position"]["y"] < 480]
            if len(assert_dialog_address) != 1:
                raise RuntimeError("Confirmation does not expose one selectable address field")
            pending_before = {item["msgID"] for item in group_rows(ui, fixture)}
            disclosure = ui.stable_png()
            ui.tap_at_key("group_card_confirm_send")

            def queued():
                return next((item for item in group_rows(ui, fixture)
                             if item["msgID"] not in pending_before and item["isSelf"]
                             and item["isPending"] and fixture["address"].casefold() in (item.get("text") or "").casefold()), None)

            capture.wait_for(queued, "new local group card queue row", 14)
            save("card-confirm", disclosure, ["完整的合成 Tox 地址", "全体群成员范围", "确认后同一合成群出现本机待发记录"],
                 checked="confirm-group-card")
            capture.wait_for(lambda: ui.contains_text("个人名片已加入发送队列。"),
                             "visible group card queued toast", 5)
            save("card-queued", ui.png(), ["新记录的发送人是本机", "群队列 isPending=true", "本机排队反馈"])

        def location():
            capture.seeded_route(ui, platform, fixture, [
                {"root": "settings"}, {"tap": "settings_mobile_general_section"},
                {"scroll": "settings_location_switch"}, {"tap": "settings_location_switch"},
            ])
            open_group(capture, ui, platform, fixture)
            known = {item["msgID"] for item in group_rows(ui, fixture)}
            if platform == "ios":
                ui.tap_at_key("message_attachment_options_button")
                ui.tap(text="位置")
            else:
                tap_group_toolbar(capture, ui, True)

            def queued():
                return next((item for item in group_rows(ui, fixture)
                             if item["msgID"] not in known and item["isSelf"] and item["isPending"]
                             and str(item.get("text", "")).startswith("__location__:")), None)

            message = capture.wait_for(queued, "new local group location queue row", 15)
            fix = json.loads(message["text"].split(":", 1)[1])
            if (fix["latitude"], fix["longitude"]) != (0, 0):
                raise RuntimeError("Queued location did not match the synthetic source")
            capture.assert_route(ui, [
                {"type": "LocationMessageBubble"}, {"key": "location_bubble_open_maps"},
            ], fixture)
            # Have a verified pending row; its progress spinner is expected to move.
            save("location-queued", ui.png(), ["位置卡坐标 0.00000, 0.00000", "同一群中新增本机 isPending 位置记录"])
            if "location-panel" in by_case:
                ui.tap_at_key("message_attachment_options_button")
                ui.require(text="位置")
                ui.require(key="location_bubble_open_maps", seconds=6)
                if ui.contains_text("个人名片"):
                    raise RuntimeError("The iOS group panel also shows a personal-card action")
                save("location-panel", ui.png(), ["位置操作", "本机待发位置卡", "面板未显示个人名片"])

        def toolbar():
            if platform == "ios":
                capture.seeded_route(ui, platform, fixture, [
                    {"root": "settings"}, {"tap": "settings_mobile_general_section"},
                    {"scroll": "settings_location_switch"}, {"tap": "settings_location_switch"},
                ])
                open_group(capture, ui, platform, fixture)
                ui.tap_at_key("message_attachment_options_button")
                ui.require(text="位置")
                if ui.visible(text="个人名片") or ui.visible(text="文件"):
                    raise RuntimeError("The mobile group panel exposed an unexpected private-chat action")
                state = ["群聊已打开", "位置是面板唯一附件操作"]
            else:
                open_group(capture, ui, platform, fixture)
                group_toolbar_points(ui, False)
                if ui.visible(key="message_attachment_file_button"):
                    raise RuntimeError("The desktop group toolbar exposes a direct-conversation file action")
                ui.hide_keyboard()
                state = ["群聊已打开", "贴纸按钮后仅一个群名片位置", "私聊文件操作未显示"]
            save("toolbar", ui.stable_png(), state)

        def quote_composer():
            open_group(capture, ui, platform, fixture)
            count = len(group_rows(ui, fixture))
            reply_action = "message_menu_item:reply"
            if platform == "ios":
                result = ui.skill("longPress", text=ORIGINAL, duration=800)
                if not result.get("success"):
                    raise RuntimeError("Could not long press the original group message")
            else:
                row = next(item for item in group_rows(ui, fixture) if item["text"] == ORIGINAL and not item["isSelf"])
                key = "message_list_item:" + row["msgID"]
                ui.require(key=key)
                item = ui.skill("getWidgetProperties", key=key)["properties"]
                x = item["position"]["x"] + min(120, item["size"]["width"] / 2)
                for ratio in (.67, .82, .52):
                    y = item["position"]["y"] + item["size"]["height"] * ratio
                    ui.l3("ui_secondary_tap", x=x, y=y)
                    if ui.visible(key=reply_action):
                        break
            ui.require(key=reply_action)
            ui.tap_at_key(reply_action)
            ui.hide_keyboard()
            capture.assert_route(ui, [
                {"key": "message_input_reply_container"}, {"text": ORIGINAL},
            ], fixture)
            if len(group_rows(ui, fixture)) != count:
                raise RuntimeError("Opening a reply unexpectedly changed the group history")
            save("quote-composer", ui.png(), ["正式引用控件", "合成原消息", "群历史条数没有变化"])
            if "quote-draft" in by_case:
                ui.l3("l3_composer_set_text", text=DRAFT)
                ui.hide_keyboard()
                capture.wait_for(lambda: ui.contains_text(DRAFT), "visible unsent group draft", 10)
                ui.require(key="message_input_reply_container")
                if len(group_rows(ui, fixture)) != count:
                    raise RuntimeError("An unsent draft altered local group history")
                save("quote-draft", ui.stable_png(), ["当前合成群", "可见引用和草稿", "群历史没有新增"])

        def irc():
            capture.seeded_route(ui, platform, fixture, [
                {"l3": "l3_irc_set_state", "args": {"installed": "false"}},
                {"root": "applications"},
            ])
            capture.assert_route(ui, [
                {"type": "ApplicationsPage"}, {"key": "applications_irc_install_button"},
            ], fixture)
            save("irc-not-installed", ui.stable_png(), ["应用页处于未安装 IRC 的状态", "安装按钮可见"])

        for wanted, action in (({"card-confirm", "card-queued"}, card),
                               ({"location-queued", "location-panel"}, location),
                               ({"toolbar"}, toolbar),
                               ({"quote-composer", "quote-draft"}, quote_composer),
                               ({"irc-not-installed"}, irc)):
            if not wanted.intersection(by_case):
                continue
            try:
                action()
            except (KeyError, OSError, RuntimeError, ValueError) as exc:
                error = re.sub(r"\b[a-fA-F0-9]{12,}\b", "[fixture]", str(exc))
                errors.append(f"{action.__name__}: {error}")

    if errors:
        raise RuntimeError(" · ".join(errors))


def run_groups(capture, request, rows):
    jobs = request["jobs"]
    ready_build = build_group(capture, request, jobs[0]["platform"])
    composer = [job for job in jobs if job["group_capture"] in COMPOSER_VIEWS]
    actions = [job for job in jobs if job["group_capture"] not in COMPOSER_VIEWS]
    failures = []
    with tempfile.TemporaryDirectory(prefix="ui-atlas-toxee-group-") as temporary:
        # Sending cards and location adds pending rows with active animations
        # and changes the Location toolbar preference. Composer views start
        # in a clean account, using the same compiled product build.
        for name, batch in (("composer", composer), ("attachments", actions)):
            if not batch:
                continue
            scratch = Path(temporary) / name
            scratch.mkdir()
            try:
                capture_group(capture, request, batch, rows, scratch, ready_build=ready_build)
            except (KeyError, OSError, RuntimeError, ValueError) as error:
                failures.append(f"{name}: {error}")
    if failures:
        raise RuntimeError(" · ".join(failures))
