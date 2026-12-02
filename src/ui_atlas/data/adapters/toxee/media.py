"""Capture Toxee chat and document picker app states on isolated accounts."""

import base64
from contextlib import ExitStack, contextmanager, nullcontext
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid


HERE = Path(__file__).resolve().parent
DRAFT = '我补充了集合地点和路线。\n如果下雨，我们在车站见面。'
FAILED_TEXT = '八点在北门见。'
FILE_NAME = 'AtlasRoute.txt'
CONTENTS = b'Atlas fixture: meet at the north gate\n'
PICKER_BUTTON = 'chat_open_file_picker'
FAILURE_NOTICE = 'send-failure-notice'
FAILURE_GUIDANCE = '消息未发送。请在消息旁点「重试」。'
CHAT_COMPOSER_PROBE = 'ext.ui_atlas.mediaKeyboard'
IOS_FILES_LOCAL = {'我的iphone', 'onmyiphone', 'myiphone'}
IOS_FILES_TITLES = IOS_FILES_LOCAL | {'浏览', 'browse', '最近项目', 'recents', '下载', 'downloads',
                                     'toxee', 'atlasdocuments', 'atlasbackup'}
IOS_FILES_FOOTER = {'浏览', 'browse', '最近项目', 'recents'}
TRANSFER_FRAMES = {('toxee-media', 'controlled-progress'), ('toxee-media-picked', 'controlled-progress'),
                   ('toxee-media-picked', 'completed'), ('toxee-media-recovered', 'main'),
                   ('toxee-media-recovered-sent', 'controlled-progress'),
                   ('toxee-media-recovered-sent', 'completed')}


def definitions():
    return json.loads((HERE / 'media-scenes.json').read_text())


@contextmanager
def media_overlay(source, *, keyboard=True, transport=False):
    entry = source / 'lib' / 'main.dart'
    original = entry.read_bytes()
    hook = b'Future<void> main() async {'
    if original.count(hook) != 1:
        raise RuntimeError('Toxee media test hook insertion point changed')
    with ExitStack() as restore:
        digest = hashlib.sha256()

        def install(directory, name):
            payload = (HERE / (name + '.dart')).read_bytes()
            target = directory / ('atlas_' + name + '.dart')
            with target.open('xb') as stream:
                restore.callback(target.unlink, missing_ok=True)
                stream.write(payload)
            digest.update(payload)
            return target.name.encode('ascii')

        imports, calls = [], []
        if keyboard:
            imports.append(install(entry.parent, 'media_fixture'))
            calls.append(b'registerAtlasMediaFixture()')
        if transport:
            imports.append(install(entry.parent, 'media_transport_tool'))
            install(entry.parent, 'media_recovery_fixture')
            calls.append(b'registerAtlasMediaTransport()')
            service = source / 'third_party/tim2tox/dart/lib/service/ffi_chat_service.dart'
            original_service = service.read_bytes()
            typedef = b'typedef _init_c ='
            offer = b'? _ffi.sendFileTracked(instanceId, pto, pfp)'
            if original_service.count(typedef) != 1 or original_service.count(offer) != 1:
                raise RuntimeError('Toxee tracked transport fixture insertion point changed')
            part = install(service.parent, 'media_transport_fixture')
            restore.callback(service.write_bytes, original_service)
            service.write_bytes(original_service.replace(typedef, b"part '" + part + b"';\n\n" + typedef)
                                .replace(offer, b'? (_atlasMediaOffer(this, normalizedPeerId, filePath) '
                                         b'?? _ffi.sendFileTracked(instanceId, pto, pfp))'))
        restore.callback(entry.write_bytes, original)
        entry.write_bytes(b''.join(b"import '" + name + b"';\n" for name in imports) + original.replace(
            hook, hook + b''.join(b'\n  if (kDebugMode) ' + call + b';' for call in calls)))
        yield digest.hexdigest()


def read_history(ui, peer):
    return ui.call('ext.mcp.toolkit.l3_dump_state', isolateId=ui.isolate, userId=peer)


def ios_cover_state(ui):
    result = ui.call('ext.mcp.toolkit.l3_native_cover_probe', isolateId=ui.isolate)
    presented = result.get('presented')
    return presented if result.get('supported') is True and isinstance(presented, bool) else None


def home_open(driver, ui, platform, fixture, peer, for_self=False):
    if platform == 'ios':
        if ios_cover_state(ui) is True:
            raise RuntimeError('An iOS native cover still obscures the chat before navigation')
        ui.l3('l3_force_home_root', tab='chats')
        ui.l3('l3_open_chat', userId=peer)

        def bound_composer():
            state = ui.call('ext.mcp.toolkit.l3_composer_send', isolateId=ui.isolate, probe='true')
            bound = state.get('boundUserID')
            return (state.get('ok') is True and state.get('seam') == 'mobile' and not state.get('boundGroupID')
                    and isinstance(bound, str) and bound[:64].casefold() == peer[:64].casefold())

        driver.wait_for(bound_composer, 'real Toxee peer composer binding', 25)
        ui.hide_keyboard()
        ui.require(key='message_attachment_options_button')
        return
    if for_self:
        ui.l3('l3_force_home_root', tab='chats')
        ui.l3('l3_open_chat', userId=peer)
        ui.hide_keyboard()
    else:
        driver.seeded_route(ui, platform, fixture, [{'root': 'chats'}, {'open': 'peer'}])
    driver.wait_for(lambda: ui.skill('findByType', type='TencentCloudChatMessage').get('elements'),
                    'real Toxee chat', 18)


def open_files(driver, ui, platform, fixture, peer, for_self=False):
    home_open(driver, ui, platform, fixture, peer, for_self)
    open_files_from_chat(ui, platform)


def open_files_from_chat(ui, platform):
    if platform == 'ios':
        ui.tap_at_key('message_attachment_options_button', onstage=True)
        ui.tap(text='文件')
    else:
        # The additional desktop toolbar option may be exposed by tooltip or by
        # the rendered Material attachment glyph in this toolkit revision.
        if ui.visible(key='message_attachment_file_button'):
            ui.tap_at_key('message_attachment_file_button')
        if not ui.visible(key=PICKER_BUTTON):
            ui.tap(text=chr(0xe0b1))
    ui.require(key=PICKER_BUTTON)


def ocr_word(label):
    return ''.join(char for char in label.casefold() if char.isalnum())


def ios_files_title(rows):
    return next((row for row in rows if .28 < row['x'] < .72 and .085 < row['y'] < .18
                 and ocr_word(row['label']) in IOS_FILES_TITLES), None)


def ios_files_search_cancel(rows):
    search = next((row for row in rows if row['x'] < .55 and .085 < row['y'] < .23
                   and ocr_word(row['label']) in {'搜索', 'search'}), None)
    if search is None:
        return None
    # An inactive search field is below the ordinary document navigation bar.
    # Only a Cancel on the search field's own row exits the active search.
    return next((row for row in rows if row['x'] > .67 and abs(row['y'] - search['y']) < .02
                 and ocr_word(row['label']) in {'取消', 'cancel'}), None)


def ios_files_footer(rows):
    return {ocr_word(row['label']) for row in rows if row['y'] > .85} & IOS_FILES_FOOTER


def ios_files_panel(rows):
    return bool(ios_files_title(rows) or ios_files_search_cancel(rows) or ios_files_footer(rows))


def ios_chat_markers(rows, keyboard_top):
    if ios_files_panel(rows):
        return 'files', (False, False, False)
    if not 0 < keyboard_top < 1:
        return 'invalid-keyboard-boundary', (False, False, False)
    content = sorted((row for row in rows if .08 < row['y'] < keyboard_top),
                     key=lambda row: (row['y'], row['x']))
    words = ''.join(ocr_word(row['label']) for row in content)
    return 'system-screen', tuple(ocr_word(expected) in words for expected in (FAILED_TEXT, *DRAFT.splitlines()))


def macos_picker_region(driver, native, path, scratch, *, fixture_name=FILE_NAME):
    labels = native.labels(path)
    column = native.button(labels, ('名称', 'Name'))
    confirm = native.button(labels, ('打开', 'Open'), right=True)
    if column is None or confirm is None:
        raise RuntimeError('The native picker document header or confirm action was absent')
    _, _, width, height = json.loads(driver.command(native.executable, 'bounds', native.target))
    left = round(width * (column['x'] - .031))
    right = round(width * (confirm['x'] + .040))
    top = round(height * (column['y'] - .10))
    bottom = round(height * (confirm['y'] + .035))
    if width != 1280 or height != 800 or not (350 < left < 445 and 100 < top < 225 and right > 1010):
        raise RuntimeError('The native picker does not fit the verified document-content region')
    extent = [right - left, bottom - top]
    cropped = scratch / 'picker-document-content.png'
    pixel_width, pixel_height = driver.size_of(path.read_bytes())
    px, py = pixel_width / width, pixel_height / height
    driver.command('sips', '-c', str(round(extent[1] * py)), str(round(extent[0] * px)),
                   '--cropOffset', str(round(top * py)), str(round(left * px)), path, '--out', cropped)
    observed = native.labels(cropped)
    fixture_names = (fixture_name,) if isinstance(fixture_name, str) else fixture_name
    if not all(native.button(observed, candidates) for candidates in
               (fixture_names, ('打开', 'Open'), ('取消', 'Cancel'))):
        raise RuntimeError('Native document region did not preserve the file and actions')
    return cropped.read_bytes(), extent


def capture_media(driver, request, app, bundle, version, facts, rows, scratch):
    source, output = Path(request['source']), Path(request['output'])
    jobs = {(j['scene'], j['frame']): j for j in request['jobs']}
    platform = request['jobs'][0]['platform']
    helper = driver.compile_native(source, scratch)
    failures = []
    build_id = f"Toxee {version} · {facts['commit'][:12]} · kernel {facts['ui_kernel_sha256'][:12]}"

    def place_seed(data):
        driver.command('xcrun', 'simctl', 'privacy', request['device'], 'revoke', 'location', bundle)
        docs = data / 'Documents' / 'AtlasDocuments'
        docs.mkdir(parents=True, exist_ok=True)
        (docs / FILE_NAME).write_bytes(CONTENTS)

    launch = (driver.ios_app(request, app, bundle, scratch, before_launch=place_seed)
              if platform == 'ios' else driver.macos_app(app, bundle, scratch))
    with driver.native_focus(request), launch as (ui, target, runtime, _):
        fixture = driver.provision_seed(ui, source, platform, scratch)
        peer = fixture['peer']
        native = driver.Native(helper, target, scratch, request.get('device') if platform == 'ios' else None)
        if platform == 'ios':
            simulator = driver.command('xcode-select', '-p') + '/Applications/Simulator.app'
            driver.command('open', '-a', simulator, '--args', '-CurrentDeviceUDID', request['device'])
        else:
            picked = scratch / 'AtlasDocuments'
            picked.mkdir()
            (picked / FILE_NAME).write_bytes(CONTENTS)
        accepted = set()

        def emit(scene, frame, png, *, checks=None, next_action=None, logical_extent=None):
            if (scene, frame) not in jobs:
                return
            job = jobs[scene, frame]
            suffix = '' if job['theme'] == 'light' else '-' + job['theme']
            image = Path('images/toxee') / platform / scene / f'{frame}{suffix}.png'
            path = output / image
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix('.tmp')
            temp.write_bytes(png)
            temp.replace(path)
            dimensions = driver.size_of(png)
            logical = logical_extent or ([round(n / 3) for n in dimensions] if platform == 'ios' and job['layer'] == 'system-screen'
                       else dimensions if job['layer'] == 'flutter-content' else [1280, 800])
            row = {**{field: job[field] for field in ('key', 'layer', 'caption', 'conditions')},
                   'observed': job['expected'], 'image': image.as_posix(), 'logical_size': logical,
                   'device': str(target) if platform == 'ios' else 'macOS 原生窗口',
                   'runtime': runtime, 'build': build_id, 'build_inputs': facts,
                   'steps': job['entry'].split(' → '), 'checks': checks or {}}
            if next_action:
                row['next_action_checked'] = next_action
            rows[:] = [existing for existing in rows if existing['key'] != row['key']]
            rows.append(row)
            accepted.add(row['key'])
            driver.write_evidence(output, platform, rows)
            print(f"captured {row['key']} {dimensions}", flush=True)

        def attempt(label, run, *, required=True):
            try:
                run()
            except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                safe = re.sub(r'[A-Fa-f0-9]{12,}|http://\S+', '[fixture]', str(exc))
                if required:
                    failures.append(f'{label}: {safe}')
                print(f'Toxee media {label}: {safe}', flush=True)

        def system_capture():
            if platform == 'macos':
                return native.host_png()[0]
            image = scratch / 'phone-screen.png'
            driver.command('xcrun', 'simctl', 'io', request['device'], 'screenshot', '--type=png', image)
            return image

        last_ios_labels = []

        def native_controls():
            nonlocal last_ios_labels
            labels = native.labels(system_capture())
            if platform == 'ios':
                last_ios_labels = labels
            return labels

        def pick_label(names, **where):
            return driver.wait_for(lambda: native.button(native_controls(), names, **where),
                                   'file-picker control ' + '/'.join(names), 20)

        def ios_open_picker_labels():
            rows = native_controls()
            permission = native.button(rows, ("Don't Allow", 'Don’t Allow', '不允许'))
            if permission and any('Allow "Toxee" to use your' in r['label'] or
                                  '允许“Toxee”使用' in r['label'] for r in rows):
                native.click(permission)
                return None
            # System-owned permission alerts are absent from the app's
            # presented-controller chain; OCR has to handle them first.
            if ios_cover_state(ui) is False:
                return None
            return rows if ios_files_panel(rows) else None

        def ios_file_item(rows, names):
            return native.button([row for row in rows if row['y'] > .21], names)

        def ios_picker_action(labels):
            if cancel := ios_files_search_cancel(labels):
                return 'cancel-search', cancel
            if item := ios_file_item(labels, (FILE_NAME, 'AtlasRoute')):
                return 'file', item
            for kind, name in (('catalog', 'AtlasDocuments'), ('app-folder', 'Toxee')):
                if folder := ios_file_item(labels, (name,)):
                    return kind, {'x': folder['x'], 'y': folder['y'] - .042}
            title = ios_files_title(labels)
            if title and ocr_word(title['label']) in {'toxee', 'atlasdocuments'}:
                # The current folder can become visible before its children.
                # Wait here rather than using the footer to leave the folder.
                return None
            for row in labels:
                if row['y'] > .21 and ocr_word(row['label']) in IOS_FILES_LOCAL:
                    return 'local-location', row
            browse = native.button([row for row in labels if row['y'] > .85], ('浏览', 'Browse'))
            if browse:
                return 'browse', {'x': browse['x'], 'y': browse['y'] - .024}
            return None

        def ios_picker_item():
            # Cold Vision initialization can take longer than the tap-to-sheet
            # transition. Leave enough time to try an updated screenshot.
            initial = driver.wait_for(ios_open_picker_labels, 'native iOS Files sheet', 90)
            action = ios_picker_action(initial)
            prior = set()

            def remaining_action():
                labels = ios_open_picker_labels()
                candidate = ios_picker_action(labels) if labels else None
                return candidate if candidate and candidate[0] not in prior else None

            # Browse can restore the local root, an app folder, or the target
            # folder itself. Choose the next control from the current panel.
            for _ in range(6):
                if action is None:
                    action = driver.wait_for(remaining_action, 'native Files action toward AtlasDocuments', 75)
                kind, point = action
                if kind == 'file':
                    return point
                native.click(point)
                prior.add(kind)
                action = None
            raise RuntimeError('Exceeded native Files steps toward AtlasDocuments')

        def close_ios_files():
            for _ in range(2):
                if ios_cover_state(ui) is False:
                    return
                labels = native_controls()
                if not ios_files_panel(labels):
                    break
                cancel = ios_files_search_cancel(labels) or native.button(
                    [row for row in labels if row['y'] < .20], ('取消', 'Cancel'), right=True)
                if cancel is None:
                    # The iOS Files sheet places its icon-only X first in the
                    # top trailing group; Vision does not transcribe the icon.
                    title = ios_files_title(labels)
                    cancel = {'x': .77, 'y': title['y'] if title else .126}
                native.click(cancel)
            if ios_cover_state(ui) is True:
                ui.l3('l3_native_cover_dismiss')
                driver.wait_for(lambda: ios_cover_state(ui) is False, 'iOS native cover dismissal', 20)
                return
            driver.wait_for(lambda: not ios_files_panel(native_controls()), 'iOS Files sheet dismissal', 8)

        def capture_send_failure_notice():
            driver.wait_for(lambda: ui.visible(key=FAILURE_NOTICE) and ui.contains_text(FAILURE_GUIDANCE),
                            'localized send-failure guidance', 3)
            notice = ui.png()
            if not ui.visible(key=FAILURE_NOTICE):
                raise RuntimeError('The send-failure guidance expired during capture')
            emit('toxee-chat-states', 'transport-error-toast', notice,
                 checks={'renderSendFailure': True, 'localizedRetryGuidance': True})

        def chat():
            home_open(driver, ui, platform, fixture, peer)
            ui.l3('l3_set_connection', connected='true')
            ui.l3('l3_seed_friend', userId=peer, nickname='陈亮', online='true')
            ui.l3('l3_composer_send', text=FAILED_TEXT)

            def failed_message():
                return next((m for m in read_history(ui, peer).get('renderMessages', [])
                             if m.get('text') == FAILED_TEXT and str(m.get('status')) == '3'), None)

            driver.wait_for(failed_message, 'actual composer send failure', 8)

            if notice_job := jobs.get(('toxee-chat-states', 'transport-error-toast')):
                attempt('send-failure notice', capture_send_failure_notice, required=notice_job['required'])

            ui.l3('l3_composer_set_text', text=DRAFT)
            for text in DRAFT.splitlines():
                driver.wait_for(lambda: ui.contains_text(text), 'actual draft text', 12)
            if platform == 'ios':
                ui.require(key='chat_send_button')
            else:
                driver.wait_for(lambda: ui.contains_text('Shift+Enter'), 'desktop keyboard hint', 12)

            def take(theme):
                if platform == 'macos':
                    return ui.stable_png()
                hook = CHAT_COMPOSER_PROBE
                result = ui.call(hook, isolateId=ui.isolate, show='true')
                if result.get('ok') is not True:
                    raise RuntimeError('Could not identify one foreground chat editor')
                inset = driver.wait_for(
                    lambda: value if (value := ui.call(hook, isolateId=ui.isolate).get('physicalInset', 0)) > 400 else None,
                    f'iOS {theme} native keyboard inset', 12,
                )
                last_image = None
                observation = 'layer=unavailable'

                def foreground_chat():
                    nonlocal last_image, observation
                    image = system_capture()
                    last_image = image.read_bytes()
                    width, height = driver.size_of(last_image)
                    keyboard_top = 1 - inset / height
                    observation = f'layer=ocr-unavailable, keyboardTop={keyboard_top:.3f}'
                    layer, (failure, first, second) = ios_chat_markers(native.labels(image), keyboard_top)
                    cover = ios_cover_state(ui)
                    if layer != 'files' and cover is True:
                        layer, failure, first, second = 'native-cover', False, False, False
                    observation = (f'layer={layer}, keyboardTop={keyboard_top:.3f}, '
                                   f'failedText={str(failure).lower()}, draftFirst={str(first).lower()}, '
                                   f'draftSecond={str(second).lower()}')
                    if failure and first and second:
                        return last_image, 'whole-screen'
                    if layer == 'system-screen' and cover is False and first and second:
                        # Vision can omit complete message rows on a keyboard-
                        # heavy screen. Re-read the same PNG's chat area only.
                        top = round(height * .08)
                        span = int(height - inset) - top
                        if span <= 0:
                            return None
                        crop = scratch / 'phone-chat-ocr.png'
                        driver.command('sips', '-c', str(span), str(width), '--cropOffset',
                                       str(top), '0', image, '--out', crop)
                        labels = [row | {'y': (top + span * row['y']) / height} for row in native.labels(crop)]
                        _, anchors = ios_chat_markers(labels, keyboard_top)
                        if all(anchors):
                            return last_image, 'chat-content'
                    return None

                try:
                    png, region = driver.wait_for(foreground_chat, f'native iOS {theme} chat content', 90)
                    return png, inset, region
                except (RuntimeError, subprocess.SubprocessError) as exc:
                    if last_image is not None:
                        rejected = output / 'diagnostics' / 'toxee-ios' / 'media' / 'rejected'
                        rejected.mkdir(parents=True, exist_ok=True)
                        (rejected / f'native-chat-{theme}.png').write_bytes(last_image)
                    raise RuntimeError(f'{exc} ({observation})') from exc


            frame = 'main'
            def retry_visible():
                return ui.contains_text('失败 · 重试') or ui.contains_text('失败·重试')

            driver.wait_for(retry_visible, 'message retry rendering', 12)
            driver.wait_for(lambda: not ui.visible(key=FAILURE_NOTICE), 'failure notification time-out', 14)
            requirements = {'renderSendFailure': True, 'draftLines': 2}
            def emit_chat(scene, theme):
                if platform == 'ios':
                    emit(scene, 'without-system-keyboard', ui.png(), checks=requirements)
                if (scene, frame) in jobs:
                    def settled_chat():
                        if platform == 'ios':
                            png, inset, region = take(theme)
                            emit(scene, frame, png, checks=requirements | {'systemKeyboardInset': inset,
                                                                         'foregroundChatVerified': True,
                                                                         'foregroundChatOCR': region})
                        else:
                            ui.hide_keyboard()

                            def desktop_chat_visible():
                                composer = ui.call(CHAT_COMPOSER_PROBE, isolateId=ui.isolate, reportTheme='true')
                                return (composer.get('ok') is True and composer.get('brightness') == theme
                                        and all(ui.contains_text(line) for line in DRAFT.splitlines())
                                        and ui.contains_text(FAILED_TEXT) and retry_visible()
                                        and ui.contains_text('Shift+Enter'))

                            driver.wait_for(desktop_chat_visible, f'macOS {theme} composer, draft and retry', 12)
                            emit(scene, frame, take(theme), checks=requirements | {'foregroundChatTheme': theme})
                    attempt(f'{theme} chat frame', settled_chat)

            emit_chat('toxee-chat-states', 'light')
            if (platform == 'ios' and ('toxee-chat-states', 'main') in jobs
                    and jobs.keys() & {('toxee-chat-failure-dark', 'main'),
                                       ('toxee-chat-failure-dark', 'without-system-keyboard')}):
                def keyboard_closed():
                    composer = ui.call(CHAT_COMPOSER_PROBE, isolateId=ui.isolate)
                    return composer.get('ok') is True and composer.get('physicalInset') == 0

                if not keyboard_closed():
                    ui.hide_keyboard()
                    driver.wait_for(keyboard_closed, 'iOS light keyboard dismissal before dark appearance', 12)
            ui.setting('themeMode', 'dark')
            time.sleep(.65)
            if platform == 'ios':
                driver.command('xcrun', 'simctl', 'ui', request['device'], 'appearance', 'dark')
            emit_chat('toxee-chat-failure-dark', 'dark')
            ui.hide_keyboard()
            ui.setting('themeMode', 'light')
            if platform == 'ios':
                driver.command('xcrun', 'simctl', 'ui', request['device'], 'appearance', 'light')

        def pick_attachment():
            ui.tap_at_key(PICKER_BUTTON, onstage=True)
            if platform == 'macos':
                native.wait_macos_sheet()
                time.sleep(.55)
                native.folder(picked)
                selected_file = pick_label((FILE_NAME,))
                native.click(selected_file)
                driver.wait_for(lambda: driver.command(helper, 'sheet-value', native.target, FILE_NAME) == 'present',
                                'native selected file', 10)
            else:
                item = ios_picker_item()
            picker = system_capture()
            picker_png = picker.read_bytes()
            if platform == 'macos' and not native.button(native.labels(picker), ('取消', 'Cancel')):
                raise RuntimeError('Native open panel Cancel control is absent')
            extent = None
            native_cover_confirmed = None
            if platform == 'macos':
                picker_png, extent = macos_picker_region(driver, native, picker, scratch)
            else:
                labels = native.labels(picker)
                native_cover_confirmed = ios_cover_state(ui)
                if (native_cover_confirmed is False or not ios_files_panel(labels)
                        or not ios_file_item(labels, (FILE_NAME, 'AtlasRoute'))):
                    raise RuntimeError('Native iOS attachment image did not show the Files sheet and exact fixture')
            emit('toxee-media-picker', 'main', picker_png, logical_extent=extent,
                 checks={'nativeOpenPanel': True, 'fixtureFileVisible': True,
                         'nativeRegionCapture': platform == 'macos', 'nativeCoverConfirmed': native_cover_confirmed})

            if platform == 'macos':
                native.click(pick_label(('打开', 'Open'), right=True))
            else:
                native.click({'x': item['x'], 'y': item['y'] - .042})
                time.sleep(.65)
                confirm = native.button(native_controls(), ('打开', 'Open'), right=True, top=True)
                if confirm:
                    native.click(confirm)

            wait_for_queued(ui, peer, FILE_NAME, driver)
            emit('toxee-media-picked', 'queued', ui.stable_png(),
                 checks={'submittedBytes': len(CONTENTS), 'sha256': hashlib.sha256(CONTENTS).hexdigest(),
                         'expectedReceipt': False, 'provider': 'system document picker'})

        def attachments():
            ui.setting('themeMode', 'light')
            ui.l3('l3_set_connection', connected='false')
            if platform == 'ios':
                ui.hide_keyboard()
            open_files(driver, ui, platform, fixture, peer)
            driver.wait_for(lambda: ui.contains_text('这段会话还没有文件。') and ui.contains_text('陈亮'),
                            'empty file workspace for the existing peer', 12)
            emit('toxee-media', 'empty', ui.stable_png())
            if not jobs.keys() & {('toxee-media-picker', 'main'), ('toxee-media-picked', 'queued')}:
                return
            if platform == 'ios':
                native_controls()
            try:
                pick_attachment()
            except RuntimeError as exc:
                if platform != 'ios':
                    raise
                title = ios_files_title(last_ios_labels)
                header = ocr_word(title['label']) if title else 'none'
                footer = '/'.join(sorted(ios_files_footer(last_ios_labels))) or 'none'
                search = 'active' if ios_files_search_cancel(last_ios_labels) else 'inactive'
                raise RuntimeError(f'{exc} (iOS Files: title={header}, footer={footer}, search={search})') from exc
            finally:
                if platform == 'ios':
                    close_ios_files()

        if any(scene.startswith('toxee-chat-') for scene, _ in jobs):
            attempt('chat', chat)
        pending_attachments = any(key in jobs for key in (('toxee-media', 'empty'),
                                  ('toxee-media-picker', 'main'), ('toxee-media-picked', 'queued')))
        if pending_attachments:
            attempt('attachments', attachments)

        def transport():
            def call(action, *, wait=False, **params):
                def run():
                    result = ui.call('ext.ui_atlas.mediaTransport', isolateId=ui.isolate,
                                     action=action, peer=peer[:64], **params)
                    return result if result.get('ok') is True else None

                result = driver.wait_for(run, f'atlas transport {action}', 12) if wait else run()
                if result is None:
                    raise RuntimeError(f'Atlas transport {action} did not match the isolated transfer')
                return result

            def read(filename, *, wait=False):
                state = call('read', filename=filename, wait=wait)
                if not (state.get('outgoing') and state.get('readableBytesMatch')
                        and not state.get('failed') and not state.get('pending')):
                    raise RuntimeError('Attachment history did not preserve the exact readable outgoing fixture')
                return state

            def offer(filename):
                try:
                    placed = ui.l3('l3_set_attachment_pick_path', fileName=filename,
                                   contentB64=base64.b64encode(CONTENTS).decode())
                    transfer = call('offer', path=placed['path'])['transfer']
                    ui.tap(key=PICKER_BUTTON)
                    initial = read(filename, wait=True)
                    if initial['completed']:
                        raise RuntimeError('Fixture history unexpectedly started in a terminal state')
                    return transfer, initial['messageMarker']
                finally:
                    ui.l3('l3_set_attachment_pick_path', path='')

            def advance(file, transfer, marker, sent, total=len(CONTENTS)):
                state = call('replay', transfer=transfer, sent=sent)
                if (state['messageMarker'] != marker or state['sent'] != sent or state['total'] != total
                        or state['completed'] != (sent == total)):
                    raise RuntimeError('Production handler did not update the same attachment at the exact byte count')
                label = '47%' if sent < total else '打开文件'
                driver.wait_for(lambda: ui.contains_text(file) and ui.contains_text(label),
                                f'visible attachment status {label}', 12)
                return {'messageMarker': marker, 'sentBytes': sent, 'totalBytes': total,
                        'outgoingComplete': state['completed'], 'remoteReceiptVerified': False}

            ui.setting('themeMode', 'light')
            ui.l3('l3_set_connection', connected='true')
            ui.l3('l3_seed_friend', userId=peer, nickname='陈亮', online='true')
            open_files(driver, ui, platform, fixture, peer)
            if ('toxee-media', 'controlled-progress') in jobs:
                meeting = 'AtlasMeeting.txt'
                advance(meeting, *offer(meeting), len(CONTENTS))
                trail = 'AtlasTrailGuide.txt'
                active = offer(trail)
                progress = advance(trail, *active, 18)
                if not read(meeting)['completed'] or not ui.contains_text('完成'):
                    raise RuntimeError('No completed history alongside the 47% attachment')
                emit('toxee-media', 'controlled-progress', ui.stable_png(), checks=progress | {'secondFileComplete': True})
                advance(trail, *active, len(CONTENTS))
            if any(scene == 'toxee-media-picked' and (scene, frame) in TRANSFER_FRAMES for scene, frame in jobs):
                filename = 'AtlasPickedRoute.txt'
                transfer, marker = offer(filename)
                progress = advance(filename, transfer, marker, 18)
                emit('toxee-media-picked', 'controlled-progress', ui.stable_png(), checks=progress)
                completed = advance(filename, transfer, marker, len(CONTENTS))
                open_files(driver, ui, platform, fixture, peer)
                observed = read(filename, wait=True)
                if not observed['completed'] or observed['messageMarker'] != marker:
                    raise RuntimeError('Reopened conversation could not read the same terminal attachment')
                driver.wait_for(lambda: all(ui.contains_text(label) for label in (filename, '完成', '打开文件')),
                                'reopened file and enabled local open action', 12)
                emit('toxee-media-picked', 'completed', ui.stable_png(),
                     checks=completed | {'reopenedFileWorkspace': True, 'localFileBytesMatch': True})
            if any(scene.startswith('toxee-media-recovered') for scene, _ in jobs):
                filename = 'AtlasRecoveredLeaf.png'
                meeting = 'AtlasMeeting.txt'
                if ('toxee-media', 'controlled-progress') not in jobs:
                    advance(meeting, *offer(meeting), len(CONTENTS))
                recovery = call('recover')
                for key in ('recovered_capture_send', 'recovered_capture_discard'):
                    ui.require(key=key)
                driver.wait_for(lambda: ui.contains_text('发送刚拍的照片？') and ui.contains_text('陈亮'),
                                'actual product recovery dialog for the recorded peer', 12)
                driver.wait_for(lambda: call('preview').get('previewDecoded'),
                                'decoded preview inside the active recovery dialog', 12)
                if any(m.get('fileName') == filename for m in read_history(ui, peer).get('messages', [])):
                    raise RuntimeError('Recovered photo reached history before the user confirmed')
                emit('toxee-media-recovered', 'main', ui.stable_png(),
                     checks={'stagedPhotoBytes': recovery['bytes'], 'originalRecipient': '陈亮',
                             'actualOSReclaim': False, 'photoPreviewDecoded': True,
                             'notSentBeforeConfirmation': True})
                if not any(scene == 'toxee-media-recovered-sent' for scene, _ in jobs):
                    ui.tap(key='recovered_capture_discard')
                    return
                ui.tap(key='recovered_capture_send')
                ui.require(key=PICKER_BUTTON, seconds=15)
                state = read(filename, wait=True)
                transfer, marker, total = recovery['transfer'], state['messageMarker'], recovery['bytes']
                progress = advance(filename, transfer, marker, (total * 47 + 50) // 100, total)
                if not read(meeting)['completed']:
                    raise RuntimeError('Recovered photo page lost the previously completed fixture')
                emit('toxee-media-recovered-sent', 'controlled-progress', ui.stable_png(), checks=progress)
                completed = advance(filename, transfer, marker, total, total)
                if ui.skill('goBack').get('success') is not True:
                    raise RuntimeError('Could not close the recovered photo file workspace')
                driver.wait_for(lambda: not ui.visible(key=PICKER_BUTTON),
                                'closed file workspace before reopening', 12)
                open_files_from_chat(ui, platform)
                observed = read(filename, wait=True)
                if not observed['completed'] or observed['messageMarker'] != marker:
                    raise RuntimeError('Could not reopen the same recovered local photo')
                driver.wait_for(lambda: all(ui.contains_text(label) for label in (filename, '完成', '打开文件')),
                                'reopened completed recovered photo and local open action', 12)
                emit('toxee-media-recovered-sent', 'completed', ui.stable_png(),
                     checks=completed | {'reopenedFileWorkspace': True, 'localFileBytesMatch': True})

        if ('toxee-media-picked', 'local-file-unavailable') in jobs:
            def local_missing():
                self_id = ui.state()['currentAccountToxId'][:64]
                open_files(driver, ui, platform, fixture, self_id, for_self=True)
                driver.wait_for(lambda: ui.contains_text('所选文件只会添加到本机的这个会话。'),
                                'self-only file workspace', 12)
                ui.l3('l3_set_attachment_pick_path', fileName='AtlasLocal.txt',
                      contentB64=base64.b64encode(CONTENTS).decode())
                ui.tap(key=PICKER_BUTTON)
                ui.l3('l3_set_attachment_pick_path', path='')
                local = driver.wait_for(lambda: next((m for m in read_history(ui, self_id).get('messages', [])
                                                       if m.get('fileName') == 'AtlasLocal.txt' and m.get('filePath')), None),
                                        'persisted local file', 18)
                file = Path(local['filePath'])
                sandbox = (Path(driver.command('xcrun', 'simctl', 'get_app_container',
                                               request['device'], bundle, 'data')) if platform == 'ios'
                           else Path.home() / 'Library' / 'Containers' / bundle)
                if (not file.resolve().is_relative_to(sandbox.resolve()) or file.name != 'AtlasLocal.txt'
                        or file.read_bytes() != CONTENTS):
                    raise RuntimeError('Refusing to move a file outside the exact local fixture')
                file.rename(file.with_name('AtlasLocal.displaced.txt'))
                open_files(driver, ui, platform, fixture, self_id, for_self=True)
                for text in ('本机文件不可用', '重新添加原文件'):
                    driver.wait_for(lambda: ui.contains_text(text), 'local file recovery text', 12)
                emit('toxee-media-picked', 'local-file-unavailable', ui.stable_png(),
                     checks={'localOriginalMissing': True, 'attachmentBytes': len(CONTENTS)})
            attempt('local attachment lost', local_missing)
        if jobs.keys() & TRANSFER_FRAMES:
            attempt('controlled attachment transport', transport)

        unreturned = {job['key'] for job in jobs.values() if job['required']} - accepted
        if unreturned:
            failures.append('states without matching assertions: ' + ', '.join(sorted(unreturned)))
    if failures:
        raise RuntimeError(' · '.join(failures))


def wait_for_queued(ui, peer, filename, driver):
    driver.wait_for(lambda: any(m.get('fileName') == filename and m.get('isPending') and not m.get('isReceived')
                               for m in read_history(ui, peer).get('messages', [])), 'real local file queue row', 22)
    driver.wait_for(lambda: ui.contains_text(filename) and ui.contains_text('等待网络'),
                    'queued document row on conversation page', 15)


def build_media(driver, request, rows):
    jobs = request['jobs']
    platform = jobs[0]['platform']
    source, output = Path(request['source']), Path(request['output'])
    diagnostics = output / 'diagnostics' / f'toxee-{platform}' / 'media'
    diagnostics.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ui-atlas-toxee-media-') as name:
        bundle_id = 'com.toxee.app.uiatlas.media' + uuid.uuid4().hex
        request['macos_test_bundle'] = bundle_id
        native_keyboard = platform == 'ios' and any(job['scene'].startswith('toxee-chat-')
                                                   and job['layer'] == 'system-screen' for job in jobs)
        desktop_theme_probe = platform == 'macos' and any(
            job['scene'] in {'toxee-chat-states', 'toxee-chat-failure-dark'} and job['frame'] == 'main' for job in jobs)
        composer_probe = native_keyboard or desktop_theme_probe
        transfer = any((job['scene'], job['frame']) in TRANSFER_FRAMES for job in jobs)
        # Canonical bootstrap verifies the pinned native overlay before the
        # capture fixture temporarily instruments the same service source.
        bootstrapped_env = driver.bootstrap_dependencies(source, diagnostics) if transfer else None
        with (media_overlay(source, keyboard=composer_probe, transport=transfer)
              if composer_probe or transfer else nullcontext()) as fixture:
            app, bundle, version, facts = driver.build(
                source, platform, bundle_id, diagnostics, bootstrapped_env=bootstrapped_env)
        if fixture:
            facts['media_fixture_sha256'] = fixture
        facts = facts | {'media_driver_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
        scratch = Path(name)
        if platform != 'macos':
            capture_media(driver, request, app, bundle, version, facts, rows, scratch)
            return

        # The pending document keeps animating after the system picker closes.
        # Use a fresh sandbox account for chat and controlled transfers.
        chooser_roles = {('toxee-media', 'empty'), ('toxee-media-picker', 'main'),
                         ('toxee-media-picked', 'queued')}
        groups = {'chooser': [], 'chat-and-controlled': []}
        for job in jobs:
            group = 'chooser' if (job['scene'], job['frame']) in chooser_roles else 'chat-and-controlled'
            groups[group].append(job)

        failures = []
        for label, batch in groups.items():
            if not batch:
                continue
            workspace = scratch / label
            workspace.mkdir()
            try:
                capture_media(driver, request | {'jobs': batch}, app, bundle, version, facts, rows, workspace)
            except (KeyError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                failures.append(f'{label}: {exc}')
        if failures:
            raise RuntimeError(' · '.join(failures))
