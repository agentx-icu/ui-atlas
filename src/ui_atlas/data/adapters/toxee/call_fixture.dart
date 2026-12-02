// Isolated Atlas fixture for the live call UI. There is no remote peer,
// microphone access, or camera access in this test path.
import 'dart:convert';
import 'dart:developer' as developer;
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:tim2tox_dart/service/ffi_chat_service.dart';
import 'package:toxee/call/call_audio_platform.dart';
import 'package:toxee/call/call_service_manager.dart';
import 'package:toxee/call/call_state_notifier.dart';
import 'package:toxee/sdk_fake/fake_uikit_core.dart';

class _AtlasCallManager extends CallServiceManager {
  _AtlasCallManager(FfiChatService service, this.state)
    : super(service, state) {
    _select('earpiece');
  }

  final CallStateNotifier state;
  final _audio = ValueNotifier(const CallAudioState());

  @override
  bool get isCallingAvailable => true;

  @override
  ValueListenable<CallAudioState> get audioState => _audio;

  @override
  Future<void> acceptCall() async {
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
  Future<void> selectAudioRoute(String id) async => _select(id);

  void _select(String id) {
    _audio.value = CallAudioState(
      sessionActive: true,
      selectedRouteId: Platform.isIOS ? id : null,
      routes: Platform.isIOS
          ? [
              CallAudioRoute(
                id: 'earpiece',
                kind: CallAudioRouteKind.earpiece,
                label: '听筒',
                selected: id == 'earpiece',
              ),
              CallAudioRoute(
                id: 'speaker',
                kind: CallAudioRouteKind.speaker,
                label: '扬声器',
                selected: id == 'speaker',
              ),
            ]
          : const [],
    );
  }
}

void registerAtlasCallFixture() {
  _AtlasCallManager? manager;
  developer.registerExtension('ext.ui_atlas.callFixture', (_, args) async {
    final kit = FakeUIKit.instance;
    final state = kit.callStateNotifier;
    final service = kit.im?.ffi;
    if (state == null || service == null) {
      return developer.ServiceExtensionResponse.result(
        jsonEncode({'ok': false}),
      );
    }
    if (manager == null) {
      manager = _AtlasCallManager(service, state);
      kit.callServiceManager = manager;
      kit.callSystemReady.value = false;
      await Future<void>.delayed(const Duration(milliseconds: 160));
      kit.callSystemReady.value = true;
    }
    if (args['mode'] == 'reset') {
      state.endCall();
      state.setState(CallUIState.idle);
      await Future<void>.delayed(const Duration(milliseconds: 500));
    } else if (args['mode'] == 'audio') {
      state.startRinging(
        mode: CallMode.audio,
        direction: CallDirection.incoming,
        inviteID: 'atlas-isolated-audio',
        remoteUserID: args['peer']!,
        remoteNickname: '陈亮',
      );
    } else {
      return developer.ServiceExtensionResponse.result(
        jsonEncode({'ok': false}),
      );
    }
    return developer.ServiceExtensionResponse.result(jsonEncode({'ok': true}));
  });
}
