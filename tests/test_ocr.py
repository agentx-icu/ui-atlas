import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ui_atlas.model import write_json
from ui_atlas.ocr import screen_text


class OcrCacheTest(unittest.TestCase):
    def test_bad_cache_can_be_rebuilt(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cache = root / 'evidence' / 'ocr.json'
            cache.parent.mkdir()
            cache.write_text('{')
            checked = {'frames': {'frame': {'image': 'frame.png', 'sha256': 'digest'}}}
            rebuilt = SimpleNamespace(stdout=json.dumps({'frame': {'lines': ['Recovered']}}))
            with patch('ui_atlas.ocr.subprocess.run', return_value=rebuilt):
                result = screen_text(root, checked)
            self.assertEqual(result['frames']['frame']['lines'], ['Recovered'])
            self.assertIsNone(result['error'])

    def test_unchanged_successful_ocr_is_reused_but_failed_ocr_is_retried(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write_json(root / 'evidence' / 'ocr.json', {'frames': {
                'successful': {'sha256': 'match', 'lines': []},
                'failed': {'sha256': 'match', 'lines': [], 'error': 'transient error'},
            }})
            checked = {'frames': {key: {'image': key + '.png', 'sha256': 'match'}
                                  for key in ('successful', 'failed')}}

            def recognise(args, **kwargs):
                request = json.loads(Path(args[-1]).read_text())
                self.assertEqual(set(request), {'failed'})
                return SimpleNamespace(stdout=json.dumps({'failed': {'lines': ['Recovered']}}))

            with patch('ui_atlas.ocr.subprocess.run', side_effect=recognise) as run:
                result = screen_text(root, checked)
            run.assert_called_once()
            self.assertEqual(result['frames']['failed']['lines'], ['Recovered'])
