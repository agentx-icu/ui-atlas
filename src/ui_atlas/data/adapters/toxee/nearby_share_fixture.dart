import 'dart:async';
import 'dart:convert';
import 'dart:developer' as developer;
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:tim2tox_dart/service/rendezvous_transport.dart';
import 'package:toxee/nearby/location_source.dart';
import 'package:toxee/nearby/nearby_controller.dart';
import 'package:toxee/nearby/nearby_crypto.dart';
import 'package:toxee/nearby/nearby_records.dart';
import 'package:toxee/nearby/nearby_service.dart';
import 'package:toxee/nearby/nearby_transport.dart';
import 'package:toxee/ui/testing/nearby_ui_keys.dart';

void registerAtlasNearbyShare() {
  final transport = _AtlasWire();
  NearbyController.locationSourceOverride = _AtlasLocation();
  NearbyController.transportOverride = (_) => transport;
  developer.registerExtension('ext.ui_atlas.nearbyShare', (
    method,
    parameters,
  ) async {
    final address = parameters['expectAddress']?.toLowerCase();
    return developer.ServiceExtensionResponse.result(
      jsonEncode({
        'addressMatched':
            address != null &&
            transport.intents.any((item) => item.address == address),
        'verifiedIntents': transport.intents.length,
        'privateAttempts': transport.privateAttempts,
        'pendingControlVisible': _pendingControlVisible(),
      }),
    );
  });
}

bool _pendingControlVisible() {
  var matches = 0;
  void visit(Element element) {
    final widget = element.widget;
    if (widget is Offstage && widget.offstage) return;
    if (widget is FilledButton &&
        widget.key == NearbyUiKeys.nearbyGreetingPending &&
        widget.onPressed == null &&
        ModalRoute.isCurrentOf(element) != false) {
      final box = element.findRenderObject();
      if (box is RenderBox &&
          box.attached &&
          box.hasSize &&
          !box.size.isEmpty) {
        final view = View.of(element);
        final bounds =
            Offset.zero & (view.physicalSize / view.devicePixelRatio);
        final button = box.localToGlobal(Offset.zero) & box.size;
        if (bounds.intersect(button) == button) matches++;
      }
    }
    element.visitChildren(visit);
  }

  final root = WidgetsBinding.instance.rootElement;
  if (root != null) visit(root);
  return matches == 1;
}

class _AtlasLocation implements LocationSource {
  @override
  Future<LocationFix> currentFix({
    Duration timeout = const Duration(seconds: 15),
  }) async =>
      LocationFix(latitude: 0, longitude: 0, accuracyM: 15, at: DateTime.now());

  @override
  Future<bool> openSettings() async => false;

  @override
  Future<LocationPermissionState> permissionState() async =>
      LocationPermissionState.granted;

  @override
  Future<LocationPermissionState> requestPermission() async =>
      LocationPermissionState.granted;
}

class _AtlasWire implements NearbyTransport {
  final _events = StreamController<RendezvousEvent>.broadcast();
  final _keys = NearbyCrypto.newSessionKeys();
  final _active = <String, String>{};
  final intents = <IntentBody>[];
  int privateAttempts = 0;
  static final _peer = 'a' * 64;

  @override
  Stream<RendezvousEvent> get events => _events.stream;

  @override
  int join(Uint8List seed, {required String name, required String nick}) {
    unawaited(_announce(seed, name.split('/').last));
    return 1;
  }

  Future<void> _announce(Uint8List seed, String cell) async {
    final chat = await NearbyService.chatIdForSeed(seed);
    _active[chat] = cell;
    _events.add(RendezvousJoined(chat, founded: false));
    final keys = await _keys;
    final record = PresenceRecord(
      skHex: keys.skHex,
      ekHex: keys.ekHex,
      seq: 1,
      exp: DateTime.now().millisecondsSinceEpoch ~/ 1000 + 180,
      name: '陈亮',
      avatarHex: '',
      latE3: 1,
      lonE3: 0,
      cells: [cell],
    );
    final packet = await PresenceRecord.encode(record, keys);
    if (packet != null && _active.containsKey(chat)) {
      _events.add(
        RendezvousPacket(
          chat,
          peerPkHex: _peer,
          isPrivate: false,
          payload: packet,
        ),
      );
    }
  }

  @override
  bool leave(String chatIdHex) => _active.remove(chatIdHex) != null;

  @override
  int leaveAll() {
    final count = _active.length;
    _active.clear();
    return count;
  }

  @override
  int send(String chatIdHex, Uint8List payload, {String? peerPkHex}) {
    if (peerPkHex != null) privateAttempts++;
    if (!_active.containsKey(chatIdHex)) return 0;
    if (peerPkHex != null) {
      if (peerPkHex != _peer) return 0;
      unawaited(_inspect(payload));
    }
    return 1;
  }

  Future<void> _inspect(Uint8List payload) async {
    final record = await IntentRecord.decode(payload);
    final body = await record?.open(
      await _keys,
      DateTime.now().millisecondsSinceEpoch ~/ 1000,
    );
    if (body != null) intents.add(body);
  }

  @override
  int peerCount(String chatIdHex) => _active.containsKey(chatIdHex) ? 1 : 0;

  @override
  int dhtAnnounceCapableCount() => 8;
}
