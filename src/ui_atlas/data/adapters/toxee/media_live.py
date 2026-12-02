"""Native Tox transfers for the three historical conversation-file roles."""

import base64
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import struct
import subprocess
import tempfile
import time
import uuid
import zlib

from media import PICKER_BUTTON, open_files_from_chat


HERE = Path(__file__).resolve().parent
RECEIVED = 'toxee-media'
PICKED = 'toxee-media-picked'
RECOVERED = 'toxee-media-recovered-sent'
MEETING = 'AtlasMeeting.txt'
DOCUMENT = 'AtlasTrail.pdf'
TEXT = 'AtlasPickedRoute.txt'
PHOTO = 'AtlasRecoveredLeaf.png'
PAYLOAD_SIZE = 12 * 1024 * 1024
OBSERVATIONS = ('two-native-peers', 'real-nonterminal-byte-progress', 'same-attachment-active',
                'cancel-transfer-visible', 'completed-companion-open-action')
ROLE_PAYLOADS = ((RECEIVED, DOCUMENT), (PICKED, TEXT), (RECOVERED, PHOTO))


def checksum(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def put_json(path, value):
    temp = path.with_suffix('.pending')
    temp.write_text(json.dumps(value, ensure_ascii=False) + '\n')
    temp.replace(path)


def available_ports(tcp_only):
    socktype = socket.SOCK_STREAM if tcp_only else socket.SOCK_DGRAM
    with socket.socket(type=socktype) as first, socket.socket(type=socktype) as second:
        first.bind(('127.0.0.1', 0))
        second.bind(('127.0.0.1', 0))
        return first.getsockname()[1], second.getsockname()[1]


def inputs(directory):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / MEETING).write_text('Atlas synthetic meeting check.\n')
    line = b'Atlas synthetic route, no contact or location data.\n'
    (directory / TEXT).write_bytes((line * (PAYLOAD_SIZE // len(line) + 1))[:PAYLOAD_SIZE])
    pdf = bytearray(b'%PDF-1.4\n')
    for _ in range(PAYLOAD_SIZE // 128):
        pdf.extend(b'%' + b'A' * 126 + b'\n')
    offsets = []
    for number, item in enumerate((b'<< /Type /Catalog /Pages 2 0 R >>',
                                   b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
                                   b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>'), 1):
        offsets.append(len(pdf))
        pdf.extend(f'{number} 0 obj\n'.encode() + item + b'\nendobj\n')
    xref = len(pdf)
    pdf.extend(b'xref\n0 4\n0000000000 65535 f \n')
    for offset in offsets:
        pdf.extend(f'{offset:010} 00000 n \n'.encode())
    pdf.extend(f'trailer\n<< /Root 1 0 R /Size 4 >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    (directory / DOCUMENT).write_bytes(pdf)
    encoded = (HERE / 'media_recovery_fixture.dart').read_text().split('const atlasRecoveredPng =', 1)[1]
    leaf = base64.b64decode(''.join(re.findall(r"'([A-Za-z0-9+/=]+)'", encoded)))
    if leaf[-8:-4] != b'IEND':
        raise RuntimeError('Known leaf PNG has no terminal chunk')
    private_chunk = b'atLs' + b'Atlas synthetic transfer payload\x00'.ljust(PAYLOAD_SIZE, b'A')
    (directory / PHOTO).write_bytes(leaf[:-12] + struct.pack('>I', len(private_chunk) - 4)
                                    + private_chunk + struct.pack('>I', zlib.crc32(private_chunk)) + leaf[-12:])
    return {name: {'bytes': (directory / name).stat().st_size, 'sha256': checksum(directory / name)}
            for name in (MEETING, DOCUMENT, TEXT, PHOTO)}


class Peer:
    def __init__(self, driver, process, exchange, port):
        self.driver = driver
        self.process = process
        self.exchange = exchange
        self.port = port
        self.sequence = 0
        self.endpoint = self.read('endpoint', 75)

    def read(self, name, seconds):
        def ready():
            path = self.exchange / f'{name}.json'
            if path.is_file():
                return json.loads(path.read_text())
            if self.process.poll() is not None:
                raise RuntimeError(f'Headless native peer exited ({self.process.returncode}) before {name}')
            return None

        return self.driver.wait_for(ready, f'headless peer {name}', seconds)

    def invoke(self, action, **args):
        self.sequence += 1
        put_json(self.exchange / f'request-{self.sequence}.json', {'action': action} | args)
        result = self.read(f'response-{self.sequence}', 20)
        if result.get('ok') is not True:
            raise RuntimeError(f'Headless peer {action} failed: {result.get("error", "unknown error")}')
        return result


@contextmanager
def peer_process(driver, source, scratch, library, port, log, tcp_only):
    exchange, temp = scratch / 'exchange', scratch / 'tmp'
    exchange.mkdir()
    temp.mkdir()
    target = source / f'test/native/atlas_media_live_peer_{uuid.uuid4().hex}_test.dart'
    with target.open('xb') as out:
        out.write((HERE / 'media_live_peer.dart').read_bytes())
    peer = None
    process = None
    try:
        with log.open('w') as transcript:
            process = subprocess.Popen(
                ['flutter', 'test', '--no-pub', '--no-test-assets', '--reporter', 'expanded', str(target)],
                cwd=source, stdout=transcript, stderr=subprocess.STDOUT, start_new_session=True,
                env=dict(os.environ, ATLAS_MEDIA_EXCHANGE=str(exchange), ATLAS_MEDIA_NATIVE=str(library),
                         TOX_FORCE_TCP_ONLY='1' if tcp_only else '0',
                         TOX_TCP_RELAY_PORT=str(port) if tcp_only else '',
                         TOX_UDP_START_PORT=str(port), TMPDIR=str(temp)),
            )
        peer = Peer(driver, process, exchange, port)
        yield peer
    finally:
        try:
            if process is not None and process.poll() is None and peer is not None:
                try:
                    peer.invoke('stop')
                    process.wait(timeout=10)
                except (OSError, RuntimeError, subprocess.TimeoutExpired):
                    pass
            if process is not None and process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)
        finally:
            target.unlink(missing_ok=True)


@contextmanager
def overlay(source):
    entry = source / 'lib/main.dart'
    target = entry.with_name('atlas_media_live_fixture.dart')
    original = entry.read_bytes()
    hook = b'Future<void> main() async {'
    if original.count(hook) != 1:
        raise RuntimeError('Toxee startup anchor changed before the live media unit')
    fixture = (HERE / 'media_live_fixture.dart').read_bytes()
    with target.open('xb') as stream:
        stream.write(fixture)
    try:
        entry.write_bytes(b"import 'atlas_media_live_fixture.dart';\n" + original.replace(
            hook, hook + b'\n  if (kDebugMode) registerAtlasLiveMedia();'))
        yield hashlib.sha256(fixture).hexdigest()
    finally:
        entry.write_bytes(original)
        target.unlink(missing_ok=True)


def connect(driver, ui, headless, ui_port, tcp_only):
    ui.wait_skill()
    ui.require(text='注册新账号', seconds=45)
    account = ui.l3('l3_register_account', nickname='林小雨', statusMessage='图册演示')
    driver.wait_for(lambda: ui.state().get('homeShellTab'), 'live media account home', 60)
    ui.setting('languageCode', 'zh-Hans')
    ui.setting('themeMode', 'light')
    own = account['toxId'][:64].upper()
    peer = headless.endpoint['address'][:64].upper()
    if own == peer:
        raise RuntimeError('Sender and receiver are not independent accounts')
    ui.l3('l3_seed_friend', userId=peer, nickname='陈亮')
    local = ui.l3('l3_dht_info')
    host_port = headless.port if tcp_only else headless.endpoint.get('udpPort')
    local_port = ui_port if tcp_only else local.get('udpPort')
    if not isinstance(host_port, int) or not isinstance(local_port, int) or min(host_port, local_port) < 1:
        raise RuntimeError('The two native engines did not report usable bootstrap ports')
    headless.invoke('pair', peer=own, dht=local['dhtId'], port=local_port)
    ui.l3('l3_add_bootstrap_node', host='127.0.0.1', port=host_port,
          pubkey=headless.endpoint['dht'])

    def both_online():
        friends = ui.state().get('friends', [])
        return any(x.get('userId', '')[:64].upper() == peer and x.get('online') is True for x in friends) and \
            headless.invoke('online')['online']

    driver.wait_for(both_online, 'real peer presence in both native engines', 120)
    return peer


def exact_row(rows, name, outgoing):
    found = [row for row in rows if row['name'] == name and row['outgoing'] == outgoing]
    if len(found) > 1:
        raise RuntimeError(f'Ambiguous same-role file history: {name}')
    return found[0] if found else None


def active_file(row, expected):
    return (row is not None and bool(row['messageMarker']) and not row['complete']
            and not row['failed'] and not row['cancelled']
            and row['total'] == expected['bytes'] and type(row['sent']) is int
            and 0 < row['sent'] < row['total'])


def publish_terminal(driver, output, platform, rows, evidence, png):
    checks = evidence['checks']
    expected = checks.get('expectedPayloadSha256')
    same_receiver = (bool(checks.get('receiverMessageMarker')) and
                     checks['receiverMessageMarker'] == checks.get('terminalReceiverMarker'))
    received = (isinstance(expected, str) and re.fullmatch(r'[a-f0-9]{64}', expected)
                and checks.get('transferReceiptSha256') == expected)
    cancelled = all(checks.get(key) is True for key in ('cancelTapped', 'nativeReceiverAborted', 'companionUnaffected'))
    if not same_receiver or not (received or cancelled):
        raise RuntimeError('Native live media output requires terminal proof for this exact attachment')
    path = output / evidence['image']
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.pending')
    temp.write_bytes(png)
    temp.replace(path)
    rows[:] = [row for row in rows if row['key'] != evidence['key']]
    rows.append(evidence)
    driver.write_evidence(output, platform, rows)


def capture_live(driver, request, app, bundle, version, facts, rows, scratch, library, *, tcp_only=False):
    jobs = {job['scene']: job for job in request['jobs']}
    if jobs.keys() - dict(ROLE_PAYLOADS).keys():
        raise ValueError('Unknown native media role')
    failures = []
    for scene, name in ROLE_PAYLOADS:
        if scene not in jobs:
            continue
        # Match the historical active-row + completed-companion layout without
        # history accumulated by preceding routes, especially on the phone.
        route = scratch / scene
        route.mkdir()
        try:
            capture_live_scene(driver, request, jobs[scene], name, app, bundle,
                               version, facts, rows, route, library, tcp_only)
        except (OSError, RuntimeError, KeyError, ValueError, subprocess.SubprocessError) as error:
            failures.append(f'{scene}: {error}')
            print(f'live media evidence gap: {failures[-1]}', flush=True)
    if failures:
        raise RuntimeError(' · '.join(failures))


def capture_live_scene(driver, request, job, name, app, bundle, version, facts, rows, scratch, library, tcp_only):
    platform, scene = job['platform'], job['scene']
    source, output = Path(request['source']), Path(request['output'])
    diagnostics = output / 'diagnostics' / f'toxee-{platform}' / 'media-live' / scene
    diagnostics.mkdir(parents=True, exist_ok=True)
    ui_port, peer_port = available_ports(tcp_only)
    network = dict(tcp_only=tcp_only, relay_port=ui_port if tcp_only else None, udp_port=ui_port)
    supplied = scratch / 'payloads'
    payload = inputs(supplied)
    ui_files = None
    ui_sandbox = None

    def place(data):
        nonlocal ui_files, ui_sandbox
        ui_sandbox = data.resolve()
        ui_files = data / 'Documents' / 'AtlasMediaLive'
        ui_files.mkdir(parents=True, exist_ok=False)
        for name in (MEETING, DOCUMENT, TEXT, PHOTO):
            shutil.copyfile(supplied / name, ui_files / name)

    launch = (driver.ios_app(request, app, bundle, scratch, before_launch=place, **network)
              if platform == 'ios' else driver.macos_app(app, bundle, scratch, **network))
    with peer_process(driver, source, scratch, library, peer_port, diagnostics / 'peer.log', tcp_only) as headless:
        supply = headless.exchange / 'supply'
        supply.symlink_to(supplied, target_is_directory=True)
        focus = driver.native_focus(request) if platform == 'macos' else nullcontext()
        with focus, launch as (ui, target, runtime, _):
            peer = connect(driver, ui, headless, ui_port, tcp_only)
            print(f"{platform}: two real loopback {'TCP' if tcp_only else 'UDP'} peers online", flush=True)
            if platform == 'macos':
                ui.l3('l3_window_state', state='bounds', width=1280, height=800)
                place(Path.home() / 'Library/Containers' / bundle / 'Data')
            native = (driver.Native(driver.compile_native(source, scratch), target, scratch)
                      if platform == 'macos' and scene == PICKED else None)
            ui.l3('l3_force_home_root', tab='chats')
            ui.l3('l3_open_chat', userId=peer)
            ui.hide_keyboard()
            open_files_from_chat(ui, platform)

            def inspect(action='files'):
                data = ui.call('ext.ui_atlas.liveMedia', isolateId=ui.isolate, peer=peer, action=action)
                if data.get('ok') is not True:
                    raise RuntimeError(f'Production media state probe failed: {action} ({data.get("error")})')
                return data

            inspect('observe')

            def current(name, outgoing):
                return exact_row(inspect()['rows'], name, outgoing)

            def remote(name):
                return exact_row(headless.invoke('files')['rows'], name, False)

            def held(name):
                state = headless.invoke('files')
                if state['holdError']:
                    raise RuntimeError('Receiving peer could not pause the actual file transfer')
                row = exact_row(state['rows'], name, False)
                if row and row['hasLiveHandle'] and row['messageMarker'] == state['heldMessageMarker']:
                    return row
                return None

            def pick(name, *, system=False):
                if system:
                    folder = scratch / 'document-picker'
                    folder.mkdir()
                    shutil.copyfile(supplied / name, folder / name)
                    ui.tap_at_key(PICKER_BUTTON, onstage=True)
                    native.wait_macos_sheet()
                    native.folder(folder)

                    def selected_filename():
                        return driver.command(native.executable, 'sheet-value', native.target, name) == 'present'

                    def document_row():
                        labels = native.labels(native.host_png()[0])
                        button = native.button(labels, (name,))
                        if button or not selected_filename():
                            return button
                        # The sheet can visually truncate a name. Use only the
                        # unique matching label in the one-document directory
                        # after the native accessibility tree confirms it.
                        matches = [item for item in labels if len(item['label']) >= len('AtlasPicked')
                                   and name.startswith(item['label'])]
                        return matches[0] if len(matches) == 1 else None

                    button = driver.wait_for(document_row, 'exact fixture in native open panel', 15)
                    native.click(button)
                    driver.wait_for(selected_filename, 'native selection confirmed by fixture basename', 10)
                    confirm = driver.wait_for(lambda: native.button(native.labels(native.host_png()[0]), ('打开', 'Open'), right=True),
                                              'native Open action', 15)
                    native.click(confirm)
                    return
                ui.l3('l3_set_attachment_pick_path', path=str(ui_files / name))
                try:
                    ui.tap_at_key(PICKER_BUTTON, onstage=True)
                finally:
                    ui.l3('l3_set_attachment_pick_path', path='')

            def completed_companion():
                row = current(MEETING, True)
                if not row or not row['complete'] or row['pending'] or row['failed'] or not row.get('filePath'):
                    return None
                path = Path(row['filePath']).resolve()
                if (not path.is_relative_to(ui_sandbox) or not path.is_file()
                        or checksum(path) != payload[MEETING]['sha256']):
                    return None
                if all(ui.contains_text(value) for value in (MEETING, '完成', '打开文件')):
                    return row
                return None

            pick(MEETING)
            companion_receipt = driver.wait_for(
                lambda: row if (row := remote(MEETING)) and row['sha256'] == payload[MEETING]['sha256'] else None,
                'actual peer receives the companion text', 50)
            companion = driver.wait_for(completed_companion, 'completed companion sender row and Open control', 15)
            print(f'{platform}: completed companion SHA-256 matched', flush=True)

            def during(scene, name):
                receiver = driver.wait_for(lambda: held(name), f'actual receiver holds {name} after nonzero progress', 40)
                before = driver.wait_for(lambda: row if active_file(row := current(name, True), payload[name]) else None,
                                         f'nonzero native Tox byte progress for {name}', 35)
                png = ui.png()
                after = current(name, True)
                if (not active_file(after, payload[name]) or after['messageMarker'] != before['messageMarker']
                        or after['sent'] < before['sent']):
                    raise RuntimeError(f'Transfer {name} finished or changed during screenshot')
                print(f'{platform}: {name} real bytes {before["sent"]}–{after["sent"]}/{after["total"]}', flush=True)
                for label in (name, '陈亮', '正在传输', '取消传输', MEETING, '打开文件'):
                    if not ui.contains_text(label):
                        (diagnostics / f'blocked-{scene}.png').write_bytes(png)
                        raise RuntimeError(f'Transfer {name} did not display {label}')
                cancel_key = f'conversation_file_cancel:{before["messageMarker"]}'
                if not ui.visible(key=cancel_key):
                    (diagnostics / f'blocked-{scene}.png').write_bytes(png)
                    raise RuntimeError(f'The visible cancellation action is not keyed to {name}')
                if not set(job['expected']).issubset(OBSERVATIONS):
                    raise RuntimeError(f'Unimplemented media assertions for {job["key"]}')
                image = Path('images/toxee') / platform / scene / 'main.png'
                checks = {
                    'nativeTwoNodeTransport': True, 'direction': 'outgoing',
                    'messageMarker': before['messageMarker'], 'bytesBeforeImage': before['sent'],
                    'bytesAfterImage': after['sent'], 'totalBytes': after['total'],
                    'receiverMessageMarker': receiver['messageMarker'], 'peerPausedAfterNativeProgress': True,
                    'expectedPayloadSha256': payload[name]['sha256'],
                    'completedCompanionMessageMarker': companion['messageMarker'],
                    'completedCompanionReceiveSha256': payload[MEETING]['sha256'],
                    'completedCompanionReceiptLocation': companion_receipt['receiptLocation'],
                    'bootstrap': 'loopback TCP relay' if tcp_only else 'loopback UDP direct DHT',
                    'supportsCancelVisible': True, 'sameRowCancelKeyVerified': True,
                }
                evidence = {**{field: job[field] for field in ('key', 'caption', 'layer', 'conditions')},
                            'observed': list(OBSERVATIONS), 'steps': job['entry'].split(' → '),
                            'image': image.as_posix(), 'logical_size': driver.size_of(png),
                            'captured_at': datetime.now(timezone.utc).isoformat(),
                            'device': str(target) if platform == 'ios' else 'macOS 原生窗口',
                            'runtime': runtime, 'build': f"Toxee {version} · {facts['commit'][:12]} · kernel {facts['ui_kernel_sha256'][:12]}",
                            'build_inputs': facts | {'headless_native_sha256': checksum(library)}, 'checks': checks}
                return evidence, png, cancel_key

            headless.invoke('hold', name=name)
            if scene != RECOVERED:
                pick(name, system=scene == PICKED and platform == 'macos')
            else:
                place_result = inspect('recover')
                if place_result['stagedBytes'] != payload[name]['bytes']:
                    raise RuntimeError('Camera recovery did not stage the exact test photo')
                ui.require(key='recovered_capture_send')
                ui.tap_at_key('recovered_capture_send', onstage=True)
                ui.require(key=PICKER_BUTTON, seconds=15)
            evidence, png, cancel_key = during(scene, name)
            checks = evidence['checks']

            def same_remote():
                row = remote(name)
                return row if row and row['messageMarker'] == checks['receiverMessageMarker'] else None

            if scene == PICKED:
                ui.tap_at_key(cancel_key, onstage=True)
                driver.wait_for(lambda: (row := current(name, True)) and row['cancelled'] and
                                row['messageMarker'] == checks['messageMarker'], 'same sender row cancelled', 14)
                terminal = driver.wait_for(
                    lambda: row if (row := same_remote()) and not row['pending'] and not row['hasLiveHandle']
                    and not row['hasFilePath'] and row['sha256'] is None else None,
                    'native receiver observes the exact aborted transfer', 25)
                if not completed_companion():
                    raise RuntimeError('Cancelling the target affected the completed companion')
                checks.update(cancelTapped=True, nativeReceiverAborted=True, companionUnaffected=True,
                              nativeDocumentPicker=platform == 'macos')
                evidence['steps'].extend(['点同一条附件的取消传输', '核对接收端释放同一份附件的原生句柄且无完成文件'])
            else:
                headless.invoke('release')
                terminal = driver.wait_for(
                    lambda: row if (row := same_remote()) and row['sha256'] == payload[name]['sha256'] else None,
                    f'actual receiving peer SHA-256 for {name}', 120)
                checks['transferReceiptSha256'] = terminal['sha256']
                checks['transferReceiptLocation'] = terminal['receiptLocation']
                evidence['steps'].append('继续真实传输并核对接收端同一文件的 SHA-256')
            checks['terminalReceiverMarker'] = terminal['messageMarker']
            publish_terminal(driver, output, platform, rows, evidence, png)
            print(f"captured {evidence['key']} with terminal validation", flush=True)


def build_host_library(driver, source, diagnostics):
    native = source / 'third_party/tim2tox'
    directory = native / 'build/atlas-media-host'
    env = dict(os.environ, SDKROOT=driver.command('xcrun', '--sdk', 'macosx', '--show-sdk-path'))
    driver.build_step(['cmake', '-S', str(native), '-B', str(directory),
                       '-DCMAKE_BUILD_TYPE=Debug', '-DCMAKE_POLICY_VERSION_MINIMUM=3.5',
                       '-DBUILD_FFI=ON', '-DBUILD_TOXAV=ON', '-DMUST_BUILD_TOXAV=ON',
                       '-DDHT_BOOTSTRAP=ON', '-DBOOTSTRAP_DAEMON=ON', '-DTIM2TOX_ENABLE_TEST_HOOKS=OFF'],
                      source, diagnostics / 'host-configure.log', env)
    driver.build_step(['cmake', '--build', str(directory), '--target', 'tim2tox_ffi', '-j6'],
                      source, diagnostics / 'host-build.log', env)
    return directory / 'ffi/libtim2tox_ffi.dylib'


def build_live(driver, request, rows):
    source, output = Path(request['source']), Path(request['output'])
    platform = request['jobs'][0]['platform']
    diagnostics = output / 'diagnostics' / f'toxee-{platform}' / 'media-live'
    diagnostics.mkdir(parents=True, exist_ok=True)
    bundle_id = 'com.toxee.app.uiatlas.medialive' + uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix='ui-atlas-toxee-media-live-') as scratch:
        with overlay(source) as fingerprint:
            app, bundle, version, facts = driver.build(source, platform, bundle_id, diagnostics)
        facts['live_media_fixture_sha256'] = fingerprint
        facts['live_media_peer_sha256'] = checksum(HERE / 'media_live_peer.dart')
        library = (build_host_library(driver, source, diagnostics) if platform == 'ios' else
                   source / 'third_party/tim2tox/build/ffi/libtim2tox_ffi.dylib')
        if not library.is_file():
            raise RuntimeError('Expected source-built macOS library for native Tox receiving peer')
        capture_live(driver, request, app, bundle, version, facts, rows, Path(scratch), library)
