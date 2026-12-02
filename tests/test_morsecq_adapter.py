import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


ADAPTER = Path(__file__).resolve().parents[1] / "src/ui_atlas/data/adapters/morsecq"


class MorseCqAdapterTest(unittest.TestCase):
    def test_pilot_requires_both_platforms_for_each_native_frame(self):
        jobs = json.loads((ADAPTER / "pilot.json").read_text())
        for frame in ("practice-result", "answer", "main", "next-actions"):
            with self.subTest(frame=frame):
                rows = [job for job in jobs if job["frame"] == frame]
                self.assertEqual({job["platform"] for job in rows}, {"ios", "macos"})
                self.assertTrue(all(job["layer"] == "flutter-content" for job in rows))
                self.assertTrue(all(job["expected"] for job in rows))

    def test_current_catalog_preserves_both_platform_roles(self):
        jobs = json.loads((ADAPTER / "scenes-current.json").read_text())
        ios = {job["scene"] for job in jobs if job["platform"] == "ios"}
        desktop = {job["scene"] for job in jobs if job["platform"] == "macos"}
        self.assertEqual(ios, desktop)
        self.assertEqual(len(ios), 90)
        self.assertNotIn("morse-privacy-consent", ios)
        self.assertEqual(len(jobs), 206)
        self.assertEqual(
            len({(job["scene"], job["platform"], job["theme"], job["frame"]) for job in jobs}),
            len(jobs),
        )

    def test_overlay_refuses_unknown_source_without_writing(self):
        spec = importlib.util.spec_from_file_location("morsecq_capture", ADAPTER / "capture.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as temporary:
            app = Path(temporary)
            main = app / "lib/main.dart"
            main.parent.mkdir()
            main.write_text("The product entrypoint was renamed.")
            with self.assertRaisesRegex(ValueError, "MorseCQ"):
                module.prepare_overlay(app, "icu.agentx.morsecq.atlas.test")
            self.assertEqual(main.read_text(), "The product entrypoint was renamed.")
