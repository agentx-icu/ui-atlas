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

    def test_explicit_missing_config_does_not_use_the_default_preset(self):
        from ui_atlas.config import workspace_config

        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / 'missing.json'
            with self.assertRaisesRegex(ValueError, '配置文件'):
                workspace_config(folder, config)

    def test_bad_config_shapes_are_reported_before_running(self):
        from ui_atlas.config import workspace_config

        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / 'ui-atlas.json'
            invalid = [[], {'apps': []}, {'timeout': 0}, {'locale': 'zh/Hans'},
                       {'apps': {'sample': {'path': 'sample', 'input_files': 'token.txt'}}}]
            for value in invalid:
                with self.subTest(value=value):
                    write_json(config, value)
                    with self.assertRaises(ValueError):
                        workspace_config(folder, config)

    def test_repeated_app_does_not_duplicate_the_plan(self):
        with tempfile.TemporaryDirectory() as folder:
            adapter = Path(folder)
            write_json(adapter / 'scenes.json', [dict(scene='form', platform='macos', title='Form',
                       frame='main', entry='Open', expected=['visible'])])
            config = {'apps': {'sample': {'adapter': folder}}, 'locale': 'zh-Hans'}
            names, jobs, gaps = expand(config, ['sample', 'sample'], None)
            self.assertEqual((names, len(jobs), gaps), (['sample'], 1, []))

    def test_colliding_app_scene_names_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            apps = {}
            for app, scene in (('a--b', 'c'), ('a', 'b--c')):
                adapter = root / app
                apps[app] = {'adapter': str(adapter)}
                write_json(adapter / 'scenes.json', [dict(scene=scene, platform='macos', title='Form',
                           frame='main', entry='Open', expected=['visible'])])
            with self.assertRaisesRegex(ValueError, '详情.*路径'):
                expand({'apps': apps, 'locale': 'zh-Hans'}, None, None)

    def test_colliding_frame_anchors_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            adapter = Path(folder)
            write_json(adapter / 'scenes.json', [dict(scene='form', platform='macos', title='Form',
                       theme=theme, frame=frame, entry='Open', expected=['visible'])
                       for theme, frame in (('a-b', 'c'), ('a', 'b-c'))])
            config = {'apps': {'sample': {'adapter': folder}}, 'locale': 'zh-Hans'}
            with self.assertRaisesRegex(ValueError, '帧.*定位'):
                expand(config, None, None)
