import 'dart:io';
import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:morse_session/morse_session.dart';
import 'package:morse_trainer/morse_trainer.dart';
import 'package:morsecq/l10n/generated/s.dart';
import 'package:morsecq/ui/learn/receive/answer_keypad.dart';
import 'package:morsecq/ui/learn/receive/receive_drill_screen.dart';
import 'package:morsecq/ui/learn/receive/receive_summary_view.dart';
import 'package:morsecq/ui/learn/receive/round_result_view.dart';
import 'support/app_walk.dart';

Future<void> completeAtlasReceive(
  WidgetTester tester,
  S s, {
  String Function(String)? answerFor,
  Future<void> Function(ReceiveRound)? afterRound,
}) async {
  final session = tester
      .widget<ReceiveDrillScreen>(find.byType(ReceiveDrillScreen))
      .session;
  while (!session.isFinished) {
    final roundNumber = session.roundCount;
    final target = session.currentDrill.text;
    final answer = answerFor?.call(target) ?? target;
    final skip = answer.isEmpty;
    final submit = skip
        ? find.widgetWithText(TextButton, s.learnSkipRound)
        : find.widgetWithText(FilledButton, s.learnSubmit);
    if (!skip && Platform.isMacOS) {
      await typeInto(tester, find.byType(TextField), answer);
    } else if (!skip) {
      for (final token in MorseText.tokenize(answer)) {
        final letter = find.descendant(
          of: find.byType(AnswerKeypad),
          matching: find.text(token == ' ' ? s.learnSpace : token),
        );
        await _tap(tester, letter, 'keypad $token');
      }
    }
    final duration = session.currentTimeline.fold(
      Duration.zero,
      (sum, element) => sum + element.duration,
    );
    await waitFor(
      tester,
      () =>
          submit.evaluate().length == 1 &&
          tester.widget<ButtonStyleButton>(submit).onPressed != null,
      'native playback finished for round ${roundNumber + 1}',
      timeout: Duration(seconds: math.max(10, duration.inSeconds + 5)),
    );
    await _tap(tester, submit, 'submit round ${roundNumber + 1}');
    final result = find.byType(RoundResultView);
    await waitForWidget(tester, result, 'actual graded round');
    final round = tester.widget<RoundResultView>(result).round;
    expect(round.answer, answer);
    expect(round.drill.text, target);
    expect(round.index, roundNumber);
    await afterRound?.call(round);
    final next = find.widgetWithText(
      FilledButton,
      session.isComplete ? s.learnFinish : s.learnNext,
    );
    await _tap(tester, next, 'advance round ${roundNumber + 1}');
  }
  await waitForWidget(
    tester,
    find.byType(ReceiveSummaryView),
    'saved receive summary',
  );
}

Future<void> _tap(WidgetTester tester, Finder button, String label) async {
  expect(button, findsOneWidget, reason: label);
  await tester.ensureVisible(button);
  await tester.pump();
  expect(button.hitTestable(), findsOneWidget, reason: label);
  await tester.tap(button);
  await tester.pump();
}
