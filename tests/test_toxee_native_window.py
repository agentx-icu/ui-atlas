import subprocess
import sys
import unittest
from pathlib import Path


ADAPTER = Path(__file__).resolve().parents[1] / 'src/ui_atlas/data/adapters/toxee'


class ToxeeNativeWindowTest(unittest.TestCase):
    def test_cold_simulator_opens_owned_window_and_waits_before_screenshot(self):
        result = subprocess.run([sys.executable, '-c', '''
import subprocess
from pathlib import Path
from unittest.mock import patch
from capture import Native

calls = []
checks = 0

def command(*args, **kwargs):
    global checks
    calls.append(args)
    if args[0] == 'xcode-select':
        return '/Xcode/Developer'
    if args[:2] == ('helper', 'bounds'):
        checks += 1
        if checks == 1:
            raise subprocess.CalledProcessError(1, args, stderr='owned target window did not appear')
        return '[0, 0, 402, 874]'
    return ''

with patch('capture.command', side_effect=command), patch('capture.time.sleep'):
    native = Native('helper', 'UI Atlas test-run', Path('.'), 'dedicated-device')
    native.host_png()
    native.host_png()
assert calls[0] == ('xcode-select', '-p'), calls
assert calls[1] == ('open', '-a', '/Xcode/Developer/Applications/Simulator.app', '--args',
                    '-CurrentDeviceUDID', 'dedicated-device'), calls
assert sum(call[0] == 'open' for call in calls) == 1
assert all(call[3] == 'dedicated-device' for call in calls if call[:3] == ('xcrun', 'simctl', 'io'))
'''], cwd=ADAPTER, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
