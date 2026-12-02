import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ADAPTER = Path(__file__).resolve().parents[1] / "src/ui_atlas/data/adapters/toxee"


class ToxeeAccountRecoveryTest(unittest.TestCase):
    def test_profile_resolution_accepts_only_the_owned_native_account_profile(self):
        self.assertTrue((ADAPTER / "account_recheck.py").is_file(), "the profile guard is not implemented")
        with tempfile.TemporaryDirectory() as name:
            completed = subprocess.run(
                ["python3", "-c", """
from pathlib import Path
from account_recheck import owned_profile
import sys
root = Path(sys.argv[1])
directory = root / 'owned/Library/Application Support/tox/AB'
directory.mkdir(parents=True)
profile = directory / 'tox_profile.tox'
profile.write_bytes(b'isolated fixture')
foreign = root / 'unrelated'
foreign.mkdir()
(foreign / 'tox_profile.tox').write_bytes(b'untouched')
link = root / 'owned/profile-symlink'
link.symlink_to(foreign, target_is_directory=True)
assert owned_profile(root / 'owned', directory) == profile.resolve()
for candidate in (foreign, link):
    try:
        owned_profile(root / 'owned', candidate)
    except ValueError:
        continue
    raise AssertionError('an unsafe profile would be touched')
""", name],
                cwd=ADAPTER,
                capture_output=True,
                text=True,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_group_share_and_quote_draft_are_native_group_routes(self):
        scenes = json.loads((ADAPTER / "scenes-current.json").read_text())
        supplements = json.loads((ADAPTER / "group-scenes.json").read_text())
        share = [row for row in scenes if row["scene"] == "toxee-group-share"]
        draft = [row for row in supplements if row["scene"] == "toxee-group-chat" and row["frame"] == "draft"]
        self.assertEqual({row["platform"] for row in draft}, {"ios", "macos"})
        self.assertTrue(all(row.get("group_capture") == "toolbar" for row in share))
        self.assertTrue(all("group-draft-unsent" in row.get("expected", []) for row in draft))

    def test_credentials_and_group_limit_have_negative_state_assertions(self):
        source_file = ADAPTER / "local-controls-scenes.json"
        rows = json.loads(source_file.read_text()) if source_file.exists() else []
        found = {(row["scene"], row["frame"]) for row in rows if row.get("expected")}
        self.assertTrue({
            ("toxee-account-safety", "password-empty"),
            ("toxee-account-safety", "password-error"),
            ("toxee-group-entry", "password-limit"),
        }.issubset(found))

    def test_backup_retry_preserves_both_distinct_historical_states(self):
        source_file = ADAPTER / "backup-recheck-scenes.json"
        rows = json.loads(source_file.read_text()) if source_file.exists() else []
        actual = {(row["frame"], row["layer"]) for row in rows}
        self.assertEqual(actual, {
            ("keep-copy-retry", "flutter-content"),
            ("new-encrypted-target", "system-screen"),
        })

    def test_native_import_uses_type_marker_when_ios_ocr_merges_two_names(self):
        completed = subprocess.run(
            ["python3", "-c", """
from account_recheck import files_fixture_items
def label(value, x, y):
    return dict(label=value, x=x, y=y)
zip_icon = label('ZIP', .18, .33)
tox_icon = label('TOX', .5, .33)
merged = label('AtlasAccount.zi Atlaslaentity.tox', .34, .36)
assert files_fixture_items([zip_icon, tox_icon, merged]) == (tox_icon, zip_icon)
assert files_fixture_items([zip_icon, tox_icon]) is None
"""],
            cwd=ADAPTER, capture_output=True, text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_ios_public_key_uses_wait_for_native_request_projection(self):
        rows = json.loads((ADAPTER / "scenes-current.json").read_text())
        job = next(row for row in rows if row["scene"] == "toxee-request-key" and row["platform"] == "ios")
        self.assertEqual(job["phase"], "local-controls")
        self.assertEqual(job["expected"], ["pending-applicant-visible", "selectable-public-key", "full-address-guidance"])


if __name__ == "__main__":
    unittest.main()
