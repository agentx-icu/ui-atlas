import 'dart:convert';
import 'dart:developer' as developer;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:tencent_cloud_chat_sdk/models/v2_tim_group_member_full_info.dart';
import 'package:toxee/ui/group/group_member_list_refresh.dart';
import 'package:toxee/ui/location/chat_location_widgets.dart';
import 'package:toxee/ui/location/member_location_map.dart';

String? _group;
List<V2TimGroupMemberFullInfo> _members = [];

Future<List<V2TimGroupMemberFullInfo>?> atlasChatLocationMembers(
  String group,
) async {
  if (group == _group) return _members;
  return fetchGroupMembersFresh(group);
}

Offset? _onstageCenter(Element element) {
  if (ModalRoute.isCurrentOf(element) == false) return null;
  final box = element.findRenderObject();
  if (box is! RenderBox || !box.attached || !box.hasSize || box.size.isEmpty) {
    return null;
  }
  final center = box.localToGlobal(box.size.center(Offset.zero));
  final view = View.of(element);
  final bounds = Offset.zero & (view.physicalSize / view.devicePixelRatio);
  if (!bounds.contains(center)) return null;
  final hits = HitTestResult();
  RendererBinding.instance.hitTestInView(hits, center, view.viewId);
  return hits.path.any((entry) => identical(entry.target, box)) ? center : null;
}

Rect? _renderBounds(Element element) {
  final box = element.findRenderObject();
  if (box is! RenderBox || !box.attached || !box.hasSize || box.size.isEmpty) {
    return null;
  }
  return MatrixUtils.transformRect(
    box.getTransformTo(null),
    Offset.zero & box.size,
  );
}

void registerAtlasChatLocations() {
  developer.registerExtension('ext.ui_atlas.chatLocations', (_, args) async {
    final group = args['group'];
    if (group != null) {
      final members = jsonDecode(args['members']!) as Map<String, dynamic>;
      if (_group != null ||
          members.length != 2 ||
          members.keys.any(
            (key) => !RegExp(r'^[0-9a-fA-F]{64}$').hasMatch(key),
          )) {
        throw StateError('Invalid isolated group location fixture');
      }
      _group = group;
      _members = [
        for (final item in members.entries)
          V2TimGroupMemberFullInfo(
            userID: item.key,
            nickName: item.value as String,
            isOnline: false,
          ),
      ];
    }

    final mapPoints = <Map<String, Object>>[];
    final renderedMarkers = <String>{};
    final visibleMarkerLabels = <String>{};
    String? selected;
    Future<Object?>? basemap;
    Element? matchingText;
    var onstageText = false;
    final positions = <Map<String, double>>[];
    final elements = WidgetsBinding.instance.rootElement;
    final tooltip = args['tooltip'];
    final text = args['text'];

    void visit(Element element, {Rect? mapBounds, bool inMemberCard = false}) {
      final widget = element.widget;
      if (widget is Offstage && widget.offstage) return;
      final memberCard = inMemberCard || widget is MemberLocationCard;
      final currentMap = widget is MemberLocationMap
          ? _renderBounds(element)
          : mapBounds;
      if (widget is MemberLocationMap &&
          ModalRoute.isCurrentOf(element) != false) {
        final selectedId = widget.selectedId;
        if (selectedId != null) {
          selected = widget.points
              .firstWhere((point) => point.id == selectedId)
              .label;
        }
        for (final point in widget.points) {
          mapPoints.add({
            'label': point.label,
            'latitude': point.latitude,
            'longitude': point.longitude,
            'live': point.live,
          });
        }
      }
      if (currentMap != null && widget is FutureBuilder<Object?>) {
        basemap = widget.future;
      }
      if (widget is IconButton &&
          widget.tooltip != null &&
          widget.onPressed != null) {
        final label = widget.tooltip!;
        final marker =
            currentMap != null && _members.any((row) => row.nickName == label);
        if (tooltip == label || marker) {
          final center = _onstageCenter(element);
          if (center != null) {
            if (marker) renderedMarkers.add(label);
            if (tooltip == label)
              positions.add({'x': center.dx, 'y': center.dy});
          }
        }
      }
      if (currentMap != null &&
          widget is Text &&
          _members.any((row) => row.nickName == widget.data) &&
          ModalRoute.isCurrentOf(element) != false) {
        final bounds = _renderBounds(element);
        final view = View.of(element);
        final available = currentMap.intersect(
          Offset.zero & (view.physicalSize / view.devicePixelRatio),
        );
        if (bounds != null && available.intersect(bounds) == bounds) {
          visibleMarkerLabels.add(widget.data!);
        }
      }
      if (text != null && (args['memberCard'] != 'true' || memberCard)) {
        final label = switch (widget) {
          Text(:final data) => data,
          SelectableText(:final data) => data,
          _ => null,
        };
        final matches = args['prefix'] == 'true'
            ? label?.startsWith(text) ?? false
            : label == text;
        if (matches && ModalRoute.isCurrentOf(element) != false) {
          matchingText ??= element;
          onstageText |= _onstageCenter(element) != null;
        }
      }
      element.visitChildren(
        (child) =>
            visit(child, mapBounds: currentMap, inMemberCard: memberCard),
      );
    }

    if (elements != null) visit(elements);
    final scrollTarget = matchingText;
    if (!onstageText && args['scroll'] == 'true' && scrollTarget != null) {
      await Scrollable.ensureVisible(
        scrollTarget,
        alignment: .8,
        duration: const Duration(milliseconds: 250),
      );
    }
    final geography = await basemap?.timeout(
      const Duration(seconds: 4),
      onTimeout: () => null,
    );
    return developer.ServiceExtensionResponse.result(
      jsonEncode({
        'basemapReady': geography != null,
        'mapPoints': mapPoints,
        'renderedMarkers': renderedMarkers.toList(),
        'visibleMarkerLabels': visibleMarkerLabels.toList(),
        'selected': selected,
        'positions': positions,
        'onstageText': onstageText,
      }),
    );
  });
}
