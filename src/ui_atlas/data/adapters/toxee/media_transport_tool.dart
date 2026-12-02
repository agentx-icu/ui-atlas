// Only the debug atlas harness imports this file. Authorization is the existing
// L3 seed-account marker on the currently active temporary account.
import 'dart:convert';
import 'dart:developer';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:tencent_cloud_chat_message/tencent_cloud_chat_message_input/mobile/tencent_cloud_chat_message_camera.dart';
import 'package:tim2tox_dart/service/ffi_chat_service.dart';

import 'atlas_media_recovery_fixture.dart';
import 'navigation/app_navigation.dart';
import 'sdk_fake/fake_uikit_core.dart';
import 'ui/home/recovered_capture_dialog.dart';
import 'util/camera_capture_recovery.dart';
import 'util/ffi_chat_service_account_key.dart';
import 'util/prefs.dart';

Future<Map<String, Object>> _recoverPhoto(
  FfiChatService service,
  String peer,
) async {
  final temp = await Directory.systemTemp.createTemp('atlas-capture-');
  try {
    final photo = File('${temp.path}/$atlasRecoveredName');
    await photo.writeAsBytes(base64Decode(atlasRecoveredPng), flush: true);
    await CameraCaptureRecovery.remember(
      accountKey: service.accountKey,
      userId: peer,
    );
    await CameraCaptureRecovery.stage(
      retrieve: () async => LostCameraCapture(path: photo.path, isVideo: false),
    );
    final pending = await CameraCaptureRecovery.pendingFor(service.accountKey);
    if (pending == null ||
        pending.userId != peer ||
        pending.isVideo ||
        pending.isFile ||
        !File(pending.path).existsSync()) {
      throw StateError('The account did not stage its exact photo fixture');
    }
    final transfer = service.offerAtlasFile(peer, pending.path);
    if (!await navigateToHomeIfPossible(service)) {
      throw StateError('Could not reopen the production home route');
    }
    return {'transfer': transfer, 'bytes': atlasRecoveredBytes};
  } finally {
    await temp.delete(recursive: true);
  }
}

Map<String, Object> _photoPreview() {
  var decoded = false;
  void visit(Element element, bool inDialog) {
    final widget = element.widget;
    if (widget is Offstage && widget.offstage) return;
    final inside = inDialog || widget is RecoveredCaptureDialog;
    if (inside && widget is RawImage && widget.image != null) decoded = true;
    if (!decoded) element.visitChildren((child) => visit(child, inside));
  }

  final root = WidgetsBinding.instance.rootElement;
  if (root != null) visit(root, false);
  return {'previewDecoded': decoded};
}

void registerAtlasMediaTransport() {
  if (!kDebugMode || !const bool.fromEnvironment('TOXEE_L3_TEST')) return;
  registerExtension('ext.ui_atlas.mediaTransport', (_, arguments) async {
    final peer = arguments['peer'] ?? '';
    final account = (await Prefs.getCurrentAccountToxId())?.toUpperCase() ?? '';
    final seeds = await Prefs.getL3SeedToxIds();
    final service = FakeUIKit.instance.im?.ffi;
    if (service == null ||
        account.length < 64 ||
        !seeds.contains(account.substring(0, 64)) ||
        !RegExp(r'^[0-9a-fA-F]{64}$').hasMatch(peer) ||
        service.isSelfPeer(peer)) {
      return ServiceExtensionResponse.result(jsonEncode({'ok': false}));
    }
    try {
      final state = switch (arguments['action']) {
        'offer' => {
          'transfer': service.offerAtlasFile(peer, arguments['path']!),
        },
        'replay' => await service.replayAtlasFile(
          peer,
          int.parse(arguments['transfer']!),
          int.parse(arguments['sent']!),
        ),
        'read' => service.atlasFileState(peer, arguments['filename']!),
        'recover' => await _recoverPhoto(service, peer),
        'preview' => _photoPreview(),
        _ => throw ArgumentError('Unknown atlas transport action'),
      };
      return ServiceExtensionResponse.result(
        jsonEncode({'ok': true, ...state}),
      );
    } on Object catch (error) {
      return ServiceExtensionResponse.result(
        jsonEncode({'ok': false, 'error': error.runtimeType.toString()}),
      );
    }
  });
}
