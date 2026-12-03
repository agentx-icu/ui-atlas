import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_contract import png
from ui_atlas.config import expand, workspace_config
from ui_atlas.evidence import validate
from ui_atlas.model import image_path, normalized_jobs, read_json, sha_file, write_json
from ui_atlas.render import publish, render_compare
from ui_atlas.runner import cleanup, execute, import_shard, provision_sim, reconcile_platform_gaps
from ui_atlas.source import adapter_hash, git, lock_source


def new_repo(repo):
    repo.mkdir()
    git(repo, 'init', '-b', 'main')
    git(repo, 'config', 'user.name', 'Atlas fixture')
    git(repo, 'config', 'user.email', 'atlas@example.invalid')


def job():
    return normalized_jobs('sample', [dict(scene='home', title='Home', platform='macos',
                                         frame='main', entry='Open', expected=['visible'])])[0]


def receipt(item, image, commit):
    return dict(key=item['key'], image=image, build=commit, layer='flutter-content',
                caption='Home', observed=['visible'], steps=['Open'], conditions=['Guest'],
                runtime='macOS', device='Mac', logical_size=[2, 3])


class CaptureIntegrityTest(unittest.TestCase):
    def test_import_does_not_replace_a_valid_frame_with_contradictory_evidence(self):
        item = job()
        commit = 'a' * 40
        image = image_path(item)
        with tempfile.TemporaryDirectory() as folder:
            run, stage = (Path(folder) / name for name in ('run', 'stage'))
            for root in (run, stage):
                path = root / image
                path.parent.mkdir(parents=True)
                path.write_bytes(png((10, 20, 30) if root == run else (90, 80, 70)))
            previous = receipt(item, image, commit) | {'sha256': sha_file(run / image)}
            manifest = {'sources': {'sample': {'fingerprint': 'locked', 'commit': commit}},
                        'frames': {item['key']: previous}}
            for field, unrelated_value in [('sha256', '0' * 64), ('input_fingerprint', 'different'),
                                           ('platform', 'ios'), ('theme', 'dark'), ('capture_attempt', 1)]:
                with self.subTest(field=field):
                    write_json(stage / 'evidence/sample-macos.json', [receipt(item, image, commit) |
                               {field: unrelated_value}])
                    imported, errors = import_shard(run, manifest, [item], stage, attempt=2)
                    self.assertEqual(imported, 0)
                    self.assertIn(field, errors[0]['message'])
                    self.assertEqual(manifest['frames'][item['key']], previous)
                    self.assertEqual(sha_file(run / image), previous['sha256'])

    def test_resume_retries_known_driver_failure_with_a_complete_receipt(self):
        item = job()
        commit = 'a' * 40
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder).resolve()
            run, adapter = workspace / 'run', workspace / 'adapter'
            adapter.mkdir()
            (adapter / 'capture.py').touch()
            source = dict(mode='worktree', commit=commit, fingerprint='locked', adapter_sha256=adapter_hash(adapter))
            manifest = dict(run_id=run.name, scope='subset', scope_apps=['sample'], version_mode='worktree',
                            jobs=[item], frames={}, sources={}, errors=[], attempts=[], resources=[], gaps=[])
            config = dict(workspace=str(workspace), locale='zh-Hans', timeout=2,
                          apps={'sample': {'path': str(workspace / 'repo'), 'adapter': str(adapter)}})
            statuses = iter([7, 0])

            def driver(_root, _manifest, command, _log, _timeout):
                stage = Path(command[-1]).parent
                relative = image_path(item)
                image = stage / relative
                image.parent.mkdir(parents=True)
                image.write_bytes(png())
                write_json(stage / 'evidence/sample-macos.json', [receipt(item, relative, commit)])
                if next(statuses):
                    raise ValueError('采集驱动退出 7')

            with patch('ui_atlas.runner.freeze', side_effect=lambda *_: ({'sample': (source, None)}, [])), \
                 patch('ui_atlas.runner.isolated_checkout', return_value=[]), \
                 patch('ui_atlas.runner.capture_driver', side_effect=driver) as capture:
                execute(run, manifest, config)
                self.assertEqual(len(validate(run, manifest)['frames']), 1)
                self.assertEqual(manifest['attempts'][-1]['status'], 'failed')
                execute(run, manifest, config, resume=True)
            self.assertEqual(capture.call_count, 2)
            self.assertEqual(manifest['attempts'][-1]['status'], 'finished')
            self.assertFalse(manifest['errors'])

    def test_new_planned_simulator_is_recoverable_without_using_other_devices(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest = {'run_id': 'fixture', 'resources': []}
            config = {'runtime': 'iOS', 'device_type': 'iPhone'}
            devices = {'UI Atlas another-run': ['unrelated-dev']}
            deleted = []

            def simctl(action, *args):
                if action == 'create':
                    devices[args[0]] = ['atlas-device']
                    raise KeyboardInterrupt
                if action == 'delete':
                    deleted.append(args[0])

            with patch('ui_atlas.runner.simctl', side_effect=simctl), \
                 patch('ui_atlas.runner.owned_simulators', side_effect=lambda name: devices.get(name, [])):
                with self.assertRaises(KeyboardInterrupt):
                    provision_sim(root, manifest, config)
                manifest = read_json(root / 'manifest.json')
                cleanup(root, manifest)
            self.assertEqual(deleted, ['atlas-device'])
            self.assertEqual(manifest['resources'][0]['status'], 'released')


class SourceIntegrityTest(unittest.TestCase):
    def test_platform_basis_carries_forward_only_for_matching_file_objects(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / 'repo'
            new_repo(repo)
            (repo / 'feature.dart').write_text('platform gate')
            git(repo, 'add', '.')
            git(repo, 'commit', '-m', 'Initial')
            original = git(repo, 'rev-parse', 'HEAD')
            blob = git(repo, 'rev-parse', f'{original}:feature.dart')
            write_json(root / 'evidence/archive-reconciliation.json', [
                dict(app='sample', disposition='out-of-scope', basis='Feature gate',
                     verified_commit=original, basis_files={'feature.dart': blob})])
            (repo / 'README').write_text('release notes')
            git(repo, 'add', '.')
            git(repo, 'commit', '-m', 'Unrelated')
            source = {'commit': git(repo, 'rev-parse', 'HEAD'), 'mode': 'remote'}
            manifest = dict(scope='full', version_mode='remote', gaps=[], sources={'sample': source})
            with self.subTest(change='unrelated'):
                reconcile_platform_gaps(root, manifest, {'sample': repo})
                self.assertEqual(manifest['gaps'], [])
            (repo / 'feature.dart').write_text('gate changed')
            git(repo, 'commit', '-am', 'Change gate')
            source['commit'] = git(repo, 'rev-parse', 'HEAD')
            with self.subTest(change='basis'):
                reconcile_platform_gaps(root, manifest, {'sample': repo})
                self.assertEqual(len(manifest['gaps']), 1)

    def test_directory_link_to_ignored_files_is_rejected_before_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo, adapter = root / 'repo', root / 'adapter'
            new_repo(repo)
            adapter.mkdir()
            (repo / '.gitignore').write_text('/assets/\n')
            (repo / 'assets').mkdir()
            (repo / 'assets/image.png').write_bytes(png())
            (repo / 'fixtures').symlink_to('assets', target_is_directory=True)
            git(repo, 'add', '.')
            git(repo, 'commit', '-m', 'Fixture symlink')
            with self.assertRaisesRegex(ValueError, 'fixtures'):
                lock_source(repo, 'worktree', adapter)

    def test_partially_tracked_directory_link_cannot_drop_an_ignored_asset(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo, adapter = root / 'repo', root / 'adapter'
            new_repo(repo)
            adapter.mkdir()
            (repo / '.gitignore').write_text('/assets/current/images/\n')
            assets = repo / 'assets/current'
            assets.mkdir(parents=True)
            (assets / 'README').write_text('Source directory')
            (assets / 'images').mkdir()
            (assets / 'images/fixture.png').write_bytes(png())
            (repo / 'fixtures').symlink_to('assets', target_is_directory=True)
            git(repo, 'add', '.')
            git(repo, 'commit', '-m', 'Fixture link and visible readme')
            with self.assertRaisesRegex(ValueError, r'fixtures.*images/fixture.png'):
                lock_source(repo, 'worktree', adapter)

    def test_builtin_capture_cannot_claim_an_unverified_language(self):
        with tempfile.TemporaryDirectory() as folder:
            config = workspace_config(Path(folder))
            config['locale'] = 'en-US'
            for pilot in (True, False):
                with self.subTest(pilot=pilot), self.assertRaisesRegex(ValueError, 'zh-Hans'):
                    expand(config, ['ditmesh'], None, pilot=pilot)


class OutputIntegrityTest(unittest.TestCase):
    def test_publication_write_failure_leaves_both_entries_on_the_previous_run(self):
        from test_source_publication import PublicationTest

        fixture = PublicationTest()
        fixture.setUp()
        try:
            old, previous = fixture.make_run('previous', '2026-11-29T00:00:00+00:00')
            self.assertTrue(publish(old, fixture.output, previous, True))
            new, next_run = fixture.make_run('next', '2026-11-30T00:00:00+00:00')
            with patch('ui_atlas.render.write_json', side_effect=OSError('Write interrupted')):
                with self.assertRaisesRegex(OSError, 'interrupted'):
                    publish(new, fixture.output, next_run, True)
            self.assertEqual(read_json(fixture.output / 'latest-complete.json')['run_id'], 'previous')
            self.assertIn('runs/previous/index.html', (fixture.output / 'index.html').read_text())
        finally:
            fixture.doCleanups()

    def test_compare_marks_changed_capture_conditions_as_reference(self):
        item = job()
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            old, run = folder / 'old', folder / 'new'
            image = image_path(item)
            for root, color in [(old, (20, 40, 60)), (run, (80, 40, 60))]:
                path = root / image
                path.parent.mkdir(parents=True)
                path.write_bytes(png(color))
            before = item | receipt(item, image, 'before') | dict(size=[2, 3], sha256=sha_file(old / image))
            after = before | dict(conditions=['Signed in'], sha256=sha_file(run / image))
            with patch('ui_atlas.render.choose_baseline', return_value=('old', old, {item['key']: before}, False)):
                render_compare(run, {'jobs': [item]}, {'frames': {item['key']: after}}, folder, folder)
            self.assertEqual(read_json(run / 'compare/pairs.json')['pairs'][0]['status'], 'reference')

    def test_toxee_desktop_capture_targets_only_the_owned_window_id(self):
        adapter = Path(__file__).resolve().parents[1] / 'src/ui_atlas/data/adapters/toxee'
        result = subprocess.run([sys.executable, '-c', '''
from pathlib import Path
from unittest.mock import patch
from capture import Native
calls = []
def command(*args, **kwargs):
    calls.append(args)
    return {'bounds': '[0, 0, 402, 874]', 'sheet': 'present', 'window-id': '42'}.get(args[1], '')
with patch('capture.command', side_effect=command):
    Native('helper', 123, Path('.')).host_png()
assert any(line[:4] == ('helper', 'capture-window', '123', '42') for line in calls), calls
assert all(not any(str(arg).startswith('-R') for arg in line) for line in calls), calls
'''], cwd=adapter, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
