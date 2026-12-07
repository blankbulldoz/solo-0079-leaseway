"""离线主备交接演练（DHCPv4 primary/standby handover drill）。

工况把一份完整主节点租径录制（主节点侧真相）与交接元数据放在一起：

- ``snapshot_tick``：主节点给出当时完整状态的刻度；
- ``cutover_tick``：交割刻度，此后请求实际到达备节点；
- ``watermarks``：各作用域“已完整收到记录”的截止刻度；
- ``exclusive_ranges``：从某刻度起确定由备节点独占、且主节点明确退池的段；
- ``evidence``：水位之外备节点仅有的片段证据；
- ``workload``：交割后备节点实际会处理的续租 / 新申请 / 释放；
- ``late_batches``：可补入的迟到记录批次，逐批重跑并归因结果变化。

本包只做离线确定性计算，不收发报文；输入契约与 ``leaseway.recording`` 一致。
"""

from dataclasses import dataclass
from ipaddress import IPv4Address

from leaseway.errors import Invalid
from leaseway.recording.document import load_recording
from leaseway.recording.events import load_event
from leaseway.recording.fields import address, integer, object_of, rows, text, unique

DRILL_FORMAT = 1
DRILL_KIND = 'handoff_drill'

EVIDENCE_KINDS = ('renew_hint', 'binding_record', 'release_record')

LONG_TEXT_LIMIT = 2000


def long_text(value, label, limit=LONG_TEXT_LIMIT):
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or not value.isprintable()):
        raise Invalid(f'{label}必须是 1–{limit} 字符的可打印字符串')
    return value.strip()

TIER_CONFIRMED = 'confirmed'
TIER_UNCERTAIN = 'uncertain'
TIER_CONFLICTED = 'conflicted'
TIER_FREE = 'free'
TIER_QUARANTINED = 'quarantined'


@dataclass(frozen=True)
class Evidence:
    id: str
    tick: int
    scope: str
    ip: IPv4Address
    kind: str
    client: str | None
    until: int | None
    complete: bool
    source: str
    ref_event: str | None

    def as_dict(self):
        result = {'id': self.id, 'tick': self.tick, 'scope': self.scope,
                  'ip': str(self.ip), 'kind': self.kind, 'complete': self.complete,
                  'source': self.source}
        if self.client is not None:
            result['client'] = self.client
        if self.until is not None:
            result['until'] = self.until
        if self.ref_event is not None:
            result['ref_event'] = self.ref_event
        return result


@dataclass(frozen=True)
class ExclusiveRange:
    scope: str
    start: IPv4Address
    end: IPv4Address
    exclusive_from: int
    withdraw_tick: int
    notice: str
    notice_id: str | None

    def contains(self, ip):
        return self.start <= ip <= self.end

    def as_dict(self):
        return {'scope': self.scope, 'start': str(self.start), 'end': str(self.end),
                'exclusive_from': self.exclusive_from,
                'primary_withdraw_tick': self.withdraw_tick,
                'notice': self.notice, 'notice_id': self.notice_id}


@dataclass(frozen=True)
class LateBatch:
    id: str
    title: str
    note: str | None
    watermarks: dict
    evidence: tuple

    def as_dict(self):
        return {'id': self.id, 'title': self.title, 'note': self.note,
                'watermarks': dict(self.watermarks),
                'evidence': [item.as_dict() for item in self.evidence]}


@dataclass(frozen=True)
class DrillScenario:
    caption: str
    drill_id: str
    description: str | None
    recording: object
    snapshot_tick: int
    cutover_tick: int
    horizon: int
    watermarks: dict
    exclusive: tuple
    evidence: tuple
    workload: tuple
    batches: tuple

    def as_meta(self):
        return {'id': self.drill_id, 'caption': self.caption,
                'description': self.description, 'horizon': self.horizon,
                'snapshot_tick': self.snapshot_tick, 'cutover_tick': self.cutover_tick,
                'watermarks': dict(self.watermarks),
                'exclusive_ranges': [item.as_dict() for item in self.exclusive],
                'evidence_count': len(self.evidence),
                'workload_count': len(self.workload),
                'late_batches': [item.as_dict() for item in self.batches]}


def _load_evidence(raw, scopes, horizon, event_ids, label_prefix='证据'):
    object_of(raw, label_prefix,
              ('id', 'tick', 'scope', 'ip', 'kind', 'source', 'complete'),
              ('client', 'until', 'ref_event'))
    item_id = text(raw['id'], f'{label_prefix}编号')
    kind = raw['kind']
    if kind not in EVIDENCE_KINDS:
        raise Invalid(f'{label_prefix} {item_id} 的证据种类未知')
    scope_key = text(raw['scope'], f'{label_prefix}作用域')
    if scope_key not in scopes:
        raise Invalid(f'{label_prefix} {item_id} 引用未知作用域 {scope_key}')
    tick = integer(raw['tick'], f'{label_prefix}刻度', 0, horizon - 1)
    ip = address(raw['ip'], f'{label_prefix}地址')
    scope = scopes[scope_key]
    if not scope.eligible(ip):
        raise Invalid(f'{label_prefix} {item_id} 的地址 {ip} 不在 {scope_key} 池范围内')
    source = long_text(raw['source'], f'{label_prefix}来源')
    complete = raw['complete']
    if type(complete) is not bool:
        raise Invalid(f'{label_prefix} {item_id} 的 complete 必须是布尔值')
    client = text(raw['client'], f'{label_prefix}终端') if 'client' in raw else None
    until = integer(raw['until'], f'{label_prefix}租期截止', 1, 100_000) if 'until' in raw else None
    ref_event = text(raw['ref_event'], f'{label_prefix}引用事件') if 'ref_event' in raw else None
    if ref_event is not None and ref_event not in event_ids:
        raise Invalid(f'{label_prefix} {item_id} 引用未知录制事件 {ref_event}')
    if kind == 'release_record' and until is not None:
        raise Invalid(f'{label_prefix} {item_id} 的释放记录不应带租期截止')
    return Evidence(item_id, tick, scope_key, ip, kind, client, until, complete,
                    source, ref_event)


def _load_exclusive(raw, scopes, horizon):
    object_of(raw, '独占段',
              ('scope', 'start', 'end', 'exclusive_from', 'primary_withdraw_tick', 'notice'),
              ('notice_id',))
    scope_key = text(raw['scope'], '独占段作用域')
    if scope_key not in scopes:
        raise Invalid(f'独占段引用未知作用域 {scope_key}')
    scope = scopes[scope_key]
    start = address(raw['start'], '独占段起点')
    end = address(raw['end'], '独占段终点')
    if start > end or not scope.eligible(start) or not scope.eligible(end):
        raise Invalid(f'{scope_key} 独占段端点越界或反向')
    if scope.gateway in range(int(start), int(end) + 1):
        raise Invalid(f'{scope_key} 独占段包含网关')
    exclusive_from = integer(raw['exclusive_from'], '独占生效刻度', 0, horizon - 1)
    withdraw_tick = integer(raw['primary_withdraw_tick'], '主节点退池刻度', 0, horizon - 1)
    notice = long_text(raw['notice'], '退池通告', 500)
    notice_id = text(raw['notice_id'], '通告编号') if 'notice_id' in raw else None
    return ExclusiveRange(scope_key, start, end, exclusive_from, withdraw_tick,
                          notice, notice_id)


def load_drill(raw):
    if not isinstance(raw, dict):
        raise Invalid('交接工况必须是 JSON 对象')
    object_of(raw, '交接工况',
              ('format', 'kind', 'id', 'caption', 'base', 'snapshot_tick',
               'cutover_tick', 'watermarks', 'exclusive_ranges', 'evidence',
               'workload', 'late_batches'),
              ('description', 'horizon'))
    integer(raw['format'], '工况格式', DRILL_FORMAT, DRILL_FORMAT)
    if raw['kind'] != DRILL_KIND:
        raise Invalid('kind 必须是 handoff_drill')
    drill_id = text(raw['id'], '工况编号')
    caption = text(raw['caption'], '工况名称')
    description = long_text(raw['description'], '工况说明') if 'description' in raw else None

    recording = load_recording(raw['base'])
    event_ids = {event.key for event in recording.events}

    snapshot_tick = integer(raw['snapshot_tick'], '快照刻度', 0, recording.horizon - 1)
    workload_raw = rows(raw['workload'], '交割后工况事件', 2000)
    workload = tuple(sorted((load_event(item, max(recording.horizon,
                                                  max((int(item.get('tick', 0)) for item in workload_raw),
                                                      default=0) + 1))
                             for item in workload_raw),
                            key=lambda item: item.position))
    # load_event needs a concrete horizon; recompute with declared horizon if present.
    declared_horizon = raw.get('horizon')
    if declared_horizon is not None:
        horizon = integer(declared_horizon, '工况跨度', recording.horizon, 100_000)
        workload = tuple(sorted((load_event(item, horizon) for item in workload_raw),
                                key=lambda item: item.position))
    else:
        horizon = max(recording.horizon,
                      max((event.tick for event in workload), default=0) + 1)
    if horizon < recording.horizon:
        raise Invalid('工况跨度不能短于基础录制跨度')

    cutover_tick = integer(raw['cutover_tick'], '交割刻度', snapshot_tick, horizon - 1)
    for event in workload:
        if event.tick < cutover_tick:
            raise Invalid(f'交割后事件 {event.key} 的刻度 {event.tick} 早于交割 {cutover_tick}')
    unique(workload, lambda item: item.key, '工况事件编号')
    unique(workload, lambda item: item.position, '工况事件位置')

    watermark_raw = raw['watermarks']
    if not isinstance(watermark_raw, dict) or not watermark_raw:
        raise Invalid('各作用域完整水位必须是非空对象')
    watermarks = {}
    for key, value in watermark_raw.items():
        scope_key = text(key, '水位作用域')
        if scope_key not in recording.scopes:
            raise Invalid(f'水位引用未知作用域 {scope_key}')
        watermarks[scope_key] = integer(value, f'{scope_key} 完整水位',
                                         snapshot_tick, recording.horizon)

    exclusive = tuple(_load_exclusive(item, recording.scopes, horizon)
                      for item in rows(raw['exclusive_ranges'], '独占段', 32))
    by_scope = {}
    for item in exclusive:
        spans = by_scope.setdefault(item.scope, [])
        for start, end in spans:
            if not (item.end < start or item.start > end):
                raise Invalid(f'{item.scope} 的独占段互相重叠')
        spans.append((item.start, item.end))

    evidence = tuple(_load_evidence(item, recording.scopes, horizon, event_ids)
                     for item in rows(raw['evidence'], '片段证据', 2000))
    unique(evidence, lambda item: item.id, '证据编号')

    batches = []
    batch_ids = set()
    evidence_ids = {item.id for item in evidence}
    for item in rows(raw['late_batches'], '迟到记录批次', 32):
        object_of(item, '迟到批次', ('id', 'title', 'watermarks', 'evidence'), ('note',))
        batch_id = text(item['id'], '批次编号')
        if batch_id in batch_ids:
            raise Invalid(f'迟到批次编号重复：{batch_id}')
        batch_ids.add(batch_id)
        title = text(item['title'], '批次标题')
        note = long_text(item['note'], '批次说明', 1000) if 'note' in item else None
        batch_watermarks = {}
        raw_watermarks = item['watermarks']
        if not isinstance(raw_watermarks, dict):
            raise Invalid(f'批次 {batch_id} 的 watermarks 必须是对象')
        for key, value in raw_watermarks.items():
            scope_key = text(key, '批次水位作用域')
            if scope_key not in recording.scopes:
                raise Invalid(f'批次 {batch_id} 水位引用未知作用域 {scope_key}')
            batch_watermarks[scope_key] = integer(value, f'{scope_key} 批次水位',
                                                  snapshot_tick, recording.horizon)
        batch_evidence = tuple(_load_evidence(entry, recording.scopes, horizon, event_ids,
                                              f'批次 {batch_id} 证据')
                               for entry in rows(item['evidence'], f'批次 {batch_id} 证据', 2000))
        for entry in batch_evidence:
            if entry.id in evidence_ids:
                raise Invalid(f'证据编号在工况内重复：{entry.id}')
            evidence_ids.add(entry.id)
        batches.append(LateBatch(batch_id, title, note, batch_watermarks, batch_evidence))

    return DrillScenario(drill_id, caption, description, recording, snapshot_tick,
                         cutover_tick, horizon, watermarks, exclusive, evidence,
                         workload, tuple(batches))


def apply_batch_watermarks(watermarks, batch):
    """返回应用批次后的水位；水位只能扩大。"""
    result = dict(watermarks)
    for scope, value in batch.watermarks.items():
        if scope in result and value < result[scope]:
            raise Invalid(f'批次 {batch.id} 试图把 {scope} 完整水位从 {result[scope]} '
                          f'回退到 {value}')
        result[scope] = value
    return result
