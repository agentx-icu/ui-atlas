from contextlib import nullcontext
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch


ADAPTER = Path(__file__).resolve().parents[1] / 'src/ui_atlas/data/adapters/toxee'
with patch.object(sys, 'path', [str(ADAPTER), *sys.path]):
    import media


def label(text, x, y):
    return {'label': text, 'x': x, 'y': y}


class ToxeeNativePickerTest(unittest.TestCase):
    def capture(self, requested, *, no_catalog=False, obstruct_chat=False, active_search=False,
                labelled_navigation_cancel=False, chat_lines=None):
        jobs = [job | {'key': f"{job['scene']}/{job['frame']}"}
                for job in media.definitions() if job['platform'] == 'ios'
                and (job['scene'], job['frame']) in requested]
        if len(jobs) != len(requested):
            raise AssertionError('Unknown test scenes')
        rows = []
        driver, ui, native = Mock(), Mock(), Mock()
        driver.ios_app.return_value = nullcontext((ui, 'isolated-simulator', 'iOS', None))
        driver.native_focus.return_value = nullcontext()
        driver.Native.return_value = native
        driver.provision_seed.return_value = {'peer': 'isolated-contact'}
        driver.size_of.return_value = [1206, 2622]
        ui.visible.return_value = False
        ui.contains_text.return_value = True
        ui.call.return_value = {'ok': True, 'physicalInset': 724}
        ui.stable_png.return_value = b'validated app content'
        screen = 'phone'

        def screenshot(*args):
            if 'screenshot' in args:
                args[-1].write_bytes(screen.encode())
            return '/Applications/Xcode.app/Contents/Developer'

        def labels(path):
            current = path.read_text()
            search = label('搜索', .18, .19)
            return {
                'phone': [label(media.FAILED_TEXT, .48, .41), label('失败 · 重试', .63, .47),
                          *(chat_lines if chat_lines is not None else
                            [label(line, .42, .53 + .025 * i) for i, line in enumerate(media.DRAFT.splitlines())])],
                'my-files': [label('我的iPhone', .5, .126), label('Toxee', .175, .363)]
                + ([label('取消', .88, .126), search] if labelled_navigation_cancel else []),
                'files-search': [label('搜索', .23, .135), label('取消', .88, .135)],
                'toxee-files': [label('Toxee', .5, .126), search]
                + ([] if no_catalog else [label('AtlasDocuments', .50, .36)]),
                'atlas-files': [label('AtlasDocuments', .5, .126), search, label('AtlasRoute.txt', .18, .36)],
            }[current]

        def native_button(labels, names, **_):
            return next((row for row in labels if row['label'] in names), None)

        def click(point):
            nonlocal screen
            if screen == 'files-search':
                screen = 'my-files'
            elif point['x'] > .7 and point['y'] < .23:
                screen = 'phone'
            elif screen == 'my-files':
                screen = 'toxee-files'
            elif screen == 'toxee-files':
                screen = 'atlas-files'
            elif screen == 'atlas-files':
                screen = 'phone'

        def open_picker(*_, **__):
            nonlocal screen
            screen = 'files-search' if active_search else 'my-files'

        def open_chat(*_):
            if obstruct_chat:
                open_picker()

        def wait(probe, name, _seconds):
            if value := probe():
                return value
            raise RuntimeError(f'Timed out waiting for {name}')

        driver.command.side_effect = screenshot
        driver.wait_for.side_effect = wait
        native.labels.side_effect = labels
        native.button.side_effect = native_button
        native.click.side_effect = click
        ui.tap_at_key.side_effect = open_picker
        facts = {'commit': 'a' * 40, 'ui_kernel_sha256': 'b' * 64}
        history = {'renderMessages': [{'text': media.FAILED_TEXT, 'status': 3}],
                   'messages': [{'fileName': media.FILE_NAME, 'isPending': True, 'isReceived': False}]}
        with TemporaryDirectory() as directory:
            scratch = Path(directory)
            request = {'device': 'owned-sim', 'source': scratch, 'output': scratch / 'out', 'jobs': jobs}
            with patch.object(media, 'open_files'), patch.object(media, 'home_open', side_effect=open_chat), \
                    patch.object(media, 'read_history', return_value=history), patch.object(media.time, 'sleep'):
                try:
                    media.capture_media(driver, request, scratch / 'Toxee.app', 'bundle', '1.0', facts, rows, scratch)
                except RuntimeError as error:
                    return rows, screen, str(error)
        return rows, screen, ''

    def test_open_picker_detects_current_local_directory_without_footer_tabs(self):
        rows, screen, error = self.capture({('toxee-media-picker', 'main'), ('toxee-media-picked', 'queued')})
        self.assertEqual(error, '')
        self.assertEqual({row['key'] for row in rows}, {'toxee-media-picker/main', 'toxee-media-picked/queued'})
        self.assertEqual(screen, 'phone')

    def test_folder_failure_closes_native_sheet_before_next_route(self):
        _, screen, error = self.capture({('toxee-media-picker', 'main')}, no_catalog=True)
        self.assertEqual(screen, 'phone')
        self.assertIn('AtlasDocuments', error)

    def test_active_files_search_is_cancelled_before_folder_navigation(self):
        rows, screen, error = self.capture({('toxee-media-picker', 'main')}, active_search=True)
        self.assertEqual(error, '')
        self.assertEqual([row['key'] for row in rows], ['toxee-media-picker/main'])
        self.assertEqual(screen, 'phone')

    def test_navigation_cancel_above_inactive_search_does_not_close_the_picker(self):
        rows, screen, error = self.capture({('toxee-media-picker', 'main')},
                                           labelled_navigation_cancel=True)
        self.assertEqual(error, '')
        self.assertEqual([row['key'] for row in rows], ['toxee-media-picker/main'])
        self.assertEqual(screen, 'phone')

    def test_system_chat_shot_rejects_picker_overlay_despite_flutter_and_keyboard_checks(self):
        rows, _, error = self.capture({('toxee-chat-states', 'main')}, obstruct_chat=True)
        self.assertEqual(rows, [])
        self.assertIn('native iOS light chat', error)

    def test_native_chat_with_original_message_and_draft_passes(self):
        rows, _, error = self.capture({('toxee-chat-states', 'main')})
        self.assertEqual(error, '')
        self.assertTrue(rows[0]['checks']['foregroundChatVerified'])

    def test_native_chat_accepts_lower_wrapped_draft_above_actual_keyboard(self):
        first, second = media.DRAFT.splitlines()
        rows, _, error = self.capture({('toxee-chat-states', 'main')}, chat_lines=[
            label(second, .49, .677), label(first[:6], .25, .639), label(first[6:], .25, .660),
        ])
        self.assertEqual(error, '')
        self.assertTrue(rows[0]['checks']['foregroundChatVerified'])

    def test_native_chat_rejects_draft_evidence_below_actual_keyboard_top(self):
        first, second = media.DRAFT.splitlines()
        rows, _, error = self.capture({('toxee-chat-states', 'main')}, chat_lines=[
            label(first, .32, .675), label(second, .32, .75),
        ])
        self.assertEqual(rows, [])
        self.assertIn('native iOS light chat', error)
