import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:morsecq/ui/learn/learn_home.dart';
import 'package:morsecq/ui/pages/offline_me_page.dart';
import 'package:morsecq/ui/reference/reference_screen.dart';
import 'package:morsecq/ui/reference/text_to_morse_view.dart';
import 'package:morsecq/ui/reference/morse_to_text_view.dart';
import 'package:morsecq/ui/stats/char_grid.dart';
import 'package:morsecq/ui/stats/stats_screen.dart';
import 'package:morsecq/ui/tools/band_tool.dart';
import 'package:morsecq/ui/tools/grid_locator_tool.dart';
import 'package:morsecq/ui/tools/radio_tools_screen.dart';
import '../support/app_walk.dart';
import '../support/scene_walk.dart';
import 'atlas_catalog_support.dart';
import 'package:morsecq/ui/keying/key_test_area.dart';

void registerQuick(AtlasCatalog catalog) {
  final run = catalog.run;
  run(
    ['learn-core', 'statistics', 'training-settings'],
    'Learn and statistics from the app shell',
    (t, s, shots) async {
      await shot(shots, t, 'learn-core');
      await tapTooltip(t, s.learnSettings);
      await shot(shots, t, 'training-settings');
      await goBack(t);
      await tapTooltip(t, s.learnStatistics);
      await shot(shots, t, 'statistics');
      await revealIn(t, find.text('U'), find.byType(StatsScreen));
      await tap(
        t,
        find.descendant(of: find.byType(CharGrid), matching: find.text('U')),
        'character U',
      );
      await shot(shots, t, 'statistics-character');
    },
  );
  run(
    ['reference', 'reference-playback'],
    'Reference and its playback settings',
    (t, s, shots) async {
      await selectTab(t, ShellTab.reference);
      await shot(shots, t, 'reference');
      await tapTooltip(t, s.referencePlaybackSettings);
      await clickLabel(t, s.referenceFarnsworth);
      expect(
        find.text(s.referenceEffectiveSpeed).hitTestable(),
        findsOneWidget,
      );
      await shot(shots, t, 'reference-playback');
    },
  );
  run(
    ['translator', 'translator-inverse', 'translator-key'],
    'The three translator modes from Reference',
    (t, s, shots) async {
      await selectTab(t, ShellTab.reference);
      await tapTooltip(t, s.referenceTranslatorTitle);
      await typeInto(
        t,
        find.byKey(TextToMorseView.inputKey),
        'CQ CQ DE T0EST K',
      );
      await dismissKeyboard(t);
      await shot(shots, t, 'translator');
      await clickLabel(t, s.referenceModeMorseToText);
      await typeInto(t, find.byKey(MorseToTextView.inputKey), '... --- ...');
      await dismissKeyboard(t);
      await shot(shots, t, 'translator-inverse');
      await clickLabel(t, s.referenceModeKey);
      await keyLetterK(t);
      await shot(shots, t, 'translator-key');
    },
  );
  run(
    ['radio-tools', 'tool-speed', 'tool-rst', 'tool-utc'],
    'Five tools through their actual Reference index',
    (t, s, shots) async {
      await selectTab(t, ShellTab.reference);
      await tap(t, find.byKey(ReferenceScreen.radioToolsKey), 'radio tools');
      await shot(shots, t, 'radio-tools');
      final labels = {
        RadioTool.speed: 'speed',
        RadioTool.rst: 'rst',
        RadioTool.clock: 'utc',
      };
      for (final entry in labels.entries) {
        await tap(t, find.byKey(entry.key.tileKey), entry.value);
        if (entry.key == RadioTool.grid) {
          await typeInto(t, find.byKey(GridLocatorTool.latitudeKey), '31.2304');
          await typeInto(
            t,
            find.byKey(GridLocatorTool.longitudeKey),
            '121.4737',
          );
          await dismissKeyboard(t);
        } else if (entry.key == RadioTool.bands) {
          await typeInto(t, find.byKey(BandTool.frequencyKey), '7.030');
          await dismissKeyboard(t);
        }
        await shot(shots, t, 'tool-${entry.value}');
        await goBack(t);
      }
    },
  );
  run(['listen'], 'Listen from Reference', (t, s, shots) async {
    await selectTab(t, ShellTab.reference);
    await tapTooltip(t, s.listenTitle);
    await shot(shots, t, 'listen');
  });
  run(
    ['appearance', 'key-edit', 'key-setup', 'key-test-active', 'me'],
    'Me, key profiles and appearance from the shell',
    (t, s, shots) async {
      await selectTab(t, ShellTab.me);
      final me = find.byType(OfflineMePage);
      await shot(shots, t, 'me');
      await clickKey(t, 'offline-keys', me);
      await shot(shots, t, 'key-setup');
      await clickKey(t, 'keys-test-active');
      expect(find.byType(KeyTestArea), findsOneWidget);
      await shot(shots, t, 'key-test-active');
      await goBack(t);
      await clickKey(t, 'keys-new');
      await typeInto(t, find.byKey(const Key('keys-name')), '桌面拨片');
      await dismissKeyboard(t);
      await shot(shots, t, 'key-edit');
      await goBack(t);
      final cancel = find.text(s.actionCancel);
      if (cancel.evaluate().isNotEmpty) await tap(t, cancel, 'cancel');
      if (find.byKey(const Key('keys-new')).evaluate().isNotEmpty)
        await goBack(t);
      await clickLabel(t, s.appearanceTitle, me);
      await shot(shots, t, 'appearance');
    },
  );
  run(['language'], 'Me language dialog', (t, s, shots) async {
    await selectTab(t, ShellTab.me);
    await clickLabel(t, s.languageTitle, find.byType(OfflineMePage));
    expect(find.byType(AlertDialog), findsOneWidget);
    await shot(shots, t, 'language');
  });
  run(['clear-data'], 'Me clear-data confirmation and cancel', (
    t,
    s,
    shots,
  ) async {
    await selectTab(t, ShellTab.me);
    await clickKey(t, 'offline-clear', find.byType(OfflineMePage));
    expect(find.byType(AlertDialog), findsOneWidget);
    await shot(shots, t, 'clear-data');
    await clickLabel(t, s.actionCancel);
  });
  run(
    ['first-use', 'placement', 'statistics-empty'],
    'First-use home, empty stats and placement offer',
    (t, s, shots) async {
      await shot(shots, t, 'first-use');
      await tapTooltip(t, s.learnStatistics);
      await shot(shots, t, 'statistics-empty');
      await goBack(t);
      await clickKey(t, 'placement-check', find.byType(LearnHome));
      await shot(shots, t, 'placement');
    },
    seed: false,
  );
}
