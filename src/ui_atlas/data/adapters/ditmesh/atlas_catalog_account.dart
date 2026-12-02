part of 'atlas_catalog_test.dart';

FakeIdentityService _fresh(_Journey w, String name) => FakeIdentityService(
  connectDelay: Duration.zero,
  dataDirectoryPath: '${w.tmp.path}/$name',
);
Identity _sampleIdentity() => Identity(
  toxId: FakeIdentityService.toxIdForSeed(42),
  displayName: '李安',
  statusMessage: '40 米波段 CW 守听中',
);

Future<void> _create(_Journey w, {bool capture = false}) async {
  await w.text(s.accountCreateIdentity);
  await w.enter(find.byType(TextField).first, '李安');
  if (capture) {
    final optional = find.widgetWithText(TextField, s.accountPasswordOptional);
    final confirmation = find.widgetWithText(
      TextField,
      s.accountConfirmPassword,
    );
    await w.enter(optional, 'demo-passphrase-44');
    await w.enter(confirmation, 'demo-passphrase-44');
    await w.stamp(
      'dit-create',
      '冷启动 → 欢迎 → 创建身份 → 输入昵称与可选密码',
      check: confirmation,
    );
    await w.enter(confirmation, '');
    await w.enter(optional, '');
  }
  await w.text(s.accountCreateButton);
  expect(find.byType(BackupWizardPage), findsOneWidget);
}

Future<void> _fillExport(_Journey w) async {
  final pass = w.keyOf('backup-x-passphrase');
  final confirmation = w.keyOf('backup-x-confirm');
  await w.enter(
    find.descendant(of: pass, matching: find.byType(TextField)),
    'backup-passphrase',
  );
  await w.enter(
    find.descendant(of: confirmation, matching: find.byType(TextField)),
    'backup-passphrase',
  );
  await w.keyTap('backup-x-export');
}

Future<void> _onboarding(_Journey w) async {
  await w.boot(identity: _fresh(w, 'first-run'));
  await w.stamp(
    'dit-welcome',
    '冷启动 → 欢迎（无身份）',
    check: find.text(s.accountCreateIdentity),
  );
  await _create(w, capture: true);
  await w.stamp(
    'dit-backup',
    '冷启动 → 创建身份 → 首次备份，风险说明未勾选',
    check: find.byType(BackupWizardPage),
  );
  w.gateway.saveResult = false;
  await w.tap(find.byKey(BackupWizardPage.saveButtonKey));
  await _fillExport(w);
  if (find.byType(BackupWizardPage).evaluate().isEmpty) await w.back();
  await w.stamp(
    'dit-backup-cancelled',
    '冷启动 → 创建身份 → 首次备份 → 配置口令 → 取消系统保存或分享 → 回到首次备份',
    check: find.byType(BackupWizardPage),
    notes: ' 模拟系统文件接口返回取消。',
  );
  w.gateway.saveResult = true;
  if (!w.phone)
    w.gateway.savePath = '${w.tmp.path}/Exports/ditmesh-李安.mcqbackup';
  await w.tap(find.byKey(BackupWizardPage.saveButtonKey));
  await _fillExport(w);
  await w.stamp(
    'dit-backup-exported',
    '冷启动 → 创建身份 → 首次备份 → 配置口令 → 系统保存或分享完成 → 回到首次备份',
    check: find.text(
      w.phone
          ? s.accountBackupShareReturned
          : s.accountBackupSavedNamed('ditmesh-李安.mcqbackup'),
    ),
    notes: w.phone ? '分享接口返回已交接，实际系统目的地待核实。' : '受控保存接口仅返回示例文件名与路径，真实写盘待核实。',
    result: w.phone ? '界面报告分享结果已交接。' : '界面显示测试接口返回的备份文件名和路径。',
  );
  await w.boot();
  w.seed.identity.fakePendingMessages = 2;
  await w.tab(ShellTab.me);
  await w.text(s.accountExportBackup);
  await w.stamp(
    'dit-backup-export',
    '启动 → 我 → 导出备份 → 选择备份类别与加密口令',
    check: w.keyOf('backup-x-export'),
  );
  if (w.phone) {
    final migration = find.text(s.backupXMigrationNote);
    await w.visible(migration);
    await w.stamp(
      'dit-backup-export',
      '我 → 导出备份 → 换设备提醒',
      check: migration,
      variant: 'migration-order',
      result: '换设备前先关闭旧设备。',
    );
  }
}

Future<void> _darkBackup(_Journey w) async {
  await w.boot(identity: _fresh(w, 'dark-first-run'), dark: true);
  await _create(w);
  await w.tap(find.byKey(BackupWizardPage.saveButtonKey));
  await _fillExport(w);
  await w.tap(find.byType(Checkbox));
  expect(w.t.widget<Checkbox>(find.byType(Checkbox)).value, isTrue);
  await w.stamp(
    'dit-backup-confirm-dark',
    '深色外观启动 → 创建身份 → 首次备份 → 导出备份 → 勾选已理解风险',
    check: find.byType(BackupWizardPage),
    notes: ' 系统文件接口模拟完成导出。',
  );
}

Future<void> _terms(_Journey w) async {
  await w.boot(terms: false);
  await w.stamp(
    'dit-terms',
    '冷启动 → 已有身份 → 首次社区准则确认',
    check: w.keyOf('terms-agree'),
  );
}

Future<void> _unlock(_Journey w) async {
  final identity = FakeIdentityService.withProfile(
    identity: _sampleIdentity(),
    password: 'identity-pass',
    dataDirectoryPath: '${w.tmp.path}/locked',
    connectDelay: Duration.zero,
  );
  await w.boot(identity: identity);
  await w.enter(find.byType(TextField), 'wrong-password');
  await w.text(s.accountUnlockButton);
  await w.stamp(
    'dit-unlock',
    '冷启动 → 有密码的本机身份 → 输错密码 → 解锁',
    check: find.text(s.errorWrongPassword),
  );
}

Future<void> _restore(_Journey w, {required bool included}) async {
  final source = FakeIdentityService.withProfile(
    identity: _sampleIdentity(),
    password: included ? 'identity-pass' : null,
    dataDirectoryPath: '${w.tmp.path}/source',
    connectDelay: Duration.zero,
  );
  addTearDown(source.dispose);
  if (included) {
    await source.unlock('identity-pass');
  } else {
    await source.open();
  }
  source.fakePendingMessages = 2;
  source.fakeBackupSizes[BackupCategory.chatHistory] = const BackupCategorySize(
    items: 42,
    bytes: 2048,
  );
  w.gateway.pickName = 'ditmesh-李安-设备迁移.mcqbackup';
  w.gateway.pickResult = await source.exportEncryptedBackup(
    EncryptedBackupRequest(
      passphrase: 'backup-passphrase',
      categories: {
        BackupCategory.training,
        BackupCategory.chatHistory,
        if (included) BackupCategory.pendingMessages,
      },
    ),
  );
  final target = included
      ? FakeIdentityService.withProfile(
          identity: Identity(
            toxId: FakeIdentityService.toxIdForSeed(33),
            displayName: '之前的身份',
          ),
          password: 'old-device-passphrase',
          dataDirectoryPath: '${w.tmp.path}/recovery-target',
          connectDelay: Duration.zero,
        )
      : _fresh(w, 'recovery-target');
  if (included) {
    await w.t.runAsync(() async {
      final directory =
          '${w.tmp.path}/recovery-target/${_sampleIdentity().publicKey.substring(0, 16)}';
      final items = [
        RestoredPendingItem(
          id: 'backup-pending-1',
          conversationId: 'group_review-1',
          text: 'CQ CQ',
          queuedAt: DateTime(2026, 11, 26, 9),
        ),
        RestoredPendingItem(
          id: 'backup-pending-2',
          conversationId: 'group_review-2',
          text: 'TNX',
          queuedAt: DateTime(2026, 11, 26, 9, 10),
        ),
      ];
      File('$directory/$restoredPendingDoc')
        ..createSync(recursive: true)
        ..writeAsStringSync(
          jsonEncode({
            'items': [for (final i in items) i.toJson()],
          }),
        );
    });
  }
  await w.boot(identity: target);
  await w.text(
    included ? s.accountUnlockRestoreInstead : s.accountRestoreFromBackup,
  );
  await w.text(s.accountRestoreChooseFile);
  if (included)
    await w.stamp(
      'dit-restore-open',
      '冷启动 → 解锁 → 改从备份恢复 → 选择加密文件',
      check: w.keyOf('restore-x-open'),
      notes: ' 归档由测试身份服务生成，经正式恢复页读取。',
    );
  Finder field(String id) =>
      find.descendant(of: w.keyOf(id), matching: find.byType(TextField));
  await w.enter(field('restore-x-passphrase'), 'backup-passphrase');
  await w.keyTap('restore-x-open');
  final pending = included
      ? s.restoreXPendingIncluded(2)
      : s.restoreXPendingExcluded(2);
  final preview = find.byType(BackupPreviewCard);
  final backup = w.t.widget<BackupPreviewCard>(preview).preview;
  expect(backup.includes(BackupCategory.chatHistory), isTrue);
  expect(backup.includes(BackupCategory.pendingMessages), included);
  FocusManager.instance.primaryFocus?.unfocus();
  await settle(w.t);
  final entry = '冷启动 → ${included ? '从解锁改为恢复' : '欢迎页从备份恢复'} → 选择备份 → 输入口令';
  final heading = find.text(s.restoreXPreviewTitle);
  if (w.phone) {
    final scroll = w.t
        .state<ScrollableState>(find.byType(Scrollable).hitTestable().first)
        .position;
    scroll.jumpTo(scroll.minScrollExtent);
    await settle(w.t);
  }
  expect(heading.hitTestable(), findsOneWidget);
  await w.stamp(
    included ? 'dit-restore' : 'dit-restore-excluded',
    '$entry → 从顶部核对备份内容',
    check: heading,
    notes: '归档由隔离身份服务生成，正式恢复页读取。',
    result: included ? '从页首核对身份和归档资料，备份包含待复核消息。' : '可核对备份身份和归档资料，备份未包含待发消息。',
  );
  if (included) {
    final identityPassword = field('restore-x-identity-password');
    await w.visible(identityPassword);
    await w.stamp(
      'dit-restore',
      '$entry → 向下查看待发与独立身份密码',
      variant: 'identity-password',
      check: find.text(pending),
      result: '查看待复核消息的数量及备份内身份的独立密码输入框。',
    );
    await w.enter(identityPassword, 'identity-pass');
  }
  await w.keyTap('restore-button');
  await w.stamp(
    included ? 'dit-restore-confirm' : 'dit-restore-confirm-excluded',
    '启动 → 从备份恢复 → 核对${included ? '含' : '不含'}待发的备份 → 替换确认',
    check: w.keyOf('restore-x-confirm'),
  );
  await w.keyTap('restore-x-confirm');
  final summary = included
      ? s.restoreXReportPendingReview(2)
      : s.restoreXReportPendingNotResumed(2);
  await w.t.ensureVisible(find.text(summary));
  await settle(w.t);
  await w.stamp(
    included ? 'dit-restore-report' : 'dit-restore-report-excluded',
    '启动 → 从备份恢复 → 确认替换 → 恢复报告',
    check: find.text(summary),
    notes: included ? ' 恢复测试数据包括两个只读待复核项目。' : '',
  );
}

Future<void> _review(_Journey w) async {
  final seed = (await w.t.runAsync(
    () => buildSeed(seedCopyFor('zh'), dataDir: '${w.tmp.path}/review-data'),
  ))!;
  await w.t.runAsync(() async {
    final directory = await seed.identity.dataDirectory();
    final items = [
      RestoredPendingItem(
        id: 'msg1',
        conversationId: seed.qsoConversationId,
        text: 'CQ CQ DE BG2AN',
        queuedAt: DateTime(2026, 11, 26, 9, 6),
      ),
      RestoredPendingItem(
        id: 'msg2',
        conversationId: seed.groupConversationId,
        text: 'TNX',
        queuedAt: DateTime(2026, 11, 26, 9, 10),
      ),
    ];
    File('$directory/$restoredPendingDoc')
      ..createSync(recursive: true)
      ..writeAsStringSync(
        jsonEncode({
          'items': [for (final i in items) i.toJson()],
        }),
      );
  });
  await w.boot(identity: seed.identity, chat: seed.chat);
  await w.tab(ShellTab.chat);
  await w.keyTap('restored-pending-banner');
  await w.stamp(
    'dit-restored-review',
    '启动 → 聊天 → 旧设备未发送的消息 → 复核',
    check: find.text(s.pendingReviewOpenConversation),
    notes: '启动前写入与真实恢复相同格式的只读待复核文件。',
  );
  await w.text(s.pendingReviewOpenConversation);
  expect(find.byType(ConversationScreen), findsOneWidget);
  await w.back();
  await w.text(s.pendingReviewIgnoreCopy);
  await w.stamp(
    'dit-restored-review',
    '聊天 → 待复核消息 → 忽略此副本',
    check: find.text(s.pendingReviewUndo),
    variant: 'single-ignored',
    result: '只移除本机待复核副本，提供撤销。',
  );
  await w.text(s.pendingReviewUndo);
  await w.text(s.pendingReviewDismissAll);
  await w.stamp(
    'dit-restored-review',
    '聊天 → 恢复待发复核 → 全部忽略',
    check: find.text(s.pendingReviewDismissAllBody(2)),
    variant: 'confirm-dismiss-all',
    result: '确认前列明作用范围及数量，仍可取消。',
  );
}
