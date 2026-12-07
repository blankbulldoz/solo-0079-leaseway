from dataclasses import dataclass

from leaseway.errors import Invalid
from leaseway.recording.document import load_recording
from leaseway.recording.fields import integer, object_of, rows, text

MAX_SOURCES = 8
MAX_DEVICES = 64
MAX_TICKETS = 4000
MAX_DEVICE_TICKETS = 512
MAX_HORIZON = 100_000


@dataclass(frozen=True)
class Ticket:
    """一份来源工单：在有效期内把来源里的某个标签判给一台物理设备。

    起止为半开区间 `[start,end)`，与合并刻度对齐。同一标签可以在不同时段
    归于不同设备；同一设备也可以在换标识期间同时持有两个作用域的工单。
    """

    id: str
    source: str
    label: str
    scope: str
    start: int
    end: int
    device: str

    def as_dict(self):
        return {'ticket': self.id, 'source': self.source, 'label': self.label,
                'scope': self.scope, 'device': self.device,
                'start': self.start, 'end': self.end}


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    tickets: tuple


@dataclass(frozen=True)
class IdentitySource:
    id: str
    source: str
    offset: int
    recording: object

    @property
    def end(self):
        return self.offset + self.recording.horizon


@dataclass(frozen=True)
class Manifest:
    caption: str
    horizon: int
    sources: tuple
    devices: tuple
    tickets: tuple


def _load_source(raw, horizon):
    object_of(raw, '合并来源', ('id', 'source', 'offset', 'recording'))
    key = text(raw['id'], '来源编号')
    source = text(raw['source'], '身份来源')
    offset = integer(raw['offset'], '来源刻度偏移', 0, horizon - 1)
    recording = load_recording(raw['recording'])
    if offset + recording.horizon > horizon:
        raise Invalid(f'{key}的录制窗口超出合并刻度')
    return IdentitySource(key, source, offset, recording)


def _load_ticket(raw, device, horizon, source_scopes):
    object_of(raw, '设备工单', ('id', 'source', 'label', 'scope', 'start', 'end'))
    key = text(raw['id'], '工单编号')
    source = text(raw['source'], '工单来源')
    scope = text(raw['scope'], '工单作用域')
    if source not in source_scopes:
        raise Invalid(f'工单 {key} 的来源 {source} 不在任何合并来源中')
    if scope not in source_scopes[source]:
        raise Invalid(f'工单 {key} 的作用域 {scope} 不在来源 {source} 的录制中')
    start = integer(raw['start'], '工单起点', 0, horizon - 1)
    end = integer(raw['end'], '工单终点', start + 1, horizon)
    return Ticket(key, source, text(raw['label'], '工单标签'), scope,
                  start, end, device)


def load_manifest(raw):
    object_of(raw, '身份合并清单', ('format', 'caption', 'horizon', 'recordings', 'devices'))
    integer(raw['format'], '合并清单格式', 1, 1)
    horizon = integer(raw['horizon'], '合并跨度', 1, MAX_HORIZON)
    caption = text(raw['caption'], '合并名称')

    sources = []
    seen = set()
    for item in rows(raw['recordings'], '合并来源', MAX_SOURCES):
        source = _load_source(item, horizon)
        if source.id in seen:
            raise Invalid(f'来源编号重复：{source.id}')
        seen.add(source.id)
        sources.append(source)
    if not sources:
        raise Invalid('合并清单至少需要一个来源录制')

    source_scopes = {}
    for source in sources:
        source_scopes.setdefault(source.source, set()).update(source.recording.scopes)

    devices, tickets, seen, seen_tickets = [], [], set(), set()
    for item in rows(raw['devices'], '设备', MAX_DEVICES):
        object_of(item, '设备', ('id', 'name', 'tickets'))
        key = text(item['id'], '设备编号')
        if key in seen:
            raise Invalid(f'设备编号重复：{key}')
        seen.add(key)
        ticket_rows = rows(item['tickets'], '设备工单', MAX_DEVICE_TICKETS)
        if len(tickets) + len(ticket_rows) > MAX_TICKETS:
            raise Invalid(f'工单总数不能超过 {MAX_TICKETS}')
        device_tickets = tuple(_load_ticket(ticket, key, horizon, source_scopes)
                               for ticket in ticket_rows)
        for ticket in device_tickets:
            if ticket.id in seen_tickets:
                raise Invalid(f'工单编号重复：{ticket.id}')
            seen_tickets.add(ticket.id)
        tickets.extend(device_tickets)
        devices.append(Device(key, text(item['name'], '设备名称'), device_tickets))

    return Manifest(caption, horizon, tuple(sources), tuple(devices), tuple(tickets))


def manifest_dict(manifest):
    """规范形状：与 load_manifest 接受的结构一致，便于内容寻址保存。"""
    return {
        'format': 1, 'caption': manifest.caption, 'horizon': manifest.horizon,
        'recordings': [{'id': source.id, 'source': source.source, 'offset': source.offset,
                        'recording': source.recording.as_dict()}
                       for source in manifest.sources],
        'devices': [{'id': device.id, 'name': device.name,
                     'tickets': [{'id': ticket.id, 'source': ticket.source,
                                  'label': ticket.label, 'scope': ticket.scope,
                                  'start': ticket.start, 'end': ticket.end}
                                 for ticket in device.tickets]}
                    for device in manifest.devices],
    }
