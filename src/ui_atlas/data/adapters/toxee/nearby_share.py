"""Photograph the actual nearby confirmation dialog and controlled queue result."""
from pathlib import Path
from tempfile import TemporaryDirectory
import uuid

QUEUED_FEEDBACK = "招呼和你的 Tox 地址已排队发送"


def capture_nearby_share(driver, request, context, build_id, facts, scratch, rows):
    source, output = Path(request["source"]), Path(request["output"])
    platform = request["jobs"][0]["platform"]
    jobs = {job["frame"]: job for job in request["jobs"]}
    with context as (ui, target, runtime, _):
        fixture = driver.provision_seed(ui, source, platform, scratch)
        address = ui.state()["currentAccountToxId"]

        def witness():
            return ui.call("ext.ui_atlas.nearbyShare", isolateId=ui.isolate, expectAddress=address)

        def record(frame, pixels, observed, **extra):
            job = jobs.get(frame)
            if job is None:
                return
            path = Path("images/toxee") / platform / job["scene"] / f"{frame}.png"
            target_file = output / path
            target_file.parent.mkdir(parents=True, exist_ok=True)
            temporary = target_file.with_suffix(".tmp")
            temporary.write_bytes(pixels)
            temporary.replace(target_file)
            rows.append(dict(key=job["key"], image=path.as_posix(), layer="flutter-content",
                             caption=job["caption"], observed=observed, steps=job["entry"].split(" → "),
                             conditions=["附近位置和陈亮为合成；内存传输发出生产格式的签名在线广播。",
                                         "此招呼的加密意图仅由受控内存传输接收。"],
                             logical_size=driver.size_of(pixels), runtime=runtime, build=build_id, build_inputs=facts,
                             device=str(target) if platform == "ios" else "macOS 原生窗口", **extra))
            driver.write_evidence(output, platform, rows)

        driver.seeded_route(ui, platform, fixture, [
            {"root": "settings"}, {"tap": "settings_mobile_general_section"},
            {"scroll": "settings_location_switch"}, {"tap_at": "settings_location_switch"},
            {"scroll": "settings_nearby_visible_switch"}, {"tap_at": "settings_nearby_visible_switch"},
        ])
        ui.require(text="开启")
        ui.tap(text="开启")
        driver.seeded_route(ui, platform, fixture, [
            {"root": "contacts"}, {"tap": "new_entry_menu_button"},
            {"tap": "new_entry_add_contact_item"}, {"tap": "add_friend_nearby_button"},
        ])
        ui.require(text="陈亮", seconds=25)
        ui.tap(text="打招呼")
        ui.tap(text="继续")
        ui.require(text="分享你的 Tox ID？")
        ui.require(text="分享地址并打招呼")
        state = witness()
        if state["verifiedIntents"] != 0 or state["privateAttempts"] != 0:
            raise RuntimeError("A nearby private send was attempted before explicit confirmation")
        before = ui.stable_png()
        ui.tap(text="分享地址并打招呼")
        driver.wait_for(lambda: ui.contains_text(QUEUED_FEEDBACK), "visible queued feedback", 14)
        after = ui.png()
        result = driver.wait_for(lambda: (w if (w := witness())["verifiedIntents"] and w["addressMatched"] else None),
                                 "real intent decrypts on the controlled recipient with the synthetic self address", 12)
        if result["privateAttempts"] != 1 or result["verifiedIntents"] != 1:
            raise RuntimeError("Confirmation emitted duplicate nearby intents")
        record("main", before,
               ["nearby-peer-visible", "address-disclosure-confirmation", "no-send-before-consent"],
               next_action_checked="queue-nearby-greeting")
        record("greeting-queued", after,
               ["one-encrypted-intent", "synthetic-account-address-matched", "queue-feedback-visible"])

        if "pending-row" in jobs:
            driver.wait_for(lambda: not ui.contains_text(QUEUED_FEEDBACK), "queue feedback dismissed", 16)
            ui.require(text="等待回复")
            pending = driver.wait_for(lambda: (state if (state := witness())["pendingControlVisible"] else None),
                                      "visible disabled FilledButton for pending greeting", 12)
            if pending["privateAttempts"] != 1 or pending["verifiedIntents"] != 1:
                raise RuntimeError("The queued greeting generated another verified intent")
            record("pending-row", ui.stable_png(),
                   ["queue-feedback-dismissed", "greeting-pending-visible-and-disabled", "no-duplicate-intent"])


def run_nearby_share(driver, request, rows):
    source, output = Path(request["source"]), Path(request["output"])
    platform = request["jobs"][0]["platform"]
    diagnostics = output / "diagnostics" / f"toxee-{platform}" / "nearby-share"
    diagnostics.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="ui-atlas-toxee-nearby-") as folder:
        scratch = Path(folder)
        bundle_id = "com.toxee.app.uiatlas." + uuid.uuid4().hex
        with driver.test_overlay(source, {"nearby_share"}) as hashes:
            app, bundle, version, facts = driver.build(source, platform, bundle_id, diagnostics)
        facts["test_overlay_sha256"] = hashes
        build_id = f"Toxee {version} · {facts['commit'][:12]} · kernel {facts['ui_kernel_sha256'][:12]} · 附近测试夹具"
        context = (driver.ios_app(request, app, bundle, scratch) if platform == "ios" else
                   driver.macos_app(app, bundle, scratch))
        capture_nearby_share(driver, request, context, build_id, facts, scratch, rows)
