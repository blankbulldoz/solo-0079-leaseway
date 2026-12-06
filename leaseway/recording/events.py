from dataclasses import dataclass
from ipaddress import IPv4Address

from leaseway.errors import Invalid
from leaseway.recording.attachment import attachment_key
from leaseway.recording.fields import address, integer, object_of, text

KINDS = ('discover', 'select', 'renew', 'release', 'decline')


@dataclass(frozen=True)
class Event:
    key: str
    tick: int
    seq: int
    kind: str
    client: str
    attachment: tuple[str, str]
    ip: IPv4Address | None

    @property
    def position(self):
        return self.tick, self.seq

    def as_dict(self):
        result = {'id': self.key, 'tick': self.tick, 'seq': self.seq, 'kind': self.kind,
                  'client': self.client, 'relay': self.attachment[0], 'circuit': self.attachment[1]}
        if self.ip is not None:
            result['ip'] = str(self.ip)
        return result


def load_event(raw, horizon):
    object_of(raw, '交换事件', ('id', 'tick', 'seq', 'kind', 'client', 'relay', 'circuit'), ('ip',))
    kind = raw['kind']
    if kind not in KINDS:
        raise Invalid('未知交换事件种类')
    if (kind != 'discover') != ('ip' in raw):
        raise Invalid('仅 discover 省略 IP，其他交换事件必须提供 IP')
    return Event(text(raw['id'], '事件编号'), integer(raw['tick'], '事件刻度', 0, horizon - 1),
                 integer(raw['seq'], '事件顺序'), kind, text(raw['client'], '终端标识'),
                 attachment_key(raw), address(raw['ip'], '请求地址') if 'ip' in raw else None)
