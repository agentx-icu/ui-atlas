import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ui_atlas.runner import capture_driver, cleanup, process_identity, provision_sim


class SimulatorOwnershipTest(unittest.TestCase):
    def test_preexisting_name_is_not_recorded_as_owned(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest = {"run_id": "test-run", "resources": []}
            config = {"runtime": "ios-test", "device_type": "phone-test"}
            with patch("ui_atlas.runner.owned_simulators", return_value=["preexisting-device"]), \
                 patch("ui_atlas.runner.simctl") as simctl:
                with self.assertRaises(ValueError):
                    provision_sim(Path(folder), manifest, config)
                simctl.assert_not_called()
            self.assertEqual(manifest["resources"], [])

    def test_cleanup_does_not_adopt_name_without_created_udid(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest = {"run_id": "test-run", "resources": [
                {"kind": "simulator", "name": "UI Atlas test-run", "status": "planned"}]}
            with patch("ui_atlas.runner.owned_simulators", return_value=["another-device"]), \
                 patch("ui_atlas.runner.simctl") as simctl:
                cleanup(Path(folder), manifest)
                simctl.assert_not_called()
            self.assertEqual(manifest["resources"][0]["status"], "ownership-unverified")


class DriverOwnershipTest(unittest.TestCase):
    def test_successful_driver_exit_releases_its_process_group(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            marker = root / "helper.pid"
            driver = root / "capture.py"
            driver.write_text("""
import subprocess
import sys
from pathlib import Path

child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(45)'])
Path(sys.argv[1]).write_text(str(child.pid))
""")
            manifest = {"resources": []}
            capture_driver(root, manifest, [sys.executable, str(driver), str(marker)], root / "driver.log", 10)
            child = int(marker.read_text())
            try:
                cleanup(root, manifest)
                self.assertIsNone(process_identity(child))
                self.assertEqual(manifest["resources"][0]["status"], "released")
            finally:
                if process_identity(child):
                    try:
                        os.kill(child, signal.SIGTERM)
                    except ProcessLookupError:
                        pass

    def test_detached_helper_requires_the_exact_inherited_environment_token(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            marker = root / "helpers.pid"
            driver = root / "capture.py"
            driver.write_text("""
import os
import subprocess
import sys
from pathlib import Path

tag = 'UI_ATLAS_DRIVER_OWNER'
command = [sys.executable, '-c', 'import time; time.sleep(45)']
owned = subprocess.Popen(command, start_new_session=True)
# A monitoring command may mention the full token in its arguments. Only an
# exact environment marker should permit the runner to terminate it.
marker = tag + '=' + os.environ[tag]
other = subprocess.Popen(command + [marker], start_new_session=True,
                         env={**os.environ, tag: os.environ[tag] + '-other', 'LOG_CONTEXT': f'found {marker} later'})
Path(sys.argv[1]).write_text(f'{owned.pid} {other.pid}')
""")
            manifest = {"resources": []}
            try:
                capture_driver(root, manifest, [sys.executable, str(driver), str(marker)], root / "driver.log", 10)
                child, other = map(int, marker.read_text().split())
                cleanup(root, manifest)
                self.assertIsNone(process_identity(child))
                self.assertIsNotNone(process_identity(other))
                self.assertEqual(manifest["resources"][0]["status"], "released")
            finally:
                if marker.is_file():
                    for pid in map(int, marker.read_text().split()):
                        try:
                            os.kill(pid, signal.SIGTERM)
                        except ProcessLookupError:
                            pass


class CleanupDiagnosticsTest(unittest.TestCase):
    def test_cleanup_redacts_interrupted_log_without_staged_receipt(self):
        from ui_atlas.runner import cleanup

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            log = root / 'diagnostics' / 'driver.log'
            log.parent.mkdir()
            log.write_text('Dart VM service: http://127.0.0.1:12345/private-session-token/\n')
            manifest = {'run_id': 'run', 'resources': [], 'attempts': [
                {'status': 'running', 'log': 'diagnostics/driver.log', 'app': 'sample', 'platform': 'macos'},
            ]}
            cleanup(root, manifest, preserve_receipts=True)
            self.assertNotIn('private-session-token', log.read_text())
            self.assertIn('<redacted>', log.read_text())
