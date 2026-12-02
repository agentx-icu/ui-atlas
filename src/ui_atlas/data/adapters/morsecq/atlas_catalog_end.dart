import 'dart:io';
import 'dart:typed_data';
import 'package:cross_file/cross_file.dart';
import 'package:file_picker_platform_interface/file_picker_platform_interface.dart';
import 'package:morsecq/ui/listen/workbench/workbench_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:morsecq/training/local_learning_store.dart';
import 'package:morsecq/l10n/generated/s.dart';
import 'package:morsecq/ui/learn/learn_home.dart';
import '../support/app_walk.dart';
import '../support/scene_walk.dart';
import 'package:morsecq/ui/learn/receive/drill_picker_sheet.dart';
import 'package:morsecq/ui/learn/receive/receive_drill_screen.dart';
import 'package:morsecq/ui/learn/receive/receive_summary_view.dart';
import 'package:morse_session/morse_session.dart';
import 'package:morsecq/training/file_trainer_store.dart';
import 'package:morse_core/morse_core.dart';
import 'package:morse_io/morse_io.dart';
import 'atlas_catalog_support.dart';
import '../ui_atlas_receiving.dart';

void registerEnd(AtlasCatalog catalog) {
  final run = catalog.run;
  final home = find.byType(LearnHome);
  String? failureDirectory;
  run(
    ['progress-unsaved'],
    'A real copy result where the temporary profile cannot save',
    (t, s, shots) async {
      final training = t.widget<LearnHome>(home).controller;
      final historyBefore = training.progress.history.length;
      await clickLabel(t, s.learnContinueLesson, home);
      final progress = File(
        '${failureDirectory!}/${FileTrainerStore.subdirectory}/${FileTrainerStore.fileName}',
      );
      final backup = await progress.rename(
        '${progress.path}.previous-for-test',
      );
      final blocker = await Directory(progress.path).create();
      await finishReceive(t, s, missU: true);
      await waitForWidget(
        t,
        key('receive-save-retry'),
        'persistent progress retry',
      );
      expect(find.text(s.learnProgressSaveFailed), findsOneWidget);
      await shot(
        shots,
        t,
        'progress-unsaved',
        observed: ['real-progress-write-failed', 'progress-save-retry-visible'],
        caption: '挑战已判分，隔离目录中的进度记录实际写入失败。小结显示失败说明和重试按钮。',
      );
      await blocker.delete();
      await backup.rename(progress.path);
      await clickKey(t, 'receive-save-retry');
      final summary = find.byType(ReceiveSummaryView);
      await waitFor(
        t,
        () => t.widget<ReceiveSummaryView>(summary).outcome.saved,
        'save succeeded after removing the filesystem blocker',
      );
      expect(find.text(s.learnProgressSaveFailed), findsNothing);
      expect(training.progress.history.length, historyBefore + 1);
      expect(await progress.exists(), isTrue);
      final persisted = await FileTrainerStore.inDataDirectory(
        failureDirectory!,
      ).load();
      expect(persisted?.history.length, historyBefore + 1);
      shots.recordNextAction(
        'progress-unsaved',
        'retry-progress-save',
        '移除隔离测试的写盘阻塞，点击「重试」，应用确认已保存并且进度历史只增加一次。',
      );
    },
    prepare: (store) async => failureDirectory = await store.directory(),
  );
  run(
    ['free-recorded'],
    'Free receive result and continuation to a three-character group',
    (t, s, shots) async {
      final c = t.widget<LearnHome>(home).controller;
      await c.updateSettings(
        c.settings.copyWith(
          trainer: c.settings.trainer.copyWith(
            sessionLengthChars: 50,
            characterWpm: 35,
            farnsworthWpm: 35,
          ),
        ),
      );
      await clickLabel(t, s.learnReceivePractice, home);
      await tap(
        t,
        find.byKey(DrillPickerList.tileKey(ReceiveDrillKind.characters)),
        'free characters',
      );
      await finishReceive(t, s);
      expect(find.text(s.learnVerdictPractice), findsOneWidget);
      expect(c.currentLesson, 4);
      await shot(
        shots,
        t,
        'free-recorded',
        observed: ['practice-recorded', 'lesson-unchanged'],
        caption: '本轮 50 字符单字速认已写入练习记录，课次仍为第 4 课。',
      );
    },
  );
  run(['guided-three'], 'Choose the actual three-character guided level', (
    t,
    s,
    shots,
  ) async {
    await clickLabel(t, s.learnGuidedPractice, home);
    await clickKey(t, 'guided-level-short');
    expect(
      t
          .widget<ReceiveDrillScreen>(find.byType(ReceiveDrillScreen))
          .session
          .currentDrill
          .text
          .length,
      3,
    );
    await shot(shots, t, 'guided-three');
  });
  run(['recording-library-empty'], 'Empty recording library from Listen', (
    t,
    s,
    shots,
  ) async {
    await openWorkbench(t, s);
    await tapTooltip(t, s.workbenchLibrary);
    await waitForWidget(t, find.text(s.workbenchLibraryEmpty), 'empty library');
    await shot(shots, t, 'recording-library-empty');
  });
  run(
    [
      'recording-library',
      'recording-library-delete',
      'workbench',
      'workbench-copy',
      'workbench-copy-blank',
      'workbench-copy-assisted',
    ],
    'Saved local recording through the library to decoder and reference answer',
    (t, s, shots) async {
      await openWorkbench(t, s);
      await tapTooltip(t, s.workbenchLibrary);
      await waitForWidget(
        t,
        key('workbench-item-clip'),
        'saved audio selection',
      );
      await shot(shots, t, 'recording-library');
      if (shots.selected.contains('morse-recording-library-delete')) {
        await tapTooltip(t, s.workbenchDelete);
        await waitForWidget(
          t,
          key('workbench-delete-confirm'),
          'delete confirmation',
        );
        expect(find.text(s.workbenchDeleteTitle), findsOneWidget);
        expect(find.text(s.workbenchDeleteWithCopy('早间练习')), findsOneWidget);
        await shot(
          shots,
          t,
          'recording-library-delete',
          observed: ['delete-copy-scope-visible'],
          caption: '确认框说明会删除「早间练习」的记录以及该条目独用的应用副本。',
        );
        await clickLabel(t, s.actionCancel);
        await waitForWidget(
          t,
          key('workbench-item-clip'),
          'clip remains after cancel',
        );
      }
      await clickKey(t, 'workbench-item-clip');
      final screen = find.byType(WorkbenchScreen);
      await revealIn(t, key('workbench-decode'), screen);
      await clickKey(t, 'workbench-decode');
      await waitForWidget(
        t,
        find.text(s.workbenchModeDecoder),
        'decoder finished',
      );
      if (shots.selected.contains('morse-workbench-copy-blank')) {
        final submit = key('workbench-submit');
        await revealIn(t, submit, screen);
        expect(t.widget<FilledButton>(submit).onPressed, isNull);
        expect(key('workbench-text'), findsNothing);
        await shot(
          shots,
          t,
          'workbench-copy-blank',
          observed: ['blank-copy-submit-disabled', 'decoder-text-hidden'],
          caption: '抄收框留空时核对不可操作，译码文本保持隐藏。',
        );
      }
      final ref = find.widgetWithText(TextField, s.workbenchReference);
      await revealIn(t, ref, screen);
      await typeInto(t, ref, 'CQ DE T0EST');
      await revealIn(t, key('workbench-answer'), screen);
      await typeInto(t, key('workbench-answer'), 'CQ DE');
      await dismissKeyboard(t);
      expect(find.text(s.learnVerdictAssisted), findsNothing);
      await shot(shots, t, 'workbench-copy');
      await clickKey(t, 'workbench-show-decoder', screen);
      expect(find.text(s.learnVerdictAssisted), findsOneWidget);
      await shot(shots, t, 'workbench-copy-assisted');
      await clickLabel(t, s.workbenchModeDecoder, screen);
      expect(key('workbench-text'), findsOneWidget);
      await shot(shots, t, 'workbench');
    },
    prepare: (store) => prepareRecording(store, missing: false),
  );
  run(
    ['workbench-copy-estimate'],
    'Own copy graded against the real decoder without a reference',
    (t, s, shots) async {
      await openWorkbench(t, s);
      await tapTooltip(t, s.workbenchLibrary);
      await clickKey(t, 'workbench-item-clip');
      final screen = find.byType(WorkbenchScreen);
      await clickKey(t, 'workbench-decode', screen);
      await waitForWidget(
        t,
        key('workbench-answer'),
        'decoder result with copy fields',
      );
      await revealIn(t, key('workbench-answer'), screen);
      await typeInto(t, key('workbench-answer'), 'CQ DE');
      await dismissKeyboard(t);
      await clickKey(t, 'workbench-submit', screen);
      final against = find.text(s.workbenchAgainstDecoder);
      final match = find.textContaining(s.workbenchEstimateMatch('').trim());
      await revealIn(t, match, screen);
      expect(against, findsOneWidget);
      await shot(shots, t, 'workbench-copy-estimate');
    },
    prepare: (store) => prepareRecording(store, missing: false),
  );
  run(
    [
      'recording-library-bad-relink',
      'recording-library-missing',
      'recording-library-missing-short-wav',
      'recording-library-missing-shared-restored',
    ],
    'Missing recording and a bad WAV returned by the chooser',
    (t, s, shots) async {
      await openWorkbench(t, s);
      await tapTooltip(t, s.workbenchLibrary);
      await waitForWidget(t, find.text(s.workbenchMissing), 'file unavailable');
      expect(find.text(s.workbenchMissing), findsNWidgets(2));
      expect(find.text(s.workbenchRelinkShared(2)), findsNWidgets(2));
      await shot(
        shots,
        t,
        'recording-library-missing',
        observed: ['two-linked-clips-missing'],
        caption: '两段记录共用一个已缺失的应用内 WAV，并分别保留 1–18 秒与 1–30 秒选段。',
      );
      final scratch = await Directory.systemTemp.createTemp('invalid_wave_');
      addTearDown(() => scratch.delete(recursive: true));
      final invalid = await File(
        '${scratch.path}/not-a-wave.wav',
      ).writeAsString('Not a valid RIFF/WAVE file');
      final original = FilePickerPlatform.instance;
      addTearDown(() => FilePickerPlatform.instance = original);
      final relink = find.descendant(
        of: key('workbench-item-clip'),
        matching: find.byTooltip(s.workbenchRelink),
      );
      if (shots.selected.contains('morse-recording-library-bad-relink')) {
        FilePickerPlatform.instance = FixedNativePicker(
          PickedLocalPath(invalid),
        );
        await tap(t, relink, 'relink with invalid WAV');
        await waitForWidget(
          t,
          find.text(s.workbenchErrorNotWav),
          'real invalid WAV report',
        );
        await shot(shots, t, 'recording-library-bad-relink');
      }
      if (shots.selected.contains(
        'morse-recording-library-missing-short-wav',
      )) {
        final short = await File(
          '${scratch.path}/short.wav',
        ).writeAsBytes(fixtureWav(20));
        FilePickerPlatform.instance = FixedNativePicker(PickedLocalPath(short));
        await tap(t, relink, 'relink with twenty seconds');
        await waitForWidget(
          t,
          find.text(s.workbenchRelinkTooShort('30', '20')),
          'short WAV rejected',
        );
        expect(find.text(s.workbenchMissing), findsNWidgets(2));
        await shot(
          shots,
          t,
          'recording-library-missing-short-wav',
          observed: ['short-wav-rejected', 'two-linked-clips-missing'],
          caption: '20 秒的 WAV 无法覆盖同源 1–30 秒片段。两条记录仍显示缺失。',
        );
      }
      if (shots.selected.contains(
        'morse-recording-library-missing-shared-restored',
      )) {
        final long = await File(
          '${scratch.path}/long.wav',
        ).writeAsBytes(fixtureWav(32));
        FilePickerPlatform.instance = FixedNativePicker(PickedLocalPath(long));
        await tap(t, relink, 'relink with thirty-two seconds');
        await waitFor(
          t,
          () => find.text(s.workbenchMissing).evaluate().isEmpty,
          'both shared clips restored',
        );
        expect(t.widget<ListTile>(key('workbench-item-clip')).onTap, isNotNull);
        expect(
          t.widget<ListTile>(key('workbench-item-evening')).onTap,
          isNotNull,
        );
        await shot(
          shots,
          t,
          'recording-library-missing-shared-restored',
          observed: ['shared-wav-restored', 'two-linked-clips-openable'],
          caption: '32 秒的 WAV 通过重新关联校验。两段记录仍保留各自原有选段，并同时可以打开。',
        );
        final page = find.byType(WorkbenchScreen);
        await clickKey(t, 'workbench-item-evening');
        await waitForWidget(
          t,
          key('workbench-info'),
          'relinked evening clip opened',
        );
        await revealIn(t, find.text('晚间复听'), page);
        await tapTooltip(t, s.workbenchLibrary);
        await clickKey(t, 'workbench-item-clip');
        await waitForWidget(
          t,
          key('workbench-info'),
          'relinked morning clip opened',
        );
        await revealIn(t, find.text('早间练习'), page);
        shots.recordNextAction(
          'recording-library-missing-shared-restored',
          'open-both-restored-clips',
          '分别点击「晚间复听」和「早间练习」，两段都在录音工作台打开。',
        );
      }
    },
    prepare: (store) => prepareRecording(store, missing: true, shared: true),
  );
  File? sharedWav;
  run(
    ['recording-library-missing-resaved'],
    'Resave a saved clip, then remove its shared synthetic WAV',
    (t, s, shots) async {
      final training = t.widget<LearnHome>(home).controller;
      await openWorkbench(t, s);
      await tapTooltip(t, s.workbenchLibrary);
      await clickKey(t, 'workbench-item-clip');
      final page = find.byType(WorkbenchScreen);
      await clickKey(t, 'workbench-save', page);
      await typeInto(t, key('workbench-save-title'), '复听笔记');
      await dismissKeyboard(t);
      await clickKey(t, 'workbench-save-confirm');
      await waitForWidget(
        t,
        find.text(s.workbenchSaved),
        'selection persisted',
      );
      final items = await training.loadAudioMaterials();
      expect(items, hasLength(2));
      expect(items.map((clip) => clip.file).toSet(), hasLength(1));
      expect(items.map((clip) => clip.originalName).toSet(), {'练习片段.wav'});
      await sharedWav!.delete();
      await tapTooltip(t, s.workbenchLibrary);
      await waitForWidget(t, find.text('复听笔记'), 'resaved selection visible');
      expect(find.text(s.workbenchMissing), findsNWidgets(2));
      expect(find.text('练习片段.wav'), findsNWidgets(2));
      await shot(
        shots,
        t,
        'recording-library-missing-resaved',
        observed: [
          'saved-copy-shares-original-wav',
          'shared-original-filename-visible',
        ],
        caption: '在既有片段中另存「复听笔记」后，两条记录仍指向同一文件。移动合成 WAV 后，二者显示原文件名和重新关联入口。',
      );
    },
    prepare: (store) async {
      await prepareRecording(store, missing: false);
      sharedWav = File(
        '${await store.directory()}/media/recordings/example.wav',
      );
    },
  );
}

final class FixedNativePicker extends FilePickerPlatform {
  FixedNativePicker(this.file);
  final PlatformFile file;
  @override
  Future<PlatformFile?> pickFile({
    String? dialogTitle,
    String? initialDirectory,
    FileType type = FileType.any,
    List<String>? allowedExtensions,
    Function(FilePickerStatus)? onFileLoading,
    int compressionQuality = 0,
    AndroidOptions androidOptions = const AndroidOptions(),
    DarwinOptions darwinOptions = const DarwinOptions(),
    WindowsOptions windowsOptions = const WindowsOptions(),
    LinuxOptions linuxOptions = const LinuxOptions(),
    WebOptions webOptions = const WebOptions(),
  }) async => file;
}

final class PickedLocalPath extends PlatformFile {
  PickedLocalPath(this.file);
  final File file;
  @override
  String get name => file.uri.pathSegments.last;
  @override
  Uri get uri => file.uri;
  @override
  XFile get xFile => XFile(file.path);
  @override
  int? lengthSync() => file.lengthSync();
  @override
  Future<int?> length() => file.length();
  @override
  Future<Uint8List> readAsBytes() => file.readAsBytes();
  @override
  Stream<Uint8List> readAsByteStream() =>
      file.openRead().map(Uint8List.fromList);
}

Future<void> openWorkbench(WidgetTester t, S s) async {
  await selectTab(t, ShellTab.reference);
  await tapTooltip(t, s.listenTitle);
  await clickKey(t, 'listen-open-workbench');
  await waitForWidget(
    t,
    find.byType(WorkbenchScreen),
    'real recording workbench',
  );
}

Future<void> prepareRecording(
  LocalLearningStore store, {
  required bool missing,
  bool shared = false,
}) async {
  final dir = await store.directory();
  const relative = 'media/recordings/example.wav';
  if (!missing) {
    final audio = File('$dir/$relative');
    await audio.parent.create(recursive: true);
    await audio.writeAsBytes(
      MorseWavExport.renderText(
        'CQ DE T0EST K CQ DE T0EST K CQ DE T0EST K CQ DE T0EST K CQ DE T0EST K',
        const MorseTiming(wpm: 20),
        toneHz: 700,
      ),
    );
  }
  final c = await store.openController();
  try {
    await c.upsertAudioMaterial(
      AudioMaterial(
        id: 'clip',
        title: '早间练习',
        file: relative,
        originalName: '练习片段.wav',
        start: const Duration(seconds: 1),
        end: const Duration(seconds: 18),
        sampleRate: 48000,
        channels: 1,
        createdAt: DateTime.now(),
      ),
    );
    if (shared) {
      await c.upsertAudioMaterial(
        AudioMaterial(
          id: 'evening',
          title: '晚间复听',
          file: relative,
          originalName: '练习片段.wav',
          start: const Duration(seconds: 1),
          end: const Duration(seconds: 30),
          sampleRate: 48000,
          channels: 1,
          createdAt: DateTime.now(),
        ),
      );
    }
  } finally {
    c.dispose();
  }
}

Uint8List fixtureWav(int seconds) {
  final signal = MorseEncoder.encode(
    'CQ DE DEMO1 K',
    const MorseTiming(wpm: 20),
  );
  const start = Duration(milliseconds: 500);
  final tail =
      Duration(seconds: seconds) -
      MorseWavExport.durationOf(signal, leadIn: start);
  return MorseWavExport.render(signal, leadIn: start, tail: tail);
}

Future<void> finishReceive(WidgetTester t, S s, {bool missU = false}) async {
  var remainingErrors = missU ? 4 : 0;
  await completeAtlasReceive(
    t,
    s,
    answerFor: (target) => target.split('').map((piece) {
      if (piece == 'U' && remainingErrors > 0) {
        remainingErrors--;
        return 'S';
      }
      return piece;
    }).join(),
  );
}
