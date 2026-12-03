import base64
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_contract import png
from ui_atlas.model import image_path, normalized_jobs, read_json, write_json
from ui_atlas.runner import execute, import_shard, pending_jobs, process_identity
from ui_atlas.source import adapter_hash


class ShardImportTest(unittest.TestCase):
    def test_resume_repeats_linked_action_frames_from_one_attempt(self):
        spec = dict(scene='form', platform='macos', title='Form', entry='Open', expected=['visible'])
        jobs = normalized_jobs('sample', [
            spec | dict(frame='trigger', next_action='open', next_action_evidence='result'),
            spec | dict(frame='result', next_action='finish', next_action_evidence='confirmation'),
            spec | dict(frame='confirmation'),
            spec | dict(frame='unrelated'),
        ])
        trigger, result, confirmation, unrelated = [job['key'] for job in jobs]
        frames = {key: {'capture_attempt': 1} for key in (trigger, result, unrelated)}
        self.assertEqual([job['key'] for job in pending_jobs(jobs, frames)], [trigger, result, confirmation])
        frames[confirmation] = {'capture_attempt': 2}
        self.assertEqual([job['key'] for job in pending_jobs(jobs, frames)], [trigger, result, confirmation])
        frames[confirmation] = {'capture_attempt': 1}
        self.assertEqual(pending_jobs(jobs, frames), [])

    def test_bad_receipt_rows_do_not_discard_later_approved_frames(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stage, output = root / 'stage', root / 'run'
            jobs = normalized_jobs('sample', [dict(scene='form', platform='macos', frame=frame,
                                   title='Form', entry='Open', expected=['visible'])
                                   for frame in ('bad-path', 'duplicate', 'missing', 'saved')])
            bad_path, duplicate, missing, saved = jobs
            image = stage / image_path(saved)
            image.parent.mkdir(parents=True)
            image.write_bytes(png())
            write_json(stage / 'evidence/sample-macos.json', [
                {'key': bad_path['key'], 'image': '../unapproved.png'},
                {'key': duplicate['key'], 'image': image_path(duplicate)},
                {'key': duplicate['key'], 'image': image_path(duplicate)},
                {'key': missing['key'], 'image': image_path(missing)},
                {'key': saved['key'], 'image': image_path(saved)},
            ])
            manifest = {'frames': {}, 'sources': {'sample': {'fingerprint': 'source'}}}
            count, errors = import_shard(output, manifest, jobs, stage, attempt=1)
            self.assertEqual(count, 1)
            self.assertEqual(set(manifest['frames']), {saved['key']})
            self.assertEqual((output / image_path(saved)).read_bytes(), image.read_bytes())
            self.assertEqual({row['key'] for row in errors}, {job['key'] for job in jobs[:-1]})
            self.assertEqual(read_json(output / 'evidence/sample-macos.json'), list(manifest['frames'].values()))

    def test_interruption_during_import_preserves_the_completed_receipt_for_resume(self):
        self.check_resume_after_import_interruption(invalid_receipt=False)

    def test_resume_retries_when_a_successful_driver_left_an_invalid_receipt(self):
        self.check_resume_after_import_interruption(invalid_receipt=True)

    def check_resume_after_import_interruption(self, *, invalid_receipt):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Path(folder).resolve()
            root, adapter = workspace / 'run', workspace / 'adapter'
            adapter.mkdir()
            (adapter / 'capture.py').touch()
            job, = normalized_jobs('sample', [dict(scene='form', platform='macos', frame='main',
                                                    title='Form', entry='Open', expected=['visible'])])
            commit = 'a' * 40
            manifest = dict(run_id='run', scope='subset', scope_apps=['sample'], version_mode='worktree',
                            frames={}, sources={}, errors=[], attempts=[], resources=[], gaps=[], jobs=[job])
            source = dict(mode='worktree', commit=commit, fingerprint='source', adapter_sha256=adapter_hash(adapter))
            config = dict(workspace=str(workspace), locale='zh-Hans', timeout=5, apps={
                'sample': dict(path=str(workspace / 'repo'), adapter=str(adapter))})

            attempts = 0

            def driver(_root, _manifest, command, _log, _timeout):
                nonlocal attempts
                attempts += 1
                request = read_json(Path(command[-1]))
                stage = Path(request['output'])
                relative = image_path(job)
                image = stage / relative
                image.parent.mkdir(parents=True)
                image.write_bytes(png())
                evidence = [dict(key=job['key'], image=relative,
                    layer='flutter-content', caption='Form', steps=['Open'], observed=['visible'],
                    conditions=['Fixture'], device='Mac', runtime='macOS', logical_size=[2, 3], build=commit)]
                if invalid_receipt and attempts == 1:
                    evidence.append({'key': 'unexpected-frame'})
                write_json(stage / 'evidence/sample-macos.json', evidence)

            with (
                patch('ui_atlas.runner.freeze', side_effect=lambda *_: ({'sample': (source, None)}, [])),
                patch('ui_atlas.runner.isolated_checkout', return_value=[]),
                patch('ui_atlas.runner.capture_driver', side_effect=driver) as capture,
            ):
                with patch('ui_atlas.runner.import_shard', side_effect=KeyboardInterrupt):
                    execute(root, manifest, config)
                stage = root / '.work/sample/macos'
                self.assertTrue((stage / 'evidence/sample-macos.json').is_file())
                self.assertTrue((stage / image_path(job)).is_file())
                execute(root, manifest, config, resume=True)
            self.assertEqual(capture.call_count, 2 if invalid_receipt else 1)
            self.assertEqual(manifest['attempts'][0]['status'], 'failed' if invalid_receipt else 'recovered')
            if invalid_receipt:
                self.assertEqual(manifest['attempts'][0]['frame_errors'][0]['key'], 'unexpected-frame')
                self.assertEqual(manifest['attempts'][1]['status'], 'finished')
            self.assertIn(job['key'], manifest['frames'])
            self.assertFalse((root / '.work').exists())


class ResumeCheckpointTest(unittest.TestCase):
    def start_interrupted_run(self, root):
        repo, adapter = root / "app", root / "adapter"
        repo.mkdir()
        adapter.mkdir()
        (repo / "build-input").write_text("original")
        for args in (("init", "-b", "main"), ("add", "."), ("commit", "-m", "initial")):
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=Atlas",
                            "-c", "user.email=atlas@example.invalid", *args],
                           check=True, capture_output=True)
        write_json(root / "ui-atlas.json", {"apps": {"sample": {"path": "app", "adapter": "adapter"}}})
        write_json(adapter / "scenes.json", [dict(scene="form", title="Form", platform="macos",
                   frame="main", entry="Open the form", expected=["shown"])])
        (adapter / "capture.py").write_text(f"""
import base64
import json
import os
import sys
import time
from pathlib import Path

request = json.loads(Path(sys.argv[1]).read_text())
stage, workspace = Path(request['output']), Path(request['workspace'])
relative = 'images/sample/macos/form/main.png'
image = stage / relative
image.parent.mkdir(parents=True)
image.write_bytes(base64.b64decode({base64.b64encode(png()).decode()!r}))
receipt = stage / 'evidence/sample-macos.json'
receipt.parent.mkdir()
receipt.write_text(json.dumps([dict(key=request['jobs'][0]['key'], image=relative,
    caption='Form visible', layer='flutter-content', observed=['shown'], conditions=['fixture'],
    steps=['Open the form'], device='test', runtime='test', logical_size=[2, 3],
    build=request['source_record']['commit'][:12], captured_at='2026-12-01T01:00:00+00:00')]))
marker = workspace / 'driver-attempts'
if marker.exists():
    marker.write_text('2')
else:
    (workspace / 'driver-pid').write_text(str(os.getpid()))
    marker.write_text('1')
    time.sleep(45)
""")
        command = [sys.executable, "-m", "ui_atlas.cli"]
        workspace = ["--workspace", str(root)]
        # This macOS fixture does not need the host's iOS runtime probe.
        tools = root / "bin"
        tools.mkdir()
        xcrun = tools / "xcrun"
        xcrun.write_text("#!/bin/sh\nexit 1\n")
        xcrun.chmod(0o755)
        env = {**os.environ, "PATH": os.pathsep.join((str(tools), os.environ.get("PATH", os.defpath)))}
        owner_log = root / "owner.log"
        with owner_log.open("w") as output:
            owner = subprocess.Popen([*command, "run", *workspace, "--source", "worktree"],
                                     stdout=output, stderr=subprocess.STDOUT, env=env)
        self.addCleanup(self.stop, owner.pid, owner)
        marker = root / "driver-attempts"
        deadline = time.monotonic() + 15
        while not marker.exists() and owner.poll() is None and time.monotonic() < deadline:
            time.sleep(0.03)
        if not marker.is_file():
            self.fail(f"driver failed to write staged evidence (CLI exit: {owner.poll()})\n{owner_log.read_text()}")
        self.addCleanup(self.stop, int((root / "driver-pid").read_text()))
        run = next((root / "ui-atlas-output/runs").iterdir())
        self.assertTrue((run / ".work/sample/macos/evidence/sample-macos.json").is_file())
        self.assertEqual(read_json(run / "manifest.json")["frames"], {})
        owner.kill()
        owner.wait(timeout=5)
        return run, repo, [*command, "resume", run.name, *workspace]

    @staticmethod
    def stop(pid, process=None):
        if (process and process.poll() is not None) or not process_identity(pid):
            return
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        if process:
            process.wait(timeout=5)

    def test_recovers_staged_original_but_retries_a_driver_without_proven_success(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            run, _, command = self.start_interrupted_run(root)
            result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((root / "driver-attempts").read_text(), "2")
            receipt = next(iter(read_json(run / "manifest.json")["frames"].values()))
            self.assertEqual(receipt["captured_at"], "2026-12-01T01:00:00+00:00")
            self.assertFalse((run / ".work").exists())

    def test_rejected_resume_preserves_staged_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            run, repo, command = self.start_interrupted_run(root)
            (repo / "build-input").write_text("changed")
            result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertTrue((run / ".work/sample/macos/evidence/sample-macos.json").is_file())
            self.assertEqual(read_json(run / "manifest.json")["frames"], {})

    def test_stale_staged_source_cannot_be_adopted(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            run, _, command = self.start_interrupted_run(root)
            request = run / ".work/sample/macos/request.json"
            contents = read_json(request)
            contents["source_record"]["fingerprint"] = "changed"
            write_json(request, contents)
            result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((root / "driver-attempts").read_text(), "2")
            attempt = read_json(run / "manifest.json")["attempts"][0]
            self.assertIn("锁定计划不一致", attempt["recovery_error"])

    def test_malformed_input_map_is_recorded_and_capture_can_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            run, _, command = self.start_interrupted_run(root)
            request = run / ".work/sample/macos/request.json"
            write_json(request, read_json(request) | {"input_files": []})
            result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((root / "driver-attempts").read_text(), "2")
            attempt = read_json(run / "manifest.json")["attempts"][0]
            self.assertIn("外部输入副本", attempt["recovery_error"])

    def test_explicit_cleanup_removes_checkout_and_keeps_resumable_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            run, _, command = self.start_interrupted_run(root)
            clean = subprocess.run(["cleanup" if arg == "resume" else arg for arg in command],
                                   capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(clean.returncode, 0, clean.stderr)
            self.assertFalse((run / ".work/sample/source").exists())
            self.assertTrue((run / ".work/sample/macos/evidence/sample-macos.json").is_file())
            self.assertTrue((run / ".work/sample/macos/images/sample/macos/form/main.png").is_file())
            result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((root / "driver-attempts").read_text(), "2")
            self.assertFalse((run / ".work").exists())
