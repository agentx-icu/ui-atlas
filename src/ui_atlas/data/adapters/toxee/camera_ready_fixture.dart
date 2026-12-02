import 'dart:async';
import 'dart:convert';
import 'dart:developer' as developer;

import 'package:flutter/widgets.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
// The application pins permission_handler, which uses this platform interface.
// ignore: depend_on_referenced_packages
import 'package:permission_handler_platform_interface/permission_handler_platform_interface.dart';

void registerAtlasCameraReady() {
  final camera = _AtlasScanner();
  MobileScannerPlatform.instance = camera;
  PermissionHandlerPlatform.instance = _AtlasPermissions(PermissionHandlerPlatform.instance);
  developer.registerExtension('ext.ui_atlas.cameraReady', (method, parameters) async {
    final address = parameters['address'];
    if (camera.running && address != null && RegExp(r'^[0-9a-fA-F]{76}$').hasMatch(address)) {
      camera.captures.add(BarcodeCapture(barcodes: [Barcode(rawValue: address, format: BarcodeFormat.qrCode)]));
    }
    return developer.ServiceExtensionResponse.result(jsonEncode({'running': camera.running}));
  });
}

class _AtlasPermissions extends PermissionHandlerPlatform {
  _AtlasPermissions(this.delegate);
  final PermissionHandlerPlatform delegate;

  @override
  Future<PermissionStatus> checkPermissionStatus(Permission permission) =>
      permission == Permission.camera ? Future.value(PermissionStatus.granted) : delegate.checkPermissionStatus(permission);

  @override
  Future<bool> openAppSettings() => delegate.openAppSettings();

  @override
  Future<Map<Permission, PermissionStatus>> requestPermissions(List<Permission> permissions) =>
      delegate.requestPermissions(permissions);
}

class _AtlasScanner extends MobileScannerPlatform {
  final captures = StreamController<BarcodeCapture?>.broadcast();
  bool running = false;

  @override
  Stream<BarcodeCapture?> get barcodesStream => captures.stream;

  @override
  Stream<TorchState> get torchStateStream => const Stream.empty();

  @override
  Stream<double> get zoomScaleStateStream => const Stream.empty();

  @override
  Widget buildCameraView() => const ColoredBox(color: Color(0xFF29333E));

  @override
  Future<MobileScannerViewAttributes> start(StartOptions startOptions) async {
    running = true;
    return const MobileScannerViewAttributes(
      cameraDirection: CameraFacing.back,
      currentTorchMode: TorchState.unavailable,
      numberOfCameras: 1,
      size: Size(402, 874),
    );
  }

  @override
  Future<void> stop() async {
    running = false;
  }

  @override
  Future<void> updateScanWindow(Rect? window) async {}

  @override
  Future<void> dispose() async {
    running = false;
  }
}
