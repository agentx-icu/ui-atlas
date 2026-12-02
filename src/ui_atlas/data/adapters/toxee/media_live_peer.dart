// The headless peer uses the real native Tox library. JSON only coordinates
// its independent, throwaway account and exposes transfer observations.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:path_provider_platform_interface/path_provider_platform_interface.dart';
import 'package:tencent_cloud_chat_sdk/native_im/bindings/native_library_manager.dart'
    show setNativeLibraryName, setNativeLibraryPath;
import 'package:tim2tox_dart/ffi/tim2tox_ffi.dart';
import 'package:tim2tox_dart/service/ffi_chat_service.dart';

import '../../third_party/tim2tox/auto_tests/test/test_fixtures.dart'
    show MockPreferencesService;

class _PeerPaths extends PathProviderPlatform {
  _PeerPaths(this.root);

  final Directory root;

  Future<String> _path(String name) async =>
      (await Directory('${root.path}/$name').create()).path;

  @override
  Future<String> getTemporaryPath() => _path('temporary');

  @override
  Future<String> getApplicationSupportPath() => _path('app-support');

  @override
  Future<String> getApplicationDocumentsPath() => _path('documents');

  @override
  Future<String> getApplicationCachePath() => _path('cache');

  @override
  Future<String> getDownloadsPath() => _path('downloads');
}

Future<void> _write(Directory exchange, String name, Object value) async {
  final destination = '${exchange.path}/$name.json';
  final staging = File('$destination.pending');
  await staging.writeAsString(jsonEncode(value), flush: true);
  await staging.rename(destination);
}

bool _isKey(String value) => RegExp(r'^[0-9A-Fa-f]{64}$').hasMatch(value);

void main() {
  test(
    'Atlas headless peer uses real Tox file transfers',
    () async {
      TestWidgetsFlutterBinding.ensureInitialized();
      final env = Platform.environment;
      final exchange = Directory(env['ATLAS_MEDIA_EXCHANGE']!);
      final received = Directory('${exchange.path}/received');
      final downloads = Directory('${exchange.path}/downloads');
      final imageStorage = Directory('${exchange.path}/avatars');
      await received.create();
      await downloads.create();
      await imageStorage.create();
      final library = env['ATLAS_MEDIA_NATIVE']!;
      Tim2ToxFfi.setLibraryPathOverride(library);
      setNativeLibraryName('tim2tox_ffi');
      setNativeLibraryPath(library);
      PathProviderPlatform.instance = _PeerPaths(exchange);
      final preferences = MockPreferencesService();
      await preferences.setDownloadsDirectory(downloads.path);
      await preferences.setAutoDownloadSizeLimit(30);
      final service = FfiChatService(
        preferencesService: preferences,
        historyDirectory: '${exchange.path}/history',
        queueFilePath: '${exchange.path}/queue.json',
        fileRecvPath: received.path,
        avatarsPath: imageStorage.path,
      );
      final progress = <String, ({int received, int total})>{};
      String? peer;
      String? holdName;
      String? heldId;
      String? holdError;
      var holdConfirmed = false;
      final subscription = service.progressUpdates.listen((event) {
        if (event.msgID case final id?) {
          progress[id] = (received: event.received, total: event.total);
          if (peer != null &&
              holdName != null &&
              heldId == null &&
              event.received > 0 &&
              event.received < event.total) {
            for (final row in service.getHistory(peer!)) {
              if (row.isSelf || row.msgID != id || row.fileName != holdName)
                continue;
              final (sender, number, _) = service.getFileTransferInfoFromMsgID(
                id,
              );
              if (sender == null || number == null) continue;
              heldId = id;
              unawaited(
                service
                    .pauseFileTransfer(sender, number)
                    .then(
                      (_) {
                        holdConfirmed = true;
                      },
                      onError: (Object error) {
                        holdError = error.toString();
                      },
                    ),
              );
              break;
            }
          }
        }
      });
      try {
        await service.init(profileDirectory: '${exchange.path}/profile');
        await service.login(userId: 'Atlas-media-peer', userSig: 'atlas');
        await service.startPolling();
        final address = service.getSelfToxId();
        final dht = service.getDhtId();
        if (address == null ||
            address.length != 76 ||
            dht == null ||
            !_isKey(dht)) {
          throw StateError('Native host identity is unavailable');
        }
        await _write(exchange, 'endpoint', {
          'address': address,
          'dht': dht,
          'pid': pid,
          'udpPort': service.getUdpPort(),
        });
        for (var index = 1; index < 2000; index++) {
          final request = File('${exchange.path}/request-$index.json');
          while (!await request.exists()) {
            await Future<void>.delayed(const Duration(milliseconds: 35));
          }
          final args =
              jsonDecode(await request.readAsString()) as Map<String, dynamic>;
          try {
            final result = <String, Object?>{'ok': true};
            switch (args['action']) {
              case 'stop':
                await _write(exchange, 'response-$index', result);
                return;
              case 'pair':
                final candidate = args['peer'] as String;
                final peerDht = args['dht'] as String;
                if (peer != null || !_isKey(candidate) || !_isKey(peerDht)) {
                  throw StateError('Invalid or repeated peer assignment');
                }
                await service.acceptFriendRequest(candidate);
                if (!await service.addBootstrapNode(
                  '127.0.0.1',
                  args['port'] as int,
                  peerDht,
                )) {
                  throw StateError(
                    'Could not attach the client loopback relay',
                  );
                }
                peer = candidate;
              case 'online':
                result['online'] = (await service.getFriendList()).any(
                  (friend) =>
                      friend.userId.toUpperCase().startsWith(peer!) &&
                      friend.online,
                );
              case 'hold':
                holdName = args['name'] as String;
                heldId = null;
                holdError = null;
                holdConfirmed = false;
              case 'release':
                holdName = null;
                if (heldId case final id?) {
                  final (sender, number, _) = service
                      .getFileTransferInfoFromMsgID(id);
                  if (sender != null && number != null)
                    await service.resumeFileTransfer(sender, number);
                }
              case 'send':
                final name = args['name'] as String;
                if (!RegExp(
                  r'^Atlas[A-Za-z]+\.(pdf|txt|png)$',
                ).hasMatch(name)) {
                  throw ArgumentError('Only named Atlas payloads may be sent');
                }
                final file = File('${exchange.path}/supply/$name');
                final row = await service.sendFile(peer!, file.path);
                if (row == null || row.msgID == null)
                  throw StateError('No outgoing row');
                result['messageMarker'] = row.msgID;
              case 'files':
                result['heldMessageMarker'] = holdConfirmed ? heldId : null;
                result['holdError'] = holdError;
                result['rows'] = [
                  for (final row in service.getHistory(peer!))
                    if (row.fileName != null || row.filePath != null)
                      {
                        'name':
                            row.fileName ??
                            row.filePath!.split(Platform.pathSeparator).last,
                        'messageMarker': row.msgID,
                        'outgoing': row.isSelf,
                        'complete': row.isOutgoingFileComplete,
                        'failed': row.isFailed,
                        'pending': row.isPending,
                        'cancelled': row.isCancelled,
                        'hasFilePath': row.filePath?.isNotEmpty == true,
                        'hasLiveHandle':
                            row.msgID != null &&
                            service
                                    .getFileTransferInfoFromMsgID(row.msgID!)
                                    .$2 !=
                                null,
                        'sent': progress[row.msgID]?.received,
                        'total': progress[row.msgID]?.total,
                        ...await _receivedFile(
                          received,
                          downloads,
                          imageStorage,
                          row.isSelf,
                          row.isPending,
                          row.filePath,
                        ),
                      },
                ];
              default:
                throw ArgumentError('Unknown Atlas media peer action');
            }
            await _write(exchange, 'response-$index', result);
          } on Object catch (error) {
            await _write(exchange, 'response-$index', {
              'ok': false,
              'error': error.toString(),
            });
          }
        }
        throw StateError('Atlas peer command budget exhausted');
      } finally {
        await subscription.cancel();
        await service.dispose();
      }
    },
    timeout: const Timeout(Duration(minutes: 12)),
  );
}

Future<Map<String, String?>> _receivedFile(
  Directory received,
  Directory downloads,
  Directory imageStorage,
  bool outgoing,
  bool pending,
  String? path,
) async {
  if (outgoing || pending || path == null)
    return {'sha256': null, 'receiptLocation': null};
  final file = File(path);
  if (!await file.exists()) return {'sha256': null, 'receiptLocation': null};
  final resolved = await file.resolveSymbolicLinks();
  for (final (directory, location) in [
    (downloads, 'isolated-downloads'),
    (received, 'isolated-native-receive'),
    (imageStorage, 'isolated-image-storage'),
  ]) {
    final root = await directory.resolveSymbolicLinks();
    if (resolved.startsWith('$root${Platform.pathSeparator}')) {
      return {
        'sha256': (await sha256.bind(File(resolved).openRead()).first)
            .toString(),
        'receiptLocation': location,
      };
    }
  }
  throw StateError(
    'Completed receipt escaped the dedicated native peer directory',
  );
}
