import tempfile
import unittest
from pathlib import Path

from ui_atlas.config import expand
from ui_atlas.model import write_json


class ScopeTest(unittest.TestCase):
    def test_empty_full_catalog_cannot_silently_select_the_pilot(self):
        with tempfile.TemporaryDirectory() as folder:
            adapter = Path(folder)
            write_json(adapter / "scenes.json", [])
            write_json(adapter / "pilot.json", [dict(scene="pilot", platform="macos", title="Pilot",
                       frame="main", entry="Open", expected=["visible"])])
            config = {"apps": {"sample": {"adapter": folder}}, "locale": "zh-Hans"}
            _, jobs, gaps = expand(config, None, None)
            self.assertEqual(jobs, [])
            self.assertTrue(any(gap.get("app") == "sample" for gap in gaps))
            _, jobs, gaps = expand(config, None, None, pilot=True)
            self.assertEqual([job["scene"] for job in jobs], ["pilot"])
            self.assertEqual(gaps, [])
