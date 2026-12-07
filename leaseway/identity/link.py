"""把多份已校准刻度的录制按设备工单接成一份合并复盘。

清单里的录制只读：每份都用自己的作用域、附着和事件独立重放，合并仅做
派生投影。工单是唯一把「来源里的终端标签」判给「物理设备」的凭据。
"""

from collections import defaultdict

from leaseway.archive.encoding import digest
from leaseway.engine.replay import replay
from leaseway.errors import Invalid


def _covered(tickets, left, right):
    """票券覆盖区间的并集，端点裁剪到 [left,right)。"""
    spans = sorted((max(ticket.start, left), min(ticket.end, right)) for ticket in tickets)
    merged = []
    for start, end in spans:
        if start >= end:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _gaps(covered, left, right):
    cursor, result = left, []
    for start, end in covered:
        if start > cursor:
            result.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < right:
        result.append((cursor, right))
    return result


def _bound_segments(source):
    """从独立重放账簿里切出真实绑定租约的完整有效期。

    一段租约从进入 bound 的 ACK 时刻开始，到同地址离开 bound（释放、
    拒用隔离、到期，或被另一终端覆盖）为止；被覆盖前的截止刻度仍会
    标出，便于确认旧地址实际何时可再分配。
    """
    offset = source.offset
    run = replay(source.recording)
    active, segments = {}, []
    for row in run.registry.journal:
        key = (row.scope, row.ip)
        current = active.get(key)
        if current is not None:
            if (row.after is not None and row.after.state == 'bound'
                    and row.after.client == current['label'] and row.before is not None
                    and row.before.state == 'bound' and row.before.client == current['label']):
                current['scheduled_until'] = offset + row.after.until
                current['last_event'] = row.event
                continue
            current['_stop'] = row.tick
            current['release_reason'] = row.cause
            current['release_event'] = row.event
            current['_reusable'] = (row.after.until
                                    if row.after is not None and row.after.state == 'held'
                                    else row.tick)
            del active[key]
        if row.after is not None and row.after.state == 'bound':
            segment = {
                'source_id': source.id, 'source': source.source,
                'scope': row.scope, 'ip': row.ip, 'label': row.after.client,
                'start': offset + row.tick, 'end': None,
                'scheduled_until': offset + row.after.until,
                'release_reason': None, 'release_event': None,
                'start_event': row.event, 'last_event': row.event,
                '_stop': None, '_reusable': None,
            }
            active[key] = segment
            segments.append(segment)
    for segment in segments:
        stop = segment.pop('_stop')
        reusable = segment.pop('_reusable')
        end = offset + stop if stop is not None else None
        segment['end'] = end
        segment['reusable_from'] = offset + reusable if reusable is not None else None
        segment['valid_to'] = end if end is not None else min(
            segment['scheduled_until'], source.end)
    for index, segment in enumerate(segments):
        segment['id'] = f'{source.id}:{index + 1:02d}'
    return run, segments


def _resolution(tick, tickets):
    active = [ticket for ticket in tickets if ticket.start <= tick < ticket.end]
    devices = sorted({ticket.device for ticket in active})
    if not active:
        return {'state': 'uncredentialed', 'device': None, 'devices': [],
                'tickets': []}
    if len(devices) == 1:
        return {'state': 'confirmed', 'device': devices[0], 'devices': devices,
                'tickets': [ticket.id for ticket in active]}
    return {'state': 'conflict', 'device': None, 'devices': devices,
            'tickets': [ticket.id for ticket in active]}


def _identity(segment, tickets):
    """按工单边界把租约有效期切成已确认、未凭证和冲突片段。"""
    right = segment['valid_to']
    left = segment['start']
    points = {left, right}
    for ticket in tickets:
        for edge in (ticket.start, ticket.end):
            if left < edge < right:
                points.add(edge)
    ordered = sorted(points)
    intervals = []
    for start, end in zip(ordered, ordered[1:]):
        if start >= end:
            continue
        wire = _resolution(start, tickets)
        if intervals and all(intervals[-1][field] == value for field, value in wire.items()):
            intervals[-1]['end'] = end
        else:
            intervals.append({'lease': segment['id'], 'start': start, 'end': end, **wire})
    if not intervals:
        intervals.append({'lease': segment['id'], 'start': left, 'end': right,
                          'state': 'uncredentialed', 'device': None,
                          'devices': [], 'tickets': []})
    return intervals


def _label_conflicts(tickets):
    """同一来源的同一标签在同一刻度出现互斥设备工单的区间。"""
    grouped = defaultdict(list)
    for ticket in tickets:
        grouped[(ticket.source, ticket.label)].append(ticket)
    conflicts = []
    for (source, label), items in sorted(grouped.items()):
        points = sorted({edge for ticket in items for edge in (ticket.start, ticket.end)})
        for start, end in zip(points, points[1:]):
            active = [ticket for ticket in items if ticket.start <= start < ticket.end]
            devices = sorted({ticket.device for ticket in active})
            if len(devices) < 2:
                continue
            last = conflicts[-1] if conflicts else None
            if (last is not None and last['source'] == source and last['label'] == label
                    and last['end'] == start and last['devices'] == devices):
                last['end'] = end
                last['tickets'] = [ticket.as_dict() for ticket in active]
            else:
                conflicts.append({'id': f'C{len(conflicts) + 1:02d}', 'source': source,
                                  'label': label, 'start': start, 'end': end,
                                  'devices': devices,
                                  'tickets': [ticket.as_dict() for ticket in active]})
    return conflicts


def _coverage(manifest, tickets_by_label):
    rows = []
    for source in manifest.sources:
        domain = (source.offset, source.end)
        labels = {event.client for event in source.recording.events}
        rows_for_source = []
        for label in sorted(labels):
            tickets = [ticket for ticket in tickets_by_label.get((source.source, label), ())
                       if ticket.scope in source.recording.scopes]
            covered = _covered(tickets, *domain)
            rows_for_source.append({
                'source_id': source.id, 'source': source.source, 'label': label,
                'window': [domain[0], domain[1]],
                'coverage': [list(span) for span in covered],
                'gaps': [list(span) for span in _gaps(covered, *domain)],
                'tickets': [ticket.as_dict() for ticket in tickets],
            })
        rows.extend(rows_for_source)
    return rows


def _devices(manifest, segments, intervals):
    reports = []
    for device in manifest.devices:
        leases, network_changes, identifier_changes = [], [], []
        for segment in segments:
            rows = [row for row in intervals[segment['id']]
                    if row['state'] == 'confirmed' and row['device'] == device.id]
            conflict = any(row['state'] == 'conflict' and device.id in row['devices']
                           for row in intervals[segment['id']])
            if not rows and not conflict:
                continue
            leases.append({
                'lease': segment['id'], 'source_id': segment['source_id'],
                'scope': segment['scope'], 'ip': segment['ip'], 'label': segment['label'],
                'start': segment['start'], 'end': segment['end'],
                'scheduled_until': segment['scheduled_until'],
                'released_at': segment['released_at'],
                'release_reason': segment['release_reason'],
                'attested_from': min(row['start'] for row in rows) if rows else None,
                'attested_to': max(row['end'] for row in rows) if rows else None,
                'conflict': conflict,
            })
        leases.sort(key=lambda row: (row['start'], row['source_id'], row['scope'],
                                     row['ip'], row['label']))
        for previous, current in zip(leases, leases[1:]):
            if previous['label'] != current['label']:
                identifier_changes.append({
                    'at': current['start'], 'from_label': previous['label'],
                    'to_label': current['label'], 'from_lease': previous['lease'],
                    'to_lease': current['lease'], 'from_scope': previous['scope'],
                    'to_scope': current['scope'],
                })
            if previous['scope'] != current['scope']:
                held_at_start = (previous['end'] is None
                                 or previous['end'] > current['start'])
                network_changes.append({
                    'at': current['start'], 'from_lease': previous['lease'],
                    'to_lease': current['lease'], 'from_scope': previous['scope'],
                    'to_scope': current['scope'], 'from_ip': previous['ip'],
                    'to_ip': current['ip'],
                    'from_label': previous['label'], 'to_label': current['label'],
                    'old_still_bound_at_start': held_at_start,
                    'overlap_until': previous['end'] if held_at_start else None,
                    'old_released_at': previous['released_at'],
                    'old_release_reason': previous['release_reason'],
                    'old_scheduled_until': previous['scheduled_until'],
                })
        reports.append({
            'id': device.id, 'name': device.name,
            'labels': sorted({row['label'] for row in leases
                              } | {ticket.label for ticket in device.tickets}),
            'tickets': [ticket.as_dict() for ticket in device.tickets],
            'leases': leases,
            'network_changes': network_changes,
            'identifier_changes': identifier_changes,
        })
    return reports


def _addresses(segments):
    grouped = defaultdict(list)
    for segment in segments:
        grouped[(segment['source_id'], segment['scope'], segment['ip'])].append(segment)
    rows = []
    for (source_id, scope, ip), epochs in sorted(grouped.items()):
        epochs.sort(key=lambda item: item['start'])
        previous = None
        entries = []
        for segment in epochs:
            devices = sorted(set(segment['confirmed_devices'])
                             | set(segment['conflict_devices']))
            owner_change = bool(previous and previous['devices'] and devices
                                and devices != previous['devices'])
            entries.append({
                'lease': segment['id'], 'label': segment['label'],
                'start': segment['start'], 'end': segment['end'],
                'scheduled_until': segment['scheduled_until'],
                'released_at': segment['released_at'],
                'release_reason': segment['release_reason'],
                'devices': devices, 'owner_change': owner_change,
                'previous_label': previous['label'] if previous else None,
            })
            previous = {'devices': devices, 'label': segment['label'],
                        'end': segment['end']}
        rows.append({'source_id': source_id, 'scope': scope, 'ip': ip, 'epochs': entries})
    return rows


def analyze(manifest):
    tickets_by_label = defaultdict(list)
    for ticket in manifest.tickets:
        tickets_by_label[(ticket.source, ticket.label)].append(ticket)

    segments, runs, summaries = [], [], []
    for source in manifest.sources:
        run, source_segments = _bound_segments(source)
        runs.append((source, run))
        for segment in source_segments:
            tickets = tickets_by_label.get((source.source, segment['label']), ())
            rows = _identity(segment, tickets)
            segment['identity'] = rows
            segment['confirmed_devices'] = sorted({row['device'] for row in rows
                                                   if row['state'] == 'confirmed'})
            segment['conflict_devices'] = sorted({device for row in rows
                                                  if row['state'] == 'conflict'
                                                  for device in row['devices']})
            segment['uncredentialed'] = [{'start': row['start'], 'end': row['end']}
                                         for row in rows if row['state'] == 'uncredentialed']
            segment['state'] = _segment_state(rows)
            segments.append(segment)
        summaries.append({
            'id': source.id, 'source': source.source, 'offset': source.offset,
            'window': [source.offset, source.end], 'caption': source.recording.caption,
            'event_count': len(source.recording.events),
            'content_id': digest(source.recording.as_dict()),
            'decision_count': len(run.decisions),
            'replay_id': digest([decision.as_dict() for decision in run.decisions]),
        })

    segments.sort(key=lambda item: (item['start'], item['source_id'], item['scope'],
                                    item['ip'], item['label']))
    for index, segment in enumerate(segments):
        segment['id'] = f'L{index + 1:02d}'
        for row in segment['identity']:
            row['lease'] = segment['id']
        segment['released_at'] = (segment['reusable_from'] if segment['reusable_from']
                                  is not None else segment['end'])
    intervals = {segment['id']: segment['identity'] for segment in segments}
    conflicts = _label_conflicts(manifest.tickets)
    for conflict in conflicts:
        conflict['lease_ids'] = sorted(
            segment['id'] for segment in segments
            if segment['source'] == conflict['source']
            and segment['label'] == conflict['label']
            and segment['start'] < conflict['end']
            and (segment['end'] is None or segment['end'] > conflict['start']))

    uncredentialed = []
    for segment in segments:
        for row in segment['uncredentialed']:
            uncredentialed.append({
                'lease': segment['id'], 'source_id': segment['source_id'],
                'scope': segment['scope'], 'ip': segment['ip'],
                'label': segment['label'], 'start': row['start'], 'end': row['end'],
                'state': 'uncredentialed'})

    return {
        'caption': manifest.caption, 'horizon': manifest.horizon,
        'sources': summaries,
        'devices': _devices(manifest, segments, intervals),
        'leases': segments,
        'conflicts': conflicts,
        'coverage': _coverage(manifest, tickets_by_label),
        'uncredentialed': uncredentialed,
        'addresses': _addresses(segments),
    }, runs


def _segment_state(rows):
    states = {row['state'] for row in rows}
    if 'conflict' in states:
        return 'conflict'
    if states == {'uncredentialed'}:
        return 'uncredentialed'
    if 'uncredentialed' in states:
        return 'partial'
    return 'confirmed'


def verify(manifest):
    """只读复核：来源编号、来源重放结果和工单与合并投影保持一致。"""
    result, runs = analyze(manifest)
    for summary, (source, run) in zip(result['sources'], runs):
        if summary['content_id'] != digest(source.recording.as_dict()):
            raise Invalid(f'{source.id} 的录制摘要不稳定')
        if summary['replay_id'] != digest([decision.as_dict() for decision in run.decisions]):
            raise Invalid(f'{source.id} 的重放结果不稳定')
    return {'verified': True, 'horizon': result['horizon'],
            'source_ids': [source['id'] for source in result['sources']],
            'replay_ids': [source['replay_id'] for source in result['sources']],
            'content_ids': [source['content_id'] for source in result['sources']]}
