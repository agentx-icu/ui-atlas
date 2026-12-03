part of 'atlas_catalog_test.dart';

Future<void> _chatLocations(_Journey w) async {
  final previous = GeolocatorPlatform.instance;
  final position = _Geolocator();
  GeolocatorPlatform.instance = position;
  addTearDown(() => GeolocatorPlatform.instance = previous);
  await w.boot();
  final seed = w.seed;
  final anchor = seedAnchor(DateTime.now()).add(const Duration(minutes: 30));
  const first = ChatLocation(latitude: 39.12345, longitude: 116.23456);
  const second = ChatLocation(latitude: 31.34567, longitude: 121.45678);
  const excluded = ChatLocation(latitude: 45.12345, longitude: 127.23456);
  seed.chat.receiveMessage(
    seed.qsoConversationId,
    first.encode(),
    senderId: seed.firstFriendKey,
    timestamp: anchor,
  );
  for (final (index, point) in [(1, first), (2, second), (15, excluded)]) {
    seed.chat.receiveMessage(
      seed.groupConversationId,
      point.encode(),
      senderId: seedKey(index),
      timestamp: anchor.add(Duration(minutes: index)),
    );
  }
  const boundary = '使用合成人物和已接收坐标；未读取设备定位，未启动系统地图或浏览器。';
  final firstCoords = LocationMessageBubble.coordinates(first);
  final secondCoords = LocationMessageBubble.coordinates(second);
  final excludedCoords = LocationMessageBubble.coordinates(excluded);

  await w.tab(ShellTab.chat);
  await w.openChat();
  final bubble = find.byType(LocationMessageBubble);
  final chatCoordinates = find.descendant(
    of: bubble,
    matching: find.text(firstCoords),
  );
  await w.visible(chatCoordinates);
  expect(
    w.keyOf('location_bubble_copy_coordinates').hitTestable(),
    findsOneWidget,
  );
  await w.stamp(
    'dit-chat-location',
    '启动 → 聊天 → 陈亮 → 查看收到的位置消息',
    check: chatCoordinates.hitTestable(),
    observed: ['snapshot-coordinates-visible', 'copy-is-separate'],
    notes: boundary,
  );
  await w.tap(chatCoordinates, '点收到的位置消息正文');
  expect(find.text(s.chatLocationMapsConfirm), findsOneWidget);
  expect(find.text(s.chatLocationMapsAppleProviders), findsOneWidget);
  w.checkedNextAction('dit-chat-location', 'tap-snapshot-opens-map-disclosure');
  await w.stamp(
    'dit-chat-location',
    '收到的位置消息 → 点坐标正文 → 打开外部地图前的告知',
    check: w.keyOf('location_bubble_confirm_maps'),
    variant: 'external-disclosure',
    observed: ['external-coordinate-warning', 'apple-and-web-provider-named'],
    notes: boundary,
  );
  await w.text(s.actionCancel);
  expect(find.text(s.chatLocationMapsConfirm), findsNothing);

  final conversation = w.t.widget<ConversationScreen>(
    find.byType(ConversationScreen),
  );
  if (!conversation.embedded) await w.back();
  await w.tab(ShellTab.groups);
  await w.openGroup();
  await w.menu();
  await w.text(s.chatMemberLocationsOnMap);
  final sheet = find.byType(ConversationLocationsSheet);
  final map = w.keyOf('chat-member-location-map');
  final mapMode = w.keyOf('chat-member-location-map-view');
  final listMode = w.keyOf('chat-member-location-list-view');
  expect(w.t.widget<ChoiceChip>(mapMode).selected, isTrue);
  expect(w.t.widget<ChoiceChip>(listMode).selected, isFalse);
  final mapWidget = w.t.widget<MemberLocationMap>(map);
  expect(
    mapWidget.points.map((p) => p.id),
    unorderedEquals([seedKey(1), seedKey(2)]),
  );
  expect(mapWidget.points.every((p) => !p.live), isTrue);
  final geography = w.t.widget<FutureBuilder<dynamic>>(
    find.descendant(
      of: map,
      matching: find.bySubtype<FutureBuilder<dynamic>>(),
    ),
  );
  final basemap = geography.future;
  expect(basemap, isNotNull);
  expect(
    await w.t.runAsync(() => basemap!.timeout(const Duration(seconds: 5))),
    isNotNull,
  );
  await settle(w.t);
  expect(position.prompts, 0);
  expect(position.reads, 0);
  Finder memberMarker(String name) =>
      find.descendant(of: map, matching: find.byTooltip(name));
  final marker = memberMarker(seed.copy.friends.first.name);
  final otherMarker = memberMarker(seed.copy.friends[1].name);
  expect(marker.hitTestable(), findsOneWidget);
  expect(otherMarker.hitTestable(), findsOneWidget);
  final mapBounds = w.t.getRect(map);
  for (final member in seed.copy.friends.take(2)) {
    final label = find.descendant(of: map, matching: find.text(member.name));
    expect(label, findsOneWidget);
    final bounds = w.t.getRect(label);
    expect(bounds.isEmpty, isFalse);
    expect(mapBounds.intersect(bounds), bounds);
  }
  await w.stamp(
    'dit-group-member-map',
    '群组 → 周末通联网 → 更多 → 在地图上查看群成员位置',
    check: map.hitTestable(),
    observed: [
      'group-opens-on-map',
      'offline-basemap-loaded',
      'current-member-pins-only',
      'marker-names-visible-without-hover',
    ],
    notes: boundary,
  );
  await w.tap(marker, '点陈亮的位置标记');
  expect(w.t.widget<MemberLocationMap>(map).selectedId, seed.firstFriendKey);
  Finder detailCoordinates(String value) =>
      find.descendant(of: sheet, matching: find.text(value));
  final detail = detailCoordinates(firstCoords);
  if (detail.hitTestable().evaluate().isEmpty) await w.visible(detail);
  expect(detailCoordinates(excludedCoords), findsNothing);
  w.checkedNextAction('dit-group-member-map', 'select-current-member-pin');
  await w.stamp(
    'dit-group-member-map',
    '群成员地图 → 点陈亮的位置标记 → 该成员的位置详情',
    check: detail.hitTestable(),
    variant: 'selected-pin',
    observed: ['member-pin-selected', 'selected-snapshot-coordinates-visible'],
    notes: boundary,
  );
  if (listMode.hitTestable().evaluate().isEmpty) {
    final list = find.descendant(of: sheet, matching: find.byType(Scrollable));
    final scroll = w.t.state<ScrollableState>(list).position;
    scroll.jumpTo(scroll.minScrollExtent);
    await settle(w.t);
  }
  await w.tap(listMode, '切换到群成员位置列表');
  expect(w.t.widget<ChoiceChip>(listMode).selected, isTrue);
  expect(map, findsNothing);
  expect(detailCoordinates(firstCoords).hitTestable(), findsOneWidget);
  expect(detailCoordinates(excludedCoords), findsNothing);
  final secondDetail = detailCoordinates(secondCoords);
  if (secondDetail.hitTestable().evaluate().isEmpty)
    await w.visible(secondDetail);
  expect(position.prompts, 0);
  expect(position.reads, 0);
  w.checkedNextAction(
    'dit-group-member-map--selected-pin',
    'switch-to-member-location-list',
  );
  await w.stamp(
    'dit-group-member-map',
    '群成员位置 → 列表 → 查看群成员分享的位置',
    check: secondDetail.hitTestable(),
    variant: 'member-list',
    observed: ['member-list-selected', 'current-member-snapshots-visible'],
    notes: boundary,
  );
}
