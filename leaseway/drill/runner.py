"""工况阶段运行、报告组装与迟到批次的结果变化归因。"""

from leaseway.engine.replay import replay
from leaseway.recording.attachment import resolve

from leaseway.drill.engine import DrillExecutor
from leaseway.drill.knowledge import build_knowledge
from leaseway.drill.scenario import (
    TIER_CONFIRMED, TIER_CONFLICTED, TIER_FREE, TIER_UNCERTAIN,
    apply_batch_watermarks,
)

CAUSE_WATERMARK = 'watermark_expanded'
CAUSE_CONFIRMED = 'binding_confirmed'
CAUSE_CONFLICT = 'evidence_conflict'
CAUSE_UPDATE = 'record_update'

CAUSE_LABELS = {
    CAUSE_WATERMARK: '完整收到区间扩大',
    CAUSE_CONFIRMED: '某个绑定被证实',
    CAUSE_CONFLICT: '冲突证据得到仲裁',
    CAUSE_UPDATE: '记录更新',
}

POLICY_RULES = [
    '快照刻度的主节点状态作为起点；各作用域只采用不超过其完整水位的记录。',
    '完整记录或完整绑定凭据可证明仍有效的绑定，续租与重选一律续用原地址。',
    '缺口期可能被旧节点续期、但备节点不知道最终租期的地址记为存疑占用，'
    '不得分配给其他终端；原终端本人续租时可在原地址重新签发租期。',
    '仅有证据互相冲突且无完整记录仲裁的地址冻结，请求返回带原因的 NAK。',
    '明确由备节点独占且主节点已通告退池的段属于备节点服务池，段内空闲地址正常新分配。',
    '补入迟到批次后从同一快照重算；每次结果变化按水位扩大、绑定证实或冲突仲裁归因。',
]


def _primary_gap(scenario, watermarks):
    """主节点在快照后到交割前的实际交换，以及当前水位下备节点是否已完整收到。"""
    truth = replay(scenario.recording)
    linked = {}
    for item in scenario.evidence:
        if item.ref_event:
            linked.setdefault(item.ref_event, []).append(item.id)
    rows = []
    for decision in truth.decisions:
        event = decision.event
        if not (scenario.snapshot_tick < event.tick <= scenario.cutover_tick):
            continue
        scope_key, _error = resolve(scenario.recording.attachments, event.attachment)
        complete = scope_key is not None and event.tick <= watermarks.get(
            scope_key, scenario.snapshot_tick)
        rows.append({
            'event': event.key, 'tick': event.tick, 'seq': event.seq,
            'scope': decision.scope, 'kind': event.kind, 'client': event.client,
            'ip': decision.ip or (str(event.ip) if event.ip else None),
            'reply': decision.reply, 'reason': decision.reason, 'until': decision.until,
            'complete_received': complete,
            'linked_evidence': linked.get(event.key, []),
            'anchors': [{'kind': 'tick', 'scope': decision.scope, 'tick': event.tick,
                         'event': event.key},
                        {'kind': 'address', 'scope': decision.scope,
                         'ip': decision.ip or (str(event.ip) if event.ip else None)}]
            if decision.scope and (decision.ip or event.ip) else
            [{'kind': 'tick', 'scope': decision.scope, 'tick': event.tick,
              'event': event.key}] if decision.scope else [],
        })
    return rows


def _highlights(report):
    exchanges = report['exchanges']
    dispositions = {(row['scope'], row['ip']): row for row in report['scope_reports']
                    for row in row['dispositions']}
    safe, uncertain, conflicted, exclusive = [], [], [], []
    for decision in exchanges:
        if decision['reason'] in ('renewed', 'already_bound') and decision['ip']:
            disp = dispositions.get((decision['scope'], decision['ip']))
            if disp and disp['tier'] == TIER_CONFIRMED:
                safe.append({
                    'scope': decision['scope'], 'ip': decision['ip'],
                    'client': decision['event']['client'], 'tick': decision['event']['tick'],
                    'event': decision['event']['id'], 'until': decision['until'],
                    'reason': decision['reason'], 'anchors': decision['anchors'],
                })
        if decision.get('pool') == 'exclusive' and decision['reply'] in ('offer', 'ack'):
            exclusive.append({
                'scope': decision['scope'], 'ip': decision['ip'],
                'client': decision['event']['client'], 'tick': decision['event']['tick'],
                'event': decision['event']['id'], 'reply': decision['reply'],
                'reason': decision['reason'], 'until': decision['until'],
                'anchors': decision['anchors'],
            })
    for scope_report in report['scope_reports']:
        for disp in scope_report['dispositions']:
            if disp['tier'] == TIER_UNCERTAIN:
                uncertain.append({'scope': disp['scope'], 'ip': disp['ip'],
                                   'client': disp['client'], 'until': disp['until'],
                                   'claimed_until': disp['claimed_until'],
                                   'reasons': disp['reasons'], 'basis': disp['basis'],
                                   'anchors': [b for b in disp['basis']
                                               if b.get('tick') is not None] and
                                              [{'kind': 'tick', 'scope': disp['scope'],
                                                'tick': b['tick'], 'event': b.get('ref')}
                                               for b in disp['basis'] if b.get('tick') is not None]
                                              + [{'kind': 'address', 'scope': disp['scope'],
                                                  'ip': disp['ip']}]})
            elif disp['tier'] == TIER_CONFLICTED:
                conflicted.append({'scope': disp['scope'], 'ip': disp['ip'],
                                    'client': disp['client'], 'conflicts': disp['conflicts'],
                                    'basis': disp['basis'],
                                    'anchors': [{'kind': 'address', 'scope': disp['scope'],
                                                 'ip': disp['ip']}]
                                    + [{'kind': 'tick', 'scope': disp['scope'],
                                        'tick': item['tick']}
                                       for pair in disp['conflicts'] for side in ('a', 'b')
                                       for item in [pair[side]] if item.get('tick') is not None]})
    return {'safe_renewals': safe, 'uncertain': uncertain, 'conflicts': conflicted,
            'exclusive_allocations': exclusive}


def run_stage(scenario, applied_batches=()):
    batch_by_id = {batch.id: batch for batch in scenario.batches}
    watermarks = dict(scenario.watermarks)
    evidence = list(scenario.evidence)
    applied = []
    for batch_id in applied_batches:
        if batch_id not in batch_by_id:
            raise ValueError(f'未知迟到记录批次：{batch_id}')
        batch = batch_by_id[batch_id]
        watermarks = apply_batch_watermarks(watermarks, batch)
        evidence.extend(batch.evidence)
        applied.append(batch_id)

    knowledge = build_knowledge(scenario, watermarks, tuple(evidence))
    executor = DrillExecutor(scenario, knowledge)
    decisions = executor.run()

    scope_reports = []
    for key in sorted(scenario.recording.scopes):
        scope = scenario.recording.scopes[key]
        disps = [d.as_dict() for d in knowledge.dispositions if d.scope == key]
        counts = {}
        for disp in disps:
            counts[disp['tier']] = counts.get(disp['tier'], 0) + 1
        exclusive_free = sum(1 for d in disps if d['exclusive'] and d['tier'] == TIER_FREE)
        scope_reports.append({
            'scope': key, 'cidr': str(scope.network), 'gateway': str(scope.gateway),
            'ranges': [[str(start), str(end)] for start, end in scope.ranges],
            'lease_ticks': scope.lease_ticks, 'offer_ticks': scope.offer_ticks,
            'watermark': watermarks.get(key),
            'exclusive_ranges': [item.as_dict() for item in scenario.exclusive
                                 if item.scope == key],
            'address_size': scope.size, 'counts': counts,
            'exclusive_free': exclusive_free, 'dispositions': disps,
        })

    report = {
        'meta': {**scenario.as_meta(), 'applied_batches': applied},
        'policy': POLICY_RULES,
        'effective_watermarks': watermarks,
        'evidence_ids': list(knowledge.evidence_ids),
        'known_event_ids': sorted(knowledge.known_event_ids),
        'scope_reports': scope_reports,
        'exchanges': decisions,
        'state_log': executor.journal,
        'primary_gap': _primary_gap(scenario, watermarks),
    }
    report['highlights'] = _highlights(report)
    return report


def _dispo_map(report):
    return {(row['scope'], row['ip']): row
            for scope_report in report['scope_reports']
            for row in scope_report['dispositions']}


def _decision_map(report):
    return {row['event']['id']: row for row in report['exchanges']}


def _attribute_disposition(cur_disp, prev_disp, batch, new_events, new_evidence):
    cur_basis_refs = {(b.get('origin'), b.get('ref')): b for b in cur_disp['basis']}
    for basis in cur_disp['basis']:
        if basis.get('origin') == 'complete_event' and basis.get('ref') in new_events:
            return CAUSE_WATERMARK
    for basis in cur_disp['basis']:
        if basis.get('origin') == 'evidence' and basis.get('ref') in new_evidence:
            if prev_disp['tier'] == TIER_CONFLICTED:
                return CAUSE_CONFLICT
            if cur_disp['tier'] == TIER_CONFIRMED:
                return CAUSE_CONFIRMED
    if prev_disp['tier'] == TIER_CONFLICTED and cur_disp['tier'] != TIER_CONFLICTED:
        return CAUSE_CONFLICT
    if prev_disp['tier'] == TIER_UNCERTAIN and cur_disp['tier'] == TIER_CONFIRMED:
        return CAUSE_CONFIRMED
    if any(item.id in new_evidence for item in batch.evidence):
        return CAUSE_UPDATE
    if batch.watermarks:
        return CAUSE_WATERMARK
    return CAUSE_UPDATE


def _change_row(subject, cause, scope, ip, before, after, detail, anchors, ref=None):
    return {'subject': subject, 'cause': cause, 'cause_label': CAUSE_LABELS[cause],
            'scope': scope, 'ip': ip, 'ref': ref, 'before': before, 'after': after,
            'detail': detail, 'anchors': anchors}


def diff_reports(prev, cur, batch):
    changes = []
    prev_dispo, cur_dispo = _dispo_map(prev), _dispo_map(cur)
    new_events = set(cur['known_event_ids']) - set(prev['known_event_ids'])
    new_evidence = set(cur['evidence_ids']) - set(prev['evidence_ids'])

    outcome_fields = ('tier', 'client', 'until', 'claimed_until', 'reasons')
    cause_by_ip = {}
    for key in sorted(cur_dispo):
        before, after = prev_dispo.get(key), cur_dispo[key]
        if before is None or after is None:
            continue
        if all(before.get(field) == after.get(field) for field in outcome_fields):
            continue
        cause = _attribute_disposition(after, before, batch, new_events, new_evidence)
        cause_by_ip[key] = cause
        labels = {'confirmed': '已证实绑定', 'uncertain': '存疑占用',
                  'conflicted': '证据冲突', 'free': '空闲', 'quarantined': '隔离中'}
        detail = (f"{key[1]} 处置由「{labels.get(before['tier'], before['tier'])}」"
                  f"变为「{labels.get(after['tier'], after['tier'])}」")
        anchors = [{'kind': 'address', 'scope': key[0], 'ip': key[1]}]
        anchors += [{'kind': 'tick', 'scope': key[0], 'tick': b['tick'], 'event': b.get('ref')}
                    for b in after['basis'] if b.get('tick') is not None]
        changes.append(_change_row('disposition', cause, key[0], key[1],
                                   {field: before.get(field) for field in outcome_fields},
                                   {field: after.get(field) for field in outcome_fields},
                                   detail, anchors[:6]))

    prev_decisions, cur_decisions = _decision_map(prev), _decision_map(cur)
    for event_id in sorted(cur_decisions):
        before, after = prev_decisions.get(event_id), cur_decisions[event_id]
        if before is None:
            continue
        compare_fields = ('reply', 'ip', 'reason', 'until', 'lease_effect', 'tier')
        if all(before.get(field) == after.get(field) for field in compare_fields):
            continue
        key = (after['scope'], after['ip']) if after.get('ip') else None
        cause = cause_by_ip.get(key, CAUSE_UPDATE)
        if cause == CAUSE_UPDATE and after.get('reason') in ('renewed', 'doubt_self_renewed'):
            cause = CAUSE_CONFIRMED
        detail = (f"工况事件 {event_id} 的备节点答复由 "
                  f"{before.get('reply') or '无答复'}/{before.get('reason')} "
                  f"变为 {after.get('reply') or '无答复'}/{after.get('reason')}")
        anchors = list(after.get('anchors') or [])
        changes.append(_change_row('exchange', cause, after.get('scope'), after.get('ip'),
                                   {field: before.get(field) for field in compare_fields},
                                   {field: after.get(field) for field in compare_fields},
                                   detail, anchors))
    return changes


def run_sequence(scenario):
    initial = run_stage(scenario, ())
    stages = [{
        'id': 'initial', 'title': '初始交接视图：快照 + 各作用域完整水位 + 首批片段证据',
        'batch_id': None, 'applied_batches': [], 'report': initial, 'changes': [],
    }]
    evolution = []
    applied = []
    previous = initial
    for batch in scenario.batches:
        applied.append(batch.id)
        current = run_stage(scenario, tuple(applied))
        changes = diff_reports(previous, current, batch)
        stage = {'id': f'after:{batch.id}',
                 'title': f"补入迟到记录 {batch.id}：{batch.title}",
                 'batch_id': batch.id, 'applied_batches': list(applied),
                 'report': current, 'changes': changes}
        stages.append(stage)
        evolution.append({'batch_id': batch.id, 'title': batch.title,
                          'note': batch.note, 'changes': changes})
        previous = current
    return {'drill': scenario.as_meta(), 'policy': POLICY_RULES,
            'stages': stages, 'evolution': evolution}
