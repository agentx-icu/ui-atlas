import 'dart:convert';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:atlas_form/main.dart' as app;

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets('registration follows the real application entry', (tester) async {
    app.main();
    await tester.pumpAndSettle();
    final frames = <String, Object?>{};
    Future<void> capture(String id, List<String> assertions) async {
      await tester.pumpAndSettle();
      final boundary = app.frameBoundary.currentContext!.findRenderObject()! as RenderRepaintBoundary;
      final shot = await boundary.toImage(pixelRatio: 1);
      final bytes = await shot.toByteData(format: ui.ImageByteFormat.png);
      shot.dispose();
      frames[id] = {
        'png': base64Encode(bytes!.buffer.asUint8List()),
        'logical_size': [boundary.size.width, boundary.size.height],
        'observed': assertions,
      };
    }

    expect(find.text('设备登记'), findsOneWidget);
    expect(find.byKey(const Key('device-name')), findsOneWidget);
    await capture('home', ['home-and-form-visible']);
    await tester.tap(find.text('登记'));
    await tester.pumpAndSettle();
    expect(find.text('请输入设备名称'), findsOneWidget);
    expect(find.textContaining('已登记：'), findsNothing);
    await capture('invalid', ['required-error-visible', 'form-stays-open']);

    await tester.enterText(find.byKey(const Key('device-name')), '演示设备');
    await tester.tap(find.text('登记'));
    await tester.pumpAndSettle();
    expect(find.text('已登记：演示设备'), findsOneWidget);
    await capture('saved', ['submission-confirmed']);
    await tester.tap(find.text('登记另一台设备'));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('device-name')), findsOneWidget);
    final field = tester.widget<EditableText>(find.byType(EditableText));
    expect(field.controller.text, isEmpty);
    binding.reportData = {'frames': frames, 'next_action_checked': 'register-another'};
  });
}
