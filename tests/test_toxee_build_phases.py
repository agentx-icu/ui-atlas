from contextlib import contextmanager
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


ADAPTER = Path(__file__).resolve().parents[1] / "src/ui_atlas/data/adapters/toxee"
with patch.object(sys, "path", [str(ADAPTER), *sys.path]):
    from media import build_media
    from startup import startup_overlay


class ToxeeBuildPhaseTests(unittest.TestCase):
    def test_startup_fixture_runs_inside_owned_start(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            entry = source / "lib/main.dart"
            entry.parent.mkdir()
            original = (
                "Future<void> _startOwnedApp() async {\n"
                "  final result = await AppBootstrap.initialize();\n}"
            )
            entry.write_text(original)

            with startup_overlay(source):
                self.assertIn(
                    "Future<void> _startOwnedApp() async {\n"
                    "  if (kDebugMode) await prepareAtlasStartup();\n"
                    "  final result = await AppBootstrap.initialize();",
                    entry.read_text(),
                )

            self.assertEqual(entry.read_text(), original)
            self.assertFalse(entry.with_name("atlas_startup_fixture.dart").exists())

    def test_canonical_dependency_bootstrap_precedes_media_transport_overlay(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            request = {"source": str(source), "output": str(source / "output"), "jobs": [
                {"scene": "toxee-media", "frame": "controlled-progress", "platform": "ios"},
            ]}
            driver = Mock()
            driver.build.return_value = ("app", "bundle", "version", {})
            calls = []

            def bootstrap(*_args):
                calls.append("bootstrap")
                return {"PATH": "/bin"}

            def build(*_args, **_kwargs):
                calls.append("build")
                return driver.build.return_value

            driver.bootstrap_dependencies.side_effect = bootstrap
            driver.build.side_effect = build

            @contextmanager
            def overlay(*_args, **_kwargs):
                calls.append("fixture")
                yield "fixture SHA"

            with patch("media.media_overlay", overlay), patch("media.capture_media"):
                build_media(driver, request, [])

            self.assertEqual(calls, ["bootstrap", "fixture", "build"])
            self.assertEqual(driver.build.call_args.kwargs["bootstrapped_env"], {"PATH": "/bin"})
