import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:morse_io/morse_io.dart';
import 'package:morsecq/desktop/desktop_shell_controller.dart';
import 'package:morsecq/desktop/window_bounds.dart';
import 'package:morsecq/di/app_settings.dart';
import 'package:morsecq/i18n/key_value_store.dart';
import 'package:morsecq/i18n/locale_controller.dart';
import 'package:morsecq/l10n/generated/s.dart';
import 'package:morsecq/lifecycle/application_support_directory.dart';
import 'package:morsecq/main.dart' as product;
import 'package:morsecq/training/local_learning_store.dart';
import 'package:morsecq/ui/learn/learn_home.dart';
import 'package:morsecq/ui/learn/materials/material_file_gateway.dart';
import 'package:morsecq/ui/reference/tap_to_key_view.dart';
import 'package:provider/provider.dart';

import '../support/app_walk.dart';
import '../support/seed_data.dart';
import '../support/shot_harness.dart';

typedef RouteWalk = Future<void> Function(WidgetTester, S, CatalogShots);

const _hostStorage = String.fromEnvironment('UI_ATLAS_MORSECQ_STORAGE');
final wanted = const String.fromEnvironment(
  'UI_ATLAS_MORSECQ_FRAMES',
).split(',').toSet();

class AtlasCatalog {
  AtlasCatalog(this.binding);

  final IntegrationTestWidgetsFlutterBinding binding;

  void run(
    List<String> ids,
    String name,
    RouteWalk walk, {
    bool seed = true,
    bool failedClear = false,
    bool failedAppearance = false,
    Future<void> Function(LocalLearningStore)? prepare,
    MaterialFileGateway? materialGateway,
    LocalLearningStore Function(String root)? makeStore,
  }) {
    final selected = ids.map((id) => 'morse-$id').toSet().intersection(wanted);
    if (selected.isEmpty) return;
    testWidgets(name, (tester) async {
      debugPrint('[atlas] $name');
      if (!binding.testTextInput.isRegistered) {
        binding.testTextInput.register();
        addTearDown(binding.testTextInput.unregister);
      }
      final area = Platform.isIOS
          ? Directory.systemTemp
          : Directory(_hostStorage);
      await area.create(recursive: true);
      final scratch = await area.createTemp('case-');
      atlasSupportDirectory = scratch;
      addTearDown(() async {
        atlasSupportDirectory = null;
        await scratch.delete(recursive: true);
      });
      final store = failedClear
          ? FailingClearStore('${scratch.path}/blocked')
          : makeStore?.call('${scratch.path}/assessment') ??
                LocalLearningStore.inApplicationSupportDirectory(scratch);
      if (seed) {
        await seedTrainingProgress(
          await store.directory(),
          anchor: seedAnchor(DateTime.now()),
        );
      }
      await prepare?.call(store);
      final preferences = await JsonFileKeyValueStore.open(
        File('${scratch.path}/settings.json'),
      );
      await preferences.setString(LocaleController.storageKey, 'zh');
      await preferences.setString(
        AppSettings.storageKey,
        jsonEncode({
          'style': 'white',
          'mode': const String.fromEnvironment(
            'MORSECQ_SHOT_THEME',
            defaultValue: 'light',
          ),
        }),
      );
      if (Platform.isMacOS) {
        final size = desktopWindowSize();
        await preferences.setString(
          DesktopShellController.boundsKey,
          WindowBounds(
            rect: Rect.fromLTWH(24, 64, size.width, size.height + 32),
          ).encode(),
        );
      }
      final conditions = [
        '通过应用正式启动入口运行，简体中文，使用单独的本地测试资料。',
        if (seed) '预置合成的第 4 课学习历史。',
        if (!seed) '使用新建的空白学习资料。',
        if (prepare != null) '本场景准备了可重复的本地学习或录音输入。',
        if (failedClear) '仅对测试资料注入清除失败。',
        if (failedAppearance) '仅对测试资料注入外观偏好写入失败。',
        if (materialGateway != null) '受控文件选择器提供合成材料文件。',
        if (name.contains('synthetic PCM'))
          '注入合成的麦克风样本，应用进行实际解码；系统麦克风授权不在此帧范围内。',
        if (name.contains('bad WAV')) '受控文件选择器返回非 WAV 文件。',
        if (name.contains('profile cannot save')) '将测试进度文件替换为目录，触发实际写盘失败。',
      ];
      final shots = CatalogShots(binding, selected, name, conditions);
      final previousHandler = FlutterError.onError;
      await product.main(
        atlasLearningStore: store,
        atlasPreferences: failedAppearance
            ? FailingAppearanceStore(preferences)
            : preferences,
        atlasRelease: (release) => addTearDown(release),
        atlasWrap: (application) => shots.wrap(
          materialGateway == null
              ? application
              : Provider<MaterialFileGateway>.value(
                  value: materialGateway,
                  child: application,
                ),
        ),
      );
      FlutterError.onError = previousHandler;
      await waitFor(tester, () {
        final home = find.byType(LearnHome);
        return home.evaluate().length == 1 &&
            tester.widget<LearnHome>(home).controller.isLoaded;
      }, 'native Learn root is visible');
      if (Platform.isMacOS) {
        final target = desktopWindowSize();
        final actual = tester.view.physicalSize / tester.view.devicePixelRatio;
        if ((actual.width - target.width).abs() > 2 ||
            (actual.height - target.height).abs() > 2) {
          await shots.prepareWindow(tester);
        }
      }
      await walk(tester, appStrings(tester), shots);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
    }, timeout: const Timeout(Duration(minutes: 5)));
  }
}

class CatalogShots extends ShotHarness {
  CatalogShots(super.binding, this.selected, this.flow, this.conditions);

  final Set<String> selected;
  final String flow;
  final List<String> conditions;

  Future<void> record(
    WidgetTester tester,
    String shortId, {
    List<String> observed = const [],
    String? caption,
  }) async {
    final id = 'morse-$shortId';
    if (!selected.contains(id)) return;
    await settle(tester);
    final entry = find.byType(AppBar).hitTestable();
    final dialog = find.byType(ModalBarrier);
    expect(
      entry.evaluate().isNotEmpty || dialog.evaluate().isNotEmpty,
      isTrue,
      reason: '$id: screen or active sheet visible',
    );
    expect(
      tester.widget<MaterialApp>(find.byType(MaterialApp)).locale?.languageCode,
      'zh',
    );
    final size = tester.view.physicalSize / tester.view.devicePixelRatio;
    final now = DateTime.now().toUtc().toIso8601String();
    final texts = tester
        .widgetList<Text>(find.byType(Text).hitTestable())
        .map((widget) => widget.data ?? widget.textSpan?.toPlainText() ?? '')
        .map((value) => value.trim())
        .where((value) => value.isNotEmpty)
        .toSet()
        .take(30)
        .toList();
    expect(texts, isNotEmpty, reason: '$id: visible content');
    expect(tester.takeException(), isNull, reason: '$id: clean rendered frame');
    await capture(tester, 'zh', id);
    final report = binding.reportData ??= <String, dynamic>{};
    final entries = (report['atlasEvidence'] ??= <String, Object?>{}) as Map;
    entries[id] = <String, Object?>{
      'observed': ['catalog-route-tested', 'localized-ui-visible', ...observed],
      if (caption != null) 'caption': caption,
      'steps': ['从正式启动进入学习首页', flow],
      'checks': {'visible_text': texts},
      'conditions': conditions,
      'logical_size': [size.width.round(), size.height.round()],
      'captured_at': now,
    };
  }

  void recordNextAction(String shortId, String action, String proof) {
    final entries = binding.reportData?['atlasEvidence'] as Map?;
    final row = entries?['morse-$shortId'] as Map<String, Object?>?;
    if (row == null) return;
    row['next_action_checked'] = action;
    (row['steps']! as List<String>).add(proof);
  }
}

class FailingClearStore extends LocalLearningStore {
  FailingClearStore(String path) : super(root: () async => path);
  @override
  Future<void> clear() async =>
      throw const FileSystemException('Atlas clear permission denied');
}

class FailingAppearanceStore implements KeyValueStore {
  FailingAppearanceStore(this.base);

  final KeyValueStore base;

  @override
  String? getString(String key) => base.getString(key);
  @override
  Future<void> setString(String key, String value) {
    if (key == AppSettings.storageKey) {
      throw const FileSystemException('Atlas appearance write failed');
    }
    return base.setString(key, value);
  }

  @override
  Future<void> remove(String key) => base.remove(key);
}

class TestMaterialFileGateway implements MaterialFileGateway {
  TestMaterialFileGateway(this.next);
  final PickedFile next;
  @override
  Future<PickedFile?> pick({required int maxBytes}) async => next;
  @override
  Future<bool> save(
    Uint8List bytes, {
    required String fileName,
    required String mimeType,
    Rect? shareOrigin,
  }) async => true;
}

Finder key(String key) => find.byKey(ValueKey(key));

Future<void> shot(
  CatalogShots shots,
  WidgetTester tester,
  String id, {
  List<String> observed = const [],
  String? caption,
}) => shots.record(tester, id, observed: observed, caption: caption);

Future<void> tap(WidgetTester tester, Finder finder, String why) =>
    tapFirstHittable(tester, finder, why);

Future<void> clickLabel(
  WidgetTester tester,
  String label, [
  Finder? pane,
]) async {
  final finder = find.text(label);
  if (pane != null) await revealIn(tester, finder.first, pane);
  await tap(tester, finder, label);
}

Future<void> clickKey(WidgetTester tester, String label, [Finder? pane]) async {
  final finder = key(label);
  if (pane != null) await revealIn(tester, finder, pane);
  await tap(tester, finder, label);
}

Future<void> keyLetterK(WidgetTester tester) async {
  final paddle = find.byType(StraightKeyButton);
  await tester.ensureVisible(paddle);
  await tester.pump();
  final live = tester.binding as LiveTestWidgetsFlutterBinding;
  final policy = live.framePolicy;
  live.framePolicy = LiveTestWidgetsFlutterBindingFramePolicy.onlyPumps;
  try {
    for (final hold in [300, 70, 300]) {
      final gesture = await tester.startGesture(tester.getCenter(paddle));
      await Future<void>.delayed(Duration(milliseconds: hold));
      await gesture.up();
      await Future<void>.delayed(const Duration(milliseconds: 70));
    }
  } finally {
    live.framePolicy = policy;
  }
  await waitFor(
    tester,
    () =>
        tester
            .widget<SelectableText>(find.byKey(TapToKeyView.decodedKey))
            .data
            ?.trim() ==
        'K',
    'translator decodes the keyed letter K',
  );
}
