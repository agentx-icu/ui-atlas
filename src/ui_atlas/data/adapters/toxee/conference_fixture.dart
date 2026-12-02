// Debug-run fixture for Atlas. The normal bridge remains the default.
// Controlled branches return to the production session controller; they
// never open media devices, attach peers, or emit received audio frames.
import 'dart:convert';
import 'dart:developer' as developer;

import 'package:toxee/call/av_conference_session_bridge.dart';
import 'package:toxee/sdk_fake/fake_uikit_core.dart';
import 'package:toxee/util/prefs.dart';

enum _AtlasConferenceMode { native, fail, active }

_AtlasConferenceMode _mode = _AtlasConferenceMode.native;

void registerAtlasConferenceFixture() {
  developer.registerExtension('ext.ui_atlas.conferenceFixture', (
    _,
    args,
  ) async {
    final requested = args['mode'];
    if (requested == 'create') {
      final im = FakeUIKit.instance.im;
      final service = im?.ffi;
      if (im == null || service == null) return _response({'ok': false});
      const name = '周末徒步队';
      final group = await service.createGroup(name, groupType: 'av_conference');
      if (group == null || group.isEmpty) return _response({'ok': false});
      await Prefs.setGroupName(group, name);
      await im.refreshConversations();
      return _response({
        'ok': true,
        'group': group,
        'kind': service.storedGroupKind(group),
      });
    }
    if (requested == 'native-state') {
      final bridge = FakeUIKit.instance.callServiceManager?.conferenceBridge;
      return _response({
        'ok': bridge != null,
        'ownsGroup': bridge?.activeGroupId == args['group'],
        'sentFrames': bridge?.sentFrameCount,
      });
    }
    final modes = _AtlasConferenceMode.values.where(
      (mode) => mode.name == requested,
    );
    if (modes.isEmpty) {
      return _response({'ok': false});
    }
    _mode = modes.single;
    return developer.ServiceExtensionResponse.result(
      jsonEncode({'ok': true, 'mode': _mode.name}),
    );
  });
}

developer.ServiceExtensionResponse _response(Map<String, Object?> value) =>
    developer.ServiceExtensionResponse.result(jsonEncode(value));

AvConferenceSessionBridge atlasConferenceBridge(
  AvConferenceSessionBridge live,
) {
  return _mode == _AtlasConferenceMode.native ? live : _AtlasConferenceBridge();
}

class _AtlasConferenceBridge implements AvConferenceSessionBridge {
  AvConferenceSessionOwner? _owner;
  String? _group;

  bool _owns(String groupId, AvConferenceSessionOwner owner) =>
      _group == groupId && identical(_owner, owner);

  @override
  Future<AvConferenceEnableResult> enable({
    required String groupId,
    required String displayName,
    required AvConferenceSessionOwner owner,
    required AvConferenceAudioFrameCallback onAudioFrame,
    AvConferenceMediaStateCallback? onMediaStateChanged,
    bool Function()? canEnable,
  }) async {
    if (_mode != _AtlasConferenceMode.active || !(canEnable?.call() ?? true)) {
      return AvConferenceEnableResult.failed;
    }
    _owner = owner;
    _group = groupId;
    return AvConferenceEnableResult.enabled;
  }

  @override
  Future<bool> disable({
    required String groupId,
    required AvConferenceSessionOwner owner,
  }) async {
    if (!_owns(groupId, owner)) return false;
    _clear();
    return true;
  }

  @override
  Future<bool> setMicMuted({
    required String groupId,
    required AvConferenceSessionOwner owner,
    required bool muted,
  }) async => _owns(groupId, owner);

  @override
  Future<bool> setDeafened({
    required String groupId,
    required AvConferenceSessionOwner owner,
    required bool deafened,
  }) async => _owns(groupId, owner);

  @override
  void clearReceiveCallback({
    required String groupId,
    required AvConferenceSessionOwner owner,
  }) {
    if (_owns(groupId, owner)) _clear();
  }

  void _clear() {
    _owner = null;
    _group = null;
  }
}
