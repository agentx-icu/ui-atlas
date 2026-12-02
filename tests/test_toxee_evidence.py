import importlib.util
from pathlib import Path
import tempfile
import unittest

DRIVER = Path(__file__).resolve().parents[1] / 'src/ui_atlas/data/adapters/toxee/capture.py'


def load_driver():
    spec = importlib.util.spec_from_file_location("toxee_capture", DRIVER)
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    return driver


class ToxeeEvidenceTests(unittest.TestCase):
    def test_staged_encrypted_file_does_not_prove_save_to_destination(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / 'AtlasBackup'
            target.mkdir()
            (root / 'staged.tox').write_bytes(b'toxEsave' + b'e' * 200)
            self.assertTrue(DRIVER.is_file(), 'Toxee driver is missing')
            driver = load_driver()
            self.assertIsNone(driver.inspect_saved_export(target))
            (target / 'atlas.tox').write_bytes(b'plain' + b'p' * 200)
            self.assertIsNone(driver.inspect_saved_export(target))
            (target / 'atlas.tox').write_bytes(b'toxEsave' + b'e' * 200)
            self.assertEqual(driver.inspect_saved_export(target)['bytes'], 208)


    def test_temporary_nearby_overlay_restores_source_after_failure(self):
        driver = load_driver()
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            lib = source / "lib"
            lib.mkdir()
            entry = lib / "main.dart"
            original = "Future<void> main() async {\n}\n"
            entry.write_text(original)
            with self.assertRaisesRegex(RuntimeError, "capture failed"):
                with driver.test_overlay(source, {"nearby"}) as fingerprints:
                    self.assertIn("configureAtlasNearby()", entry.read_text())
                    self.assertEqual(len(fingerprints["nearby"]), 64)
                    raise RuntimeError("capture failed")
            self.assertEqual(entry.read_text(), original)
            self.assertEqual(list(lib.iterdir()), [entry])


if __name__ == '__main__':
    unittest.main()
