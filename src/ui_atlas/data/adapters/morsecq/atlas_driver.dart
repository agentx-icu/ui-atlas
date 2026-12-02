// Runs in the host Flutter driver. A report bundles PNGs and assertions
// from the same native test process.
import 'dart:convert';
import 'dart:io';

import 'package:integration_test/integration_test_driver_extended.dart';

Future<void> main() => integrationDriver(
  responseDataCallback: (data) async {
    if (data == null) return;
    final report = File(Platform.environment['UI_ATLAS_MORSECQ_REPORT']!);
    await report.parent.create(recursive: true);
    final staging = File('${report.path}.tmp');
    await staging.writeAsString(jsonEncode(data), flush: true);
    await staging.rename(report.path);
  },
  writeResponseOnFailure: true,
);
