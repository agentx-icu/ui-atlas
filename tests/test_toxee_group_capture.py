import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock, patch


ADAPTER = Path(__file__).resolve().parents[1] / 'src/ui_atlas/data/adapters/toxee/group.py'
SPEC = importlib.util.spec_from_file_location('atlas_toxee_group', ADAPTER)
GROUP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GROUP)


class GroupCaptureIsolationTests(unittest.TestCase):
    def test_toolbar_and_draft_are_captured_without_prior_queued_messages(self):
        cases = ('card-queued', 'location-queued', 'toolbar', 'quote-composer', 'quote-draft')
        jobs = [dict(platform='macos', group_capture=case) for case in cases]
        source = Path('/owned-source')
        with patch.object(GROUP, 'capture_group') as capture_group, \
                patch.object(GROUP, 'build_group') as build_group:
            GROUP.run_groups(Mock(), {'jobs': jobs, 'source': str(source)}, [])

        batches = capture_group.call_args_list
        self.assertEqual([[job['group_capture'] for job in batch.args[2]] for batch in batches],
                         [['toolbar', 'quote-composer', 'quote-draft'], ['card-queued', 'location-queued']])
        self.assertNotEqual(batches[0].args[4], batches[1].args[4])
        self.assertIs(batches[0].kwargs['ready_build'], batches[1].kwargs['ready_build'])
        build_group.assert_called_once()

    def test_missing_composer_evidence_does_not_skip_attachment_captures(self):
        jobs = [dict(platform='ios', group_capture=case) for case in ('toolbar', 'location-queued')]
        with patch.object(GROUP, 'capture_group', side_effect=(RuntimeError('toolbar assertion'), None)) as capture_group, \
                patch.object(GROUP, 'build_group'):
            with self.assertRaisesRegex(RuntimeError, 'composer: toolbar assertion'):
                GROUP.run_groups(Mock(), {'jobs': jobs}, [])
        self.assertEqual(capture_group.call_args_list[1].args[2], [jobs[1]])
