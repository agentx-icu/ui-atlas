import 'dart:convert';
import 'dart:io';

import 'package:vm_service/vm_service.dart';
import 'package:vm_service/vm_service_io.dart';

import 'ATLAS_SOURCE/tool/screenshots/seed_data.dart';
import 'ATLAS_SOURCE/tool/screenshots/seed_runner.dart';

class AtlasSeed implements SeedClient {
  AtlasSeed(this.vm, this.isolate, this.platform, this.toxId);

  final VmService vm;
  final String isolate;
  @override
  final String platform;
  @override
  final String toxId;

  @override
  Future<Map<String, dynamic>> l3(
      String name, Map<String, Object?> args, {bool lenient = false}) async {
    final response = await vm.callServiceExtension('ext.mcp.toolkit.$name',
        isolateId: isolate, args: args.map((k, v) => MapEntry(k, '$v')));
    final result = response.json ?? {};
    if (result['ok'] != true && !lenient) {
      throw StateError('Could not apply synthetic fixture: $name');
    }
    return result;
  }

  @override
  Future<Map<String, dynamic>> dumpState({String? userId, String? convId}) async {
    final response = await vm.callServiceExtension('ext.mcp.toolkit.l3_dump_state',
        isolateId: isolate, args: {
      if (userId != null) 'userId': userId,
      if (convId != null) 'conversationId': convId,
    });
    return response.json ?? {};
  }

  @override
  Future<void> waitMs(int ms) => Future.delayed(Duration(milliseconds: ms));
}

Future<void> main(List<String> args) async {
  // The loopback VM URL goes through stdin to keep its token out of process listings.
  final request = jsonDecode(await stdin.transform(utf8.decoder).join()) as Map;
  final vm = await vmServiceConnectUri(request['vm'] as String);
  try {
    final client = AtlasSeed(vm, request['isolate'] as String,
        request['platform'] as String, request['toxId'] as String);
    final script = seedScripts['zh']!;
    final group = await seedAll(client, script);
    File(args.single).writeAsStringSync(jsonEncode({
      'group': group,
      'peer': script.alex.pubKey,
      'request': script.applicants.first.pubKey,
    }));
  } finally {
    await vm.dispose();
  }
}
