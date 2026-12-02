from contextlib import nullcontext
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch


ADAPTER = Path(__file__).resolve().parents[1] / "src/ui_atlas/data/adapters/toxee"
with patch.object(sys, "path", [str(ADAPTER), *sys.path]):
    import media


class ToxeeMediaCaptureTest(unittest.TestCase):
    def test_expired_optional_notice_keeps_both_required_chat_images(self):
        jobs = [job | {"key": f"{job['scene']}/{job['frame']}"}
                for job in media.definitions()
                if job["platform"] == "macos" and job["scene"].startswith("toxee-chat-")]
        rows = []
        ui = Mock()
        ui.visible.return_value = False
        ui.contains_text.side_effect = lambda query: query != media.FAILURE_GUIDANCE
        ui.call.side_effect = [{"ok": True, "brightness": theme} for theme in ("light", "dark")]
        ui.stable_png.return_value = b"draft screenshot"
        driver = Mock()
        driver.macos_app.return_value = nullcontext((ui, 123, "macOS", None))
        driver.native_focus.return_value = nullcontext()
        driver.provision_seed.return_value = {"peer": "isolated-contact"}
        driver.size_of.return_value = [1280, 800]

        def wait_for(probe, label, _seconds):
            if value := probe():
                return value
            raise RuntimeError(f"Timed out waiting for {label}")

        driver.wait_for.side_effect = wait_for
        history = {"renderMessages": [{"text": media.FAILED_TEXT, "status": 3}]}
        facts = {"commit": "a" * 40, "ui_kernel_sha256": "b" * 64}
        with TemporaryDirectory() as temporary:
            scratch = Path(temporary)
            request = {"source": str(scratch), "output": str(scratch / "out"), "jobs": jobs}
            with patch.object(media, "home_open"), patch.object(media, "read_history", return_value=history), \
                    patch.object(media.time, "sleep"):
                media.capture_media(driver, request, scratch / "Toxee.app", "bundle", "1.0", facts, rows, scratch)

        self.assertEqual({row["key"] for row in rows}, {job["key"] for job in jobs if job["required"]})
