import copy
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from ui_atlas.catalog import archive
from ui_atlas.evidence import inspect_png, review_trace_candidate, validate, validate_review, validate_saved_review
from ui_atlas.model import detail_id, detail_path, frame_key, image_path, publishable


def png(rgb=(24, 40, 62)):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 3, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\x00" + bytes(rgb) * 2) * 3)) + chunk(b"IEND", b""))


class ContractTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.job = dict(app="toxee", scene="backup", platform="ios", title="备份",
                        theme="light", frame="cancel", required=True, locale="zh-Hans",
                        layer="flutter-content", entry="设置 → 备份",
                        expected=["share-dismissed"], next_action="reopen-share",
                        pixel_size=[2, 3])
        self.job["key"] = frame_key(self.job)
        self.image = self.root / image_path(self.job)
        self.image.parent.mkdir(parents=True)
        self.image.write_bytes(png())
        self.row = dict(key=self.job["key"], image=image_path(self.job),
                        layer="flutter-content", caption="已关闭分享面板",
                        observed=["share-dismissed"], conditions=["隔离测试身份"],
                        steps=["打开分享", "关闭", "重新打开分享并核对面板出现"], next_action_checked="reopen-share",
                        device="iPhone", logical_size=[2, 3], build="build-1", runtime="iOS",
                        input_fingerprint="a" * 64)
        self.manifest = dict(run_id="one", jobs=[self.job], frames={self.job["key"]: self.row},
                             sources={"toxee": {"fingerprint": "a" * 64, "mode": "remote"}},
                             gaps=[], scope="full", errors=[])

    def test_missing_frame_blocks_publication_and_names_exact_frame(self):
        self.assertTrue(publishable(self.manifest, validate(self.root, self.manifest)))
        self.image.unlink()
        result = validate(self.root, self.manifest)
        self.assertEqual(result["errors"][0]["key"], self.job["key"])
        self.assertFalse(publishable(self.manifest, result))

    def test_saved_caption_requires_disk_evidence(self):
        self.row["caption"] = "备份已保存"
        self.assertIn("caption-unsupported", {e["code"] for e in validate(self.root, self.manifest)["errors"]})

    def test_old_source_evidence_rejected(self):
        self.manifest["sources"]["toxee"]["fingerprint"] = "b" * 64
        self.assertIn("source-mismatch", {e["code"] for e in validate(self.root, self.manifest)["errors"]})

    def test_follow_up_trace_uses_the_frame_that_records_the_result(self):
        self.job["next_action_evidence"] = "reopened"
        result = self.job | {"frame": "reopened", "expected": ["picker-reopened"]}
        del result["next_action"]
        del result["next_action_evidence"]
        result["key"] = frame_key(result)
        self.manifest["jobs"].append(result)
        path = self.root / image_path(result)
        path.write_bytes(png((130, 40, 0)))
        steps = ["重新打开并观察真实保存面板"]
        self.manifest["frames"][result["key"]] = self.row | {
            "key": result["key"], "image": image_path(result), "observed": result["expected"], "steps": steps}
        checked = validate(self.root, self.manifest)
        frames = checked["frames"]
        row = frames[self.job["key"]]
        trace = review_trace_candidate(self.job, row, frames)
        self.assertEqual(trace, dict(frame=result["key"], sha256=frames[result["key"]]["sha256"],
                                     action="reopen-share", steps=steps))
        before = {"key": self.job["key"], "status": "seen", "sha256": row["sha256"], "notes": "看过",
                  "next_action": "verified", "trace": trace}
        receipt = {"run_id": "one", "review_schema": 2, "frames": [before]}
        self.assertEqual(validate_review(self.manifest, checked, receipt)["frames"][0]["trace"], trace)
        legacy = {"run_id": "one", "frames": [before | {"trace": steps}, {
            "key": result["key"], "status": "seen", "sha256": "b" * 64, "notes": "补拍前看过",
        }]}
        recovered, stale = validate_saved_review(self.manifest, checked, legacy)
        self.assertIsNotNone(stale)
        self.assertEqual(recovered["frames"][0]["next_action"], "unverified")
        self.assertEqual(recovered["frames"][0]["legacy_trace"], steps)
        self.assertIn(result["key"], recovered["missing_frames"])
        row["capture_attempt"] = 1
        frames[result["key"]]["capture_attempt"] = 2
        self.assertIsNone(review_trace_candidate(self.job, row, frames))
        with self.assertRaises(ValueError):
            validate_review(self.manifest, checked, receipt)
        frames[result["key"]]["capture_attempt"] = 1
        self.assertEqual(review_trace_candidate(self.job, row, frames), trace)
        self.manifest["attempts"] = [{"app": "toxee", "platform": "ios"} for _ in range(2)]
        legacy_check = validate(self.root, self.manifest)
        legacy_frames = legacy_check["frames"]
        self.assertIsNone(review_trace_candidate(self.job, legacy_frames[self.job["key"]], legacy_frames))
        self.assertIn("action-attempt-mismatch", {error["code"] for error in legacy_check["warnings"]})
        self.row["capture_attempt"] = 1
        self.manifest["frames"][result["key"]]["capture_attempt"] = 2
        mixed = validate(self.root, self.manifest)
        self.assertIn("action-attempt-mismatch", {error["code"] for error in mixed["errors"]})
        self.assertEqual(set(mixed["frames"]), {self.job["key"], result["key"]})
        self.assertFalse(publishable(self.manifest, mixed))
        before["trace"] = trace | {"frame": self.job["key"], "sha256": row["sha256"], "steps": row["steps"]}
        with self.assertRaises(ValueError):
            validate_review(self.manifest, checked, receipt)

    def test_png_validates_pixels_and_crc(self):
        self.assertEqual(inspect_png(self.image)[:2], (2, 3))
        self.image.write_bytes(png()[:-8])
        with self.assertRaises(ValueError):
            inspect_png(self.image)

    def test_duplicate_frames_need_visual_review(self):
        other = self.job | {"scene": "other"}
        other["key"] = frame_key(other)
        other_path = self.root / image_path(other)
        other_path.parent.mkdir()
        other_path.write_bytes(png())
        self.manifest["jobs"].append(other)
        self.manifest["frames"][other["key"]] = self.row | {"key": other["key"], "image": image_path(other)}
        self.assertEqual(validate(self.root, self.manifest)["warnings"][0]["code"], "duplicate-image")

    def test_review_import_validates_run_detail_frame_and_next_action(self):
        checked = validate(self.root, self.manifest)
        key = self.job["key"]
        review = dict(run_id="one", review_schema=2,
                      details=[{"id": detail_id(self.job), "path": detail_path(self.job),
                                "route": f"index.html#toxee → {detail_path(self.job)}", "notes": "备份入口可见"}],
                      frames=[{"key": key, "status": "seen", "sha256": checked["frames"][key]["sha256"],
                               "notes": "取消结果可见", "next_action": "verified",
                               "trace": {"frame": key, "sha256": checked["frames"][key]["sha256"],
                                         "action": "reopen-share", "steps": self.row["steps"]}}],
                      findings=[])
        self.assertTrue(validate_review(self.manifest, checked, review)["complete"])
        review["details"] = []
        self.assertFalse(validate_review(self.manifest, checked, review)["complete"])
        review["frames"][0]["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            validate_review(self.manifest, checked, review)

    def test_review_rejects_route_to_wrong_detail(self):
        checked = validate(self.root, self.manifest)
        review = {"run_id": "one", "review_schema": 2,
                  "details": [{"id": detail_id(self.job), "notes": "查看了详情",
                               "route": "index.html#toxee → details/toxee--another-scene--ios.html"}]}
        with self.assertRaisesRegex(ValueError, "详情访问"):
            validate_review(self.manifest, checked, review)

    def test_review_rejects_unbound_verified_trace(self):
        checked = validate(self.root, self.manifest)
        key = self.job["key"]
        checksum = checked["frames"][key]["sha256"]
        for trace in ("已核实", ["随意填写"], {"frame": key, "sha256": checksum, "action": "wrong", "steps": self.row["steps"]},
                      {"frame": key, "sha256": "0" * 64, "action": "reopen-share", "steps": self.row["steps"]},
                      {"frame": key, "sha256": checksum, "action": "reopen-share", "steps": ["没有关联的复验"]}):
            with self.subTest(trace=trace), self.assertRaisesRegex(ValueError, "复验"):
                validate_review(self.manifest, checked, {"run_id": "one", "review_schema": 2, "frames": [
                    {"key": key, "status": "seen", "sha256": checksum, "notes": "看过", "next_action": "verified", "trace": trace},
                ]})

    def test_legacy_review_migrates_exact_trace_and_keeps_other_entries_pending(self):
        checked = validate(self.root, self.manifest)
        key = self.job["key"]
        frame = {"key": key, "status": "seen", "sha256": checked["frames"][key]["sha256"],
                 "notes": "看过取消结果", "next_action": "verified", "trace": list(self.row["steps"])}
        detail = {"id": detail_id(self.job), "notes": "来自真实旧审核",
                  "route": f"index.html → {detail_path(self.job)}"}
        review = {"run_id": "one", "details": [detail], "frames": [frame]}
        accepted = validate_review(self.manifest, checked, review)
        self.assertTrue(accepted["complete"])
        self.assertEqual(accepted["frames"][0]["trace"]["action"], self.job["next_action"])
        detail["route"] = "index.html → 设备详情"
        frame["trace"] = ["人工看到了打开和关闭"]
        pending = validate_review(self.manifest, checked, review)
        self.assertFalse(pending["complete"])
        self.assertEqual(pending["missing_details"], [detail_id(self.job)])
        self.assertEqual(pending["unresolved"], [key])
        self.assertEqual(pending["frames"][0]["legacy_trace"], frame["trace"])

    def test_legacy_detailed_navigation_still_counts_exact_target(self):
        checked = validate(self.root, self.manifest)
        for route in (f"index.html → Toxee → {detail_path(self.job)}",
                      f"index.html#toxee → {detail_path(self.job)} → 原图 PNG → 返回场景列表"):
            with self.subTest(route=route):
                review = {"run_id": "one", "details": [
                    {"id": detail_id(self.job), "notes": "返回后保留筛选", "route": route},
                ]}
                checked_review = validate_review(self.manifest, checked, review)
                self.assertEqual(checked_review["missing_details"], [])
                self.assertFalse(checked_review["complete"])

    def test_review_allows_a_specific_unverified_action_without_marking_it_complete(self):
        checked = validate(self.root, self.manifest)
        key = self.job["key"]
        frame = {"key": key, "status": "seen", "sha256": checked["frames"][key]["sha256"],
                 "notes": "查看了取消状态", "next_action": "unverified",
                 "trace": {"reason": "待核对重新打开后的系统面板"}}
        checked_review = validate_review(self.manifest, checked, {"run_id": "one", "review_schema": 2, "frames": [frame]})
        self.assertFalse(checked_review["complete"])
        self.assertEqual(checked_review["unresolved"], [key])
        self.assertEqual(checked_review["frames"], [frame])

    def test_review_cross_app_result_requires_two_reviewed_app_sources(self):
        self.job.pop("next_action")
        second = self.job | {"app": "ditmesh"}
        second["key"] = frame_key(second)
        self.manifest["jobs"].append(second)
        self.manifest["sources"]["ditmesh"] = self.manifest["sources"]["toxee"]
        second_image = self.root / image_path(second)
        second_image.parent.mkdir(parents=True)
        second_image.write_bytes(png())
        self.manifest["frames"][second["key"]] = self.row | {"key": second["key"], "image": image_path(second)}
        checked = validate(self.root, self.manifest)
        details = [{"id": detail_id(job), "route": f"index.html → {detail_path(job)}", "notes": "已打开详情"}
                   for job in (self.job, second)]
        frames = [{"key": key, "sha256": row["sha256"], "status": "seen", "notes": "已查看原图"}
                  for key, row in checked["frames"].items()]
        review = {"run_id": "one", "review_schema": 2, "details": details, "frames": frames}
        pending = validate_review(self.manifest, checked, review)
        self.assertFalse(pending["complete"])
        self.assertEqual(pending["missing_cross_app"], ["ditmesh", "toxee"])
        review["cross_app"] = [{"topic": "在原地说明下一步", "notes": "比对两个应用的取消后反馈",
                                "evidence": [self.job["key"], second["key"]]}]
        self.assertTrue(validate_review(self.manifest, checked, review)["complete"])

    def test_malformed_frame_metadata_does_not_stop_other_frames(self):
        other = self.job | {"scene": "still-valid"}
        other["key"] = frame_key(other)
        other_path = self.root / image_path(other)
        other_path.parent.mkdir(parents=True)
        other_path.write_bytes(png())
        self.manifest["jobs"].append(other)
        self.manifest["frames"][other["key"]] = self.row | {"key": other["key"], "image": image_path(other)}
        for malformed in (None, [], self.row | {"observed": None}, self.row | {"observed": [{}]},
                          self.row | {"caption": None}, self.row | {"logical_size": [float("nan"), 3]},
                          self.row | {"logical_size": [float("inf"), 3]}):
            with self.subTest(malformed=malformed):
                self.manifest["frames"][self.job["key"]] = malformed
                checked = validate(self.root, self.manifest)
                self.assertEqual(set(checked["frames"]), {other["key"]})
                self.assertIn((self.job["key"], "missing-metadata"),
                              {(error["key"], error["code"]) for error in checked["errors"]})

    def test_archive_reconciles_all_historical_rows(self):
        old = Path(__file__).resolve().parents[2] / "staging/ui-refresh-2026-11-26"
        if not old.exists():
            self.skipTest("Historical archive is optional outside its original workspace")
        rows = archive(old, check_images=True)
        self.assertEqual(len(rows), 533)
        self.assertEqual(len({row["scene"] for row in rows}), 212)
        self.assertEqual(len({(row["scene"], row["platform"]) for row in rows}), 423)
        self.assertEqual([row["platform"] for row in rows if row["scene"] == "morse-privacy-consent"], ["android"])


if __name__ == "__main__":
    unittest.main()
