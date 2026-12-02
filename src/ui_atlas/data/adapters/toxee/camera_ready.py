"""Verify the add-contact scanner through a controlled camera plugin."""
from pathlib import Path
from tempfile import TemporaryDirectory
import uuid


def capture_camera_ready(driver, request, context, build_id, facts, scratch, rows):
    job, = request["jobs"]
    output, source = Path(request["output"]), Path(request["source"])
    with context as (ui, target, runtime, _):
        fixture = driver.provision_seed(ui, source, "ios", scratch)
        driver.seeded_route(ui, "ios", fixture, [
            {"root": "contacts"}, {"tap": "new_entry_menu_button"},
            {"tap": "new_entry_add_contact_item"}, {"tap_at": "add_friend_scan_qr"},
        ])
        ui.require(key="qr_scanner_viewfinder")
        ui.require(text="粘贴或手动输入地址")
        status = ui.call("ext.ui_atlas.cameraReady", isolateId=ui.isolate)
        if status.get("running") is not True:
            raise RuntimeError("The real QR scanner did not start the controlled camera plugin")
        frame = ui.stable_png()
        address = fixture["peer_address"]
        ui.call("ext.ui_atlas.cameraReady", isolateId=ui.isolate, address=address)
        driver.wait_for(lambda: (ui.skill("getTextValue", key="add_friend_id_input").get("value") or "").upper() == address,
                        "valid synthetic QR payload returned to the add-contact field", 15)
        relative = Path("images/toxee/ios/toxee-contact-scan/camera-ready.png")
        target_file = output / relative
        target_file.parent.mkdir(parents=True, exist_ok=True)
        temp = target_file.with_suffix(".tmp")
        temp.write_bytes(frame)
        temp.replace(target_file)
        rows.append(dict(key=job["key"], image=relative.as_posix(), layer="flutter-content",
                         caption="取景框和粘贴或手输入口同屏。随后从测试插件投递合成二维码识别结果，完整地址回填到联系人表单。",
                         conditions=["iOS Simulator 上的正式扫码路由。使用受控相机插件提供许可、预览和合成识别事件。",
                                     "没有使用物理镜头，也没有提交好友请求。"],
                         observed=job["expected"], steps=job["entry"].split(" → "),
                         next_action_checked="return-detected-address", device=str(target), runtime=runtime,
                         logical_size=driver.size_of(frame), build=build_id, build_inputs=facts))
        driver.write_evidence(output, "ios", rows)


def run_camera_ready(driver, request, rows):
    source, output = Path(request["source"]), Path(request["output"])
    diagnostics = output / "diagnostics/toxee-ios/camera-ready"
    diagnostics.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="ui-atlas-toxee-camera-") as folder:
        scratch = Path(folder)
        with driver.test_overlay(source, {"camera_ready"}) as hashes:
            app, bundle, version, facts = driver.build(source, "ios", "com.toxee.app.uiatlas." + uuid.uuid4().hex,
                                                       diagnostics)
        facts["test_overlay_sha256"] = hashes
        version = f"Toxee {version} · {facts['commit'][:12]} · kernel {facts['ui_kernel_sha256'][:12]} · 相机测试夹具"
        capture_camera_ready(driver, request, driver.ios_app(request, app, bundle, scratch), version, facts, scratch, rows)
