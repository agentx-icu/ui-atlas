import 'dart:convert';
import 'dart:io';

import 'package:integration_test/integration_test_driver_extended.dart';

Future<void> main() => integrationDriver(responseDataCallback: (report) async {
  await File(Platform.environment['UI_ATLAS_FORM_REPORT']!).writeAsString(jsonEncode(report));
});
