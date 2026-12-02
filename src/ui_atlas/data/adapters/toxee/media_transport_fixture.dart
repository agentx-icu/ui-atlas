part of 'ffi_chat_service.dart';

// Installed only into an isolated atlas debug build. Replace just the next
// matching native offer. Product sendFile creates the history row and the real
// production progress handler consumes the replayed numeric transport event.
final _atlasOffers = Expando<Map<(String, String), int>>();
const _atlasFiles = {
  'AtlasMeeting.txt',
  'AtlasTrailGuide.txt',
  'AtlasPickedRoute.txt',
};
const _atlasPayload = 'Atlas fixture: meet at the north gate\n';
const _atlasRecoveredFile = 'AtlasRecoveredLeaf.png';
const _atlasRecoveredDigest =
    '454b2dee2231ae91587e1d4d013ac7e9c148d0eedc8031e6a2c20c330c5cf5e8';
int _atlasNextId = 1900000000;

bool _isAtlasAttachment(File file) {
  if (!file.existsSync()) return false;
  final name = p.basename(file.path);
  if (name == _atlasRecoveredFile) {
    return sha256.convert(file.readAsBytesSync()).toString() ==
        _atlasRecoveredDigest;
  }
  return _atlasFiles.contains(name) &&
      p.basename(p.dirname(file.path)).startsWith('l3attach') &&
      file.readAsStringSync() == _atlasPayload;
}

({int result, int? transferId})? _atlasMediaOffer(
  FfiChatService service,
  String peer,
  String path,
) {
  final offer = _atlasOffers[service]?.remove((peer.toUpperCase(), path));
  return offer == null ? null : (result: 1, transferId: offer);
}

extension AtlasMediaTransport on FfiChatService {
  int offerAtlasFile(String peer, String path) {
    final file = File(path);
    if (p.canonicalize(path) != path || !_isAtlasAttachment(file)) {
      throw ArgumentError('Unexpected atlas attachment contents or path');
    }
    final pending = _atlasOffers[this] ??= {};
    final key = (normalizeToxId(peer).toUpperCase(), path);
    if (pending.containsKey(key)) throw StateError('Atlas offer already armed');
    return pending[key] = _atlasNextId++;
  }

  Future<Map<String, Object?>> replayAtlasFile(
    String peer,
    int transfer,
    int sent,
  ) async {
    final instance = _ffi.getCurrentInstanceId();
    final send = _trackedFileSends[(instance, transfer)];
    if (send == null ||
        send.peerId.toUpperCase() != normalizeToxId(peer).toUpperCase() ||
        !_isAtlasAttachment(File(send.path))) {
      throw StateError('Atlas replay does not match the real tracked send');
    }
    final total = File(send.path).lengthSync();
    if (sent != total && sent != (total * .47).round()) {
      throw StateError('Unexpected atlas fixture byte count');
    }
    _handleTrackedFileSendEvent(
      'file_send_progress:$instance:$transfer:$sent:$total',
    );
    if (sent == total) await _saveHistoryStrict(send.peerId);
    return atlasFileState(send.peerId, p.basename(send.path))
      ..addAll({'sent': sent, 'total': total});
  }

  Map<String, Object?> atlasFileState(String peer, String fileName) {
    final rows = getHistory(peer).where((row) => row.fileName == fileName);
    final row = rows.single;
    final path = row.filePath;
    return {
      'completed': row.isOutgoingFileComplete,
      'pending': row.isPending,
      'failed': row.isFailed,
      'outgoing': row.isSelf,
      'readableBytesMatch': path != null && _isAtlasAttachment(File(path)),
      'messageMarker': sha256.convert(utf8.encode(row.msgID ?? '')).toString(),
    };
  }
}
