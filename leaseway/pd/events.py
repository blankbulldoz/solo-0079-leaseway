from dataclasses import dataclass
from ipaddress import IPv6Network

from leaseway.errors import Invalid
from leaseway.recording.fields import integer, object_of, text

KINDS = ('request', 'renew', 'release')


@dataclass(frozen=True)
class PdEvent:
    key: str
    tick: int
    seq: int
    kind: str
    duid: str
    iaid: int
    pool: str
    length: int | None
    prefix: IPv6Network | None

    @property
    def position(self):
        return self.tick, self.seq

    @property
    def identity(self):
        return self.duid, self.iaid

    def as_dict(self):
        result = {'id': self.key, 'tick': self.tick, 'seq': self.seq, 'kind': self.kind,
                  'duid': self.duid, 'iaid': self.iaid, 'pool': self.pool}
        if self.length is not None:
            result['length'] = self.length
        if self.prefix is not None:
            result['prefix'] = str(self.prefix)
        return result


def load_pd_event(raw, horizon, pools):
    object_of(raw, '委派事件',
              ('id', 'tick', 'seq', 'kind', 'duid', 'iaid', 'pool'),
              ('length', 'prefix'))
    kind = raw['kind']
    if kind not in KINDS:
        raise Invalid('未知前缀委派事件种类')
    pool_key = text(raw['pool'], '聚合前缀编号')
    if pool_key not in pools:
        raise Invalid(f'事件引用不存在的聚合前缀 {pool_key}')
    pool = pools[pool_key]
    duid = text(raw['duid'], 'DUID')
    iaid = integer(raw['iaid'], 'IAID', 0, 0xFFFFFFFF)
    length = None
    prefix = None
    if kind == 'request':
        if 'length' not in raw or 'prefix' in raw:
            raise Invalid('request 事件必须提供 length 且不能带 prefix')
        length = integer(raw['length'], '请求委派长度', pool.prefixlen, 128)
    else:
        if 'prefix' not in raw or 'length' in raw:
            raise Invalid(f'{kind} 事件必须提供 prefix 且不能带 length')
        prefix_text = text(raw['prefix'], '委派前缀')
        try:
            prefix = IPv6Network(prefix_text, strict=True)
        except ValueError as exc:
            raise Invalid(f'{pool_key}的委派前缀 {prefix_text} 无效或含主机位') from exc
        if not pool.contains_block(prefix):
            raise Invalid(f'委派前缀 {prefix_text} 不在聚合前缀 {pool_key} 内')
        if prefix.prefixlen < pool.prefixlen:
            raise Invalid(f'委派前缀 {prefix_text} 不能比聚合前缀 {pool_key} 更大')
    return PdEvent(text(raw['id'], '事件编号'),
                   integer(raw['tick'], '事件刻度', 0, horizon - 1),
                   integer(raw['seq'], '事件顺序', 0, 100_000),
                   kind, duid, iaid, pool_key, length, prefix)
