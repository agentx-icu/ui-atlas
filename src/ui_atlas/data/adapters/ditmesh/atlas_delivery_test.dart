import 'dart:io';

import 'package:ditmesh/di/app_settings.dart';
import 'package:ditmesh/di/fake_backend_factory.dart';
import 'package:ditmesh/i18n/key_value_store.dart';
import 'package:ditmesh/i18n/locale_controller.dart';
import 'package:ditmesh/l10n/generated/s.dart';
import 'package:ditmesh/main.dart';
import 'package:ditmesh/training/guest_profile.dart';
import 'package:ditmesh/ui/account/backup_file_gateway.dart';
import 'package:ditmesh/ui/chat/conversation_screen.dart';
import 'package:ditmesh/ui/chat/message_bubble.dart';
import 'package:ditmesh/ui/chat/message_status_icon.dart';
import 'package:ditmesh/ui/chat/pending_messages_page.dart';
import 'package:ditmesh/ui/shell/app_shell.dart';
import 'package:ditmesh_chat_api/ditmesh_chat_api.dart';
import 'package:ditmesh_chat_api/testing.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:morse_io/morse_io.dart';

import 'support/scene_walk.dart';
import 'support/seed_data.dart';
import 'support/shot_harness.dart';

const locale = 'zh';
const _detail = ValueKey('delivery-details');
const _conditions = [
  '正式 DitmeshApp / StartupGate / AppShell，以原生 Debug 进程运行。',
  '使用独立的临时身份和本地 Guest 目录，以及内存聊天后端；没有远端账户；测试构建允许省略 Tox FFI。',
  '发送、投递详情和重试由真实 UI 控件触发；网络状态和回执由应用已有的测试接口控制。',
  '内存后端可证明 UI 状态转换与消息行身份。真实磁盘耐久性和真实 Tox 对端收妥待验证。',
];

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets('real DitMesh UI sends, fails, retries, and separates delivery', (
    tester,
  ) async {
    final shots = ShotHarness(binding);
    final report = <Map<String, Object?>>[];
    (binding.reportData ??= <String, dynamic>{})['atlasDelivery'] = report;
    final scratch = await Directory.systemTemp.createTemp('ui_atlas_ditmesh_');
    addTearDown(() => scratch.delete(recursive: true));
    final copy = seedCopyFor(locale);
    final seed = await buildSeed(copy, dataDir: '${scratch.path}/identity');
    final chat = seed.chat;
    final conversation = seed.qsoConversationId;
    final s = lookupS(parseShotLocale(locale));
    chat.setFriendOnline(seed.firstFriendKey, false);

    await tester.pumpWidget(
      shots.wrap(
        DitmeshApp(
          backend: FakeBackendFactory(
            identityService: seed.identity,
            chatService: (_) => chat,
          ),
          backupFiles: FakeBackupFileGateway(),
          guestStore: GuestStore(root: () async => '${scratch.path}/guest'),
          localeStore: InMemoryKeyValueStore({
            LocaleController.storageKey: locale,
            AppSettings.termsKey: '$kTermsVersion',
          }),
        ),
      ),
    );
    await shots.prepareWindow(tester);
    await settle(tester);
    await shots.applyTheme(tester);
    expectScreen(AppShell);
    await selectTab(tester, ShellTab.chat);
    await tapHittable(
      tester,
      find.byKey(ValueKey<String>(conversation)),
      'open the synthetic peer conversation',
    );
    expectScreen(ConversationScreen);

    // The on-screen straight key and its decoder use the wall clock.
    final key = find.byType(StraightKeyButton).hitTestable();
    expect(key, findsOneWidget);
    final hold = await tester.startGesture(tester.getCenter(key));
    final end = DateTime.now().add(const Duration(milliseconds: 550));
    while (DateTime.now().isBefore(end)) {
      await tester.pump(const Duration(milliseconds: 20));
    }
    await hold.up();
    final draft = find
        .descendant(
          of: find.byType(ConversationScreen),
          matching: find.byType(TextField),
        )
        .last;
    final deadline = DateTime.now().add(const Duration(seconds: 5));
    while (tester.widget<TextField>(draft).controller!.text.trim() != 'T') {
      if (DateTime.now().isAfter(deadline)) {
        fail('Straight key did not decode a dash as T');
      }
      await tester.pump(const Duration(milliseconds: 25));
    }
    await tapTooltip(tester, s.chatSend);
    final sentRows = await chat.loadHistory(conversation);
    final message = sentRows.singleWhere(
      (row) => row.isMine && row.text == 'T',
    );
    expect(message.status, MessageStatus.pending);

    Future<ChatMessage> expectStatus(MessageStatus status) async {
      final rows = await chat.loadHistory(conversation);
      expect(rows.where((row) => row.isMine && row.text == 'T'), hasLength(1));
      final current = rows.singleWhere((row) => row.id == message.id);
      expect(current.status, status);
      return current;
    }

    Finder deliveryIcon() => find.descendant(
      of: find.byWidgetPredicate(
        (widget) => widget is MessageBubble && widget.message.id == message.id,
      ),
      matching: find.byType(MessageStatusIcon),
    );

    final steps = <String>[
      '从 DitmeshApp 正式根组件进入已初始化身份的启动门。',
      '打开聊天标签和陈亮会话。',
      '按住直键并松开，等解码器产出 T，点「发送」。',
      '检查该消息在受控好友离线时处于 pending。',
    ];

    Future<Map<String, Object?>> capture(
      String frame,
      String caption,
      List<String> observed,
    ) async {
      final view = tester.view.physicalSize / tester.view.devicePixelRatio;
      await shots.capture(tester, locale, frame);
      return {
        'captured_at': DateTime.now().toUtc().toIso8601String(),
        'attempt': const String.fromEnvironment('DITMESH_ATLAS_ATTEMPT'),
        'name': '${shots.platform}/$locale/$frame',
        'caption': caption,
        'observed': observed,
        'steps': List.of(steps),
        'conditions': _conditions,
        'logical_size': [view.width.round(), view.height.round()],
        'transport_status': (await chat.loadHistory(
          conversation,
        )).singleWhere((row) => row.id == message.id).status.name,
        'message_fixture_id': message.id,
      };
    }

    chat.claimMessage(message.id);
    await expectStatus(MessageStatus.sending);
    chat.failMessage(message.id);
    await expectStatus(MessageStatus.failed);
    await settle(tester);
    steps.add('测试接口领取消息并发出失败状态；检查同一消息为 failed。');
    await tapHittable(tester, deliveryIcon(), 'failed message status');
    expect(find.byKey(_detail), findsOneWidget);
    expect(find.text(s.messageStatusFailed), findsOneWidget);
    expect(find.text(s.deliveryFailedNext), findsOneWidget);
    expect(find.text(s.pendingMessagesTitle).hitTestable(), findsOneWidget);
    steps.add('点失败图标，确认投递详情解释重试入口。');
    final failedDetails =
        await capture('failed-details', '投递详情标明发送失败，并提供「待发送与失败消息」入口。', [
          'real-startup-gate',
          'morse-send-control-used',
          'message-failed',
          'failure-next-step-visible',
        ]);

    await tapText(tester, s.pendingMessagesTitle);
    expectScreen(PendingMessagesPage);
    final retry = find.byKey(ValueKey('pending-retry-${message.id}'));
    expect(retry.hitTestable(), findsOneWidget);
    steps.add('打开「待发送与失败消息」，检查原消息行有重试按钮。');
    report.add(failedDetails..['next_action_checked'] = 'open-failed-outbox');
    final failedOutbox = await capture(
      'failed-outbox',
      '原消息出现在失败分组，右侧的重试控件可点击。',
      ['message-failed', 'same-message-in-outbox', 'retry-control-visible'],
    );

    await tapHittable(tester, retry, 'retry the existing failed message');
    await expectStatus(MessageStatus.pending);
    expect(find.text(s.messageStatusPending), findsOneWidget);
    expect(
      find.byKey(ValueKey('pending-cancel-${message.id}')),
      findsOneWidget,
    );
    expect(retry, findsNothing);
    steps.add('点重试。好友仍离线；检查同一条消息只保留一行并回到 pending，可见取消控件。');
    report.add(failedOutbox..['next_action_checked'] = 'retry-same-message');
    report.add(
      await capture('retry-queued', '重试把同一条消息移回本机队列，旁边提供取消操作。', [
        'same-message-locally-queued',
        'one-message-row',
        'cancel-queued-visible',
      ]),
    );

    chat.setFriendOnline(seed.firstFriendKey, true);
    await expectStatus(MessageStatus.sent);
    await popIfCan(tester);
    expect(find.byKey(_detail), findsOneWidget);
    expect(find.text(s.messageStatusSent), findsOneWidget);
    expect(find.text(s.deliverySentDetail), findsOneWidget);
    expect(find.text(s.deliveryPeerTitle), findsNothing);
    steps.add('测试接口模拟好友恢复在线并接受发送；返回投递详情，检查还没有回执。');
    report.add(
      await capture('transport-accepted', '「已发送」旁的说明表示本机已交给传输层，等待对端确认接收。', [
        'controlled-transport-accepted',
        'peer-receipt-not-present',
        'transport-boundary-visible',
      ]),
    );

    chat.acknowledgeMessage(message.id);
    await expectStatus(MessageStatus.delivered);
    await settle(tester);
    expect(find.byKey(_detail), findsOneWidget);
    expect(find.text(s.deliveryPeerTitle), findsOneWidget);
    expect(find.text(s.deliveryPeerDetail), findsOneWidget);
    steps.add('测试接口给同一消息发出模拟对端回执，详情保持打开并更新。');
    report.add(
      await capture('peer-acknowledged', '受控回执触发「对端已接收」，说明同时限定接收与阅读、收听的区别。', [
        'controlled-peer-acknowledged',
        'same-message-id',
        'receipt-not-read-visible',
      ]),
    );
  });
}
