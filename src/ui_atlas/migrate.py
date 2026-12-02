"""Reconcile the archived inventory against explicitly ported current routes."""
import argparse
import re
from collections import Counter
from pathlib import Path

from .catalog import HISTORICAL, archive, archive_counts
from .model import APPS, DATA, normalized_jobs, read_json, write_json


def archive_index(row):
    return row["scene"], row["platform"], row["frame"]


def old_label(row):
    return row.get("label") or row.get("caption") or row["scene"]


def applicability(row):
    if row["platform"] == "android":
        return dict(reason="MorseCQ 当前 PrivacyConsentGate 只在 Android release 启用。"
                           "本轮 iOS 和 macOS 的相关入口是我 → 隐私与条款。",
                    basis="apps/morsecq/lib/ui/legal/privacy_consent_gate.dart:16",
                    verified_commit="9aacece85625ecd98e2f9469900a4e71d6937b6d")
    if row["app"] == "toxee" and row["scene"].startswith("toxee-pair-"):
        return dict(reason="历史场景启用了 QR 局域网配对。本轮默认构建关闭该选项；"
                           "登录页与账号管理入口均受同一发布开关控制。",
                    basis="lib/util/feature_flags.dart:30–38",
                    verified_commit="97c2c5b36f57355a83a262b231008888901b152c")
    if row["scene"] == "dit-notifications" and row["platform"] == "ios" and row["frame"] == "main":
        return dict(reason="旧 iPhone 画面强制渲染 Android 的消息渠道关闭分支。"
                           "iOS 正式通知入口使用 Darwin 通知授权。",
                    basis="历史帧来源与 apps/ditmesh/lib/notifications/flutter_local_notifications_api.dart 的 iOS 授权分支",
                    verified_commit="3cea75aa25789a23a83670de805b2d9be038133f")
    return None


def gap_reason(row):
    scene = row["scene"]
    frame = row["frame"]
    if any(part in scene for part in ("import", "recovery", "restore", "update-required")):
        return "缺少使用隔离身份、真实文件或升级状态，从正式恢复入口重走该分支的证据"
    if any(part in scene for part in ("call", "conference")):
        return "缺少受控通话会话、对应媒体状态与当前平台原生界面的联合取证"
    if any(part in scene for part in ("media", "scan", "permission")):
        return "缺少本轮系统选择器、权限回退或实际文件传输的对应状态证据"
    if "backup" in scene:
        return "缺少该备份分支的结果断言与文件状态，无法核实导出、取消或恢复"
    if "nearby" in scene or "share" in scene:
        return "缺少正式入口的当前分享状态、受控对象或对象范围断言"
    if "bootstrap" in scene:
        return "缺少当前节点模式和测试是否执行的状态断言"
    if frame != "main":
        return "缺少此补充状态的当前原图和操作结果"
    return "缺少该场景通过正式入口到达前台后的控件与状态断言"


def reconcile(app, history, ported):
    mapped = {}
    for item in ported:
        roles = item.get("historical_frames", [])
        if "historical_frame" in item:
            roles = [item["historical_frame"], *roles]
        for role in roles:
            identity = item.get("historical_scene", item["scene"]), item["platform"], role
            if identity in mapped:
                raise ValueError(f"{app}: 历史画面有多个映射 {identity}")
            mapped[identity] = item
    rows, gaps = [], []
    known = {archive_index(row) for row in history}
    if mapped.keys() - known:
        raise ValueError(f"{app}: 无效的历史画面映射 {sorted(mapped.keys() - known)}")
    titles = {item["scene"]: item["title"] for item in ported}
    for row in history:
        row = dict(row)
        identity = archive_index(row)
        exception = applicability(row)
        if exception:
            row.update(exception, disposition="out-of-scope")
        elif item := mapped.get(identity):
            row.update(disposition="mapped", current_scene=item["scene"], current_frame=item["frame"])
        else:
            row["disposition"] = "gap"
            row["reason"] = gap_reason(row)
            name = row["frame"]
            theme = "dark" if row["theme"] == "dark" else "light"
            if name != "main":
                name = re.sub(r"^" + re.escape(row["scene"]) + r"-(?:phone|desktop)-", "", name)
            if any(item["scene"] == row["scene"] and item["platform"] == row["platform"]
                   and item["frame"] == name and item.get("theme", "light") == theme for item in ported):
                name = f"archive-{name}"
            gaps.append(dict(scene=row["scene"], platform=row["platform"],
                             title=titles.get(row["scene"], row.get("title", row["scene"])), label=old_label(row),
                             theme=theme, frame=name, required=True,
                             layer=row["layer"] if row["layer"] != "unknown" else "flutter-content",
                             driver=False, expected=[], entry=row["entry"] or row["scene"],
                             historical_frame=row["frame"], gap_reason=row["reason"]))
        rows.append(row)
    return normalized_jobs(app, [*ported, *gaps]), rows


def main():
    parser = argparse.ArgumentParser(description="将历史覆盖目录与已接入场景对账")
    parser.add_argument("--workspace", default=".")
    parser.add_argument("--adapters", type=Path, default=DATA / "adapters")
    args = parser.parse_args()
    history = archive(Path(args.workspace) / HISTORICAL, check_images=True)
    all_rows = []
    for app in APPS:
        folder = args.adapters / app
        pilot = read_json(folder / "pilot.json")
        fragments = [folder / "scenes-current.json", *sorted(folder.glob("*-scenes.json"))]
        rows = [row for fragment in fragments if fragment.is_file() for row in read_json(fragment)]
        keys = {(row["scene"], row["platform"], row.get("theme", "light"), row["frame"]) for row in rows}
        rows.extend(row for row in pilot if (row["scene"], row["platform"], row.get("theme", "light"), row["frame"]) not in keys)
        jobs, archived = reconcile(app, [row for row in history if row["app"] == app], rows)
        write_json(folder / "scenes.json", jobs)
        write_json(folder / "archive-reconciliation.json", archived)
        all_rows.extend(archived)
        print(app, "任务", len(jobs), "对账", dict(Counter(row["disposition"] for row in archived)))
    print(archive_counts(all_rows))


if __name__ == "__main__":
    main()
