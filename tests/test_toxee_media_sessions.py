from contextlib import nullcontext
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch


ADAPTER = Path(__file__).resolve().parents[1] / 'src/ui_atlas/data/adapters/toxee'
with patch.object(sys, 'path', [str(ADAPTER), *sys.path]):
    import media


CHOOSER = {('toxee-media', 'empty'), ('toxee-media-picker', 'main'), ('toxee-media-picked', 'queued')}
OTHER = {('toxee-chat-states', 'main'), ('toxee-media-recovered', 'main'),
         ('toxee-media-recovered-sent', 'controlled-progress')}


class ToxeeMediaSessionsTest(unittest.TestCase):
    def build_request(self, directory, *, platform='macos'):
        jobs = [job | {'key': f'{job["scene"]}/{job["frame"]}'}
                for job in media.definitions() if job['platform'] == platform
                and (job['scene'], job['frame']) in CHOOSER | OTHER]
        self.assertEqual({(job['scene'], job['frame']) for job in jobs}, CHOOSER | OTHER)
        return {'source': directory, 'output': directory, 'jobs': jobs}

    def capture(self, *, failed=None, platform='macos'):
        sessions = []
        driver = Mock()
        driver.build.return_value = ('app', 'bundle', '1.0', {})

        def capture_group(_driver, request, app, bundle, _version, _facts, rows, scratch):
            self.assertEqual((app, bundle), ('app', 'bundle'))
            self.assertTrue(scratch.is_dir())
            self.assertEqual(list(scratch.iterdir()), [])
            roles = {(job['scene'], job['frame']) for job in request['jobs']}
            sessions.append((roles, scratch))
            if roles == failed:
                rows.append(request['jobs'][0]['key'])
                raise RuntimeError('synthetic capture failure after writing evidence')
            rows.extend(job['key'] for job in request['jobs'])

        with TemporaryDirectory() as directory:
            request = self.build_request(directory, platform=platform)
            rows = []
            with patch.object(media, 'media_overlay', return_value=nullcontext('fixture')), \
                    patch.object(media, 'capture_media', side_effect=capture_group):
                if failed is None:
                    media.build_media(driver, request, rows)
                else:
                    with self.assertRaisesRegex(RuntimeError, 'synthetic capture failure'):
                        media.build_media(driver, request, rows)
            driver.build.assert_called_once()
            self.assertTrue(all(not scratch.exists() for _, scratch in sessions))
        return sessions, rows

    def test_macos_chooser_and_other_frames_run_in_fresh_sessions_with_one_build(self):
        sessions, rows = self.capture()
        self.assertEqual([roles for roles, _ in sessions], [CHOOSER, OTHER])
        self.assertEqual(len({scratch for _, scratch in sessions}), 2)
        self.assertCountEqual(rows, [f'{scene}/{frame}' for scene, frame in CHOOSER | OTHER])

    def test_macos_each_group_can_fail_after_emitting_evidence(self):
        for failed, completed in ((CHOOSER, OTHER), (OTHER, CHOOSER)):
            with self.subTest(failed=failed):
                sessions, rows = self.capture(failed=failed)
                self.assertEqual([roles for roles, _ in sessions], [CHOOSER, OTHER])
                completed_keys = {f'{scene}/{frame}' for scene, frame in completed}
                failed_keys = {f'{scene}/{frame}' for scene, frame in failed}
                self.assertEqual(len(set(rows)), len(completed_keys) + 1)
                self.assertTrue(completed_keys <= set(rows))
                self.assertEqual(len(failed_keys & set(rows)), 1)

    def test_ios_keeps_the_existing_session_order(self):
        sessions, rows = self.capture(platform='ios')
        self.assertEqual([roles for roles, _ in sessions], [CHOOSER | OTHER])
        self.assertCountEqual(rows, [f'{scene}/{frame}' for scene, frame in CHOOSER | OTHER])
