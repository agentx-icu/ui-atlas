// Read-only transfer observations and the existing camera-loss staging input.
// This fixture never modifies message/progress state or intercepts native FFI.
import 'dart:async';
import 'dart:convert';
import 'dart:developer';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';
import 'package:tencent_cloud_chat_message/tencent_cloud_chat_message_input/mobile/tencent_cloud_chat_message_camera.dart';

import 'navigation/app_navigation.dart';
import 'sdk_fake/fake_uikit_core.dart';
import 'util/camera_capture_recovery.dart';
import 'util/ffi_chat_service_account_key.dart';
import 'util/prefs.dart';

void registerAtlasLiveMedia() {
  if (!kDebugMode || !const bool.fromEnvironment('TOXEE_L3_TEST')) return;
  final sent = <String, ({int received, int total})>{};
  StreamSubscription<Object?>? progressSubscription;
  Object? watchedService;
  String? watchedPeer;
  registerExtension('ext.ui_atlas.liveMedia', (_, args) async {
    final account = (await Prefs.getCurrentAccountToxId())?.toUpperCase() ?? '';
    final peer = (args['peer'] ?? '').toUpperCase();
    final seed = await Prefs.getL3SeedToxIds();
    final service = FakeUIKit.instance.im?.ffi;
    if (service == null ||
        account.length < 64 ||
        !seed.contains(account.substring(0, 64)) ||
        !RegExp(r'^[A-F0-9]{64}$').hasMatch(peer) ||
        service.isSelfPeer(peer)) {
      return ServiceExtensionResponse.result('{"ok":false}');
    }
    try {
      final result = <String, Object?>{'ok': true};
      switch (args['action']) {
        case 'observe':
          if (!identical(watchedService, service) || watchedPeer != peer) {
            await progressSubscription?.cancel();
            sent.clear();
            watchedService = service;
            watchedPeer = peer;
            progressSubscription = service.progressUpdates.listen((event) {
              final id = event.msgID;
              if (!event.isSend ||
                  id == null ||
                  event.total <= 0 ||
                  !event.peerId.toUpperCase().startsWith(peer))
                return;
              if (!sent.containsKey(id) && sent.length == 32) {
                sent.remove(sent.keys.first);
              }
              sent[id] = (received: event.received, total: event.total);
            });
          }
        case 'recover':
          final documents = await getApplicationDocumentsDirectory();
          final photo = File(
            '${documents.path}/AtlasMediaLive/AtlasRecoveredLeaf.png',
          );
          if (!await photo.exists()) throw StateError('No staged Atlas photo');
          await CameraCaptureRecovery.remember(
            accountKey: service.accountKey,
            userId: peer,
          );
          await CameraCaptureRecovery.stage(
            retrieve: () async =>
                LostCameraCapture(path: photo.path, isVideo: false),
          );
          final pending = await CameraCaptureRecovery.pendingFor(
            service.accountKey,
          );
          if (pending == null ||
              pending.userId != peer ||
              pending.isVideo ||
              pending.isFile ||
              !await File(pending.path).exists()) {
            throw StateError(
              'The original peer and staged photo were not preserved',
            );
          }
          if (!await navigateToHomeIfPossible(service)) {
            throw StateError(
              'Could not open the production home recovery route',
            );
          }
          result['stagedBytes'] = await File(pending.path).length();
        case 'files':
          if (!identical(watchedService, service) || watchedPeer != peer) {
            throw StateError('Native send observations are not active');
          }
          result['rows'] = [
            for (final row in service.getHistory(peer))
              if (row.fileName != null || row.filePath != null)
                (() {
                  final ids = [
                    if (row.msgID case final id?) id,
                    ...row.altMsgIds,
                  ];
                  final progress = ids
                      .map((id) => sent[id])
                      .firstWhere((row) => row != null, orElse: () => null);
                  return {
                    'name':
                        row.fileName ??
                        row.filePath!.split(Platform.pathSeparator).last,
                    'messageMarker': row.msgID,
                    'outgoing': row.isSelf,
                    'complete': row.isOutgoingFileComplete,
                    'failed': row.isFailed,
                    'pending': row.isPending,
                    'cancelled': row.isCancelled,
                    'sent': progress?.received,
                    'total': progress?.total,
                    'filePath': row.filePath,
                  };
                })(),
          ];
        default:
          throw ArgumentError('Unknown Atlas live media action');
      }
      return ServiceExtensionResponse.result(jsonEncode(result));
    } on Object catch (error) {
      return ServiceExtensionResponse.result(
        jsonEncode({'ok': false, 'error': error.runtimeType.toString()}),
      );
    }
  });
}
