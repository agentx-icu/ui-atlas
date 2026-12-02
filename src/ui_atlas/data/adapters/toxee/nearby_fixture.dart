// Debug capture fixture. Nearby actions use product widgets with a fixed
// synthetic location and an isolated in-memory transport.
import 'dart:typed_data';

import 'package:tim2tox_dart/service/rendezvous_transport.dart';
import 'package:toxee/nearby/location_source.dart';
import 'package:toxee/nearby/nearby_controller.dart';
import 'package:toxee/nearby/nearby_transport.dart';

void configureAtlasNearby() {
  NearbyController.locationSourceOverride = _AtlasLocation();
  NearbyController.transportOverride = (_) => _EmptyNearbyTransport();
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

class _EmptyNearbyTransport implements NearbyTransport {
  @override
  Stream<RendezvousEvent> get events => const Stream.empty();

  @override
  int join(Uint8List seed, {required String name, required String nick}) => 1;

  @override
  bool leave(String chatIdHex) => true;

  @override
  int leaveAll() => 0;

  @override
  int send(String chatIdHex, Uint8List payload, {String? peerPkHex}) => 1;

  @override
  int peerCount(String chatIdHex) => 0;

  @override
  int dhtAnnounceCapableCount() => 8;
}
