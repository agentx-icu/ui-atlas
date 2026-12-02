// Debug-only cold-start inputs. The product bootstrap reads these stores,
// selects its normal screen and performs its own quarantine.
import 'dart:convert';
import 'dart:developer' as developer;
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart'
    show SelectableText, WidgetsBinding, Element;
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:url_launcher_platform_interface/url_launcher_platform_interface.dart';

import 'util/app_paths.dart';
import 'util/prefs_upgrader.dart';

const _versionKey = 'prefs_schema_version';
const _prefsWitness = 'ui_atlas_startup_witness';
const _malformed = '{ ui-atlas isolated malformed record';
const _witness = 'isolated support file must be preserved';
const _releaseUrl = 'https://github.com/agentx-icu/toxee/releases';
const _startupMarker = 'ui-atlas-startup-request.json';

Future<void> prepareAtlasStartup() async {
  if (!kDebugMode) return;
  final environment = Platform.environment;
  if (!Platform.isIOS && environment['UI_ATLAS_STARTUP_MODE'] == null) return;
  final support = await getApplicationSupportDirectory();
  final rootPath = p.normalize(p.absolute(support.path));
  final marker = File(p.join(rootPath, _startupMarker));
  final Map<String, dynamic> request;
  if (Platform.isIOS) {
    if (!await marker.exists()) return;
    request = jsonDecode(await marker.readAsString()) as Map<String, dynamic>;
  } else {
    request = {
      'mode': environment['UI_ATLAS_STARTUP_MODE'],
      'token': environment['UI_ATLAS_STARTUP_TOKEN'],
    };
  }
  final mode = request['mode'];
  if (mode == null) return;
  final token = request['token'];
  if (token is! String ||
      !RegExp(r'^[0-9a-f]{32}$').hasMatch(token) ||
      (mode != 'recovery' && mode != 'upgrade')) {
    throw StateError('Invalid isolated Atlas startup request');
  }

  final simulator = request['simulator'];
  final inOwnedSimulator =
      Platform.isIOS &&
      simulator is String &&
      RegExp(r'^[A-F0-9-]{36}$').hasMatch(simulator) &&
      rootPath.contains('/Devices/$simulator/');
  final inOwnedMacSandbox =
      Platform.isMacOS &&
      RegExp(
        r'/Library/Containers/com\.toxee\.app\.uiatlas\.[a-f0-9]{32}/Data/',
      ).hasMatch(rootPath);
  if (!inOwnedSimulator && !inOwnedMacSandbox) {
    throw StateError('Atlas startup fixture requires an owned app sandbox');
  }
  if (inOwnedSimulator) await marker.delete();

  final root = Directory(p.join(rootPath, 'ui-atlas-startup-$token'));
  if (await root.exists())
    throw StateError('Atlas startup directory already exists');
  await root.create(recursive: true);
  AppPaths.debugApplicationSupportOverride = root.path;
  final witness = File(p.join(root.path, 'witness.txt'));
  await witness.writeAsString(_witness, flush: true);

  final prefs = await SharedPreferences.getInstance();
  final file = File(
    p.join(root.path, 'account_deletion_tombstones', 'garbage.json'),
  );
  final failingLauncher = _FailingReleaseLauncher();
  final futureSchema = currentGlobalPrefsVersion + 95;
  if (mode == 'recovery') {
    await file.parent.create(recursive: true);
    await file.writeAsString(_malformed, flush: true);
  } else {
    if (!await prefs.setString(_prefsWitness, _witness) ||
        !await prefs.setInt(_versionKey, futureSchema)) {
      throw StateError('Atlas could not prepare isolated schema validation');
    }
    // The actual release button consumes this controlled platform failure.
    // The fixture never opens a browser or sends a network request.
    UrlLauncherPlatform.instance = failingLauncher;
  }

  developer.registerExtension('ext.ui_atlas.startupState', (_, __) async {
    final quarantined = File('${file.path}.corrupt');
    await prefs.reload();
    return developer.ServiceExtensionResponse.result(
      jsonEncode({
        'mode': mode,
        'supportWitnessPreserved': await witness.readAsString() == _witness,
        'malformedInputPreserved':
            await quarantined.exists() &&
            await quarantined.readAsString() == _malformed,
        'malformedInputRenamed':
            !await file.exists() && await quarantined.exists(),
        'storedSchema': prefs.getInt(_versionKey),
        'supportedSchema': currentGlobalPrefsVersion,
        'expectedFutureSchema': futureSchema,
        'prefsWitnessPreserved': prefs.getString(_prefsWitness) == _witness,
        'controlledReleaseAttempts': failingLauncher.releaseAttempts,
        'diagnosticVisible': _selectableTextVisible(
          'platform=${Platform.operatingSystem}\nstage=deletion_record_check\nerror_type=StateError',
        ),
        'fallbackAddressVisible': _selectableTextVisible(_releaseUrl),
      }),
    );
  });
}

bool _selectableTextVisible(String expected) {
  var found = false;
  void visit(Element element) {
    if (found) return;
    final widget = element.widget;
    if (widget is SelectableText &&
        (widget.data ?? widget.textSpan?.toPlainText()) == expected) {
      found = true;
      return;
    }
    element.visitChildren(visit);
  }

  final root = WidgetsBinding.instance.rootElement;
  if (root != null) visit(root);
  return found;
}

class _FailingReleaseLauncher extends UrlLauncherPlatform {
  int releaseAttempts = 0;

  @override
  Null get linkDelegate => null;

  @override
  Future<bool> launchUrl(String url, LaunchOptions options) async {
    if (url == _releaseUrl) releaseAttempts += 1;
    return false;
  }
}
