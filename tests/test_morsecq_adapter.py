import base64
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_contract import png


ADAPTER = Path(__file__).resolve().parents[1] / "src/ui_atlas/data/adapters/morsecq"
PNG = png()


def load_driver():
    spec = importlib.util.spec_from_file_location("morsecq_capture", ADAPTER / "capture.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
        module = load_driver()
        with tempfile.TemporaryDirectory() as temporary:
            app = Path(temporary)
            main = app / "lib/main.dart"
            main.parent.mkdir()
            main.write_text("The product entrypoint was renamed.")
            with self.assertRaisesRegex(ValueError, "MorseCQ"):
                module.prepare_overlay(app, "icu.agentx.morsecq.atlas.test")
            self.assertEqual(main.read_text(), "The product entrypoint was renamed.")


class MorseCqReportTest(unittest.TestCase):
    def setUp(self):
        self.driver = load_driver()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.app = root / "source/apps/morsecq"
        kernel = self.app / (
            "build/ios/iphonesimulator/Runner.app/Frameworks/App.framework/"
            "flutter_assets/kernel_blob.bin"
        )
        kernel.parent.mkdir(parents=True)
        kernel.write_bytes(b"fixture kernel")
        self.output = root / "output"
        self.reports = []

    def run_capture(self, theme, respond, frames=("main",)):
        def run(argv, **kwargs):
            if argv[:2] != ["flutter", "drive"]:
                return subprocess.CompletedProcess(argv, 0)
            report = Path(kwargs["env"]["UI_ATLAS_MORSECQ_REPORT"])
            self.assertFalse(report.exists())
            self.reports.append(report)
            defines = dict(
                flag.removeprefix("--dart-define=").split("=", 1)
                for flag in argv if flag.startswith("--dart-define=")
            )
            self.assertEqual(defines["MORSECQ_SHOT_THEME"], theme)
            self.assertEqual(defines["MORSECQ_SHOT_PLATFORM"], "ios")
            data, failure = respond(defines)
            staging = report.with_suffix(".json.tmp")
            staging.write_text(json.dumps(data))
            staging.replace(report)
            if failure:
                raise failure
            return subprocess.CompletedProcess(argv, 0)

        jobs = [
            dict(key=f"{theme}/{frame}", scene="test-scene", frame=frame, theme=theme, title=frame)
            for frame in frames
        ]
        with (
            patch.object(self.driver, "get_device", return_value=("iPhone", "iOS")),
            patch.object(self.driver.subprocess, "run", side_effect=run),
        ):
            return self.driver.run_theme(
                {"output": str(self.output)}, self.app, jobs, "ios", theme,
                "simulator", "build", {"flutter": "test"}, "pilot",
            )

    def report(self, defines, *, name="ios/zh/main"):
        return {
            "atlasCapture": {
                "attempt": defines.get("UI_ATLAS_MORSECQ_ATTEMPT", "legacy"),
                "theme": defines["MORSECQ_SHOT_THEME"],
                "platform": "ios", "kind": "pilot",
            },
            "morsecqScreenshots": [dict(name=name, png=base64.b64encode(PNG).decode(), width=2, height=3)],
            "atlasEvidence": {
                "main": dict(observed=["asserted"], steps=["tapped"],
                             conditions=["synthetic"], logical_size=[2, 3]),
            },
        }

    def test_new_groups_reject_light_data_returned_to_fresh_report_paths(self):
        previous = []

        def light(defines):
            previous.append(self.report(defines))
            return previous[0], None

        rows, failure = self.run_capture("light", light)
        self.assertIsNone(failure)
        self.assertEqual((self.output / rows[0]["image"]).read_bytes(), PNG)

        for theme in ("light", "dark"):
            with self.subTest(theme=theme), self.assertRaisesRegex(ValueError, "capture attempt"):
                self.run_capture(theme, lambda defines: (previous[0], None))

        self.assertEqual(len({report.parent for report in self.reports}), 3)
        self.assertTrue(all(not report.exists() for report in self.reports))
        self.assertFalse(list(self.output.rglob("*-dark.png")))

    def test_rejects_wrong_or_missing_identity_even_with_fresh_attempt(self):
        for field, value in [("theme", "light"), ("platform", "macos"), ("kind", "catalog"), (None, None)]:
            def respond(defines):
                data = self.report(defines)
                if field is None:
                    data.pop("atlasCapture")
                else:
                    data["atlasCapture"][field] = value
                return data, None

            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "capture attempt"):
                self.run_capture("dark", respond)
        self.assertFalse(list(self.output.rglob("*.png")))

    def test_retains_matching_partial_evidence_after_driver_failure(self):
        for failure in (subprocess.CalledProcessError(1, "flutter drive"),
                        subprocess.TimeoutExpired("flutter drive", 900)):
            with self.subTest(failure=type(failure).__name__):
                rows, error = self.run_capture("dark", lambda defines: (self.report(defines), failure),
                                               frames=("main", "missing"))
                self.assertIs(error, failure)
                self.assertEqual([row["key"] for row in rows], ["dark/main"])
                self.assertEqual((self.output / rows[0]["image"]).read_bytes(), PNG)

    def test_ignores_frame_from_different_platform_or_locale(self):
        for name in ("macos/zh/main", "ios/en/main"):
            with self.subTest(name=name):
                rows, failure = self.run_capture("dark", lambda defines: (self.report(defines, name=name), None))
                self.assertIsNone(failure)
                self.assertEqual(rows, [])
        self.assertFalse(list(self.output.rglob("*.png")))
