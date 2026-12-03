import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:ditmesh/di/app_settings.dart';
import 'package:ditmesh/di/app_services.dart';
import 'package:ditmesh/notifications/testing/fake_badge_api.dart';
import 'package:ditmesh/notifications/testing/fake_local_notifications_api.dart';
import 'package:ditmesh/di/fake_backend_factory.dart';
import 'package:ditmesh/i18n/key_value_store.dart';
import 'package:ditmesh/i18n/locale_controller.dart';
import 'package:ditmesh/l10n/generated/s.dart';
import 'package:ditmesh/main.dart';
import 'package:ditmesh/training/guest_profile.dart';
import 'package:ditmesh/ui/account/edit_profile_page.dart';
import 'package:ditmesh/ui/chat/conversation_list.dart';
import 'package:ditmesh/training/group_practice.dart';
import 'package:ditmesh/training/audio_material_store.dart';
import 'package:ditmesh/nearby/geohash.dart';
import 'package:ditmesh/nearby/nearby_crypto.dart';
import 'package:ditmesh/nearby/nearby_records.dart';
import 'package:ditmesh/nearby/nearby_service.dart';
import 'package:ditmesh/training/training_controller_host.dart';
import 'package:ditmesh/ui/learn/chat_copy/chat_copy_screen.dart';
import 'package:ditmesh/ui/listen/workbench/workbench_waveform.dart';
import 'package:ditmesh/ui/shell/app_shell.dart';
import 'package:ditmesh/ui/tools/power_tool.dart';
import 'package:geolocator/geolocator.dart';
import 'package:ditmesh/ui/account/backup_file_gateway.dart';
import 'package:ditmesh/ui/account/backup_wizard_page.dart';
import 'package:ditmesh/ui/account/restore_report_page.dart';
import 'package:ditmesh/ui/appearance/appearance_page.dart';
import 'package:ditmesh/ui/chat/conversation_screen.dart';
import 'package:ditmesh/ui/chat/conversation_locations_sheet.dart';
import 'package:ditmesh/ui/chat/location_message_bubble.dart';
import 'package:ditmesh/ui/chat/member_location_map.dart';
import 'package:ditmesh/ui/chat/message_input.dart';
import 'package:ditmesh/ui/chat/message_playback_panel.dart';
import 'package:ditmesh/ui/chat/morse_playback_controller.dart';
import 'package:ditmesh/ui/chat/search/message_search_screen.dart';
import 'package:ditmesh/ui/listen/listen_screen.dart';
import 'package:ditmesh/ui/listen/listen_widgets.dart';
import 'package:ditmesh/ui/keying/key_test_area.dart';
import 'package:ditmesh/ui/groups/group_members_sheet.dart';
import 'package:ditmesh/ui/reference/reference_screen.dart';
import 'package:ditmesh/ui/reference/alphabet_grid.dart';
import 'package:ditmesh/ui/reference/text_to_morse_view.dart';
import 'package:ditmesh_chat_api/ditmesh_chat_api.dart';
import 'package:ditmesh_chat_api/testing.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:provider/provider.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:morse_dsp/testing.dart';
import 'package:morse_io/morse_io.dart';
import 'package:morse_io/testing.dart';
// The recorder already depends on this interface. Inject a synthetic PCM source.
// ignore: depend_on_referenced_packages
import 'package:record_platform_interface/record_platform_interface.dart';

import 'support/seed_data.dart';
import 'support/scene_walk.dart' show ShellTab, selectTab, openContacts;
import 'support/shot_harness.dart';
import '../test/layout/plugin_host.dart';
import '../test/nearby/nearby_service_test.dart' show FakeTransport;

part 'atlas_catalog_account.dart';
part 'atlas_catalog_extra.dart';
part 'atlas_catalog_locations.dart';

const zh = Locale('zh');
final s = lookupS(zh);

const _frameList = String.fromEnvironment('DITMESH_ATLAS_FRAMES');
final _requested = _frameList.split(',').toSet();
bool _windowPrepared = false;

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  final shots = ShotHarness(binding);
  const routeGroups = <String, List<String>>{
    'chat': ['chat-index', 'core', 'search', 'compose'],
    'contacts': ['add-contact', 'add-contact-manual'],
    'moderation': ['contacts'],
    'groups': ['groups', 'group-chat', 'group-members'],
    'reference': ['reference', 'translator', 'listen', 'radio-tools'],
    'settings': [
      'me',
      'network',
      'profile',
      'identity-password',
      'appearance',
      'diagnostics',
      'location',
      'key-settings',
    ],
    'onboarding': [
      'welcome',
      'create',
      'backup',
      'backup-cancelled',
      'backup-exported',
      'backup-export',
    ],
    'dark-backup': ['backup-confirm-dark'],
    'terms': ['terms'],
    'unlock': ['unlock'],
    'restore-with-pending': [
      'restore-open',
      'restore',
      'restore-confirm',
      'restore-report',
    ],
    'restore-without-pending': [
      'restore-excluded',
      'restore-confirm-excluded',
      'restore-report-excluded',
    ],
    'restored-review': ['restored-review'],
    'first-contact': ['first-contact'],
    'invites': ['invites'],
    'practice': ['group-practice'],
    'chat-practice': ['chat-practice'],
    'outbox': ['outbox', 'diagnostics-peer'],
    'workbench': ['workbench'],
    'keys': ['key-custom', 'key-conflict'],
    'notifications': ['notifications', 'privacy', 'playback-settings'],
    'nearby': ['nearby-consent', 'nearby'],
    'chat-locations': ['chat-location', 'group-member-map'],
  };
  void scenario(String group, Future<void> Function(_Journey) run) {
    final frames = routeGroups[group]!.map((id) => 'dit-$id');
    if (!frames.any(
      (frame) =>
          _requested.any((job) => job == frame || job.startsWith('$frame--')),
    )) {
      return;
    }
    testWidgets(group, (tester) async {
      final walk = _Journey(tester, shots);
      try {
        await run(walk);
      } finally {
        FocusManager.instance.primaryFocus?.unfocus();
        await tester.pumpWidget(const SizedBox());
        await tester.pump();
      }
    });
  }

  scenario('chat', _chat);
  scenario('contacts', _contacts);
  scenario('moderation', _contactsAtlas);
  scenario('groups', _groups);
  scenario('reference', _reference);
  scenario('settings', _settings);
  scenario('onboarding', _onboarding);
  scenario('dark-backup', _darkBackup);
  scenario('terms', _terms);
  scenario('unlock', _unlock);
  scenario('restore-with-pending', (w) => _restore(w, included: true));
  scenario('restore-without-pending', (w) => _restore(w, included: false));
  scenario('restored-review', _review);
  scenario('first-contact', _self);
  scenario('invites', _invites);
  scenario('practice', _practice);
  scenario('chat-practice', _atlasPractice);
  scenario('outbox', _delivery);
  scenario('workbench', _workbenchAtlas);
  scenario('keys', _keys);
  scenario('notifications', _moreSettings);
  scenario('nearby', _nearby);
  scenario('chat-locations', _chatLocations);
}

class _Journey {
  _Journey(this.t, this.shots) {
    addTearDown(() => tmp.delete(recursive: true));
    host = LayoutPluginHost(t);
  }
  final WidgetTester t;
  final ShotHarness shots;
  bool get phone => Platform.isIOS;
  final tmp = Directory.systemTemp.createTempSync('ui_atlas_ditmesh_catalog_');
  final steps = <String>[];
  late final LayoutPluginHost host;
  FakeBackupFileGateway gateway = FakeBackupFileGateway();
  late SeededBackend seed;
  late MorsePlaybackController playback;
  late FakeClock playbackClock;
  int serial = 0;
  Future<void> boot({
    FakeIdentityService? identity,
    ChatService? chat,
    FakeNetworkBootstrapService? network,
    bool terms = true,
    bool dark = false,
    NotificationApis? notifications,
    Map<String, String> preferences = const {},
  }) async {
    final i = serial++;
    if (identity == null) {
      seed = (await t.runAsync(
        () => buildSeed(seedCopyFor('zh'), dataDir: '${tmp.path}/seed-$i'),
      ))!;
      identity = seed.identity;
      chat ??= seed.chat;
    }
    final factory = FakeBackendFactory(
      identityService: identity,
      chatService: chat == null ? null : (_) => chat!,
      networkBootstrapService:
          network ?? FakeNetworkBootstrapService(supportsLan: !phone),
    );
    final root = DitmeshApp(
      key: ValueKey('atlas-boot-$i'),
      backend: factory,
      backupFiles: gateway,
      notifications: notifications,
      guestStore: GuestStore(root: () async => '${tmp.path}/guest-$i'),
      localeStore: InMemoryKeyValueStore({
        LocaleController.storageKey: 'zh',
        if (terms) AppSettings.termsKey: '$kTermsVersion',
        AppSettings.storageKey: jsonEncode({
          'style': 'white',
          'mode': dark ? 'dark' : 'light',
        }),
        ...preferences,
      }),
    );
    playbackClock = FakeClock();
    playback = MorsePlaybackController(
      sink: const NullSink(),
      clock: playbackClock,
    );
    await t.pumpWidget(
      shots.wrap(
        host.wrap(
          ChangeNotifierProvider<MorsePlaybackController>(
            create: (_) => playback,
            child: root,
          ),
        ),
      ),
    );
    // All routes in this shard reuse the same real window. Avoid issuing
    // another platform resize during every identity restart.
    if (!_windowPrepared) {
      await shots.prepareWindow(t);
      _windowPrepared = true;
    }
    await settle(t);
    steps.clear();
    steps.add('原生 Debug 进程启动正式 DitmeshApp 与 StartupGate，载入本轮隔离条件。');
  }

  Finder keyOf(String id) => find.byKey(ValueKey(id));
  Future<void> tap(Finder target, [String? info]) async {
    if (target.evaluate().isEmpty) {
      final scrolls = find.byType(Scrollable).hitTestable();
      if (scrolls.evaluate().isNotEmpty) {
        for (var count = 0; count < 8 && target.evaluate().isEmpty; count++) {
          await t.drag(scrolls.first, const Offset(0, -250));
          await settle(t);
        }
      }
    }
    expect(target, findsWidgets, reason: info);
    var item = target.hitTestable();
    if (item.evaluate().isEmpty) {
      await t.ensureVisible(target.first);
      await settle(t);
      item = target.hitTestable();
    }
    expect(item, findsWidgets, reason: info ?? '$target must be hittable');
    await t.tap(item.first);
    await settle(t);
    if (info != null) steps.add('操作：$info');
  }

  Future<void> text(String value) => tap(find.text(value), value);
  Future<void> tooltip(String value) => tap(find.byTooltip(value), value);
  Future<void> keyTap(String id) => tap(keyOf(id), id);
  Future<void> tab(ShellTab tab) => selectTab(t, tab);
  Future<void> back() async {
    final nav = t.state<NavigatorState>(find.byType(Navigator).first);
    expect(nav.canPop(), isTrue);
    nav.pop();
    await settle(t);
  }

  Future<void> stamp(
    String id,
    String entry, {
    required Finder check,
    String notes = '',
    String? variant,
    String? label,
    String? result,
    List<String> observed = const [],
  }) async {
    final name = variant == null ? id : '$id--$variant';
    if (!_requested.contains(name)) return;
    expect(check, findsWidgets, reason: id);
    await t.pump();
    expect(t.takeException(), isNull, reason: id);
    final size = t.view.physicalSize / t.view.devicePixelRatio;
    await shots.capture(t, 'zh', name);
    final report = shots.binding.reportData!;
    final rows = (report['atlasDelivery'] ??= <Object?>[]) as List<Object?>;
    rows.add({
      'name': '${shots.platform}/zh/$name',
      'caption': result ?? entry,
      'label': ?label,
      'observed': ['visible-state-$name', ...observed],
      'steps': [
        ...steps,
        entry,
        '验证目标控件：${check.describeMatch(Plurality.many)}',
      ],
      'conditions': [
        '正式 DitmeshApp / StartupGate / AppShell，以原生 Debug 进程运行。',
        '保留原生设备布局和 Flutter 内容层。使用隔离的身份、应用存储、受控后端和插件接口。',
        if (notes.trim().isNotEmpty) notes.trim(),
      ],
      'logical_size': [size.width.round(), size.height.round()],
      'captured_at': DateTime.now().toUtc().toIso8601String(),
      'attempt': const String.fromEnvironment('DITMESH_ATLAS_ATTEMPT'),
    });
  }

  void checkedNextAction(String captureId, String action) {
    if (!_requested.contains(captureId)) return;
    final rows = shots.binding.reportData!['atlasDelivery'] as List<Object?>;
    final row = rows.cast<Map<String, Object?>>().singleWhere(
      (row) => row['name'] == '${shots.platform}/zh/$captureId',
    );
    row['next_action_checked'] = action;
  }

  Future<void> visible(Finder target) async {
    await t.ensureVisible(target.first);
    await settle(t);
    expect(target.hitTestable(), findsWidgets);
  }

  Future<void> openChat() => keyTap(seed.qsoConversationId);
  Future<void> openGroup() => keyTap(seed.groupConversationId);
  Future<void> menu() => tap(
    find.descendant(
      of: find.byType(ConversationScreen),
      matching: find.byType(PopupMenuButton<String>),
    ),
  );
  Future<void> enter(Finder field, String value) async {
    await t.ensureVisible(field.first);
    await t.enterText(field.first, value);
    await settle(t);
  }
}

Future<void> _chat(_Journey w) async {
  await w.boot();
  await w.tab(ShellTab.chat);
  await w.stamp(
    'dit-chat-index',
    '启动 → 聊天',
    check: find.byType(ConversationList),
  );
  await w.openChat();
  final play = find.byTooltip(s.chatPlay).hitTestable();
  await w.tap(play.first);
  w.playbackClock.advance(const Duration(milliseconds: 240));
  await w.t.pump();
  await w.stamp(
    'dit-core',
    '启动 → 聊天 → 陈亮 → 播放一条电码并查看高亮',
    check: find.byType(InlineMessagePlayback),
    notes: ' 回放走生产播放器，系统输出设备使用 NullSink。',
  );
  w.playback.stop();
  await settle(w.t);
  await w.menu();
  await w.text(s.chatSearchMessages);
  await w.enter(
    find.descendant(
      of: find.byType(MessageSearchScreen),
      matching: find.byType(TextField),
    ),
    'CQ',
  );
  await w.t.pump(const Duration(milliseconds: 360));
  await settle(w.t);
  await w.stamp(
    'dit-search',
    '启动 → 聊天 → 陈亮 → 更多 → 搜索消息 → CQ → 查看匹配结果',
    check: find.text(
      s.chatSearchConversationScope(w.seed.copy.friends.first.name),
    ),
  );
  await w.back();
  w.seed.chat.setFriendOnline(w.seed.firstFriendKey, false);
  await settle(w.t);
  await w.tooltip(s.chatModePaddles);
  final draft = w.t.widget<TextField>(
    find.descendant(
      of: find.byType(MessageInput),
      matching: find.byType(TextField),
    ),
  );
  draft.controller!.text = 'CQ CQ DE BG2';
  await settle(w.t);
  final dit = find.text(s.learnDitLabel).hitTestable();
  final press = await w.t.startGesture(w.t.getCenter(dit.first));
  await w.t.pump();
  await w.stamp('dit-compose', '启动 → 聊天 → 陈亮 → 双桨 → 按住点桨（已有草稿）', check: dit);
  await press.up();
  await settle(w.t);
}

Future<void> _contacts(_Journey w) async {
  await w.boot();
  await openContacts(w.t);
  await w.tooltip(s.chatAddFriend);
  await w.enter(
    find.byType(TextFormField).first,
    FakeIdentityService.toxIdForSeed(12),
  );
  await w.stamp(
    'dit-add-contact',
    '启动 → 聊天 → 联系人 → 添加好友 → 输入有效对方 Tox ID',
    check: find.byType(TextFormField),
  );
  if (find.text(s.chatScanQr).evaluate().isNotEmpty) {
    final original = MobileScannerPlatform.instance;
    MobileScannerPlatform.instance = _DeniedCamera();
    addTearDown(() => MobileScannerPlatform.instance = original);
    await w.text(s.chatScanQr);
    await w.visible(find.text(s.chatScanQrPermissionDenied));
    await w.back();
    await w.stamp(
      'dit-add-contact-manual',
      '启动 → 聊天 → 联系人 → 扫码被拒绝 → 返回手动输入',
      check: find.text(s.chatScanQrPermissionHelp),
      notes: '相机测试接口返回权限拒绝。',
    );
  }
}

Future<void> _groups(_Journey w) async {
  await w.boot();
  w.seed.chat.addFakeGroup(
    const Group(
      id: 'tox_999',
      name: '华东 CW 交流',
      kind: GroupKind.conference,
      memberCount: 8,
    ),
  );
  w.seed.chat.receiveGroupInvite(
    fromPublicKey: w.seed.firstFriendKey,
    groupName: '周末 CW',
  );
  await w.tab(ShellTab.groups);
  if (w.phone) await w.tooltip(s.chatJoinGroup);
  await w.enter(find.byType(TextFormField).first, List.filled(64, 'b').join());
  FocusManager.instance.primaryFocus?.unfocus();
  await settle(w.t);
  await w.stamp(
    'dit-groups',
    w.phone ? '启动 → 群组 → 加入群组 → 填写 64 位群聊 ID' : '启动 → 群组 → 在右栏填入 64 位群聊 ID',
    check: find.text(List.filled(64, 'b').join()),
  );
  await w.openGroup();
  await w.tooltip(s.chatModePaddles);
  final draft = w.t.widget<TextField>(
    find.descendant(
      of: find.byType(MessageInput),
      matching: find.byType(TextField),
    ),
  );
  draft.controller!.text = 'CQ CQ DE BG2';
  await settle(w.t);
  await w.stamp(
    'dit-group-chat',
    '启动 → 群组 → 周末通联网 → 双桨 · 有草稿',
    check: w.phone
        ? find.text('CQ CQ DE BG2')
        : find.byType(GroupMembersPreview),
  );
  await w.menu();
  await w.tap(
    find.descendant(
      of: find.byType(PopupMenuItem<String>),
      matching: find.text(s.chatMembers),
    ),
  );
  final heading = find.text(w.seed.copy.groupName);
  final offline = find.text(s.connectionOffline);
  expect(heading, findsOneWidget);
  expect(offline, findsOneWidget);
  final entry = '启动 → 群组 → 周末通联网 → 更多 → 成员';
  await w.stamp(
    'dit-group-members',
    entry,
    variant: 'presence-before',
    label: '成员状态变化前',
    check: offline,
    result: '成员名单显示群名、在线状态和本机成员标记。此时王浩离线。',
  );
  final prior = (await w.seed.chat.groupMembers(
    w.seed.groupId,
  )).singleWhere((m) => !m.online);
  w.seed.chat.addFakeGroupMember(
    w.seed.groupId,
    GroupMember(
      publicKey: prior.publicKey,
      displayName: prior.displayName,
      online: true,
    ),
  );
  await settle(w.t);
  expect(offline, findsNothing);
  expect(find.text(s.connectionOnline), findsNWidgets(4));
  expect(w.keyOf('group-members-refresh').hitTestable(), findsOneWidget);
  await w.stamp(
    'dit-group-members',
    '$entry → 保持页面打开并更新成员状态',
    check: heading,
    notes: '受控群成员在线事件进入当前页面。',
    result: '王浩在同一详情页由离线更新为在线，右上可手动刷新成员。',
  );
}

Future<void> _reference(_Journey w) async {
  await w.boot();
  await w.tab(ShellTab.reference);
  await w.tap(
    find.ancestor(of: find.text('C'), matching: find.byType(AlphabetCard)),
  );
  await w.stamp(
    'dit-reference',
    '启动 → 参考 → 选择 C → 查看与重放同一字符',
    check: w.keyOf('reference-alphabet-preview'),
  );
  await w.tooltip(s.referenceTranslatorTitle);
  await w.enter(find.byKey(TextToMorseView.inputKey), 'CQ CQ DE BG2AN');
  FocusManager.instance.primaryFocus?.unfocus();
  await settle(w.t);
  await w.stamp(
    'dit-translator',
    '启动 → 参考 → 翻译器 → 输入 CQ CQ DE BG2AN',
    check: find.text('CQ CQ DE BG2AN'),
    result: '翻译器显示所输入的 CQ CQ DE BG2AN 及电码。',
  );
  await w.back();
  final original = RecordPlatform.instance;
  final microphone = _TestMic();
  RecordPlatform.instance = microphone;
  addTearDown(() async {
    RecordPlatform.instance = original;
    await microphone.close();
  });
  await w.tooltip(s.listenTitle);
  await w.text(s.listenStart);
  final purpose = w.keyOf('listen-mic-purpose-continue');
  if (purpose.evaluate().isNotEmpty) await w.tap(purpose);
  expect(microphone.sampleRate, 48000);
  final pcm = SyntheticMorse(snrDb: 40).renderText('CQ CQ DE BG2AN', wpm: 20);
  for (final packet in SyntheticMorse.toByteChunks(pcm, 960)) {
    microphone.stream.add(packet);
    await w.t.pump(const Duration(milliseconds: 10));
  }
  final decoded = find.byKey(ListenScreen.decodedTextKey);
  expect(w.t.widget<SelectableText>(decoded).data, contains('CQ CQ DE BG2AN'));
  expect(find.byType(ListenWaveform), findsOneWidget);
  await w.stamp(
    'dit-listen',
    '启动 → 参考 → 侦听 → 启动录音 → 解码 CQ CQ DE BG2AN',
    check: find.text(s.workbenchToneNote),
    notes: ' 系统录音接口以合成的 48 kHz Morse PCM 代替麦克风，实际应用实时 DSP 解码。',
  );
  await w.back();
  await w.tap(find.byKey(ReferenceScreen.radioToolsKey));
  await w.enter(find.byKey(PowerTool.valueKey), '5');
  FocusManager.instance.primaryFocus?.unfocus();
  await settle(w.t);
  await w.stamp(
    'dit-radio-tools',
    '启动 → 参考 → 电台工具 → 快速功率换算输入 5 W',
    check: find.textContaining('36.99 dBm'),
  );
}

Future<void> _settings(_Journey w) async {
  final network = FakeNetworkBootstrapService(supportsLan: !w.phone);
  await network.selectNode(network.catalogue.nodes.first);
  await w.boot(network: network);
  await w.tab(ShellTab.me);
  await w.stamp('dit-me', '启动 → 我', check: find.text(s.backupXMeSubtitle));
  await w.keyTap('me-network-bootstrap');
  await w.keyTap('bootstrap-current-test');
  await w.stamp(
    'dit-network',
    '启动 → 我 → 网络与引导节点 → 测试当前节点',
    check: w.keyOf('bootstrap-current-test'),
  );
  await w.back();
  await w.text(s.accountEditProfile);
  await w.stamp(
    'dit-profile',
    '启动 → 我 → 编辑资料',
    check: find.byType(EditProfilePage),
  );
  await w.back();
  await w.text(s.accountSetPassword);
  await w.enter(find.byType(TextField).at(0), 'sample-passphrase-47');
  await w.enter(find.byType(TextField).at(1), 'sample-passphrase-47');
  await w.text(s.actionSave);
  await w.text(s.accountChangePassword);
  await w.stamp(
    'dit-identity-password',
    '启动 → 我 → 设置密码并保存 → 修改密码',
    check: find.text(s.accountCurrentPassword),
  );
  await w.back();
  w.t
      .state<ScaffoldMessengerState>(find.byType(ScaffoldMessenger).first)
      .hideCurrentSnackBar();
  await w.text(s.appearanceTitle);
  await w.stamp(
    'dit-appearance',
    '启动 → 我 → 外观',
    check: find.byType(AppearancePage),
  );
  final dark = w.keyOf('mode-dark');
  await w.tap(dark);
  expect(w.t.widget<ChoiceChip>(dark).selected, isTrue);
  await w.stamp(
    'dit-appearance',
    '启动 → 我 → 外观 → 明暗模式 → 选择深色',
    variant: 'dark-controls',
    label: '明暗模式选择',
    check: dark.hitTestable(),
    result: '跟随系统、浅色与深色可见。此时选中深色并保留「应用风格」。',
  );
  await w.keyTap('appearance-apply');
  if (w.phone) {
    final body = w.t.state<ScrollableState>(
      find.byType(Scrollable).hitTestable().first,
    );
    body.position.jumpTo(0);
    await settle(w.t);
  }
  final preview = find.text('DE DITMESH').hitTestable();
  expect(preview, findsWidgets);
  expect(Theme.of(w.t.element(preview.first)).brightness, Brightness.dark);
  await w.stamp(
    'dit-appearance',
    '启动 → 我 → 外观 → 明暗模式 → 选择并应用深色 → 查看聊天预览',
    variant: 'dark-preview',
    label: '深色外观已应用',
    check: preview,
    result: '应用已切换到深色，效果区展示深色聊天预览。',
  );
  final messenger = w.t.state<ScaffoldMessengerState>(
    find.byType(ScaffoldMessenger).first,
  );
  messenger.clearSnackBars();
  await w.keyTap('mode-light');
  await w.keyTap('appearance-apply');
  await w.t.pump(const Duration(seconds: 5));
  await settle(w.t);
  expect(find.text(s.appearanceApplied), findsNothing);
  expect(
    Theme.of(w.t.element(find.byType(AppearancePage))).brightness,
    Brightness.light,
  );
  await w.back();
  await w.keyTap('me-connection-diagnostics');
  await w.stamp(
    'dit-diagnostics',
    '启动 → 我 → 连接诊断',
    check: find.text(s.diagTitle),
  );
  await w.back();
  await w.keyTap('me-location');
  await w.stamp(
    'dit-location',
    '启动 → 我 → 定位服务',
    check: find.text(s.locationEnableHere),
  );
  await w.back();
  await w.keyTap('me-keys');
  final paddle = find.descendant(
    of: find.byType(KeyTestArea),
    matching: find.text(s.learnDitLabel),
  );
  await w.t.ensureVisible(paddle.first);
  await settle(w.t);
  final pointer = await w.t.startGesture(w.t.getCenter(paddle.first));
  try {
    await w.t.pump();
    await w.stamp(
      'dit-key-settings',
      '启动 → 我 → 电键设置 → 按住测试双桨的点',
      check: paddle,
    );
  } finally {
    await pointer.up();
    await settle(w.t);
  }
}

class _DeniedCamera extends MobileScannerPlatform {
  @override
  Future<MobileScannerViewAttributes> start(StartOptions options) async =>
      throw MobileScannerException(
        errorCode: MobileScannerErrorCode.permissionDenied,
      );
  @override
  Stream<BarcodeCapture?> get barcodesStream => const Stream.empty();
  @override
  Stream<TorchState> get torchStateStream => const Stream.empty();
  @override
  Stream<double> get zoomScaleStateStream => const Stream.empty();
  @override
  Widget buildCameraView() => const SizedBox();
  @override
  Future<void> stop() async {}
  @override
  Future<void> dispose() async {}
}

class _TestMic extends RecordPlatform {
  final stream = StreamController<Uint8List>.broadcast();
  final states = StreamController<RecordState>.broadcast();
  int? sampleRate;

  Future<void> close() async {
    await stream.close();
    await states.close();
  }

  @override
  Future<void> create(String id) async {}
  @override
  Future<void> dispose(String id) async {}
  @override
  Future<String?> stop(String id) async => null;
  @override
  Future<bool> hasPermission(String id, {bool request = true}) async => true;
  @override
  Future<bool> isRecording(String id) async => sampleRate != null;
  @override
  Future<Amplitude> getAmplitude(String id) async =>
      Amplitude(current: -12, max: -8);
  @override
  Future<List<InputDevice>> listInputDevices(String id) async => [
    InputDevice(id: 'test-mic', label: 'Test Microphone'),
  ];
  @override
  Stream<RecordState> onStateChanged(String id) => states.stream;
  @override
  Future<Stream<Uint8List>> startStream(String id, RecordConfig config) async {
    sampleRate = config.sampleRate;
    states.add(RecordState.record);
    return stream.stream;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<void> _atlasPractice(_Journey w) async {
  await w.boot();
  await w.tab(ShellTab.groups);
  await w.openGroup();
  await w.tap(find.byTooltip(s.chatMessageLearnActions).hitTestable().first);
  await w.text(s.chatPracticeMessage);
  final screen = find.byType(ChatCopyScreen);
  final source = find.text(
    s.chatPracticeFromConversation(w.seed.copy.groupName),
  );
  expect(source, findsOneWidget);
  await w.enter(
    find.descendant(of: screen, matching: find.byType(TextField)),
    'CQ',
  );
  FocusManager.instance.primaryFocus?.unfocus();
  await settle(w.t);
  await w.stamp(
    'dit-chat-practice',
    '启动 → 群组 → 周末通联网 → 聊天气泡的学习操作 → 从此消息练习 → 输入 CQ',
    check: source,
    result: '从群聊消息的学习菜单直接进入抄收。页面标明来源会话，已输入 CQ，原答案尚未揭示。',
  );
}
