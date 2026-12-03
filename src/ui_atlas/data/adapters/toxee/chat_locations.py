"""Capture production chat location widgets with private synthetic records."""

from contextlib import contextmanager, nullcontext
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import uuid

from group import FRIEND, GROUP as FIXTURE_GROUP, provision_group


DIRECT = "toxee-chat-location-message"
GROUP = "toxee-group-member-map"
MAP_TOOLTIP = "群成员地图"
DIRECT_LABEL = "海边集合点"
GROUP_LOCATIONS = (
    (FRIEND, "陈亮", 35.68, 139.69),
    ("B" * 64, "周岚", 22.31, 114.17),
)


@contextmanager
def group_roster_overlay(source):
    """Use the existing member-loader seam and keep the route and history real."""
    entry = source / "lib/ui/home_page.dart"
    original = entry.read_bytes()
    hook = b"isCurrentRoom: () => _isCurrentLocationRoom(room),"
    if original.count(hook) != 1:
        raise RuntimeError("Toxee does not expose the expected group location route fixture seam")
    overlay = b"import 'package:toxee/atlas_chat_locations_fixture.dart';\n" + original.replace(
        hook, hook + b"\n        fetchGroupMembers: atlasChatLocationMembers,"
    )
    try:
        entry.write_bytes(overlay)
        yield hashlib.sha256(overlay).hexdigest()
    finally:
        entry.write_bytes(original)


def text_location(latitude, longitude, label):
    return "__location__:" + json.dumps(
        {"latitude": latitude, "longitude": longitude, "desc": label},
        ensure_ascii=False,
        separators=(",", ":"),
    )


def assert_ingested(result):
    if result.get("ingested") is not True:
        raise RuntimeError("The production history ingestion rejected a synthetic location")


def capture_chat_locations(driver, request, context, build_id, facts, rows):
    output = Path(request["output"])
    platform = request["jobs"][0]["platform"]
    jobs = {(job["scene"], job["frame"]): job for job in request["jobs"]}
    receipts = {}

    with context as (ui, target, runtime, _):
        fixture = provision_group(driver, ui, platform)

        def probe(**args):
            return ui.call("ext.ui_atlas.chatLocations", isolateId=ui.isolate, **args)

        def record(scene, frame, observed, checks):
            job = jobs.get((scene, frame))
            if job is None:
                return
            image = ui.stable_png()
            path = Path("images/toxee") / platform / scene / f"{frame}.png"
            dest = output / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            temporary = dest.with_suffix(".tmp")
            temporary.write_bytes(image)
            temporary.replace(dest)
            row = {
                "key": job["key"],
                "image": path.as_posix(),
                "layer": "flutter-content",
                "caption": job["caption"],
                "observed": observed,
                "route_checks": checks,
                "conditions": (
                    ["使用专用测试账号和本地注入的合成位置消息。", "流程只打开应用内的告知和取消，未启动外部地图。"]
                    if scene == DIRECT else
                    ["使用邀请制测试群。群成员通过测试接口提供，合成位置走正式历史记录读取路径。",
                     "流程使用应用随附的离线底图，未启动外部地图或测试系统定位和实时分享。"]
                ),
                "steps": job["entry"].split(" → "),
                "device": str(target) if platform == "ios" else "macOS 原生窗口",
                "runtime": runtime,
                "logical_size": driver.size_of(image),
                "build": build_id,
                "build_inputs": facts,
            }
            rows.append(row)
            receipts[scene, frame] = row
            driver.write_evidence(output, platform, rows)

        def claim(scene, before, after, action):
            row = receipts.get((scene, before))
            if row is not None and (scene, after) in receipts:
                job = jobs[scene, before]
                if job.get("next_action_evidence") != after or job.get("next_action") != action:
                    raise RuntimeError(f"Unexpected action declaration for {scene}/{before}")
                row["next_action_checked"] = action
                driver.write_evidence(output, platform, rows)

        def tap_tooltip(label):
            def position():
                points = probe(tooltip=label)["positions"]
                return points[0] if len(points) == 1 else None

            point = driver.wait_for(position, f"unique onstage map action {label}", 12)
            if ui.skill("tapAt", **point).get("success") is not True:
                raise RuntimeError(f"Could not tap the production map action {label}")

        def require_text(*labels, prefix=False, scroll=False, member_card=False):
            for label in labels:
                args = {"text": label, "prefix": str(prefix).lower(),
                        "memberCard": str(member_card).lower()}
                if scroll and not probe(**args)["onstageText"]:
                    probe(**args, scroll="true")
                driver.wait_for(lambda: probe(**args)["onstageText"], f"onstage text {label}", 12)

        if any(scene == DIRECT for scene, _ in jobs):
            peer = {"peer": FRIEND}
            assert_ingested(ui.l3("l3_inject_c2c_text", userId=FRIEND,
                                  text=text_location(35.5, 118.25, DIRECT_LABEL)))
            driver.seeded_route(ui, platform, peer, [{"root": "chats"}, {"open": "peer"}])
            driver.assert_route(ui, [
                {"type": "LocationMessageBubble"}, {"text": DIRECT_LABEL},
                {"key": "location_bubble_open_maps"}, {"text": "复制坐标"},
            ], peer)
            require_text(DIRECT_LABEL, "35.50000, 118.25000", "复制坐标")
            record(DIRECT, "main",
                   ["inbound-synthetic-location-card", "synthetic-coordinates-visible", "secondary-copy-visible"],
                   ["合成单聊中显示正式位置卡、坐标和复制操作。"])

            ui.tap(text=DIRECT_LABEL)
            driver.assert_route(ui, [{"type": "AlertDialog"}], peer)
            require_text("打开此位置可能会将坐标发送给Apple 地图。", "取消")
            record(DIRECT, "provider-disclosure",
                   ["primary-card-opens-provider-disclosure", "apple-maps-provider-disclosed", "cancel-visible"],
                   ["点击位置卡正文后出现确认弹窗，弹窗说明坐标的接收方。"])
            claim(DIRECT, "main", "provider-disclosure", "open-default-map-disclosure")

            ui.tap(text="取消")
            driver.wait_for(lambda: not ui.skill("findByType", type="AlertDialog").get("elements"),
                            "dismissed map disclosure", 12)
            ui.require(key="location_bubble_open_maps")
            require_text(DIRECT_LABEL, "35.50000, 118.25000")
            record(DIRECT, "cancelled", ["disclosure-dismissed", "same-location-card-still-visible"],
                   ["取消后弹窗消失，同一位置卡仍在单聊。"])
            claim(DIRECT, "provider-disclosure", "cancelled", "cancel-external-map-disclosure")

        if any(scene == GROUP for scene, _ in jobs):
            group_id = fixture["group"]
            probe(group=group_id, members=json.dumps({key: label for key, label, _, _ in GROUP_LOCATIONS}))
            now = int(time.time() * 1000)
            for index, (key, label, lat, lon) in enumerate(GROUP_LOCATIONS):
                assert_ingested(ui.l3("l3_inject_group_text", groupId=group_id, fromUserId=key,
                                      text=text_location(lat, lon, label), epochMs=now - (2 - index) * 22000))
            driver.seeded_route(ui, platform, fixture, [{"root": "chats"}, {"open": "group"}])
            require_text(FIXTURE_GROUP, prefix=True)
            tap_tooltip(MAP_TOOLTIP)
            require_text("群成员位置")
            expected = [
                {"label": label, "latitude": lat, "longitude": lon, "live": False}
                for _, label, lat, lon in GROUP_LOCATIONS
            ]
            names = {label for _, label, _, _ in GROUP_LOCATIONS}

            def map_ready():
                state = probe()
                return (state["mapPoints"] == expected and state["basemapReady"]
                        and set(state["renderedMarkers"]) == names
                        and set(state["visibleMarkerLabels"]) == names)

            driver.wait_for(map_ready, "offline basemap and both named synthetic history pins", 18)
            require_text("列表")
            record(GROUP, "main",
                   ["group-map-default", "two-historical-members-plotted", "member-list-control-visible",
                    "offline-basemap-loaded", "marker-names-visible-without-hover"],
                   ["从群聊标题栏进入后直接显示地图。离线底图已加载，两处可点选的历史位置标记均有常显姓名。"])

            name = GROUP_LOCATIONS[0][1]
            tap_tooltip(name)
            driver.wait_for(lambda: probe()["selected"] == name, "selected production map pin", 12)
            driver.assert_route(ui, [{"type": "MemberLocationCard"}], fixture)
            require_text(name, "在地图中打开", member_card=True)
            require_text("历史位置 · ", prefix=True, member_card=True)
            record(GROUP, "selected-history", ["selected-member-verified", "historical-position-attribution-visible",
                                                "open-map-action-visible-without-scroll"],
                   ["点选陈亮后首屏同时显示地图、详情和外部地图操作。"])
            claim(GROUP, "main", "selected-history", "select-member-history-pin")

            require_text("列表", scroll=True)
            ui.tap(text="列表")
            driver.wait_for(lambda: not probe()["mapPoints"], "group map replaced by list", 12)
            for _, label, lat, lon in GROUP_LOCATIONS:
                require_text(label, f"{lat:.5f}, {lon:.5f}")
            require_text("历史位置 · ", prefix=True)
            record(GROUP, "list",
                   ["map-replaced-by-list", "same-two-members-visible", "historical-positions-labeled"],
                   ["切换列表后呈现相同两位成员的历史位置。"])
            claim(GROUP, "selected-history", "list", "switch-member-map-to-list")


def run_chat_locations(driver, request, rows):
    source, output = Path(request["source"]), Path(request["output"])
    platform = request["jobs"][0]["platform"]
    diagnostics = output / "diagnostics" / f"toxee-{platform}" / "chat-locations"
    diagnostics.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="ui-atlas-toxee-chat-locations-") as folder:
        scratch = Path(folder)
        bundle_id = "com.toxee.app.uiatlas." + uuid.uuid4().hex
        with driver.test_overlay(source, {"chat_locations"}) as hashes, group_roster_overlay(source) as digest:
            app, bundle, version, facts = driver.build(source, platform, bundle_id, diagnostics)
        facts["test_overlay_sha256"] = hashes | {"group_roster_injection": digest}
        build_id = (f"Toxee {version} · {facts['commit'][:12]} · "
                    f"kernel {facts['ui_kernel_sha256'][:12]} · 聊天位置夹具")
        context = (driver.ios_app(request, app, bundle, scratch) if platform == "ios" else
                   driver.macos_app(app, bundle, scratch))
        focus = driver.native_focus(request) if platform == "macos" else nullcontext()
        with focus:
            capture_chat_locations(driver, request, context, build_id, facts, rows)
