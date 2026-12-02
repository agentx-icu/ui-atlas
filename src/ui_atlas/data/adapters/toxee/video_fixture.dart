// Debug Atlas fixture for the production call overlay. Frames are synthetic,
// and the fixture never starts microphone, camera, or peer media channels.
import 'dart:convert';
import 'dart:developer' as developer;
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:tim2tox_dart/service/ffi_chat_service.dart';
import 'package:toxee/call/call_audio_platform.dart';
import 'package:toxee/call/call_media_capabilities.dart';
import 'package:toxee/call/call_service_manager.dart';
import 'package:toxee/call/call_state_notifier.dart';
import 'package:toxee/call/camera_availability.dart';
import 'package:toxee/sdk_fake/fake_uikit_core.dart';

class _AtlasVideoCallManager extends CallServiceManager {
  _AtlasVideoCallManager(FfiChatService service, this.state)
    : super(service, state);

  final CallStateNotifier state;

  final _audio = ValueNotifier(
    CallAudioState(
      sessionActive: true,
      selectedRouteId: Platform.isIOS ? 'atlas-earpiece' : null,
      routes: Platform.isIOS
          ? const [
              CallAudioRoute(
                id: 'atlas-earpiece',
                kind: CallAudioRouteKind.earpiece,
                label: '听筒',
                selected: true,
              ),
            ]
          : const [],
    ),
  );
  final _remote = ValueNotifier<ui.Image?>(null);
  final _preview = ValueNotifier<ui.Image?>(null);

  @override
  bool get isCallingAvailable => true;

  @override
  ValueListenable<CallAudioState> get audioState => _audio;

  @override
  ValueListenable<ui.Image?> get remoteVideo => _remote;

  @override
  Listenable get previewListenable => _preview;

  @override
  Widget? get localPreview => _preview.value == null
      ? null
      : RawImage(
          key: const ValueKey('atlas-video-local-frame'),
          image: _preview.value,
          fit: BoxFit.cover,
        );

  @override
  Future<void> acceptCall() async {
    _remote.value ??= _sampleFrame(local: false);
    if (CallMediaCapabilities.supportsVideoCapture()) {
      _preview.value ??= _sampleFrame(local: true);
    } else {
      state.disableLocalVideo();
    }
    state.enterCall();
    state.setCallQuality(CallQuality.good);
  }

  @override
  Future<void> rejectCall() async => state.endCall();

  @override
  Future<void> hangUp() async => state.endCall();

  @override
  Future<void> toggleMute() async => state.toggleMute();

  @override
  Future<void> toggleVideo() async {
    if (!CallMediaCapabilities.supportsVideoCapture()) return;
    state.toggleVideo();
    if (state.isVideoEnabled) {
      _preview.value ??= _sampleFrame(local: true);
      CameraAvailability.apply(unavailable: false, reason: 0);
    }
  }

  @override
  Future<void> switchCamera() async {}

  @override
  Future<void> selectAudioRoute(String routeId) async {}

  Future<void> reset() async {
    state.endCall();
    state.setState(CallUIState.idle);
    final previousRemote = _remote.value;
    final previousPreview = _preview.value;
    _remote.value = null;
    _preview.value = null;
    CameraAvailability.apply(unavailable: false, reason: 0);
    await Future<void>.delayed(const Duration(milliseconds: 550));
    previousRemote?.dispose();
    previousPreview?.dispose();
  }
}

ui.Image _sampleFrame({required bool local}) {
  final width = local ? 216 : 640;
  final height = local ? 288 : 360;
  const colors = <Color>[
    Color(0xff185d65),
    Color(0xff284970),
    Color(0xff594569),
    Color(0xff975c43),
  ];
  final recorder = ui.PictureRecorder();
  final canvas = Canvas(recorder);
  final paint = Paint();
  for (var column = 0; column < colors.length; column++) {
    paint.color = colors[(column + (local ? 2 : 0)) % colors.length];
    canvas.drawRect(
      Rect.fromLTRB(
        width * column / colors.length,
        0,
        width * (column + 1) / colors.length,
        height.toDouble(),
      ),
      paint,
    );
  }
  final heading = ui.ParagraphBuilder(
    ui.ParagraphStyle(textAlign: TextAlign.center, fontSize: local ? 19 : 29),
  )..pushStyle(ui.TextStyle(color: const Color(0xffffffff)));
  heading.addText(local ? 'ATLAS / LOCAL SAMPLE' : 'ATLAS / REMOTE SAMPLE');
  final label = heading.build()
    ..layout(ui.ParagraphConstraints(width: width.toDouble()));
  canvas.drawParagraph(label, Offset(0, (height - label.height) / 2));
  final picture = recorder.endRecording();
  try {
    return picture.toImageSync(width, height);
  } finally {
    picture.dispose();
  }
}

void registerAtlasVideoFixture() {
  _AtlasVideoCallManager? manager;
  developer.registerExtension('ext.ui_atlas.videoFixture', (_, args) async {
    developer.ServiceExtensionResponse result(bool ok) =>
        developer.ServiceExtensionResponse.result(jsonEncode({'ok': ok}));

    final kit = FakeUIKit.instance;
    final state = kit.callStateNotifier;
    final service = kit.im?.ffi;
    if (state == null || service == null) return result(false);

    if (manager == null) {
      manager = _AtlasVideoCallManager(service, state);
      kit.callServiceManager = manager;
      kit.callSystemReady.value = false;
      await Future<void>.delayed(const Duration(milliseconds: 160));
      kit.callSystemReady.value = true;
    }
    switch (args['mode']) {
      case 'reset':
        await manager!.reset();
      case 'receive-only':
      case 'camera-supported':
        final peer = args['peer'];
        if (peer == null || peer.isEmpty) return result(false);
        CallMediaCapabilities.setDeviceHasCameraOverride(
          args['mode'] == 'camera-supported',
        );
        state.startRinging(
          mode: CallMode.video,
          direction: CallDirection.incoming,
          inviteID: 'atlas-isolated-video',
          remoteUserID: peer,
          remoteNickname: '陈亮',
        );
      case 'paused':
      case 'unavailable':
        if (state.state != CallUIState.inCall || state.mode != CallMode.video) {
          return result(false);
        }
        CameraAvailability.apply(
          unavailable: true,
          reason: args['mode'] == 'paused' ? 4 : 1,
        );
      case 'verify-camera-off':
        return result(
          state.state == CallUIState.inCall && !state.isVideoEnabled,
        );
      default:
        return result(false);
    }
    return result(true);
  });
}
