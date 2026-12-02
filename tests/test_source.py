import subprocess
import tempfile
import unittest
from pathlib import Path

from ui_atlas.source import isolated_checkout, lock_source


class WorktreeInputsTest(unittest.TestCase):
    def test_staged_unstaged_and_untracked_changes_lock_independently(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo, adapter = root / "source", root / "adapter"
            repo.mkdir()
            adapter.mkdir()
            git = ["git", "-C", str(repo)]

            def command(*args):
                subprocess.run([*git, *args], capture_output=True, check=True)

            command("init", "-b", "main")
            (repo / "tracked").write_text("remote")
            command("add", "tracked")
            command("-c", "user.name=Sample", "-c", "user.email=test@example.invalid", "commit", "-m", "Initial")
            (repo / "tracked").write_text("stage")
            command("add", "tracked")
            (repo / "tracked").write_text("work")
            (repo / "untracked").write_text("fixture")
            record, inputs = lock_source(repo, "worktree", adapter)
            copy = root / "checkout"
            isolated_checkout(repo, copy, record, inputs)
            self.assertEqual((copy / "tracked").read_text(), "work")
            self.assertEqual((copy / "untracked").read_text(), "fixture")
            command("add", "tracked")
            self.assertNotEqual(lock_source(repo, "worktree", adapter)[0]["fingerprint"], record["fingerprint"])
            (repo / "untracked").write_text("changed")
            with self.assertRaises(ValueError):
                isolated_checkout(repo, root / "another", record, inputs)

    def test_resume_rejection_preserves_original_run_evidence(self):
        from ui_atlas.model import read_json
        from ui_atlas.runner import execute

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "source"
            adapter = root / "adapter"
            run = root / "run"
            for path in (repo, adapter, run):
                path.mkdir()
            git = ["git", "-C", str(repo)]
            fixture = repo / "build-input"
            fixture.write_text("original")
            for args in (["init", "-b", "main"], ["add", "."],
                         ["-c", "user.name=Example", "-c", "user.email=test@example.invalid",
                          "commit", "-m", "Initial"]):
                subprocess.run([*git, *args], check=True, capture_output=True)
            record, _ = lock_source(repo, "worktree", adapter)
            manifest = dict(run_id="run", scope_apps=["sample"], version_mode="worktree",
                            sources={"sample": record}, errors=[], resources=[], jobs=[], frames={})
            config = {"apps": {"sample": {"path": str(repo), "adapter": str(adapter), "input_files": []}}}
            fixture.write_text("changed")
            with self.assertRaisesRegex(ValueError, "输入已变化"):
                execute(run, manifest, config, resume=True)
            self.assertEqual(manifest["errors"], [])
            self.assertEqual(read_json(run / "resume-rejected.json")["run_id"], "run")
