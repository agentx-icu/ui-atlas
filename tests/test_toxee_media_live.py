import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


ADAPTER = Path(__file__).resolve().parents[1] / 'src/ui_atlas/data/adapters/toxee'
with patch.object(sys, 'path', [str(ADAPTER), *sys.path]):
    from media_live import active_file, capture_live, publish_terminal

driver_spec = importlib.util.spec_from_file_location('toxee_capture_transport', ADAPTER / 'capture.py')
native_driver = importlib.util.module_from_spec(driver_spec)
driver_spec.loader.exec_module(native_driver)


class ToxeeLiveMediaTests(unittest.TestCase):
    def test_explicit_live_udp_overrides_inherited_tcp_mode_for_both_hosts(self):
        for prefix in ('', 'SIMCTL_CHILD_'):
            with self.subTest(prefix=prefix):
                mode = f'{prefix}TOX_FORCE_TCP_ONLY'
                udp_port = f'{prefix}TOX_UDP_START_PORT'
                explicit = native_driver.native_transport_overrides(False, None, 48123, child_prefix=prefix)
                self.assertEqual({mode: '1'} | explicit, {mode: '0', udp_port: '48123'})
                self.assertEqual(native_driver.native_transport_overrides(False, None, None, child_prefix=prefix), {})

    def test_roles_use_fresh_profiles_even_after_one_role_fails(self):
        jobs = [dict(scene=scene, platform='ios') for scene in
                ('toxee-media', 'toxee-media-picked', 'toxee-media-recovered-sent')]
        with tempfile.TemporaryDirectory() as temporary, patch('media_live.capture_live_scene') as scene_capture:
            scratch = Path(temporary)
            scene_capture.side_effect = [None, RuntimeError('picker blocked'), None]
            with self.assertRaisesRegex(RuntimeError, 'toxee-media-picked: picker blocked'):
                capture_live(Mock(), {'jobs': jobs}, Mock(), 'bundle', 'version', {}, [], scratch, Mock())
            paths = [call.args[9] for call in scene_capture.call_args_list]
            self.assertEqual(paths, [scratch / job['scene'] for job in jobs])
            self.assertTrue(all(path.is_dir() for path in paths))

    def test_only_partial_nonterminal_bytes_for_exact_attachment_are_active(self):
        expected = {'bytes': 64}
        row = dict(messageMarker='sender-row', complete=False, failed=False,
                   cancelled=False, sent=15, total=64)
        self.assertTrue(active_file(row, expected))
        for change in (dict(sent=0), dict(sent=64), dict(sent=True), dict(total=65),
                       dict(complete=True), dict(failed=True), dict(cancelled=True),
                       dict(messageMarker='')):
            with self.subTest(change=change):
                self.assertFalse(active_file(row | change, expected))

    def test_wrong_receipt_or_unobserved_cancel_leaves_no_published_picture(self):
        expected = 'a' * 64
        checks = dict(expectedPayloadSha256=expected, receiverMessageMarker='receiver-row')
        for invalid in (dict(transferReceiptSha256='b' * 64, terminalReceiverMarker='receiver-row'),
                        dict(transferReceiptSha256=expected, terminalReceiverMarker='another-row'),
                        dict(cancelTapped=True, nativeReceiverAborted=True, companionUnaffected=True),
                        dict(cancelTapped=True, nativeReceiverAborted=True, terminalReceiverMarker='receiver-row')):
            with self.subTest(invalid=invalid), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary)
                rows, driver = [], Mock()
                evidence = dict(key='key', image='images/main.png', checks=checks | invalid)
                with self.assertRaisesRegex(RuntimeError, 'terminal proof'):
                    publish_terminal(driver, output, 'ios', rows, evidence, b'picture')
                self.assertEqual(rows, [])
                self.assertFalse((output / evidence['image']).exists())
                driver.write_evidence.assert_not_called()

    def test_verified_same_receiver_terminal_path_publishes_picture_and_evidence(self):
        digest = 'a' * 64
        checks = dict(expectedPayloadSha256=digest, receiverMessageMarker='match', terminalReceiverMarker='match')
        for proof in (dict(transferReceiptSha256=digest),
                      dict(cancelTapped=True, nativeReceiverAborted=True, companionUnaffected=True)):
            with self.subTest(proof=proof), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary)
                rows, driver = [], Mock()
                evidence = dict(key='key', image='images/main.png', checks=checks | proof)
                publish_terminal(driver, output, 'ios', rows, evidence, b'picture')
                self.assertEqual((output / evidence['image']).read_bytes(), b'picture')
                driver.write_evidence.assert_called_once_with(output, 'ios', [evidence])
