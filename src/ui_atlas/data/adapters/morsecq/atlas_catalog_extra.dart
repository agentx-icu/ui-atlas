import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:morsecq/training/local_learning_store.dart';
import 'package:morsecq/ui/learn/learn_home.dart';
import 'package:morsecq/ui/pages/offline_me_page.dart';
import 'package:morsecq/ui/reference/reference_screen.dart';
import 'package:morsecq/ui/tools/band_tool.dart';
import 'package:morsecq/ui/tools/grid_locator_tool.dart';
import 'package:morsecq/ui/tools/radio_tools_screen.dart';
import '../support/app_walk.dart';
import '../support/scene_walk.dart';
import '../support/shot_harness.dart';
import '../support/pedagogy_walk.dart' as pedagogy;
import 'package:morsecq/ui/learn/receive/receive_drill_screen.dart';
import 'package:morsecq/ui/learn/materials/materials_screen.dart';
import 'package:morse_session/morse_session.dart';
import 'package:morse_trainer/morse_trainer.dart';
import 'package:morsecq/training/file_trainer_store.dart';
import 'package:morsecq/ui/learn/send/send_practice_screen.dart';
import 'package:morsecq/ui/learn/send/send_guide_card.dart';
import 'package:morsecq/ui/learn/send/send_result_view.dart';
import 'atlas_catalog_support.dart';

void registerExtra(AtlasCatalog catalog) {
  final run = catalog.run;
  final home = find.byType(LearnHome);
  final me = find.byType(OfflineMePage);
  run(
    ['today-done'],
    'Finished daily plan from a real local plan',
    (t, s, shots) async {
      final c = t.widget<LearnHome>(home).controller;
      expect(c.todayPlan?.isComplete, isTrue);
      await shot(shots, t, 'today-done');
    },
    prepare: (store) => preparePlan(store, completed: true),
  );
  run(
    ['plan-focus-su'],
    'Frozen S/U practice from the actual plan action',
    (t, s, shots) async {
      final c = t.widget<LearnHome>(home).controller;
      expect(c.todayPlan?.nextStep?.pool, ['S', 'U']);
      await shot(shots, t, 'learn-core');
      await clickKey(t, 'plan-start', home);
      final session = t
          .widget<ReceiveDrillScreen>(find.byType(ReceiveDrillScreen))
          .session;
      expect(session.chars, ['S', 'U']);
      expect(session.currentDrill.text.length, 5);
      await shot(shots, t, 'plan-focus-su');
    },
    prepare: (store) => preparePlan(store, completed: false),
  );
  run(
    ['review-due'],
    'Review due from persisted SRS evidence',
    (t, s, shots) async {
      final c = t.widget<LearnHome>(home).controller;
      expect(c.reviewDueChars, isNotEmpty);
      await clickLabel(t, s.learnReviewDue, home);
      expect(
        find.text(s.learnReviewDueCount(c.reviewDueChars.length)),
        findsOneWidget,
      );
      await shot(shots, t, 'review-due');
    },
    seed: false,
    prepare: (store) async {
      final at = DateTime.now().subtract(const Duration(days: 14));
      final score = SessionScore.evaluate(
        'UUSSS SSSUU',
        'USSSS SSSUU',
        at: at,
        lesson: 4,
      );
      await FileTrainerStore.inDataDirectory(await store.directory()).save(
        TrainerProgress(
          currentLesson: 4,
        ).recordSession(score, now: at, lesson: 4),
      );
    },
  );
  run(
    ['material-edit', 'material-export', 'material-invalid', 'materials'],
    'Valid and invalid raw local material plus real export form',
    (t, s, shots) async {
      await clickKey(t, 'more-practice', home);
      await clickLabel(t, s.materialsTitle, home);
      final materials = find.byType(MaterialsScreen);
      await clickKey(t, 'material-new', materials);
      await typeInto(
        t,
        find.widgetWithText(TextField, s.materialsTitleField),
        '常用通联短语',
      );
      await typeInto(
        t,
        key('material-text'),
        'CQ CQ DE T0EST K\nTNX FER QSO <SK>',
      );
      await dismissKeyboard(t);
      await shot(shots, t, 'material-edit');
      await clickKey(t, 'material-save');
      await waitForWidget(t, find.text('常用通联短语'), 'local material saved');
      await shot(shots, t, 'materials');
      await tap(
        t,
        find.byTooltip(s.materialsActions).first,
        'material actions',
      );
      await clickLabel(t, s.materialsExportWav);
      await shot(shots, t, 'material-export');
      await t.binding.handlePopRoute();
      await settle(t);
      await clickKey(t, 'material-new', materials);
      await typeInto(t, key('material-text'), '中国电报码');
      await dismissKeyboard(t);
      await shot(shots, t, 'material-invalid');
    },
  );
  run(['qso-protocol'], 'Real QSO protocol reference from the setup toolbar', (
    t,
    s,
    shots,
  ) async {
    await clickLabel(t, s.learnQsoAction, home);
    await tapTooltip(t, s.learnQsoHowTitle);
    expect(find.text(s.learnQsoHowBody), findsOneWidget);
    await shot(shots, t, 'qso-protocol');
  });
  run(
    [
      'comprehension',
      'comprehension-answer',
      'comprehension-answer-partial',
      'comprehension-words',
    ],
    'Choose words at 10 WPM and QSO information after real playback',
    (t, s, shots) async {
      await clickKey(t, 'learn-comprehension', home);
      await clickKey(t, 'comprehension-speed');
      await tap(t, find.text('10').last, '10 WPM');
      await shot(shots, t, 'comprehension-words');
      await clickKey(t, 'comprehension-mode');
      await tap(t, find.text(s.comprehensionQso).last, 'QSO information');
      await shot(shots, t, 'comprehension');
      await clickKey(t, 'comprehension-play');
      await waitForWidget(
        t,
        key('comprehension-answer-callsign'),
        'QSO info questions',
        timeout: const Duration(seconds: 90),
      );
      expect(
        t.widget<FilledButton>(key('comprehension-submit')).onPressed,
        isNull,
      );
      await shot(shots, t, 'comprehension-answer');
      if (shots.selected.contains('morse-comprehension-answer-partial')) {
        await typeInto(t, key('comprehension-answer-callsign'), 'ZZZZZZ');
        await dismissKeyboard(t);
        await clickKey(t, 'comprehension-submit');
        await waitForWidget(
          t,
          key('comprehension-target'),
          'partial result revealed',
        );
        expect(find.text(s.comprehensionFieldWrong), findsOneWidget);
        expect(find.text(s.comprehensionFieldUnanswered), findsNWidgets(3));
        await shot(
          shots,
          t,
          'comprehension-answer-partial',
          observed: ['partial-copy-graded', 'three-fields-unanswered'],
          caption: '只提交了第一项。第一项标为错误，后三项分别标为未作答。',
        );
      }
    },
  );
  run(
    ['guided-keying', 'keying-feedback'],
    'Fresh guided sending and keyed effort feedback',
    (t, s, shots) async {
      final c = t.widget<LearnHome>(home).controller;
      await c.updateSettings(
        c.settings.copyWith(
          keyerMode: KeyerMode.straight,
          trainer: c.settings.trainer.copyWith(characterWpm: 12),
        ),
      );
      await clickKey(t, 'more-practice', home);
      await clickKey(t, 'guided-send', home);
      expect(find.byType(SendGuideCard), findsOneWidget);
      await shot(shots, t, 'guided-keying');
      await pedagogy.keyGuidedK(t);
      expect(find.byType(SendResultView), findsOneWidget);
      await shot(shots, t, 'keying-feedback');
    },
    seed: false,
  );
  run(
    ['free-keying'],
    'Free sending after completed guided practice',
    (t, s, shots) async {
      await clickLabel(t, s.learnSendPractice, home);
      expect(find.byType(SendPracticeScreen), findsOneWidget);
      expect(find.byType(SendGuideCard), findsNothing);
      await shot(shots, t, 'free-keying');
    },
    prepare: (store) async {
      final c = await store.openController();
      try {
        for (final stage in GuidedSendStage.values) {
          final score = SessionScore.evaluate(
            stage.target,
            stage.target,
            lesson: 4,
            at: DateTime.now(),
            drillKind: stage.drillKind,
          );
          await c.recordExercise(
            score: score,
            id: 'guide-${stage.name}',
            source: ExerciseSource.send,
            assistance: const {},
            answered: true,
          );
        }
      } finally {
        c.dispose();
      }
    },
  );
  run(
    ['appearance-error'],
    'Appearance write failure from a real Apply action',
    (t, s, shots) async {
      await selectTab(t, ShellTab.me);
      await clickLabel(t, s.appearanceTitle, me);
      await clickKey(t, 'mode-dark');
      await clickKey(t, 'appearance-apply');
      expect(find.text(s.appearanceSaveFailed), findsOneWidget);
      await shot(shots, t, 'appearance-error');
    },
    failedAppearance: true,
  );
  run(
    ['clear-data-error'],
    'Clear learning failure from actual confirmation',
    (t, s, shots) async {
      await selectTab(t, ShellTab.me);
      await clickKey(t, 'offline-clear', me);
      final confirm = find.descendant(
        of: find.byType(AlertDialog),
        matching: find.byType(FilledButton),
      );
      await tap(t, confirm, 'confirm clear');
      await waitForWidget(t, find.text(s.offlineClearFailed), 'clear failure');
      await shot(shots, t, 'clear-data-error');
    },
    failedClear: true,
  );
  run(
    ['tool-band', 'tool-grid'],
    'Updated grid and band calculations from Reference',
    (t, s, shots) async {
      await selectTab(t, ShellTab.reference);
      await tap(t, find.byKey(ReferenceScreen.radioToolsKey), 'radio tools');
      await tap(t, find.byKey(RadioTool.grid.tileKey), 'grid');
      await typeInto(t, find.byKey(GridLocatorTool.latitudeKey), '31.2304');
      await typeInto(t, find.byKey(GridLocatorTool.longitudeKey), '121.4737');
      await dismissKeyboard(t);
      await tap(t, find.text(s.learnCharsCount(6)), 'six-character grid');
      expect(find.text('PM01rf'), findsOneWidget);
      await shot(shots, t, 'tool-grid');
      await goBack(t);
      await tap(t, find.byKey(RadioTool.bands.tileKey), 'bands');
      await tap(t, find.text(s.toolsBandsRegionLabel(3)), 'region three');
      await typeInto(t, find.byKey(BandTool.frequencyKey), '7.030');
      await dismissKeyboard(t);
      expect(find.text('20.26 m'), findsOneWidget);
      await shot(shots, t, 'tool-band');
    },
  );
  run(['legal'], 'Legal privacy guide through Me', (t, s, shots) async {
    await selectTab(t, ShellTab.me);
    await clickLabel(t, s.aboutPrivacyPolicy, me);
    expect(find.text(s.privacyPolicyText), findsOneWidget);
    await shot(shots, t, 'legal');
  });
}

Future<void> preparePlan(
  LocalLearningStore store, {
  required bool completed,
}) async {
  final file = FileTrainerStore.inDataDirectory(await store.directory());
  final original = (await file.load())!;
  final date = DailyPlan.dateKey(DateTime.now());
  final id = 'guest/$date';
  PlanStep step(
    String name,
    PlanStepKind kind,
    List<String> pool,
    int count,
    PlanReason reason,
  ) => PlanStep(
    id: '$id/$name',
    kind: kind,
    pool: pool,
    minutes: 2,
    charBudget: count,
    lesson: 4,
    reason: reason,
    state: completed ? PlanStepState.done : PlanStepState.pending,
    accuracy: completed ? 0.94 : null,
    groupSize: 5,
  );
  final plan = DailyPlan(
    id: id,
    date: date,
    profileKey: 'guest',
    seed: 19,
    budgetMinutes: 10,
    settings: const PlanSettings(
      characterWpm: 20,
      effectiveWpm: 8,
      toneHz: 700,
      groupSize: 5,
    ),
    steps: [
      step('0', PlanStepKind.focus, ['S', 'U'], 40, PlanReason.confusions),
      step(
        '1',
        PlanStepKind.course,
        ['K', 'M', 'R', 'S', 'U'],
        30,
        PlanReason.courseGuided,
      ),
      step('2', PlanStepKind.review, ['M', 'U'], 20, PlanReason.dueReview),
    ],
  );
  await file.save(original.withDailyPlan(plan));
}
