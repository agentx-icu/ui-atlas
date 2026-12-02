import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:morsecq/ui/learn/learn_home.dart';
import 'package:morsecq/ui/stats/char_grid.dart';
import 'package:morsecq/ui/stats/stats_screen.dart';
import '../support/app_walk.dart';
import '../support/scene_walk.dart';
import '../support/shot_harness.dart';
import 'package:morsecq/ui/learn/onboarding/first_lesson_trial_view.dart';
import 'package:morsecq/ui/learn/receive/drill_picker_sheet.dart';
import 'package:morsecq/ui/learn/receive/receive_drill_screen.dart';
import 'package:morsecq/ui/learn/receive/round_result_view.dart';
import 'package:morsecq/ui/learn/qso/qso_screen.dart';
import 'package:morsecq/ui/learn/qso/qso_setup_screen.dart';
import 'package:morsecq/ui/learn/qso/qso_summary_view.dart';
import 'package:morse_session/morse_session.dart';
import 'package:morse_trainer/morse_trainer.dart';
import 'atlas_catalog_support.dart';
import 'package:morsecq/ui/learn/mistakes/mistake_notebook_screen.dart';

void registerLearn(AtlasCatalog catalog) {
  final run = catalog.run;
  final home = find.byType(LearnHome);
  run(
    [
      'onboard-audio',
      'onboard-demo',
      'onboard-demo-revealed',
      'onboard-next',
      'onboard-no-audio',
      'onboard-short',
      'onboard-sounds',
      'onboard-trial',
      'onboard-trial-answered',
    ],
    'Fresh training: six first-lesson answers from the initial offer',
    (t, s, shots) async {
      await clickKey(t, 'start-here', home);
      await shot(shots, t, 'onboard-audio');
      await clickKey(t, 'first-lesson-not-heard');
      await shot(shots, t, 'onboard-no-audio');
      await clickKey(t, 'first-lesson-play');
      await clickKey(t, 'first-lesson-heard');
      await shot(shots, t, 'onboard-sounds');
      await clickKey(t, 'first-lesson-continue-worked');
      await shot(shots, t, 'onboard-demo');
      await clickKey(t, 'worked-K');
      await waitForWidget(
        t,
        find.text(s.firstLessonWorkedReveal('K')),
        'K after listen',
      );
      await clickKey(t, 'worked-M');
      await waitForWidget(
        t,
        find.text(s.firstLessonWorkedReveal('M')),
        'M after listen',
      );
      await shot(shots, t, 'onboard-demo-revealed');
      await clickKey(t, 'first-lesson-continue-trials');
      await shot(shots, t, 'onboard-trial');
      for (var i = 0; i < 6; i++) {
        final view = t.widget<FirstLessonTrialView>(
          find.byType(FirstLessonTrialView),
        );
        final correct = view.session.currentDrill.text;
        final answer = i == 2 || i == 3
            ? (correct == 'K' ? 'M' : 'K')
            : correct;
        final option = key('trial-$answer');
        await waitFor(
          t,
          () =>
              option.evaluate().isNotEmpty &&
              t.widget<ButtonStyleButton>(option).onPressed != null,
          'first-lesson playback finished for trial ${i + 1}',
        );
        await clickKey(t, 'trial-$answer');
        await waitForWidget(t, key('trial-feedback'), 'trial answer evaluated');
        if (i == 0) await shot(shots, t, 'onboard-trial-answered');
        await clickKey(t, 'trial-next');
      }
      await shot(shots, t, 'onboard-next');
      await clickKey(t, 'next-guided');
      expect(
        t
            .widget<ReceiveDrillScreen>(find.byType(ReceiveDrillScreen))
            .session
            .currentDrill
            .text
            .length,
        1,
      );
      await shot(shots, t, 'onboard-short');
    },
    seed: false,
  );
  run(
    ['onboard-challenge'],
    'First lesson independent challenge from the first-use offer',
    (t, s, shots) async {
      await clickKey(t, 'placement-skip-intro', home);
      expect(
        t
            .widget<ReceiveDrillScreen>(find.byType(ReceiveDrillScreen))
            .session
            .lesson,
        1,
      );
      await shot(shots, t, 'onboard-challenge');
    },
    seed: false,
  );
  run(
    ['statistics-character'],
    'Current training settings and statistics character sheet',
    (t, s, shots) async {
      await tapTooltip(t, s.learnSettings);
      await shot(shots, t, 'training-settings');
      await goBack(t);
      await tapTooltip(t, s.learnStatistics);
      final u = find.descendant(
        of: find.byType(CharGrid),
        matching: find.text('U'),
      );
      await revealIn(t, u, find.byType(StatsScreen));
      await tap(t, u, 'U');
      await shot(shots, t, 'statistics-character');
    },
  );
  run(
    [
      'challenge-round',
      'challenge-replay',
      'input-challenge',
      'receive-picker',
    ],
    'Copy practice picker and a real lesson round',
    (t, s, shots) async {
      await clickLabel(t, s.learnReceivePractice, home);
      expect(find.byType(DrillPickerList), findsOneWidget);
      await shot(shots, t, 'receive-picker');
      await t.binding.handlePopRoute();
      await settle(t);
      await clickLabel(t, s.learnContinueLesson, home);
      expect(find.byType(ReceiveDrillScreen), findsOneWidget);
      await shot(shots, t, 'input-challenge');
      await waitForWidget(
        t,
        find.text(s.learnReplayTurnsToPractice),
        'completed unassisted playback',
      );
      await shot(shots, t, 'challenge-replay');
      await clickLabel(t, s.learnSkipRound, find.byType(ReceiveDrillScreen));
      final result = find.byType(RoundResultView);
      expect(result, findsOneWidget);
      expect(t.widget<RoundResultView>(result).round.answer, isEmpty);
      await shot(
        shots,
        t,
        'challenge-round',
        observed: ['round-skip-verified'],
        caption: '听完挑战首轮后使用跳过。对照页显示发出的字符与未填写的抄收结果。',
      );
    },
  );
  run(['learning-goals'], 'Learning goals and mistake notebook', (
    t,
    s,
    shots,
  ) async {
    await clickKey(t, 'learn-goal-route', home);
    await shot(shots, t, 'learning-goals');
    await goBack(t);
    await clickKey(t, 'learn-mistakes', home);
  });
  run(
    ['telegraph', 'telegraph-digits'],
    'Telegraph receive from the actual codebook',
    (t, s, shots) async {
      await clickKey(t, 'more-practice', home);
      await clickLabel(t, s.telegraphTitle, home);
      await shot(shots, t, 'telegraph');
      await clickKey(t, 'telegraph-digits');
      await shot(shots, t, 'telegraph-digits');
    },
  );
  run(
    [
      'telegraph-recall',
      'telegraph-recall-character',
      'telegraph-recall-revealed',
    ],
    'Telegraph recall and its assisted reveal',
    (t, s, shots) async {
      await clickKey(t, 'more-practice', home);
      await clickLabel(t, s.telegraphTitle, home);
      await clickKey(t, 'telegraph-recall');
      await shot(shots, t, 'telegraph-recall');
      await clickKey(t, 'telegraph-reveal');
      await shot(shots, t, 'telegraph-recall-revealed');
      final card = find.textContaining(RegExp(r' = [0-9]{4}')).first;
      final digits = t
          .widget<Text>(card)
          .data!
          .split(' = ')
          .last
          .substring(0, 4);
      await typeInto(t, key('telegraph-code-field'), digits);
      await dismissKeyboard(t);
      await clickKey(t, 'telegraph-check');
      await clickKey(t, 'telegraph-next');
      await shot(shots, t, 'telegraph-recall-character');
    },
  );
  run(['review-empty'], 'Review empty from blank real Learn profile', (
    t,
    s,
    shots,
  ) async {
    await clickLabel(t, s.learnReviewDue, home);
    expect(find.text(s.learnReviewDueCount(0)), findsOneWidget);
    await shot(shots, t, 'review-empty');
  }, seed: false);
  run(
    [
      'qso-exchange-missing-ending',
      'qso-setup',
      'qso-summary',
      'qso-opening',
      'qso-exchange',
      'qso-closing',
      'qso-opening-replayed',
      'qso-opening-revealed',
      'qso-setup-protocol-notes',
    ],
    'Three actual short QSO replies with a missing ending',
    (t, s, shots) async {
      await clickLabel(t, s.learnQsoAction, home);
      final setup = find.byType(QsoSetupScreen);
      await typeInto(
        t,
        find.widgetWithText(TextField, s.learnQsoYourCall),
        'T0EST',
      );
      await dismissKeyboard(t);
      final scenario = find.widgetWithText(
        RadioListTile<QsoScenario>,
        s.learnQsoShortExchange,
      );
      await Scrollable.ensureVisible(t.element(scenario), alignment: 0.15);
      await t.pumpAndSettle();
      expect(scenario.hitTestable(), findsOneWidget);
      await shot(shots, t, 'qso-setup');
      if (shots.selected.contains('morse-qso-setup-protocol-notes')) {
        final notes = find.text(s.learnQsoHowBody);
        await Scrollable.ensureVisible(t.element(notes), alignment: 0.35);
        await t.pumpAndSettle();
        expect(find.text(s.learnQsoHowTitle).hitTestable(), findsOneWidget);
        expect(notes.hitTestable(), findsOneWidget);
        await shot(
          shots,
          t,
          'qso-setup-protocol-notes',
          observed: ['qso-setup-notes-visible'],
        );
      }
      await clickKey(t, 'qso-start', setup);
      final active = find.byType(QsoScreen);
      await waitForWidget(t, active, 'QSO running');
      final session = t.widget<QsoScreen>(active).session;
      const ids = ['qso-opening', 'qso-exchange', 'qso-closing'];
      for (var stage = 0; stage < ids.length; stage++) {
        final pause = find.byTooltip(s.learnQsoPause);
        if (stage > 0 && pause.evaluate().isNotEmpty) {
          await tap(t, pause, 'pause the remote');
        }
        await waitForWidget(
          t,
          find.text(stage == 0 ? s.learnQsoYourTurn : s.learnQsoYourTypedTurn),
          'learner turn',
          timeout: const Duration(seconds: 50),
        );
        if (stage == 0) {
          final hidden = find.text(s.learnQsoRemoteHidden);
          await revealIn(t, hidden.first, active);
          expect(hidden, findsWidgets);
          expect(session.hasHeardRemoteTurn(0), isTrue);
          expect(session.learnerTurns, 0);
          await shot(
            shots,
            t,
            'qso-opening',
            observed: ['initial-transmission-heard', 'qso-transcript-hidden'],
          );
          if (shots.selected.contains('morse-qso-opening-replayed') ||
              shots.selected.contains('morse-qso-opening-revealed')) {
            await clickKey(t, 'qso-play-0', active);
            expect(session.repeats, 1);
            expect(session.usedAssistanceAt(session.stage), isTrue);
            expect(hidden, findsWidgets);
            await shot(
              shots,
              t,
              'qso-opening-replayed',
              observed: [
                'qso-replay-assistance-verified',
                'qso-transcript-hidden',
              ],
            );
            if (shots.selected.contains('morse-qso-opening-revealed')) {
              await clickKey(t, 'qso-reveal-0', active);
              final transcript = find.text(session.turns.first.text);
              expect(transcript, findsWidgets);
              await Scrollable.ensureVisible(
                t.element(transcript.first),
                alignment: 0.30,
              );
              await settle(t);
              expect(transcript.hitTestable(), findsWidgets);
              await shot(
                shots,
                t,
                'qso-opening-revealed',
                observed: [
                  'qso-transcript-revealed',
                  'qso-replay-assistance-verified',
                ],
              );
            }
            final replayPause = find.byTooltip(s.learnQsoPause);
            if (replayPause.evaluate().isNotEmpty) {
              await tap(t, replayPause, '暂停辅助重听后继续作答');
            }
            await waitForWidget(
              t,
              find.text(s.learnQsoYourTurn),
              'open answer controls after supplementary replay',
              timeout: const Duration(seconds: 60),
            );
          }
        }
        final typed = key('qso-typed-reply');
        if (typed.evaluate().isEmpty) {
          await clickKey(t, 'qso-typed-mode', active);
        }
        final reply = switch (stage) {
          0 => '${session.remote.callsign} DE ${session.local.callsign} K',
          1 => 'R UR RST 599 K',
          _ => 'TU 73 <SK>',
        };
        await typeInto(t, typed, reply);
        await dismissKeyboard(t);
        if (stage != 0) await shot(shots, t, ids[stage]);
        if (stage == 1) {
          await typeInto(t, typed, 'R UR RST 599');
          await dismissKeyboard(t);
          await clickKey(t, 'qso-send', active);
          expect(session.stage, QsoStage.exchange);
          await shot(shots, t, 'qso-exchange-missing-ending');
          await typeInto(t, typed, reply);
          await dismissKeyboard(t);
        }
        await clickKey(t, 'qso-send', active);
      }
      await waitForWidget(t, find.byType(QsoSummaryView), 'QSO results');
      await shot(shots, t, 'qso-summary');
    },
  );
  run(['mistakes-empty'], 'Mistake notebook with no reviews', (
    t,
    s,
    shots,
  ) async {
    await clickKey(t, 'learn-mistakes', home);
    expect(find.byType(MistakeNotebookScreen), findsOneWidget);
    expect(key('mistakes-retry'), findsNothing);
    await shot(shots, t, 'mistakes-empty');
  }, seed: false);
  run(
    ['mistakes'],
    'Mistake notebook after a persisted practice error',
    (t, s, shots) async {
      await clickKey(t, 'learn-mistakes', home);
      await waitForWidget(t, key('mistakes-retry'), 'recorded copy mistakes');
      await shot(shots, t, 'mistakes');
    },
    prepare: (store) async {
      final c = await store.openController();
      try {
        final exercise = c.startReceiveSession(ReceiveDrillKind.groups);
        while (!exercise.isComplete) {
          final target = exercise.currentDrill.text;
          final copy = MorseText.tokenize(
            target,
          ).map((symbol) => symbol == 'U' ? 'S' : symbol).join();
          exercise.submit(copy);
        }
        final outcome = await c.recordReceiveSession(exercise);
        expect(outcome.saved, isTrue);
      } finally {
        c.dispose();
      }
    },
  );
}
