from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call

from test_toxee_evidence import load_driver


class ToxeeAuthPipelineTest(unittest.TestCase):
    def test_preview_and_save_acquire_separate_native_focus_contexts(self):
        driver = load_driver()
        preview = [{"phase": "auth-register"}, {"phase": "auth-wizard"}]
        actual = [{"phase": None}, {}]
        backup = {}
        launches = []
        locks = []

        def launch(jobs, name, lock, *, restore_input=None):
            with lock:
                locks.append(lock)
                launches.append((jobs, name, restore_input))
                if name == "auth":
                    self.assertIs(restore_input, backup)
                    backup["sha256"] = "saved fixture witness"

        with TemporaryDirectory() as folder:
            request = {"focus_lock": str(Path(folder) / "native.lock")}
            focus = partial(driver.native_focus, request)
            driver.capture_backup_sections(launch, [preview[0], *actual, preview[1]], focus, backup)

        self.assertEqual(launches, [(preview, "auth-preview", None), (actual, "auth", backup)])
        self.assertIsNot(locks[0], locks[1])
        self.assertEqual(backup["sha256"], "saved fixture witness")

    def test_encrypted_export_uses_keyed_fields_and_identifies_retry_error(self):
        driver = load_driver()
        screen = Mock()

        driver.open_encrypted_backup(screen, "initial export")

        self.assertEqual(screen.mock_calls, [
            call.require(key=driver.WIZARD_EXPORT), call.tap_at_key(driver.WIZARD_EXPORT),
            call.enter("settings_export_password_field", driver.PASSWORD),
            call.enter("settings_export_password_confirm_field", driver.PASSWORD),
            call.hide_keyboard(), call.require(key="settings_export_password_ok_button"),
            call.tap_at_key("settings_export_password_ok_button"),
        ])
        screen.enter.side_effect = RuntimeError("password field was not exposed")
        with self.assertRaisesRegex(RuntimeError, "reopen after cancel: password field was not exposed"):
            driver.open_encrypted_backup(screen, "reopen after cancel")
