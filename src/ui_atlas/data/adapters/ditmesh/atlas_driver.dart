// Host side of flutter drive. Keep PNG bytes separate from action evidence.
import 'dart:convert';
import 'dart:io';

import 'package:integration_test/integration_test_driver_extended.dart';

Future<void> main() => integrationDriver(
  responseDataCallback: writeAtlas,
  writeResponseOnFailure: true,
);

Future<void> writeAtlas(Map<String, dynamic>? report) async {
  final output = Platform.environment['DITMESH_ATLAS_RAW']!;
  final evidence = report?['atlasDelivery'];
  final frames = report?['ditmeshScreenshots'];
  if (evidence is! List || frames is! List) {
    return; // The adapter records a missing frame when a route fails before capture.
  }
  for (final frame in frames) {
    final name = frame['name'] as String;
    if (!RegExp(r'^[a-z]+/zh/[a-z][a-z0-9_-]*$').hasMatch(name)) {
      throw StateError('Unexpected DitMesh Atlas frame name: $name');
    }
    final file = File('$output/$name.png');
    await file.parent.create(recursive: true);
    await file.writeAsBytes(base64Decode(frame['png'] as String), flush: true);
  }
  await File(
    '$output/evidence.json',
  ).writeAsString(jsonEncode(evidence), flush: true);
}
