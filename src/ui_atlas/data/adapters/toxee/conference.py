"""Exercise Toxee's real conference route with a scoped debug bridge."""
from contextlib import contextmanager, nullcontext
import hashlib
import json
from pathlib import Path
import tempfile
import uuid


@contextmanager
def conference_overlay(source):
    fixture = Path(__file__).with_name("conference_fixture.dart")
    target = source / "lib/atlas_conference_fixture.dart"
    main = source / "lib/main.dart"
    header = source / "lib/ui/home/message_header_actions.dart"
    entry_point = "Future<void> main() async {"
    original_bridge = "bridge: manager.conferenceBridge,"
    originals = {main: main.read_text(), header: header.read_text()}
    if (originals[main].count(entry_point) != 1 or originals[header].count(original_bridge) != 1
            or target.exists()):
        raise RuntimeError("Pinned Toxee conference registration entry changed")
    flutter_debug = "import 'package:flutter/foundation.dart' show kDebugMode;\n"
    fixture_import = "import 'package:toxee/atlas_conference_fixture.dart';\n"
    overlays = {
        main: fixture_import + originals[main].replace(
            entry_point, entry_point + "\n  if (kDebugMode) registerAtlasConferenceFixture();"),
        header: flutter_debug + fixture_import + originals[header].replace(
            original_bridge,
            "bridge: kDebugMode ? atlasConferenceBridge(manager.conferenceBridge) : manager.conferenceBridge,"),
    }
    try:
        with target.open("xb") as file:
            file.write(fixture.read_bytes())
        for file, content in overlays.items():
            file.write_text(content)
        hashes = {str(file.relative_to(source)): hashlib.sha256(content.encode()).hexdigest()
                  for file, content in overlays.items()}
        hashes["conference"] = hashlib.sha256(target.read_bytes()).hexdigest()
        yield hashes
    finally:
        for file, content in originals.items():
            file.write_text(content)
        target.unlink(missing_ok=True)


def build_conference(core, source, platform, output):
    diagnostics = output / "diagnostics" / f"toxee-{platform}" / "conference"
    diagnostics.mkdir(parents=True, exist_ok=True)
    bundle_id = "com.toxee.app.uiatlas." + uuid.uuid4().hex
    with conference_overlay(source) as hashes:
        app, bundle, version, facts = core.build(source, platform, bundle_id, diagnostics)
    facts["test_overlay_sha256"] = hashes
    return app, bundle, version, facts


TITLE = "周末徒步队"
ENABLED = "已启用会议语音"
NO_REMOTE = "暂未收到远端音频"
FAILED = "未能加入语音会议。你仍在群聊中，可以重试。"
RECEIVE_ONLY = "仅收听 — 麦克风不可用。"
DIAGNOSTICS = "音频诊断"
ZERO_FRAMES = "已接收 0 帧"
JOIN = "av_conference_join_button"
AUDIO = "av_conference_enable_button"
LEAVE = "av_conference_leave_button"


def fixture_mode(ui, mode):
    result = ui.call("ext.ui_atlas.conferenceFixture", isolateId=ui.isolate, mode=mode)
    if not result.get("ok") or result.get("mode") != mode:
        raise RuntimeError(f"Toxee conference fixture rejected mode {mode}")


def tap_key(ui, key):
    ui.require(key=key)
    ui.tap_at_key(key, onstage=True)


def conference_route(core, ui, platform):
    ui.wait_skill()
    ui.require(text="注册新账号", seconds=45)
    ui.l3("l3_register_account", nickname="林小雨", statusMessage="图册演示")
    core.wait_for(lambda: ui.state().get("homeShellTab"), "conference account home", 45)
    if platform == "macos":
        ui.l3("l3_window_state", state="bounds", width=1280, height=800)
    ui.setting("languageCode", "zh-Hans")
    ui.setting("themeMode", "light")
    ui.l3("l3_set_connection", connected="true")
    create = ui.call("ext.ui_atlas.conferenceFixture", isolateId=ui.isolate, mode="create")
    if not create.get("ok") or create.get("kind") != "av_conference":
        raise RuntimeError(f"Native A/V seed creation did not return av_conference (kind={create.get('kind')})")
    group = create["group"]
    open_conference_chat(core, ui, platform, group)
    return group


def open_conference_chat(core, ui, platform, group):
    core.seeded_route(ui, platform, {}, [{"root": "chats"}])
    tap_key(ui, f"conversation_list_item:group_{group}")
    if platform == "ios" and not ui.visible(key=JOIN):
        if not ui.skill("findByType", type="TencentCloudChatMessage").get("elements"):
            ui.l3("l3_open_chat", groupId=group)
    ui.require(key=JOIN, seconds=14)


def join_conference(core, ui):
    def center():
        item = ui.l3("ui_key_center", key=JOIN)
        if item.get("onstage") and 0 <= item["x"] < item["viewWidth"] and 0 <= item["y"] < item["viewHeight"]:
            return item["x"], item["y"]
        return None

    x, y = core.wait_for(center, "visible conference button center", 8)
    response = ui.skill("tapAt", x=x, y=y)
    if not response.get("success"):
        raise RuntimeError("Could not tap the real conference button")
    core.wait_for(lambda: ui.skill("findByType", type="AvConferenceSessionPage").get("elements"),
                  "real conference page", 10)


def leave_conference(core, ui):
    controls = ui.skill("inspectInteractive").get("data", {}).get("elements", [])
    close = next((item["bounds"] for item in controls
                  if item.get("type") == "IconButton" and item.get("text") == "挂断"
                  and item.get("visible") and 0 < item["bounds"]["y"] < 120), None)
    if close:
        ui.skill("tapAt", x=close["x"] + close["w"] / 2, y=close["y"] + close["h"] / 2)
    else:
        tap_key(ui, LEAVE)
    core.wait_for(lambda: not ui.skill("findByType", type="AvConferenceSessionPage").get("elements"),
                  "conference session page closes", 10)


def expand_diagnostics(core, ui, platform):
    def tile():
        widgets = ui.skill("findByType", type="ExpansionTile").get("elements", [])
        matches = [widget for widget in widgets if widget.get("type") == "ExpansionTile"
                   and widget.get("coordinatesReliable")]
        return matches[0] if len(matches) == 1 else None

    bounds = core.wait_for(tile, "real collapsed audio diagnostics tile", 8)
    pos, size = bounds["position"], bounds["size"]
    response = ui.skill("tapAt", x=pos["x"] + size["width"] / 2,
                        y=pos["y"] + size["height"] / 2)
    if not response.get("success"):
        raise RuntimeError("Could not expand the conference audio diagnostics")
    core.wait_for(lambda: ui.contains_text(ZERO_FRAMES), "zero received audio frames", 8)
    if platform == "ios":
        ui.l3("ui_scroll_at", x=280, y=620, dy=150)


def capture_conference(core, request, rows, scratch, *, ready=None):
    jobs = request["jobs"]
    output, source = Path(request["output"]), Path(request["source"])
    platform = jobs[0]["platform"]
    if ready is None:
        app, bundle, version, facts = build_conference(core, source, platform, output)
    else:
        app, bundle, version, facts = (ready[name] for name in ("app", "bundle", "version", "facts"))
    modes = {job["frame"]: job for job in jobs}
    lock = core.native_focus(request) if platform == "macos" else nullcontext()

    def launch(name):
        directory = scratch / name
        directory.mkdir()
        if platform == "ios":
            return core.ios_app(request, Path(app), bundle, directory)
        return core.macos_app(Path(app), bundle, directory)

    with lock, launch("native-probe") as (ui, _, _, _):
        group = conference_route(core, ui, platform)
        ui.l3("l3_set_call_permission", granted="false", requiresSettings="false")
        fixture_mode(ui, "native")
        join_conference(core, ui)
        try:
            native_status = core.wait_for(
                lambda: "native-listen-only" if ui.contains_text(ENABLED) and ui.contains_text(RECEIVE_ONLY)
                else "native-join-rejected" if ui.contains_text(FAILED) else None,
                "native ToxAV conference outcome with microphone permission forced off", 18)
        except RuntimeError:
            native_status = "native-probe-timed-out"
        native = ui.call("ext.ui_atlas.conferenceFixture", isolateId=ui.isolate, mode="native-state", group=group)
        if native_status == "native-listen-only" and (not native.get("ownsGroup") or native.get("sentFrames") != 0):
            raise RuntimeError("Native receive-only screen does not match the native bridge state")
        probe_path = output / "diagnostics" / f"toxee-{platform}" / "conference-native-probe.json"
        probe_path.parent.mkdir(parents=True, exist_ok=True)
        probe = {
            "result": native_status, "native_bridge_owned_group": native.get("ownsGroup"),
            "native_sent_frames": native.get("sentFrames"),
            "test_microphone_permission": "denied", "remote_peer_seeded": False,
        }
        probe_path.write_text(json.dumps(probe, indent=2) + "\n")
        native_probe = {
            "native-listen-only": "另行复验了生产 ToxAV 仅收听路径，应用测试权限结果拒绝麦克风。",
            "native-join-rejected": "另行试跑生产 ToxAV，原生后端在本地受控条件下没有加入。",
            "native-probe-timed-out": "另行试跑生产 ToxAV，在 18 秒内未见已入会或明确失败结果。",
        }[native_status]

    lock = core.native_focus(request) if platform == "macos" else nullcontext()
    build = f"Toxee {version} · {facts['commit'][:12]} · kernel {facts['ui_kernel_sha256'][:12]} · 会议夹具"
    with lock, launch("controlled-states") as (ui, device, runtime, _):
        group = conference_route(core, ui, platform)

        def save(frame, png, observed, *, next_action=None):
            job = modes.get(frame)
            if job is None:
                return
            name = Path("images/toxee") / platform / "toxee-conference" / f"{frame}.png"
            path = output / name
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_bytes(png)
            temporary.replace(path)
            row = {
                "key": job["key"], "image": name.as_posix(), "layer": "flutter-content",
                "caption": job["caption"], "observed": job["expected"], "route_checks": observed,
                "conditions": [
                    "原生 FFI 创建隔离 A/V 会议群，只有本机测试账号参加。标准新建表单创建的是传统文字会议。",
                    "正式聊天标题按钮和产品控制器运行。受控桥为失败或可用返回值，未启用真实麦克风、扬声器或远端音频。",
                    native_probe,
                ],
                "steps": job["entry"].split(" → "),
                "device": str(device) if platform == "ios" else "macOS 原生窗口",
                "runtime": runtime, "logical_size": core.size_of(png), "build": build,
                "build_inputs": facts, "native_conference_probe": native_status,
                "conference_native_probe": probe,
            }
            if next_action is not None:
                row["next_action_checked"] = next_action
            rows.append(row)
            core.write_evidence(output, platform, rows)

        fixture_mode(ui, "fail")
        join_conference(core, ui)
        core.wait_for(lambda: ui.contains_text(FAILED) and ui.visible(key=AUDIO), "join failure and retry", 10)
        failed = ui.stable_png()
        fixture_mode(ui, "active")
        tap_key(ui, AUDIO)
        core.wait_for(lambda: ui.contains_text(ENABLED) and ui.contains_text(NO_REMOTE) and ui.visible(key=LEAVE),
                      "conference retry enables without remote audio", 10)
        save("join-failed", failed, ["真实控制器显示入会失败", "重试后在同一会议页进入启用状态"],
             next_action="retry-conference-join")
        save("main", ui.stable_png(), ["产品会议控制器已启用", NO_REMOTE, "音频诊断折叠"])
        expand_diagnostics(core, ui, platform)
        save("diagnostics", ui.stable_png(), [DIAGNOSTICS, ZERO_FRAMES, "远端未参与"])
        leave_conference(core, ui)
        state = ui.state()
        if not any(item.get("conversationID") == f"group_{group}" for item in state.get("conversations", [])):
            raise RuntimeError("Leaving conference audio changed the group membership")


def run_conference(core, request, rows):
    with tempfile.TemporaryDirectory(prefix="ui-atlas-toxee-conference-") as temporary:
        capture_conference(core, request, rows, Path(temporary))
