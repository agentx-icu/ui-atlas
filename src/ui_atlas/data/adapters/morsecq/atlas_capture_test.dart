import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:morse_session/morse_session.dart';
import 'package:morse_trainer/morse_trainer.dart';
import 'package:morsecq/di/app_settings.dart';
import 'package:morsecq/i18n/key_value_store.dart';
import 'package:morsecq/i18n/locale_controller.dart';
import 'package:morsecq/lifecycle/application_support_directory.dart';
import 'package:morsecq/main.dart' as app;
import 'package:morsecq/training/local_learning_store.dart';
import 'package:morsecq/ui/learn/learn_home.dart';
import 'package:morsecq/ui/learn/receive/receive_drill_screen.dart';
import 'package:morsecq/ui/learn/receive/receive_summary_view.dart';

import 'ui_atlas_capture_identity.dart';
import 'ui_atlas_receiving.dart';
import 'support/app_walk.dart';
import 'support/scene_walk.dart';
import 'support/seed_data.dart';
import 'support/shot_harness.dart';

final _wanted = const String.fromEnvironment(
  'UI_ATLAS_MORSECQ_FRAMES',
).split(',').toSet();
const _hostStorage = String.fromEnvironment('UI_ATLAS_MORSECQ_STORAGE');
const _lesson = 4;

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  (binding.reportData ??= <String, dynamic>{})['atlasCapture'] =
      atlasCaptureIdentity('pilot');
  final shots = ShotHarness(binding);
  final atlas = <String, Object?>{};
  testWidgets(
    'MorseCQ native learning results and recovery',
    (tester) async {
      if (!binding.testTextInput.isRegistered) {
        binding.testTextInput.register();
        addTearDown(binding.testTextInput.unregister);
      }
      final root = Platform.isIOS
          ? await Directory.systemTemp.createTemp('morsecq_ui_atlas_')
          : await Directory(_hostStorage).create(recursive: true);
      addTearDown(() async {
        if (await root.exists()) await root.delete(recursive: true);
      });
      atlasSupportDirectory = root;
      final prefs = await JsonFileKeyValueStore.open(
        File('${root.path}/settings.json'),
      );
      await prefs.setString(LocaleController.storageKey, 'zh');
      await prefs.setString(
        AppSettings.storageKey,
        jsonEncode({'style': 'white', 'mode': atlasTheme}),
      );
      await seedTrainingProgress(
        await LocalLearningStore.inApplicationSupportDirectory(
          root,
        ).directory(),
        anchor: seedAnchor(DateTime.now()),
      );

      // Call the native app's actual main(). The test overlay only overrides
      // support storage and wraps the root in a screenshot boundary.
      final previousHandler = FlutterError.onError;
      await app.main(atlasWrap: shots.wrap);
      FlutterError.onError = previousHandler;
      await waitFor(
        tester,
        () =>
            find.byType(LearnHome).evaluate().isNotEmpty &&
            tester
                .widget<LearnHome>(find.byType(LearnHome))
                .controller
                .isLoaded,
        'production learning home with the isolated profile',
      );
      await shots.prepareWindow(tester);
      final home = tester.widget<LearnHome>(find.byType(LearnHome));
      final c = home.controller;
      final s = appStrings(tester);
      final context = tester.element(find.byType(LearnHome));
      expect(Localizations.localeOf(context).languageCode, 'zh');
      expect(
        Theme.of(context).brightness,
        atlasTheme == 'dark' ? Brightness.dark : Brightness.light,
      );
      expect(c.currentLesson, _lesson);
      final report = binding.reportData ??= <String, dynamic>{};
      report['atlasEvidence'] = atlas;

      Future<Map<String, Object?>> frame(
        String id, {
        required String caption,
        required List<String> observed,
        required List<String> steps,
        Map<String, Object?>? checks,
        ReceiveSession? session,
      }) async {
        final logical = tester.view.physicalSize / tester.view.devicePixelRatio;
        final row = <String, Object?>{
          'captured_at': DateTime.now().toUtc().toIso8601String(),
          'caption': caption,
          'observed': observed,
          'steps': steps,
          'logical_size': [logical.width.round(), logical.height.round()],
          'conditions': [
            '自动化从隔离的第 4 课回访资料进入，内含合成练习记录。',
            '真实设备播放与应用判分。自动化读取程序生成的听抄目标，随后使用应用作答控件输入。',
            if (Platform.isMacOS)
              'macOS 测试构建使用单独的 bundle ID，关闭此调试构建的 App Sandbox，学习目录由本次运行提供。',
            if (Platform.isIOS) '专用 iPhone 模拟器内使用独立临时学习资料；截图范围为 Flutter 内容层。',
          ],
          if (checks != null) 'checks': checks,
          if (session != null)
            'rounds': [
              for (final round in session.rounds)
                {
                  'target': round.drill.text,
                  'answer': round.answer,
                  'correct': round.score.correctChars,
                  'total': round.score.totalChars,
                },
            ],
        };
        if (_wanted.contains(id)) {
          await shots.capture(tester, 'zh', id);
          atlas[id] = row;
        }
        return row;
      }

      if (_wanted.contains('practice-result')) {
        await tapText(tester, s.learnGuidedPractice);
        await tapHittable(
          tester,
          _key('guided-level-short'),
          'three-symbol guided practice',
        );
        final practice = _session(tester);
        expect(practice.countsTowardLesson, isFalse);
        final beforePractice = c.progress.history.length;
        await completeAtlasReceive(tester, s);
        final summary = tester.widget<ReceiveSummaryView>(
          find.byType(ReceiveSummaryView),
        );
        expect(summary.outcome.saved, isTrue);
        expect(summary.outcome.challenge, isFalse);
        expect(summary.outcome.passed, isFalse);
        expect(
          summary.outcome.score.correctChars,
          summary.outcome.score.totalChars,
        );
        expect(c.progress.history.length, beforePractice + 1);
        expect(c.currentLesson, _lesson);
        expect(find.text(s.learnVerdictPractice), findsOneWidget);
        expect(find.text(s.learnVerdictGuidedPracticeHint), findsOneWidget);
        expect(find.text(s.learnVerdictPracticeHint), findsNothing);
        expect(_key('receive-challenge-evidence'), findsNothing);
        final row = await frame(
          'practice-result',
          caption: '三字符辅助练习全部答对并写入学习记录，仍停留在第 4 课。小结说明通过独立挑战后才能推进课程。',
          observed: [
            'practice-result-visible',
            'practice-saved',
            'lesson-unchanged',
          ],
          steps: ['打开学习首页的辅助带练', '选择 3 字符短组', '听完每组并用应用作答控件逐组提交', '完成后核对判分与进度'],
          session: practice,
          checks: {
            'challenge': false,
            'saved': true,
            'lesson': c.currentLesson,
          },
        );
        await tapHittable(tester, _key('receive-done'), 'return from practice');
        await waitForWidget(
          tester,
          find.byType(LearnHome).hitTestable(),
          'Learn reopened',
        );
        row['next_action_checked'] = 'return-to-learn';
        (row['steps']! as List<String>).add('点击「完成」后确认返回学习首页');
      }

      if (_wanted.intersection({'answer', 'main', 'next-actions'}).isNotEmpty) {
        await tapText(tester, s.learnContinueLesson);
        final session = _session(tester);
        expect(session.countsTowardLesson, isTrue);
        final previousHistory = c.progress.history.length;
        final newSymbol = c.course.newCharsForLesson(_lesson).single;
        const substitute = 'S';
        expect(session.chars, contains(substitute));
        expect(substitute, isNot(newSymbol));
        var errorsRemaining = 4;
        await completeAtlasReceive(
          tester,
          s,
          answerFor: (target) {
            final symbols = MorseText.tokenize(target);
            return symbols.map((token) {
              if (token == newSymbol && errorsRemaining > 0) {
                errorsRemaining--;
                return substitute;
              }
              return token;
            }).join();
          },
          afterRound: (round) async {
            if (round.index != 0) return;
            expect(round.answer, isNot(round.drill.text));
            expect(find.text(s.learnSent), findsOneWidget);
            expect(find.text(s.learnYourCopy), findsOneWidget);
            await frame(
              'answer',
              caption:
                  '挑战首轮由应用判分。画面列出播放组「${round.drill.text}」、提交答案「${round.answer}」和本轮 ${round.score.correctChars}/${round.score.totalChars}。',
              observed: ['round-result-visible', 'submitted-copy-verified'],
              steps: [
                '从学习首页进入继续课程',
                '等实际播放结束',
                '通过应用输入提交首轮答案',
                '逐项核对已播放目标与已提交答案',
              ],
              session: session,
            );
          },
        );
        final summary = tester.widget<ReceiveSummaryView>(
          find.byType(ReceiveSummaryView),
        );
        final outcome = summary.outcome;
        final score = outcome.score;
        expect(errorsRemaining, 0);
        expect(outcome.saved, isTrue);
        expect(outcome.challenge, isTrue);
        expect(outcome.passed, isFalse);
        expect(outcome.advanced, isFalse);
        expect(c.currentLesson, _lesson);
        expect(c.progress.history.length, previousHistory + 1);
        expect(c.course.passAccuracy, 0.90);
        expect(score.totalChars, 50);
        expect(score.correctChars, 46);
        expect(score.strictAccuracy, closeTo(0.92, 0.0001));
        final symbol = score.charStats[newSymbol]!;
        expect(symbol.accuracy, lessThan(c.course.passAccuracy));
        expect(_key('receive-challenge-evidence'), findsOneWidget);
        expect(find.textContaining('46 / 50 · 92% / ≥ 90%'), findsOneWidget);
        final retry = _key('take-challenge');
        expect(retry.hitTestable(), findsOneWidget);
        expect(find.text(s.learnRetryChallenge).hitTestable(), findsOneWidget);
        final measurements = {
          'challenge': true,
          'saved': true,
          'passed': false,
          'lesson': c.currentLesson,
          'correct': score.correctChars,
          'total': score.totalChars,
          'pass_accuracy': c.course.passAccuracy,
          'new_symbol': newSymbol,
          'new_symbol_correct': symbol.correct,
          'new_symbol_attempts': symbol.attempts,
        };
        await frame(
          'main',
          caption:
              '独立挑战的整体正确率为 46/50（92%）。新字符 $newSymbol 答对 ${symbol.correct}/${symbol.attempts} 次，低于本课的 90% 门槛，因此仍停在第 4 课。首屏可直接重新挑战。',
          observed: [
            'challenge-result-visible',
            'challenge-rule-visible',
            'threshold-verified',
            'challenge-not-passed',
            'lesson-unchanged',
          ],
          steps: [
            '通过学习首页继续课程',
            '播放结束后逐轮作答与提交',
            '把 4 个新字符 $newSymbol 填成 $substitute',
            '小结对照总体及新字符门槛与课次',
          ],
          checks: measurements,
          session: session,
        );
        final weak = find.text(s.learnWeakChars);
        final confusions = find.text(s.learnConfusions);
        await Scrollable.ensureVisible(tester.element(weak), alignment: 0.15);
        await settle(tester);
        expect(weak.hitTestable(), findsOneWidget);
        expect(confusions.hitTestable(), findsOneWidget);
        expect(retry.hitTestable(), findsOneWidget);
        expect(find.text(s.learnRetryChallenge).hitTestable(), findsOneWidget);
        final actionRow = await frame(
          'next-actions',
          caption: '向下滚动可看到薄弱字符和易混淆项，底部仍可重新挑战。点击后开始同一课的新挑战。',
          observed: ['retry-visible'],
          steps: ['在独立挑战小结向下滚动，核对薄弱字符和易混淆项，同时确认「重新挑战」仍可用'],
          checks: measurements,
        );
        await tapHittable(tester, retry, 'retry the unsuccessful challenge');
        final restarted = _session(tester);
        expect(restarted.id, isNot(session.id));
        expect(restarted.lesson, _lesson);
        expect(restarted.countsTowardLesson, isTrue);
        expect(restarted.roundCount, 0);
        actionRow['next_action_checked'] = 'retry-challenge';
        (actionRow['observed']! as List<String>).add(
          'retry-started-new-challenge',
        );
        (actionRow['steps']! as List<String>).add('点击「重新挑战」，确认出现同一课未作答的新会话');
        if (_wanted.contains('boundary')) {
          await goBack(tester);
          await waitForWidget(
            tester,
            find.byType(LearnHome).hitTestable(),
            'return to Learn',
          );
        }
      }
      if (_wanted.contains('boundary')) {
        await c.updateSettings(
          c.settings.copyWith(
            trainer: c.settings.trainer.copyWith(
              sessionLengthChars: 200,
              characterWpm: 35,
              farnsworthWpm: 35,
            ),
          ),
        );
        await settle(tester);
        await tapText(tester, s.learnContinueLesson);
        final boundary = _session(tester);
        int remaining = 21;
        await completeAtlasReceive(
          tester,
          s,
          answerFor: (target) {
            final tokens = MorseText.tokenize(target);
            final omit = math.min(remaining, tokens.length);
            remaining -= omit;
            return tokens.take(tokens.length - omit).join();
          },
        );
        final measured = tester
            .widget<ReceiveSummaryView>(find.byType(ReceiveSummaryView))
            .outcome;
        expect(measured.saved, isTrue);
        expect(measured.challenge, isTrue);
        expect(measured.passed, isFalse);
        expect(measured.score.correctChars, 179);
        expect(measured.score.totalChars, 200);
        expect(measured.score.strictAccuracy, closeTo(0.895, 0.0001));
        expect(c.currentLesson, _lesson);
        expect(find.text('89.5%'), findsOneWidget);
        expect(
          find.text(s.learnLessonNotPassed(s.learnAccuracyPercent(90))),
          findsOneWidget,
        );
        expect(find.text(s.learnVerdictBelowAccuracyHint), findsOneWidget);
        expect(
          find.textContaining('179 / 200 · 89.5% / ≥ 90%'),
          findsOneWidget,
        );
        await frame(
          'boundary',
          caption: '独立挑战抄对 179/200 个字符。小结指出 89.5% 低于 90% 的总体门槛，并说明新字符也要独立达标。课次保持第 4 课。',
          observed: [
            'challenge-result-visible',
            'threshold-boundary-verified',
            'challenge-not-passed',
          ],
          steps: [
            '把本次测试资料的会话长度设为 200 字符、速度设为 35 WPM',
            '从学习首页开启独立挑战',
            '实际播放后跳过或漏写前 21 个字符，提交其余字符',
            '核对小结中的 179/200、89.5% 和 90% 门槛',
          ],
          checks: {
            'correct': 179,
            'total': 200,
            'pass_accuracy': c.course.passAccuracy,
          },
          session: boundary,
        );
      }
      expect(atlas.keys.toSet(), _wanted);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
    },
    timeout: const Timeout(Duration(minutes: 5)),
  );
}

Finder _key(String key) => find.byKey(ValueKey(key));

ReceiveSession _session(WidgetTester tester) =>
    tester.widget<ReceiveDrillScreen>(find.byType(ReceiveDrillScreen)).session;
