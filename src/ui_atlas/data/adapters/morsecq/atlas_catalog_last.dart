import 'dart:async';
import 'dart:math';
import 'package:morse_dsp/testing.dart';
import 'package:record_platform_interface/record_platform_interface.dart';
import 'package:morsecq/ui/learn/placement/placement_screen.dart';
import 'package:morsecq/training/training_controller.dart';
import 'package:morsecq/training/training_doc_store.dart';
import 'package:morsecq/training/training_settings_store.dart';
import 'dart:convert';
import 'dart:typed_data';
import 'package:morsecq/ui/listen/listen_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:morsecq/training/local_learning_store.dart';
import 'package:morsecq/ui/learn/learn_home.dart';
import 'package:morsecq/ui/pages/offline_me_page.dart';
import '../support/app_walk.dart';
import '../support/scene_walk.dart';
import 'package:morsecq/ui/learn/materials/materials_screen.dart';
import 'package:morse_session/morse_session.dart';
import 'package:morse_trainer/morse_trainer.dart';
import 'package:morsecq/training/file_trainer_store.dart';
import 'package:morsecq/ui/learn/materials/material_file_gateway.dart';
import 'package:morsecq/ui/keying/key_test_area.dart';
import 'package:morse_io/morse_io.dart';
import 'atlas_catalog_support.dart';

void registerLast(AtlasCatalog catalog) {
  final run = catalog.run;
  run(
    ['listen-active', 'mic-request'],
    'Native listen permission explanation and real decoder fed synthetic PCM',
    (t, s, shots) async {
      final original = RecordPlatform.instance;
      final device = SampleRecordDevice();
      RecordPlatform.instance = device;
      addTearDown(() => RecordPlatform.instance = original);
      await selectTab(t, ShellTab.reference);
      await tapTooltip(t, s.listenTitle);
      await shot(shots, t, 'listen');
      await clickLabel(t, s.listenStart);
      await waitForWidget(
        t,
        find.textContaining(s.listenMicPurposeBody),
        'permission rationale',
      );
      expect(device.requested, false);
      await shot(shots, t, 'mic-request');
      await clickLabel(t, s.actionCancel);
      expect(device.requested, false);
      await clickLabel(t, s.listenStart);
      await waitForWidget(
        t,
        find.textContaining(s.listenMicPurposeBody),
        'retry permission rationale',
      );
      await clickLabel(t, s.listenMicPurposeContinue);
      await waitForWidget(t, find.text(s.listenStop), 'active microphone');
      expect(device.requested, true);
      final pcm = SyntheticMorse(
        snrDb: 20,
      ).renderText('CQ CQ DE DEMO1 K', wpm: 16);
      for (final bytes in SyntheticMorse.toByteChunks(pcm, 960)) {
        device.audio.add(bytes);
      }
      await waitFor(t, () {
        final decoded = find.byKey(ListenScreen.decodedTextKey);
        return decoded.evaluate().isNotEmpty &&
            t.widget<SelectableText>(decoded).data!.trim() ==
                'CQ CQ DE DEMO1 K';
      }, 'production decoder transcript');
      await shot(shots, t, 'listen-active');
      await clickLabel(t, s.listenStop);
      await waitForWidget(t, find.text(s.listenStart), 'normal stop');
    },
  );

  final incoming = MaterialImport.create(
    id: 'collision',
    title: '呼号练习',
    kind: MaterialKind.callsigns,
    text: 'K1ABC\nDL2XY',
    analysis: MaterialImport.analyze('K1ABC\nDL2XY', MaterialKind.callsigns),
    now: DateTime.now(),
  );
  run(
    ['material-import'],
    'Duplicate imported training material results in three explicit policies',
    (t, s, shots) async {
      await clickKey(t, 'more-practice', find.byType(LearnHome));
      await clickLabel(t, s.materialsTitle, find.byType(LearnHome));
      await tapTooltip(t, s.materialsImport);
      await waitForWidget(
        t,
        find.text(s.materialsDuplicateTitle),
        'real import collision',
      );
      for (final p in ['overwrite', 'keepCopy', 'skip']) {
        expect(key('import-$p'), findsOneWidget);
      }
      await shot(shots, t, 'material-import');
      await clickLabel(t, s.actionCancel);
      final screen = t.widget<MaterialsScreen>(find.byType(MaterialsScreen));
      expect((await screen.controller.loadMaterials()).single.title, '已保存呼号');
    },
    prepare: (store) async {
      final c = await store.openController();
      await c.upsertMaterial(
        MaterialImport.create(
          id: 'collision',
          title: '已保存呼号',
          kind: MaterialKind.callsigns,
          text: 'K1ABC',
          analysis: MaterialImport.analyze('K1ABC', MaterialKind.callsigns),
          now: DateTime.now(),
        ),
      );
      c.dispose();
    },
    materialGateway: TestMaterialFileGateway(
      PickedFile(
        'training.json',
        Uint8List.fromList(
          utf8.encode(MaterialLibraryCodec.encode([incoming])),
        ),
      ),
    ),
  );

  run(
    ['key-test-stuck'],
    'Release a held straight key in the new profile test',
    (t, s, shots) async {
      await selectTab(t, ShellTab.me);
      await clickKey(t, 'offline-keys', find.byType(OfflineMePage));
      await clickKey(t, 'keys-new');
      final profile = find.byType(Scaffold).last;
      await clickKey(t, 'keys-mode-straight', profile);
      final test = find.byType(KeyTestArea);
      final straight = find.descendant(
        of: test,
        matching: find.byType(StraightKeyButton),
      );
      final release = find.byKey(KeyTestArea.releaseKey);
      await revealIn(t, straight, profile);
      await Scrollable.ensureVisible(t.element(release), alignment: 0.45);
      await t.pumpAndSettle();
      expect(release.hitTestable(), findsOneWidget);
      expect(straight.hitTestable(), findsOneWidget);
      final lamp = find.byKey(KeyTestArea.lampKey);
      final idle = t.widget<Icon>(lamp).color;
      // The catalog asks for a held Space key. A touch on the raw-pointer
      // straight key also starts the enclosing ListView's drag, which keeps
      // its controls out of the hit-test path until the touch ends.
      try {
        expect(await t.sendKeyDownEvent(LogicalKeyboardKey.space), isTrue);
        await t.pump();
        expect(t.widget<Icon>(lamp).color, isNot(idle));
        expect(find.text(s.keysTestOn).hitTestable(), findsOneWidget);
        await shot(shots, t, 'key-test-stuck');
        expect(t.widget<Icon>(lamp).color, isNot(idle));
        expect(release.hitTestable(), findsOneWidget);
        await t.tap(release.hitTestable());
        await t.pump();
        expect(t.widget<Icon>(lamp).color, idle);
        expect(find.text(s.keysTestReleased).hitTestable(), findsOneWidget);
      } finally {
        await t.sendKeyUpEvent(LogicalKeyboardKey.space);
      }
    },
  );

  run(
    ['placement-result'],
    'Passed first level makes a real placement suggestion',
    (t, s, shots) async {
      final c = t.widget<LearnHome>(find.byType(LearnHome)).controller;
      final random = c.random as PlacementRandom;
      await clickKey(t, 'placement-check', find.byType(LearnHome));
      final screen = find.byType(PlacementScreen);
      await clickKey(t, 'placement-start', screen);
      await waitFor(
        t,
        () => random.placementSeed != null,
        'placement uses actual generated seed',
      );
      final assessment = PlacementAssessment(
        course: c.course,
        seed: random.placementSeed!,
      );
      final submit = key('placement-submit');
      final answer = find.descendant(
        of: screen,
        matching: find.byType(TextField),
      );
      for (final round in assessment.tiers.first.rounds) {
        await revealIn(t, answer, screen);
        await typeInto(t, answer, round);
        await dismissKeyboard(t);
        await waitFor(
          t,
          () => t.widget<FilledButton>(submit).onPressed != null,
          'placement audio completed',
          timeout: const Duration(seconds: 60),
        );
        await revealIn(t, submit, screen);
        await tap(t, submit, 'submit placement');
        await t.pumpAndSettle();
      }
      await waitForWidget(
        t,
        find.text(s.placementTierPassed),
        'first tier passes independently',
      );
      await clickLabel(t, s.placementStop, screen);
      expect(c.currentLesson, 1);
      expect(key('placement-adopt'), findsOneWidget);
      expect(find.text(s.placementKeepCurrent), findsOneWidget);
      await shot(
        shots,
        t,
        'placement-result',
        observed: ['tier-one-answers-graded', 'placement-not-yet-adopted'],
        caption: '完成首阶段四轮听抄。应用已计算建议起点，保留当前第 1 课，等待用户选择是否采用。',
      );
    },
    seed: false,
    makeStore: PlacementStore.new,
  );
}

final class SampleRecordDevice extends RecordPlatform {
  final audio = StreamController<Uint8List>();
  bool requested = false;
  @override
  Future<void> create(String id) async {}
  @override
  Future<bool> hasPermission(String id, {bool request = true}) async {
    if (request) requested = true;
    return requested;
  }

  @override
  Future<List<InputDevice>> listInputDevices(String id) async => [
    const InputDevice(id: 'fixture-input', label: 'Isolated synthesized input'),
  ];
  @override
  Future<Stream<Uint8List>> startStream(String id, RecordConfig config) async =>
      audio.stream;
  @override
  Stream<RecordState> onStateChanged(String id) => const Stream.empty();
  @override
  Future<String?> stop(String id) async {
    unawaited(audio.close());
    return null;
  }

  @override
  Future<void> dispose(String id) async {
    if (!audio.isClosed) unawaited(audio.close());
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

final class PlacementStore extends LocalLearningStore {
  PlacementStore(String path) : super(root: () async => path);
  @override
  Future<TrainingController> openController() async {
    final dir = await directory();
    final c = TrainingController(
      progressStore: FileTrainerStore.inDataDirectory(dir),
      settingsStore: FileTrainingSettingsStore.inDataDirectory(dir),
      profileKey: 'guest',
      docs: FileTrainingDocStore.inDataDirectory(dir),
      random: PlacementRandom(),
    );
    await c.load();
    return c;
  }
}

final class PlacementRandom implements Random {
  final _random = Random(5);
  int? placementSeed;
  @override
  int nextInt(int max) {
    final value = _random.nextInt(max);
    if (max == 1 << 30) placementSeed = value;
    return value;
  }

  @override
  double nextDouble() => _random.nextDouble();
  @override
  bool nextBool() => _random.nextBool();
}
