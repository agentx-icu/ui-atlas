"""Capture real product startup guards with narrowly scoped cold-start fixtures."""

from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import uuid

HERE = Path(__file__).resolve().parent
STARTUP_HOOK = (
    "Future<void> _startOwnedApp() async {\n"
    "  final result = await AppBootstrap.initialize();"
)
STARTUP_FIXTURE_HOOK = (
    "Future<void> _startOwnedApp() async {\n"
    "  if (kDebugMode) await prepareAtlasStartup();\n"
    "  final result = await AppBootstrap.initialize();"
)


@contextmanager
def startup_overlay(source):
    entry = source / "lib/main.dart"
    target = entry.with_name("atlas_startup_fixture.dart")
    original = entry.read_bytes()
    hook = STARTUP_HOOK.encode()
    if original.count(hook) != 1:
        raise RuntimeError("Toxee bootstrap location changed")
    overlay = (HERE / "startup_fixture.dart").read_bytes()
    with target.open("xb") as file:
        file.write(overlay)
    try:
        entry.write_bytes(b"import 'atlas_startup_fixture.dart';\n" + original.replace(
            hook, STARTUP_FIXTURE_HOOK.encode()))
        yield hashlib.sha256(overlay).hexdigest()
    finally:
        entry.write_bytes(original)
        target.unlink(missing_ok=True)


@contextmanager
def owned_startup_env(mode, token):
    variables = {"UI_ATLAS_STARTUP_MODE": mode, "UI_ATLAS_STARTUP_TOKEN": token}
    original = {name: os.environ.get(name) for name in variables}
    os.environ.update(variables)
    try:
        yield
    finally:
        for name, value in original.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def write_ios_startup_marker(container, mode, token, device):
    support = container / "Library/Application Support"
    support.mkdir(parents=True, exist_ok=True)
    with (support / "ui-atlas-startup-request.json").open("x", encoding="utf-8") as marker:
        json.dump({"mode": mode, "token": token, "simulator": device}, marker)


def read_state(ui):
    return ui.call("ext.ui_atlas.startupState", isolateId=ui.isolate)


def guard_visible(driver, ui, page, title, marker):
    driver.wait_for(lambda: ui.skill("findByType", type=page).get("elements"), page, 40)
    ui.require(text=title)
    driver.wait_for(lambda: ui.contains_text(marker), "startup screen guidance", 8)
    for exposed in ("EchoUIKitApp", "LoginPage", "HomePage"):
        if ui.skill("findByType", type=exposed).get("elements"):
            raise RuntimeError("Startup guard exposed normal account UI")


def capture_startup_rows(driver, request, app, bundle, platform, build_id, facts, rows):
    output = Path(request["output"])
    mapped = {(job["scene"], job["frame"]): job for job in request["jobs"]}
    cases = {
        "recovery": ("toxee-recovery-blocked", "RecoveryBlockedApp", "账号恢复未完成", "保留"),
        "upgrade": ("toxee-update-required", "UpgradeRequiredScreen", "请升级应用", "打开 Toxee 版本下载页"),
    }
    browser_frame = "browser-unavailable"
    with tempfile.TemporaryDirectory(prefix="ui-atlas-toxee-startup-") as name:
        scratch = Path(name)
        for mode, (scene, page, title, marker) in cases.items():
            if not any(candidate == scene for candidate, _ in mapped):
                continue
            work = scratch / mode
            work.mkdir()
            token = uuid.uuid4().hex
            if platform == "ios":
                def before_launch(container):
                    write_ios_startup_marker(container, mode, token, request["device"])

                launch = driver.ios_app(request, app, bundle, work, before_launch=before_launch)
                environment = nullcontext()
            else:
                launch = driver.macos_app(app, bundle, work)
                environment = owned_startup_env(mode, token)
            with environment, launch as (ui, target, runtime, _):
                def frame(role, caption, observed, conditions, steps, state):
                    job = mapped.get((scene, role))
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
                        "caption": caption, "observed": observed, "conditions": conditions, "steps": steps,
                        "device": str(target) if platform == "ios" else "macOS 原生窗口",
                        "logical_size": driver.size_of(png), "runtime": runtime, "build": build_id,
                        "build_inputs": facts, "startup_state": state,
                    })
                    driver.write_evidence(output, platform, rows)

                ui.wait_skill()
                guard_visible(driver, ui, page, title, marker)
                state = read_state(ui)
                if state.get("mode") != mode or state.get("supportWitnessPreserved") is not True:
                    raise RuntimeError("Startup condition or independent witness did not survive")
                if mode == "recovery":
                    if state.get("malformedInputPreserved") is not True or state.get("malformedInputRenamed") is not True:
                        raise RuntimeError("Product recovery did not quarantine the exact malformed bytes")
                    if state.get("diagnosticVisible") is not True:
                        raise RuntimeError("Recovery screen did not expose the sanitized reason")
                    frame("main", "冷启动时无法把损坏的删除记录对应到账号。应用暂缓开放账号，原记录按原内容隔离，无关文件保留。",
                          ["startup-recovery-blocked", "no-account-ui", "malformed-record-preserved"],
                          ["专用应用支持目录内放入不含真实账号的无效删除记录；从正常 main 冷启动。未打开外部支持。"],
                          ["准备独立损坏记录和无关样本", "启动正常应用入口", "核对恢复保护界面和脱敏原因",
                           "比较隔离前后的字节并校验无关样本"], state)
                    continue

                stored = state.get("storedSchema")
                supported = state.get("supportedSchema")
                if not isinstance(stored, int) or not isinstance(supported, int) or (
                    stored <= supported or stored != state.get("expectedFutureSchema") or
                    state.get("prefsWitnessPreserved") is not True
                ):
                    raise RuntimeError("Product startup changed unsupported preferences or companion value")
                if not ui.contains_text(str(stored)) or not ui.contains_text(str(supported)):
                    raise RuntimeError("Upgrade screen omitted the schema numbers")
                base_conditions = ["独立应用的首选项写入更高的架构版本和独立样本。正常启动检查首选项。"]
                frame("main", f"本机测试数据版本为 {stored}，此版本应用支持 {supported}。门禁提供下载入口，测试首选项保持原值。",
                      ["startup-upgrade-required", "no-account-ui", "future-prefs-preserved"],
                      base_conditions, ["准备更高版本的首选项", "冷启动应用", "核对界面显示的两个数字",
                                        "重新读取实际首选项和值"], state)
                if (scene, browser_frame) not in mapped:
                    continue
                ui.tap(text="打开 Toxee 版本下载页")
                driver.wait_for(lambda: read_state(ui).get("controlledReleaseAttempts") == 1,
                                "one controlled canonical release launch", 12)
                driver.wait_for(lambda: ui.contains_text("未能打开下载页") and read_state(ui).get("fallbackAddressVisible"),
                                "product download fallback", 10)
                state = read_state(ui)
                if state.get("storedSchema") != stored or state.get("prefsWitnessPreserved") is not True:
                    raise RuntimeError("The fallback changed the protected preferences")
                guard_visible(driver, ui, page, title, marker)
                frame(browser_frame, "点版本下载后，应用接到受控打开失败反馈，保留门禁并显示可复制的备用地址。",
                      ["release-launch-failure-shown", "future-prefs-preserved", "no-account-ui"],
                      [*base_conditions, "调试平台实现只对正式下载地址计数并返回失败。没有打开浏览器或发送外部请求。"],
                      ["点真实版本下载按钮", "验证正式地址的一次受控启动", "核对备用地址和保留的首选项"],
                      state)


def build_startup(driver, request, rows):
    """Build the isolated fixture and capture only startup jobs in this request."""
    source = Path(request["source"])
    output = Path(request["output"])
    platform = request["platform"]
    diagnostics = output / "diagnostics" / f"toxee-{platform}" / "startup"
    diagnostics.mkdir(parents=True, exist_ok=True)
    bundle_id = "com.toxee.app.uiatlas." + uuid.uuid4().hex
    with startup_overlay(source) as fixture_sha:
        app, bundle, version, facts = driver.build(source, platform, bundle_id, diagnostics)
    facts["test_overlay_sha256"] = {"startup": fixture_sha}
    build_id = (f"Toxee {version} · {facts['commit'][:12]} · "
                f"kernel {facts['ui_kernel_sha256'][:12]} · 冷启动夹具")
    capture_startup_rows(driver, request, app, bundle, platform, build_id, facts, rows)


if __name__ == "__main__":
    import capture
    build_startup(capture, json.loads(Path(sys.argv[1]).read_text()), [])
