part of 'atlas_catalog_test.dart';

Future<void> _self(_Journey w) async {
  final identity = FakeIdentityService.withProfile(
    identity: _sampleIdentity(),
    dataDirectoryPath: '${w.tmp.path}/self-data',
    connectDelay: Duration.zero,
  );
  final chat = FakeChatService(identity: identity);
  await w.boot(identity: identity, chat: chat);
  await w.tab(ShellTab.chat);
  final self = chat.selfConversationId!;
  await w.keyTap('first-chat-guide-help');
  await w.keyTap('first-chat-guide-self');
  final key = find.byType(StraightKeyButton);
  for (final letter in ['-.-.', '--.-']) {
    for (final mark in letter.split('')) {
      final gesture = await w.t.press(key);
      await w.t.pump();
      w.playbackClock.advance(Duration(milliseconds: mark == '.' ? 62 : 186));
      await gesture.up();
      w.playbackClock.advance(const Duration(milliseconds: 62));
      await w.t.pump(const Duration(milliseconds: 42));
    }
    w.playbackClock.advance(const Duration(milliseconds: 170));
    await w.t.pump(const Duration(milliseconds: 42));
  }
  await w.tooltip(s.chatSend);
  expect((await chat.loadHistory(self)).single.text, 'CQ');
  await w.keyTap('first-contact-overview');
  await w.stamp(
    'dit-first-contact',
    '启动 → 聊天 → 第一次联络 → 自发 CQ → 打开本机练习小结',
    check: find.text(s.deliveryLocalTitle),
    notes: ' 使用本机 FakeChatService 的真实自发消息，提交只进入本机。',
  );
}

Future<void> _invites(_Journey w) async {
  await w.boot();
  final invite = w.seed.chat.receiveGroupInvite(
    fromPublicKey: w.seed.firstFriendKey,
    groupName: '周末 CW',
  );
  final answer = Completer<void>();
  w.seed.chat.holdAnswers = answer;
  await settle(w.t);
  await w.tab(ShellTab.groups);
  await w.keyTap('groups-invites-open');
  await w.tooltip(s.chatAccept);
  await w.seed.identity.disconnect();
  answer.completeError(
    const ChatException('not_connected', 'offline test transport'),
  );
  await settle(w.t);
  expect(
    w.seed.chat.groupInvites.map((i) => i.inviteId),
    contains(invite.inviteId),
  );
  final warning = w.keyOf('invite-error-${invite.inviteId}');
  await w.visible(warning);
  await w.stamp(
    'dit-invites',
    '启动 → 群组 → 邀请 → 接受时失去连接，原邀请保留可重试',
    check: find.text(s.groupInviteReconnectHint),
    notes: ' 测试传输在正式接受操作中返回离线错误。',
  );
}

Future<void> _practice(_Journey w) async {
  await w.boot();
  final conversation = w.seed.groupConversationId;
  final messages = (await w.seed.chat.loadHistory(
    conversation,
  )).where((message) => !message.isMine).toList();
  final host = w.t
      .element(find.byType(AppShell))
      .read<TrainingControllerHost>();
  final created = DateTime(2026, 11, 26, 9);
  await w.t.runAsync(() async {
    final ctl = await host.controller();
    await ctl.updateGroupPractice((book) {
      var revised = book.add(
        GroupPracticeSession(
          id: 'review-net',
          conversationId: conversation,
          title: '周末抄收练习',
          role: GroupPracticeRole.participant,
          createdAt: created,
        ),
      );
      revised = revised
          .addRound(
            'review-net',
            roundId: 'r1',
            messageId: messages.first.id,
            messageAt: created,
          )
          .addRound(
            'review-net',
            roundId: 'r2',
            messageId: messages.last.id,
            messageAt: created.add(const Duration(minutes: 3)),
          )
          .addRound(
            'review-net',
            roundId: 'r3',
            messageId: 'removed-record',
            messageAt: created.add(const Duration(minutes: 6)),
          );
      return revised.recordAttempt(
        'review-net',
        'r1',
        GroupPracticeAttempt(
          exerciseId: 'copy1',
          at: created,
          correct: 14,
          total: 14,
          assisted: false,
        ),
      );
    });
  });
  await w.tab(ShellTab.groups);
  await w.openGroup();
  await w.menu();
  await w.text(s.groupPracticeTitle);
  await w.keyTap('gp-session-review-net');
  await w.stamp(
    'dit-group-practice',
    '启动 → 群组 → 周末通联网 → 更多 → 群组带练 → 周末抄收练习',
    check: w.keyOf('gp-recheck-2'),
  );
  await w.keyTap('gp-complete');
  final dialog = find.byType(AlertDialog);
  await w.stamp(
    'dit-group-practice',
    '群聊 → 群组带练 → 结束练习',
    check: dialog,
    variant: 'end-confirmation',
    label: '结束前核对轮次',
    result: '确认前说明保留已完成轮次，尚未完成的进度可核对。',
  );
  await w.tap(
    find.descendant(of: dialog, matching: find.text(s.groupPracticeComplete)),
  );
  await w.stamp(
    'dit-group-practice',
    '群聊 → 群组带练 → 确认结束 → 本机小结',
    check: find.text(s.groupPracticeEnded),
    variant: 'ended',
    label: '练习已结束',
    result: '练习已结束，保留本机小结及统计。',
  );
}

Future<void> _delivery(_Journey w) async {
  await w.boot();
  w.seed.chat.setFriendOnline(w.seed.firstFriendKey, false);
  w.seed.chat.setFriendOnline(seedKey(2), false);
  await w.seed.chat.sendText(w.seed.qsoConversationId, 'CQ CQ');
  await w.t.runAsync(() async {
    final directory = await w.seed.identity.dataDirectory();
    final restored = RestoredPendingItem(
      id: 'replay-review',
      conversationId: w.seed.qsoConversationId,
      text: 'QRT',
      queuedAt: DateTime(2026, 11, 26, 9),
    );
    File('$directory/$restoredPendingDoc')
      ..createSync(recursive: true)
      ..writeAsStringSync(
        jsonEncode({
          'items': [restored.toJson()],
        }),
      );
  });
  final failed = await w.seed.chat.sendText(
    w.seed.unreadConversationId,
    'TNX FER CALL',
  );
  w.seed.chat.failMessage(failed.id);
  w.seed.chat.setGroupConnected(w.seed.groupId, false);
  final sending = await w.seed.chat.sendText(
    w.seed.groupConversationId,
    'QNI BG2AN 73',
  );
  w.seed.chat.claimMessage(sending.id);
  await settle(w.t);
  await w.tab(ShellTab.chat);
  await w.keyTap('pending-messages-open');
  await w.stamp(
    'dit-outbox',
    '启动 → 聊天 → 待发消息 → 查看待发送、发送中、发送失败及已恢复的复核项',
    check: find.text(s.pendingSendingUncancellable),
    result: '待发、发送中和失败分别显示，发送中注明无法取消。',
    notes: ' 测试传输驱动三个队列状态，另写入一个与恢复归档格式一致的待复核项目。',
  );
  await w.back();
  await w.openChat();
  await w.menu();
  await w.text(s.diagTitle);
  await w.stamp(
    'dit-diagnostics-peer',
    '启动 → 聊天 → 陈亮 → 更多 → 当前会话连接诊断',
    check: find.text(s.diagReconnectOwnNote),
    result: '会话对端离线，重新连接动作只影响本机。',
  );
}

Future<void> _keys(_Journey w) async {
  await w.boot();
  await w.tab(ShellTab.me);
  await w.keyTap('me-keys');
  await w.keyTap('keys-new');
  await w.enter(w.keyOf('keys-name'), '我的双桨');
  Future<void> setKey(String name, LogicalKeyboardKey key) async {
    await w.tap(
      find.descendant(
        of: w.keyOf('keys-capture-$name'),
        matching: find.text(s.keysSet),
      ),
    );
    await w.t.sendKeyDownEvent(key);
    await w.t.sendKeyUpEvent(key);
    await settle(w.t);
  }

  await setKey('dit', LogicalKeyboardKey.keyZ);
  await setKey('dah', LogicalKeyboardKey.keyX);
  await w.keyTap('keys-mode-iambicA');
  await w.t.ensureVisible(w.keyOf('keys-name'));
  await settle(w.t);
  await w.stamp(
    'dit-key-custom',
    '启动 → 我 → 电键设置 → 新建配置 → 拍发键 Z/X 与 Iambic A',
    check: w.keyOf('keys-name'),
  );
  await setKey('dah', LogicalKeyboardKey.keyZ);
  await w.stamp(
    'dit-key-conflict',
    '启动 → 我 → 电键设置 → 自定义方案 → 将划尝试设为已用于点的 Z',
    check: w.keyOf('keys-error'),
  );
}

Future<void> _moreSettings(_Journey w) async {
  final notifications = FakeLocalNotificationsApi(permissionGranted: false)
    ..grantOnRequest = false;
  await w.boot(
    notifications: NotificationApis(
      notifications: notifications,
      badge: FakeBadgeApi(),
    ),
  );
  await w.tab(ShellTab.me);
  await w.keyTap('me-notifications-open');
  await w.stamp(
    'dit-notifications',
    '启动 → 我 → 通知 → 尚需系统允许',
    check: find.text(s.accountNotificationsAllow),
    notes: '使用真实 iOS / macOS 平台布局，系统通知测试接口返回尚未授权。',
  );
  notifications.grantOnRequest = true;
  await w.text(s.accountNotificationsAllow);
  await w.stamp(
    'dit-notifications',
    '通知 → 允许通知 → 测试接口返回授权',
    check: find.text(s.accountNotificationsPermitted),
    variant: 'permission-granted',
    notes: '系统通知测试接口模拟授权。',
  );
  final content = find.widgetWithText(
    SwitchListTile,
    s.accountNotificationsContent,
  );
  if (w.t.widget<SwitchListTile>(content).value) await w.tap(content);
  expect(w.t.widget<SwitchListTile>(content).value, isFalse);
  await w.stamp(
    'dit-notifications',
    '启动 → 我 → 通知 → 关闭显示消息内容',
    check: content,
    variant: 'content-private',
  );
  await w.back();
  await w.seed.chat.blockPeer(seedKey(88));
  await w.keyTap('me-privacy-open');
  await w.stamp(
    'dit-privacy',
    '启动 → 我 → 隐私 → 已有一位屏蔽对象',
    check: w.keyOf('blocked_${seedKey(88)}'),
  );

  await w.back();
  await w.text(s.accountTrainingDefaults);
  await w.stamp(
    'dit-playback-settings',
    '启动 → 我 → 回放与训练默认设置',
    check: find.text(s.chatOriginalRhythm),
  );
}

class _Geolocator extends GeolocatorPlatform {
  var prompts = 0;
  var reads = 0;

  @override
  Future<bool> isLocationServiceEnabled() async => true;
  @override
  Future<LocationPermission> checkPermission() async =>
      LocationPermission.whileInUse;
  @override
  Future<LocationPermission> requestPermission() async {
    prompts++;
    return LocationPermission.whileInUse;
  }

  @override
  Future<Position> getCurrentPosition({
    LocationSettings? locationSettings,
  }) async {
    reads++;
    return Position(
      latitude: Geohash.decode('wx4g0').latitude,
      longitude: Geohash.decode('wx4g0').longitude,
      timestamp: DateTime.now(),
      accuracy: 18,
      altitude: 70,
      altitudeAccuracy: 8,
      heading: 0,
      headingAccuracy: 0,
      speed: 0,
      speedAccuracy: 0,
    );
  }
}

class _NearbyChat implements ChatService, NearbyTransportProvider {
  _NearbyChat(this.inner, this.nearbyTransport);
  final FakeChatService inner;
  @override
  final FakeTransport nearbyTransport;
  @override
  List<Friend> get friends => inner.friends;
  @override
  Stream<List<Friend>> get friendChanges => inner.friendChanges;
  @override
  List<FriendRequest> get friendRequests => inner.friendRequests;
  @override
  Stream<List<FriendRequest>> get friendRequestChanges =>
      inner.friendRequestChanges;
  @override
  List<Group> get groups => inner.groups;
  @override
  Stream<List<Group>> get groupChanges => inner.groupChanges;
  @override
  List<GroupInvite> get groupInvites => inner.groupInvites;
  @override
  Stream<List<GroupInvite>> get groupInviteChanges => inner.groupInviteChanges;
  @override
  Stream<GroupJoinRefusal> get groupJoinRefusals => inner.groupJoinRefusals;
  @override
  List<Conversation> get conversations => inner.conversations;
  @override
  Stream<List<Conversation>> get conversationChanges =>
      inner.conversationChanges;
  @override
  Stream<ChatMessage> get messageEvents => inner.messageEvents;
  @override
  bool get hasSession => inner.hasSession;
  @override
  Stream<bool> get sessionChanges => inner.sessionChanges;
  @override
  String? get selfConversationId => inner.selfConversationId;
  @override
  Set<String> get blockedPeers => inner.blockedPeers;
  @override
  Stream<Set<String>> get blockedPeerChanges => inner.blockedPeerChanges;
  @override
  Future<void> dispose() => inner.dispose();
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<void> _nearby(_Journey w) async {
  final previously = GeolocatorPlatform.instance;
  GeolocatorPlatform.instance = _Geolocator();
  addTearDown(() => GeolocatorPlatform.instance = previously);
  final seed = (await w.t.runAsync(
    () => buildSeed(seedCopyFor('zh'), dataDir: '${w.tmp.path}/nearby-data'),
  ))!;
  final wire = FakeTransport();
  await w.boot(identity: seed.identity, chat: _NearbyChat(seed.chat, wire));
  await w.tab(ShellTab.me);
  await w.keyTap('me-location');
  await w.keyTap('settings_location_switch');
  await w.keyTap('settings_nearby_visible_switch');
  await w.stamp(
    'dit-nearby-consent',
    '启动 → 我 → 定位服务 → 开启定位 → 对附近的人可见 → 同意前告知',
    check: find.text(s.nearbyPrivacyBody),
    notes: '使用受控定位和附近传输；本页是应用告知，不包含系统授权框。',
  );
  await w.text(s.nearbyPrivacyAccept);
  final visible = w.keyOf('settings_nearby_visible_switch');
  expect(w.t.widget<SwitchListTile>(visible).value, isTrue);
  expect(find.text(s.nearbyPrivacyBody), findsNothing);
  w.checkedNextAction('dit-nearby-consent', 'accept-nearby-visibility');
  await w.stamp(
    'dit-nearby-consent',
    '附近可见告知 → 同意 → 返回定位服务设置，附近可见已开启',
    check: visible,
    variant: 'accepted',
    observed: ['nearby-visibility-switch-on'],
    notes: '这是应用内的可见设置；设备位置和权限由测试接口提供。',
  );
  await w.t.tap(find.text(s.peopleNearby).hitTestable());
  await w.t.pump(const Duration(milliseconds: 300));
  for (var i = 0; i < 30 && wire.joins.isEmpty; i++) {
    await w.t.pump(const Duration(milliseconds: 20));
    await w.t.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 10)),
    );
  }
  expect(wire.joins, isNotEmpty);
  final cell = await NearbyService.chatIdForSeed(
    NearbyCrypto.seedForCell('wx4g0'),
  );
  for (final entry in wire.joins) {
    wire.emit(
      RendezvousJoined(
        await NearbyService.chatIdForSeed(entry.seed),
        founded: true,
      ),
    );
  }
  await settle(w.t);
  final position = Geohash.decode('wx4g0');
  for (final (index, name) in [(1, '王宁'), (2, '李华')]) {
    final keys = await NearbyCrypto.newSessionKeys();
    final packet = (await PresenceRecord.encode(
      PresenceRecord(
        skHex: keys.skHex,
        ekHex: keys.ekHex,
        seq: 1,
        exp: DateTime.now().millisecondsSinceEpoch ~/ 1000 + 180,
        name: name,
        avatarHex: '',
        latE3: (position.latitude * 1000).round() + index,
        lonE3: (position.longitude * 1000).round(),
        cells: const ['wx4g0'],
      ),
      keys,
    ))!;
    wire.emit(
      RendezvousPacket(
        cell,
        peerPkHex: '${index + 2}' * 64,
        isPrivate: false,
        payload: packet,
      ),
    );
    await settle(w.t);
  }
  expect(find.text('王宁'), findsOneWidget);
  expect(find.text('李华'), findsOneWidget);
  await w.stamp(
    'dit-nearby',
    '启动 → 我 → 定位服务 → 同意附近可见 → 附近的人 → 已发现两个参与者',
    check: find.text(s.nearbyHideSession),
    notes: ' 定位由测试接口提供，参与者使用生产签名存在记录，经假群传输走生产验签和索引。',
  );
  final nearbyCard = find.ancestor(
    of: find.text('王宁'),
    matching: find.byType(Card),
  );
  await w.tap(
    find.descendant(of: nearbyCard, matching: find.text(s.nearbyHideSession)),
  );
  expect(find.text('王宁'), findsNothing);
  expect(find.text('李华'), findsOneWidget);
  w.checkedNextAction('dit-nearby', 'hide-only-selected-nearby-session');
  await w.stamp(
    'dit-nearby',
    '附近的人 → 王宁 → 隐藏此次附近会话',
    check: find.text(s.nearbySessionHidden),
    variant: 'session-hidden',
    result: '隐藏仅作用于本次附近会话。',
  );
}

Future<void> _contactsAtlas(_Journey w) async {
  await w.boot();
  await openContacts(w.t);
  await w.stamp(
    'dit-contacts',
    '启动 → 聊天 → 联系人 → 好友请求',
    check: find.text(s.chatRejectedRequests),
    result: '待处理申请的操作及已拒绝申请管理入口。',
  );
  final dialog = find.byType(AlertDialog);
  await w.text(s.moderationBlock);
  await w.stamp(
    'dit-contacts',
    '联系人 → 好友请求 → 屏蔽',
    check: find.text(s.moderationBlockRequestBody),
    variant: 'block-request',
    label: '屏蔽陌生申请前说明',
    result: '说明拒绝当前申请以及随后屏蔽该申请者的私聊、申请和邀请。',
  );
  await w.tap(find.descendant(of: dialog, matching: find.text(s.actionCancel)));
  await w.text(s.chatReject);
  await w.stamp(
    'dit-contacts',
    '联系人 → 好友请求 → 拒绝',
    check: find.text(s.chatRejectRequestBody),
    variant: 'reject-request',
    label: '拒绝前说明后续过滤',
    result: '拒绝前可核对本机还会隐藏此人的后续请求，并看到管理入口。',
  );
  await w.tap(find.descendant(of: dialog, matching: find.text(s.chatReject)));
  await w.text(s.chatRejectedRequests);
  await w.stamp(
    'dit-contacts',
    '联系人 → 已拒绝的申请',
    check: find.text(s.chatAllowFutureRequests),
    variant: 'manage-rejections',
    label: '恢复接收申请',
    result: '可核对公钥并单独撤销拒绝过滤，联系人屏蔽独立保持。',
  );
  await w.text(s.chatAllowFutureRequests);
  expect(find.text(s.chatRejectedRequestsEmpty), findsOneWidget);
}

Future<void> _workbenchAtlas(_Journey w) async {
  await w.boot();
  final host = w.t
      .element(find.byType(AppShell))
      .read<TrainingControllerHost>();
  final training = (await w.t.runAsync(host.controller))!;
  await w.tab(ShellTab.reference);
  await w.tooltip(s.listenTitle);
  await w.keyTap('listen-open-workbench');
  final import = w.keyOf('workbench-import');
  Future<void> waitFor(Finder target) async {
    for (var i = 0; i < 280 && target.evaluate().isEmpty; i++) {
      await w.t.pump(const Duration(milliseconds: 28));
      await w.t.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 18)),
      );
    }
    expect(target, findsWidgets);
    await settle(w.t);
  }

  for (
    var i = 0;
    i < 100 && w.t.widget<IconButton>(import).onPressed == null;
    i++
  ) {
    await w.t.pump(const Duration(milliseconds: 22));
    await w.t.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 14)),
    );
  }
  await w.t.tap(import);
  final wave = find.byType(WorkbenchWaveform);
  await waitFor(wave);
  final controller = w.t.widget<WorkbenchWaveform>(wave).controller;
  final save = w.keyOf('workbench-save');
  await w.tap(save);
  await w.enter(w.keyOf('workbench-save-title'), '周末通联');
  await w.keyTap('workbench-save-confirm');
  await waitFor(find.text(s.workbenchSaved));
  await w.stamp(
    'dit-workbench',
    '启动 → 参考 → 收听 → 录音工作台 → 导入 WAV → 保存片段 → 保存反馈',
    check: wave,
    notes: ' 文件选择接口提供 4.20 秒合成莫尔斯 WAV，位置与保存走实际生产逻辑。',
    result: '显示真实波形、选区及保存片段反馈。',
  );
  await w.t.runAsync(
    () => training.upsertAudioMaterial(
      AudioMaterial(
        id: 'missing-audio',
        title: '待找回的长片段',
        file: 'media/recordings/missing-audio.wav',
        originalName: 'long.wav',
        start: const Duration(seconds: 2),
        end: const Duration(seconds: 8),
        sampleRate: 8000,
        channels: 1,
        createdAt: DateTime.utc(2026, 11, 26),
      ),
    ),
  );
  await w.tooltip(s.workbenchLibrary);
  final sheet = find.byType(BottomSheet);
  final clip = find.descendant(of: sheet, matching: find.text('周末通联'));
  await waitFor(clip);
  await w.stamp(
    'dit-workbench',
    '录音工作台 → 已保存片段',
    check: clip,
    variant: 'saved-library',
    label: '已保存片段库',
    result: '列表区分有本机录音的片段和缺失文件的片段。',
  );
  final clipRow = find.ancestor(of: clip, matching: find.byType(ListTile));
  await w.tap(
    find.descendant(of: clipRow, matching: find.byTooltip(s.workbenchDelete)),
  );
  final confirm = find.byKey(const ValueKey('workbench-confirm-delete'));
  await waitFor(confirm);
  expect(find.text(s.workbenchDeleteClipAndFile), findsOneWidget);
  await w.stamp(
    'dit-workbench',
    '录音工作台 → 已保存片段 → 删除周末通联',
    check: confirm,
    variant: 'delete-confirm',
    label: '删除最后片段前确认',
    result: '列出片段名和应用内录音删除范围，并提供取消。',
  );
  await w.tap(confirm);
  await waitFor(find.text(s.workbenchRemovedClipAndFile));
  await w.stamp(
    'dit-workbench',
    '录音工作台 → 确认删除片段与本机录音',
    check: find.text(s.workbenchRemovedClipAndFile),
    variant: 'deleted',
    label: '片段及本机录音已删除',
    result: '界面报告片段及应用内录音删除完成。',
  );
  final missing = w.keyOf('workbench-item-missing-audio');
  await w.tap(
    find.descendant(of: missing, matching: find.byTooltip(s.workbenchRelink)),
  );
  final short = find.text(s.workbenchRelinkTooShort('0:04.20', '0:08.00'));
  await waitFor(short);
  expect(
    await w.t.runAsync(
      () => controller.library.exists('media/recordings/missing-audio.wav'),
    ),
    isFalse,
  );
  await w.stamp(
    'dit-workbench',
    '已保存片段 → 为缺失长片段重新选择 4.20 秒 WAV',
    check: short,
    variant: 'relink-too-short',
    label: '录音过短，无法覆盖原选区',
    notes: ' 受控文件接口返回有效 4.20 秒 PCM WAV，缺失片段原结束时间为 8 秒。',
    result: '重选过短时拒绝替换，提示现有时长和所需时长。',
  );
}
