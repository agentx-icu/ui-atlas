from contextlib import nullcontext
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch


ADAPTER = Path(__file__).resolve().parents[1] / 'src/ui_atlas/data/adapters/toxee'
with patch.object(sys, 'path', [str(ADAPTER), *sys.path]):
    import capture
    import media


def label(text, x, y):
    return {'label': text, 'x': x, 'y': y}


class ToxeeNativePickerTest(unittest.TestCase):
    def capture(self, requested, *, no_catalog=False, obstruct_chat=False, active_search=False,
                labelled_navigation_cancel=False, chat_lines=None, events=None, slow_open=False,
                fail_chat_after_files=False, no_panel=False, browse_direct_to_app=False,
                slow_folder_items=False, native_cover_without_ocr=False, content_ocr_only=False,
                permission_prompt=None, trace_keyboard=False):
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
        ui.call.return_value = {'ok': True, 'physicalInset': 724.0}
        ui.stable_png.return_value = b'validated app content'
        screen = 'phone'
        covered = False
        now = 0
        events = [] if events is None else events
        theme = 'light'
        physical_inset = 0
        closing_polls = 0

        def setting(key, value):
            nonlocal theme
            if key == 'themeMode':
                theme = value
                events.append(f'theme:{theme}')

        def hide_keyboard():
            nonlocal closing_polls
            if physical_inset:
                events.append(f'unfocus:{theme}')
                closing_polls = 2

        def app_content():
            events.append(f'content:{theme}:{physical_inset}')
            return b'validated Flutter content'

        def screenshot(*args):
            if 'screenshot' in args:
                args[-1].write_bytes(screen.encode())
            elif args[0] == 'sips':
                self.assertEqual(args[1:7], ('-c', '1688', '1206', '--cropOffset', '210', '0'))
                args[-1].write_text('chat-crop')
            elif args[:3] == ('xcrun', 'simctl', 'ui'):
                events.append(f'system:{args[-1]}')
            return '/Applications/Xcode.app/Contents/Developer'

        def labels(path):
            nonlocal screen, now
            current = path.read_text()
            events.append(f'ocr:{current}')
            if slow_folder_items:
                now += 1
            if current == 'presenting':
                screen = 'my-files'
                now += 27
                current = 'phone'
            elif current in ('toxee-loading', 'atlas-loading'):
                screen = current.replace('loading', 'files')
            search = label('搜索', .18, .19)
            return {
                'phone': ([] if content_ocr_only else [label(media.FAILED_TEXT, .48, .41), label('失败 · 重试', .63, .47)])
                + [*(chat_lines if chat_lines is not None else
                            [label(line, .42, .53 + .025 * i) for i, line in enumerate(media.DRAFT.splitlines())])],
                'chat-crop': [label(media.FAILED_TEXT, .48, .48),
                              *(label(line, .42, .7 + .04 * i) for i, line in enumerate(media.DRAFT.splitlines()))],
                'my-files': [label('我的iPhone', .5, .126), label('Toxee', .175, .363)]
                + ([label('取消', .88, .126), search] if labelled_navigation_cancel else []),
                'recents': [label('最近项目', .5, .126), label('浏览', .71, .95)],
                'system-permission': [label(permission_prompt or '', .50, .41), label("Don't Allow", .25, .60)],
                'files-search': [label('搜索', .23, .135), label('取消', .88, .135)],
                'toxee-files': [label('Toxee', .5, .126), search]
                + ([] if no_catalog else [label('AtlasDocuments', .50, .36)]),
                'toxee-loading': [label('Toxee', .50, .126), label('浏览', .71, .95)],
                'atlas-files': [label('AtlasDocuments', .5, .126), search, label('AtlasRoute.txt', .18, .36)],
                'atlas-loading': [label('AtlasDocuments', .5, .126), label('浏览', .71, .95)],
            }[current]

        def native_button(labels, names, **_):
            return next((row for row in labels if row['label'] in names), None)

        def click(point):
            nonlocal screen
            if screen == 'system-permission':
                events.append('deny-system-permission')
                screen = 'my-files'
            elif screen == 'files-search':
                screen = 'my-files'
            elif screen == 'recents' and point['y'] > .85:
                screen = 'toxee-files'
            elif point['x'] > .7 and point['y'] < .23:
                screen = 'phone'
            elif screen == 'my-files':
                screen = 'toxee-loading' if slow_folder_items else 'toxee-files'
            elif screen == 'toxee-files':
                screen = ('phone' if point['y'] > .85 else
                          'atlas-loading' if slow_folder_items else 'atlas-files')
            elif screen == 'atlas-files':
                screen = 'phone'

        def open_picker(*_, **__):
            nonlocal screen, covered
            events.append('tap-picker')
            covered = native_cover_without_ocr
            screen = ('system-permission' if permission_prompt else 'phone' if no_panel else 'presenting' if slow_open else
                      'files-search' if active_search else 'recents' if browse_direct_to_app else 'my-files')

        def probe_tool(tool, **arguments):
            nonlocal closing_polls, physical_inset
            if trace_keyboard and tool == 'ext.ui_atlas.mediaKeyboard':
                if arguments.get('show') == 'true':
                    physical_inset = 724
                    events.append(f'show:{theme}')
                if closing_polls:
                    closing_polls -= 1
                    if not closing_polls:
                        physical_inset = 0
                    events.append(f'closing-inset:{physical_inset}')
                return {'ok': True, 'physicalInset': physical_inset}
            if permission_prompt and tool == 'ext.mcp.toolkit.l3_native_cover_probe':
                return {'ok': True, 'supported': True, 'presented': screen not in ('phone', 'system-permission')}
            if (native_cover_without_ocr or content_ocr_only) and tool == 'ext.mcp.toolkit.l3_native_cover_probe':
                return {'ok': True, 'supported': True, 'presented': covered}
            return {'ok': True, 'physicalInset': 724.0}

        def run_tool(tool, **_):
            nonlocal covered
            if tool == 'l3_native_cover_dismiss':
                events.append('dismiss-native-cover')
                covered = False
            return {'ok': True}

        def open_chat(*_):
            events.append('chat')
            if fail_chat_after_files and 'files' in events:
                raise RuntimeError('attachment route still blocks the real chat')
            if obstruct_chat:
                open_picker()

        def wait(probe, name, seconds):
            if slow_open and name == 'native iOS Files sheet':
                with patch.object(capture.time, 'monotonic', lambda: now):
                    return capture.wait_for(probe, name, seconds)
            if slow_folder_items and name == 'native Files action toward AtlasDocuments':
                with patch.object(capture.time, 'monotonic', lambda: now):
                    return capture.wait_for(probe, name, seconds)
            if value := probe():
                return value
            if trace_keyboard:
                if value := probe():
                    return value
            if permission_prompt and name == 'native iOS Files sheet' and screen == 'my-files':
                if value := probe():
                    return value
            raise RuntimeError(f'Timed out waiting for {name}')

        driver.command.side_effect = screenshot
        driver.wait_for.side_effect = wait
        native.labels.side_effect = labels
        native.button.side_effect = native_button
        native.click.side_effect = click
        ui.call.side_effect = probe_tool
        ui.l3.side_effect = run_tool
        ui.tap_at_key.side_effect = open_picker
        if trace_keyboard:
            ui.setting.side_effect = setting
            ui.hide_keyboard.side_effect = hide_keyboard
            ui.png.side_effect = app_content
        facts = {'commit': 'a' * 40, 'ui_kernel_sha256': 'b' * 64}
        history = {'renderMessages': [{'text': media.FAILED_TEXT, 'status': 3}],
                   'messages': [{'fileName': media.FILE_NAME, 'isPending': True, 'isReceived': False}]}
        with TemporaryDirectory() as directory:
            scratch = Path(directory)
            request = {'device': 'owned-sim', 'source': scratch, 'output': scratch / 'out', 'jobs': jobs}
            with patch.object(media, 'open_files', side_effect=lambda *_: events.append('files')), \
                    patch.object(media, 'home_open', side_effect=open_chat), \
                    patch.object(media, 'read_history', return_value=history), patch.object(media.time, 'sleep'):
                try:
                    media.capture_media(driver, request, scratch / 'Toxee.app', 'bundle', '1.0', facts, rows, scratch)
                except RuntimeError as error:
                    rejected = scratch / 'out/diagnostics/toxee-ios/media/rejected/native-chat-light.png'
                    if rejected.is_file():
                        events.append(f'rejected:{rejected.read_text()}')
                    return rows, screen, str(error)
                if content_ocr_only and rows:
                    events.append('published:' + (scratch / 'out' / rows[0]['image']).read_text())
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

    def test_files_waits_after_slow_first_capture_and_warms_the_native_recognizer(self):
        events = []
        rows, _, error = self.capture({('toxee-media-picker', 'main')}, slow_open=True, events=events)
        self.assertEqual(error, '')
        self.assertEqual([row['key'] for row in rows], ['toxee-media-picker/main'])
        self.assertEqual(events[:3], ['files', 'ocr:phone', 'tap-picker'])

    def test_failed_attachment_cannot_precede_and_block_required_chat(self):
        events = []
        rows, screen, error = self.capture({('toxee-chat-states', 'main'), ('toxee-media-picker', 'main')},
                                           events=events, no_catalog=True, fail_chat_after_files=True)
        self.assertEqual([row['key'] for row in rows], ['toxee-chat-states/main'])
        self.assertLess(events.index('chat'), events.index('files'))
        self.assertEqual(screen, 'phone')
        self.assertIn('AtlasDocuments', error)

    def test_picker_timeout_records_only_whitelisted_native_markers(self):
        rows, _, error = self.capture({('toxee-media-picker', 'main')}, no_panel=True)
        self.assertEqual(rows, [])
        self.assertIn('title=none, footer=none, search=inactive', error)
        self.assertNotIn(media.FAILED_TEXT, error)

    def test_browse_deep_links_into_toxee_without_a_local_location_list(self):
        rows, screen, error = self.capture({('toxee-media-picker', 'main')}, browse_direct_to_app=True)
        self.assertEqual(error, '')
        self.assertEqual([row['key'] for row in rows], ['toxee-media-picker/main'])
        self.assertEqual(screen, 'phone')

    def test_rejected_native_chat_keeps_capture_diagnostic_and_boolean_markers(self):
        events = []
        rows, _, error = self.capture({('toxee-chat-states', 'main')}, obstruct_chat=True, events=events)
        self.assertEqual(rows, [])
        self.assertIn('rejected:my-files', events)
        self.assertIn('layer=files', error)
        self.assertIn('keyboardTop=0.724', error)
        self.assertIn('failedText=false, draftFirst=false, draftSecond=false', error)

    def test_waits_for_current_folder_items_without_pressing_the_browse_footer(self):
        rows, _, error = self.capture({('toxee-media-picker', 'main')}, slow_folder_items=True)
        self.assertEqual(error, '')
        self.assertEqual([row['key'] for row in rows], ['toxee-media-picker/main'])

    def test_cleans_an_isolated_known_attachment_cover_without_requiring_ocr(self):
        events = []
        rows, _, error = self.capture({('toxee-media-picker', 'main')}, no_panel=True,
                                      native_cover_without_ocr=True, events=events)
        self.assertEqual(rows, [])
        self.assertIn('native iOS Files sheet', error)
        self.assertEqual(events.count('dismiss-native-cover'), 1)

    def test_chat_uses_production_open_hook_and_waits_for_exact_composer_binding(self):
        ui, driver = Mock(), Mock()
        peer = 'A' * 64
        bindings = iter(['B' * 64, peer.lower()])

        def query(tool, **_):
            if tool == 'ext.mcp.toolkit.l3_composer_send':
                return {'ok': True, 'seam': 'mobile', 'boundUserID': next(bindings), 'boundGroupID': None}
            return {'ok': True, 'supported': True, 'presented': False}

        def wait(probe, _label, _seconds):
            self.assertFalse(probe())
            return self.assertTrue(probe())

        ui.call.side_effect = query
        ui.skill.side_effect = AssertionError('fixed message widget type is unrelated to composer binding')
        driver.wait_for.side_effect = wait
        media.home_open(driver, ui, 'ios', {'peer': peer}, peer)
        ui.l3.assert_any_call('l3_open_chat', userId=peer)
        ui.require.assert_called_once_with(key='message_attachment_options_button')

    def test_crop_recovers_exact_chat_anchors_and_still_publishes_original_system_png(self):
        events = []
        rows, _, error = self.capture({('toxee-chat-states', 'main')}, content_ocr_only=True, events=events)
        self.assertEqual(error, '')
        self.assertEqual(rows[0]['checks']['foregroundChatOCR'], 'chat-content')
        self.assertIn('ocr:chat-crop', events)
        self.assertIn('published:phone', events)

    def test_system_permission_is_denied_even_without_an_app_native_cover(self):
        events = []
        rows, screen, error = self.capture({('toxee-media-picker', 'main')}, events=events,
                                           permission_prompt='Allow "Toxee" to use your microphone?')
        self.assertEqual(error, '')
        self.assertEqual([row['key'] for row in rows], ['toxee-media-picker/main'])
        self.assertEqual(events.count('deny-system-permission'), 1)
        self.assertEqual(screen, 'phone')

    def test_an_unrelated_system_permission_is_not_clicked(self):
        events = []
        rows, _, error = self.capture({('toxee-media-picker', 'main')}, events=events,
                                      permission_prompt='Allow "Other App" to use your microphone?')
        self.assertEqual(rows, [])
        self.assertIn('native iOS Files sheet', error)
        self.assertNotIn('deny-system-permission', events)

    def test_ios_waits_for_the_light_keyboard_to_close_before_switching_dark(self):
        events = []
        light, dark = 'toxee-chat-states', 'toxee-chat-failure-dark'
        rows, _, error = self.capture({(light, 'main'), (dark, 'without-system-keyboard'), (dark, 'main')},
                                      events=events, trace_keyboard=True)
        self.assertEqual(error, '')
        self.assertEqual([row['key'] for row in rows], [f'{light}/main', f'{dark}/without-system-keyboard', f'{dark}/main'])
        lifecycle = [event for event in events if event not in {'chat', 'content:light:0', 'ocr:phone'}]
        self.assertEqual(lifecycle[:8],
                         ['show:light', 'unfocus:light', 'closing-inset:724', 'closing-inset:0',
                          'theme:dark', 'system:dark', 'content:dark:0', 'show:dark'])

    def test_ios_dark_only_keeps_its_first_keyboard_session_for_the_dark_theme(self):
        events = []
        dark = 'toxee-chat-failure-dark'
        rows, _, error = self.capture({(dark, 'without-system-keyboard'), (dark, 'main')},
                                      events=events, trace_keyboard=True)
        self.assertEqual(error, '')
        self.assertEqual([row['key'] for row in rows], [f'{dark}/without-system-keyboard', f'{dark}/main'])
        self.assertEqual([event for event in events if event not in {'chat', 'content:light:0'}][:4],
                         ['theme:dark', 'system:dark', 'content:dark:0', 'show:dark'])

    def macos_chat(self, *, theme='dark', brightness=None, missing_text=()):
        driver, ui = Mock(), Mock()
        driver.macos_app.return_value = nullcontext((ui, 'owned-mac-app', 'macOS', None))
        driver.native_focus.return_value = nullcontext()
        driver.provision_seed.return_value = {'peer': 'isolated-contact'}
        driver.size_of.return_value = [1280, 800]
        scene = 'toxee-chat-failure-dark' if theme == 'dark' else 'toxee-chat-states'
        job = next(job for job in media.definitions() if job['platform'] == 'macos'
                   and job['scene'] == scene and job['frame'] == 'main')
        job = job | {'key': f'{scene}/main'}
        events, rows = [], []
        ui.visible.return_value = False
        ui.setting.side_effect = lambda key, value: events.append((key, value))
        ui.hide_keyboard.side_effect = lambda: events.append('unfocus')

        def live_composer(tool, **arguments):
            self.assertEqual(tool, 'ext.ui_atlas.mediaKeyboard')
            self.assertEqual(arguments['reportTheme'], 'true')
            self.assertNotIn('show', arguments)
            events.append('live-composer-theme')
            return {'ok': True, 'brightness': brightness or theme}

        def visible_text(text):
            if 'unfocus' in events:
                events.append(text)
                return text not in missing_text
            return True

        def stable_png():
            events.append('stable-png')
            if 'unfocus' not in events:
                raise RuntimeError('Flutter view did not settle before capture')
            return b'stable desktop chat'

        def wait(probe, name, _):
            result = probe()
            if not result:
                raise RuntimeError(f'Timed out waiting for {name}')
            return result

        ui.call.side_effect = live_composer
        ui.contains_text.side_effect = visible_text
        ui.stable_png.side_effect = stable_png
        driver.wait_for.side_effect = wait
        history = {'renderMessages': [{'text': media.FAILED_TEXT, 'status': 3}]}
        facts = {'commit': 'a' * 40, 'ui_kernel_sha256': 'b' * 64}
        with TemporaryDirectory() as directory:
            scratch = Path(directory)
            request = {'source': scratch, 'output': scratch / 'out', 'jobs': [job]}
            with patch.object(media, 'home_open'), patch.object(media, 'read_history', return_value=history), \
                    patch.object(media.time, 'sleep'):
                try:
                    media.capture_media(driver, request, scratch / 'Toxee.app', 'bundle', '1.0', facts, rows, scratch)
                except RuntimeError as error:
                    return rows, events, str(error)
        return rows, events, ''

    def test_macos_dark_unfocuses_then_verifies_the_live_draft_and_failure_before_capture(self):
        rows, events, error = self.macos_chat()
        self.assertEqual(error, '')
        self.assertEqual([row['key'] for row in rows], ['toxee-chat-failure-dark/main'])
        self.assertEqual(rows[0]['checks']['foregroundChatTheme'], 'dark')
        self.assertLess(events.index(('themeMode', 'dark')), events.index('unfocus'))
        for marker in ('live-composer-theme', *media.DRAFT.splitlines(), media.FAILED_TEXT, '失败 · 重试'):
            self.assertLess(events.index('unfocus'), events.index(marker))
            self.assertLess(events.index(marker), events.index('stable-png'))

    def test_macos_light_also_unfocuses_and_checks_the_live_light_theme_before_capture(self):
        rows, events, error = self.macos_chat(theme='light')
        self.assertEqual(error, '')
        self.assertEqual([row['key'] for row in rows], ['toxee-chat-states/main'])
        self.assertEqual(rows[0]['checks']['foregroundChatTheme'], 'light')
        self.assertLess(events.index('unfocus'), events.index('live-composer-theme'))
        self.assertLess(events.index('live-composer-theme'), events.index('stable-png'))
        self.assertLess(events.index('stable-png'), events.index(('themeMode', 'dark')))

    def test_macos_dark_rejects_the_wrong_live_theme_or_missing_draft_and_retry(self):
        retries = ('失败 · 重试', '失败·重试')
        for brightness, missing_text in (('light', ()), ('dark', media.DRAFT.splitlines()[1:]), ('dark', retries)):
            with self.subTest(brightness=brightness, missing_text=missing_text):
                rows, events, error = self.macos_chat(brightness=brightness, missing_text=missing_text)
                self.assertEqual(rows, [])
                self.assertIn('macOS dark', error)
                self.assertNotIn('stable-png', events)
