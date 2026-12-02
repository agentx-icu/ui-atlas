from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_contract import png
from ui_atlas.runner import collect_diagnostics


class ToxeeDiagnosticRetentionTest(unittest.TestCase):
    def test_copies_only_the_two_named_diagnostic_images_with_valid_png_bytes(self):
        with TemporaryDirectory() as sandbox:
            run = Path(sandbox)
            stage = run / '.work/toxee/ios'
            source = stage / 'diagnostics/toxee-ios/media/rejected'
            source.mkdir(parents=True)
            data = png()
            (source / 'native-chat-light.png').write_bytes(data)
            (source / 'native-chat-dark.png').write_bytes(b'invalid PNG data')
            (source / 'unrelated.png').write_bytes(data)
            collect_diagnostics(run, stage, 3)
            target = run / 'diagnostics/driver-3/toxee-ios/media/rejected'
            self.assertEqual((target / 'native-chat-light.png').read_bytes(), data)
            self.assertEqual(sorted(file.name for file in target.iterdir()), ['native-chat-light.png'])

    def test_does_not_follow_path_to_external_diagnostic_directory(self):
        with TemporaryDirectory() as sandbox:
            run = Path(sandbox)
            stage = run / '.work/toxee/ios'
            parent = stage / 'diagnostics/toxee-ios/media'
            parent.mkdir(parents=True)
            unrelated = run / 'unrelated'
            unrelated.mkdir()
            (unrelated / 'native-chat-dark.png').write_bytes(png())
            (parent / 'rejected').symlink_to(unrelated, target_is_directory=True)
            collect_diagnostics(run, stage, 3)
            self.assertFalse((run / 'diagnostics/driver-3/toxee-ios/media/rejected').exists())
