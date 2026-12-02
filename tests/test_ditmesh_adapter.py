"""DitMesh app evidence invariants confirmed against the native driver."""

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ui_atlas.model import DATA


ADAPTER = DATA / "adapters" / "ditmesh"
SPEC = importlib.util.spec_from_file_location("ditmesh_capture", ADAPTER / "capture.py")
CAPTURE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CAPTURE)


class DitmeshEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.raw = self.root / "raw"
        self.output = self.root / "output"
        self.raw.mkdir()
        self.job = {
            "key": "ditmesh/dit-delivery/ios/zh-Hans/light/failed-details",
            "scene": "dit-delivery",
            "frame": "failed-details",
            "theme": "light",
            "layer": "flutter-content",
            "expected": ["message-failed"],
        }

    def save_raw(self, attempt):
        name = "ios/zh/failed-details"
        frame = self.raw / f"{name}.png"
        frame.parent.mkdir(parents=True)
        frame.write_bytes(b"PNG bytes are checked separately by the core")
        (self.raw / "evidence.json").write_text(json.dumps([{
            "name": name,
            "attempt": attempt,
            "observed": ["message-failed"],
            "caption": "发送失败",
        }]))

    def publish(self, attempt):
        return CAPTURE.publish(
            self.output, "ios", [self.job], self.raw, "iPhone", "iOS", "Debug", attempt,
        )

    def test_rejects_cached_application_from_previous_build_attempt(self):
        self.save_raw("previous")
        with self.assertRaisesRegex(ValueError, "different build attempt"):
            self.publish("active")
        self.assertFalse(self.output.exists())

    def test_retains_verified_frame_and_removes_internal_attempt_token(self):
        self.save_raw("active")
        self.assertEqual(self.publish("active"), 1)
        record, = json.loads(
            (self.output / "evidence/ditmesh-ios.json").read_text()
        )
        self.assertEqual(record["key"], self.job["key"])
        self.assertNotIn("attempt", record)
        self.assertTrue((self.output / record["image"]).is_file())

    def test_missing_stage_stays_missing(self):
        self.assertEqual(self.publish("active"), 0)
        self.assertFalse(self.output.exists())

    def test_bootstrap_checks_frozen_index_pin_for_worktree_mode(self):
        def output(args, cwd, **kwargs):
            from subprocess import CompletedProcess

            expected = 'old' if args[-1] == 'HEAD:third_party/tim2tox' else 'frozen'
            return CompletedProcess(args, 0, stdout=expected)

        with patch.object(CAPTURE, 'run', side_effect=output):
            CAPTURE.bootstrap(self.root, worktree=True)
            with self.assertRaisesRegex(RuntimeError, 'pin mismatch'):
                CAPTURE.bootstrap(self.root)


if __name__ == "__main__":
    unittest.main()
