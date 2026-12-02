from pathlib import Path
import subprocess
import sys
import unittest


ADAPTER = Path(__file__).resolve().parents[1] / 'src/ui_atlas/data/adapters/toxee'


class ToxeePasswordGuardTest(unittest.TestCase):
    def test_waits_for_render_then_requires_real_rejection(self):
        result = subprocess.run([sys.executable, '-c', '''
from local_controls import GUARD_CONFIRM, GUARD_INPUT, PASSWORD, account_password_guards

class Driver:
    @staticmethod
    def wait_for(probe, label, seconds):
        for _ in range(4):
            if probe():
                return
        raise RuntimeError(f'Timed out waiting for {label}')

class Screen:
    def __init__(self, reject):
        self.reject = reject
        self.entered_wrong = False
        self.submitted = False
        self.entered_probe_count = 0
        self.rejected_probe_count = 0
    def l3(self, *args, **kwargs):
        pass
    def tap(self, **locator):
        pass
    def require(self, **locator):
        pass
    def visible(self, **locator):
        return False
    def enter(self, key, value):
        if key == GUARD_INPUT:
            assert value != PASSWORD
            self.entered_wrong = True
    def tap_at_key(self, key):
        if key == GUARD_CONFIRM:
            assert self.entered_wrong and self.entered_probe_count >= 2
            self.submitted = True
    def contains_text(self, text):
        if text in ('密码错误', '密码不正确'):
            return text == '密码错误' and self.submitted and self.reject
        return text == '输入当前账号密码'
    def skill(self, action):
        assert action == 'inspectInteractive'
        if self.submitted:
            self.rejected_probe_count += 1
            ready = self.rejected_probe_count == 1
        elif self.entered_wrong:
            self.entered_probe_count += 1
            ready = self.entered_probe_count >= 2
        else:
            ready = False
        return {'data': {'elements': [{'key': GUARD_CONFIRM, 'visible': True, 'enabled': ready}]}}
    def state(self):
        return {'currentAccountToxId': 'synthetic-address'}

for reject in (True, False):
    screen = Screen(reject)
    frames = []
    try:
        account_password_guards(Driver(), screen, 'synthetic-address',
                                lambda scene, frame, proof: frames.append((frame, proof)))
    except RuntimeError as error:
        assert not reject and 'real password rejection' in str(error), error
    assert screen.submitted
    assert [frame for frame, _ in frames] == (['password-empty', 'password-error'] if reject else ['password-empty'])
    if reject:
        assert frames[-1][1] == ['wrong-password-rejected', 'delete-disabled-after-rejection', 'original-account-active']
'''], cwd=ADAPTER, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
