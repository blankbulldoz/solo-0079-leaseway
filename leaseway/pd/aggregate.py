from dataclasses import dataclass
from ipaddress import IPv6Network

from leaseway.errors import Invalid
from leaseway.recording.fields import integer, object_of, rows, text, unique

MAX_LENGTHS = 16
MAX_EVENTS = 8000
MAX_PREFIXES = 32


@dataclass(frozen=True)
class Aggregate:
    """同一个上游聚合前缀；不同客户端可在其中申请不同长度的委派块。"""

    key: str
    network: IPv6Network
    preferred_ticks: int
    valid_ticks: int
    lengths: tuple[int, ...]

    @property
    def prefixlen(self):
        return self.network.prefixlen

    @property
    def base(self):
        return int(self.network.network_address)

    @property
    def span(self):
        return 1 << (128 - self.prefixlen)

    def block_unit(self, length):
        return 1 << (128 - length)

    def total_blocks(self, length):
        """聚合前缀内长度为 length 的对齐块总数。"""
        return 1 << (length - self.prefixlen)

    def contains_block(self, network):
        start = int(network.network_address)
        size = 1 << (128 - network.prefixlen)
        return self.base <= start and start + size <= self.base + self.span

    def as_dict(self):
        return {
            'id': self.key,
            'cidr': str(self.network),
            'preferred_ticks': self.preferred_ticks,
            'valid_ticks': self.valid_ticks,
            'lengths': list(self.lengths),
        }


def load_aggregate(raw):
    object_of(raw, '聚合前缀', ('id', 'cidr', 'preferred_ticks', 'valid_ticks'), ('lengths',))
    key = text(raw['id'], '聚合前缀编号')
    cidr = text(raw['cidr'], '聚合前缀')
    try:
        network = IPv6Network(cidr, strict=True)
    except ValueError as exc:
        raise Invalid(f'{key}的 IPv6 聚合前缀无效或含主机位') from exc
    if not 0 < network.prefixlen < 128:
        raise Invalid(f'{key}的聚合前缀长度需在 1–127 之间')
    preferred = integer(raw['preferred_ticks'], '首选期限', 1)
    valid = integer(raw['valid_ticks'], '有效期限', 1)
    if valid < preferred:
        raise Invalid(f'{key}的有效期限不能短于首选期限')
    lengths_raw = raw.get('lengths', [])
    lengths = tuple(sorted(unique(
        (integer(item, '委派长度', network.prefixlen, 128) for item in rows(lengths_raw, '委派长度', MAX_LENGTHS)),
        lambda item: item, '委派长度')))
    return Aggregate(key, network, preferred, valid, lengths)
