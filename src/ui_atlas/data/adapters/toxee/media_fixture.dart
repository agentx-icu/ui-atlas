// Only the atlas debug build registers this extension. The real chat editor
// opens its platform text-input connection and reports its view inset or theme.
import 'dart:convert';
import 'dart:developer';

import 'package:extended_text_field/extended_text_field.dart'
    show ExtendedEditableTextState;
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart' show Theme;
import 'package:flutter/widgets.dart';

void registerAtlasMediaFixture() {
  if (!kDebugMode) return;
  registerExtension('ext.ui_atlas.mediaKeyboard', (_, parameters) async {
    final composers = <({State state, VoidCallback show})>[];
    void visit(Element element, bool insideComposer) {
      final widget = element.widget;
      if (widget is Offstage && widget.offstage) return;
      final inside =
          insideComposer ||
          widget.key == const ValueKey('chat_input_text_field');
      if (inside && element is StatefulElement) {
        final state = element.state;
        if (state is ExtendedEditableTextState) {
          composers.add((state: state, show: state.requestKeyboard));
          return;
        }
        if (state is EditableTextState) {
          composers.add((state: state, show: state.requestKeyboard));
          return;
        }
      }
      element.visitChildren((child) => visit(child, inside));
    }

    final root = WidgetsBinding.instance.rootElement;
    if (root != null) visit(root, false);
    if (composers.length != 1) {
      return ServiceExtensionResponse.result(
        jsonEncode({'ok': false, 'composerCount': composers.length}),
      );
    }
    final composer = composers.single;
    if (parameters['show'] == 'true') {
      composer.show();
      await Future<void>.delayed(const Duration(milliseconds: 450));
    }
    return ServiceExtensionResponse.result(
      jsonEncode({
        'ok': composer.state.mounted,
        'physicalInset': composer.state.mounted
            ? View.of(composer.state.context).viewInsets.bottom
            : 0,
        if (composer.state.mounted && parameters['reportTheme'] == 'true')
          'brightness': Theme.of(composer.state.context).brightness.name,
      }),
    );
  });
}
