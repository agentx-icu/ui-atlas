import 'dart:convert';
import 'dart:io';

import 'package:archive/archive.dart';
import 'package:toxee/util/account_export/full_backup_crypto.dart';
import 'package:toxee/util/secret_password.dart';

Future<void> main() async {
  final request =
      jsonDecode(await stdin.transform(utf8.decoder).join())
          as Map<String, dynamic>;
  final identity = request['identity'] as String;
  final encryptedProfile = base64Decode(request['data'] as String);
  if (!RegExp(r'^[0-9a-fA-F]{76}$').hasMatch(identity) ||
      encryptedProfile.length <= 80 ||
      ascii.decode(encryptedProfile.take(8).toList()) != 'toxEsave') {
    throw FormatException(
      'Expected an isolated encrypted Tox profile and its address',
    );
  }
  final metadata = utf8.encode(
    jsonEncode({
      'formatVersion': fullBackupEncryptedFormatVersion,
      'toxId': identity,
      'nickname': request['nickname'],
    }),
  );
  final inner = Archive()
    ..addFile(
      ArchiveFile.noCompress(
        'tox_profile.tox',
        encryptedProfile.length,
        encryptedProfile,
      ),
    )
    ..addFile(
      ArchiveFile.noCompress('metadata.json', metadata.length, metadata),
    );
  final password = SecretPassword.fromString(
    request['outer_password'] as String,
  );
  try {
    final outer = await encryptFullBackupArchive(
      plaintextArchive: inner,
      password: password,
    );
    stdout.write(
      jsonEncode({
        'identity': identity,
        'zip': base64Encode(ZipEncoder().encode(outer)),
      }),
    );
  } finally {
    password.dispose();
  }
}
