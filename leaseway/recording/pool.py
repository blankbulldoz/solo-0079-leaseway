from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network

from leaseway.errors import Invalid
from leaseway.recording.fields import address, integer, object_of, rows, text, unique

MAX_POOL = 4096


@dataclass(frozen=True)
class Scope:
    key: str
    network: IPv4Network
    gateway: IPv4Address
    ranges: tuple
    reserved: dict
    lease_ticks: int
    offer_ticks: int
    hold_ticks: int

    @property
    def size(self):
        return sum(int(end) - int(start) + 1 for start, end in self.ranges)

    def eligible(self, ip):
        return any(start <= ip <= end for start, end in self.ranges)

    def addresses(self):
        for start, end in self.ranges:
            for number in range(int(start), int(end) + 1):
                yield IPv4Address(number)

    def reservation_for(self, client):
        return next((ip for ip, owner in self.reserved.items() if owner == client), None)

    def as_dict(self):
        return {
            'id': self.key, 'cidr': str(self.network), 'gateway': str(self.gateway),
            'ranges': [[str(start), str(end)] for start, end in self.ranges],
            'reserved': [{'ip': str(ip), 'client': client}
                         for ip, client in sorted(self.reserved.items())],
            'lease_ticks': self.lease_ticks, 'offer_ticks': self.offer_ticks,
            'hold_ticks': self.hold_ticks,
        }


def load_scope(raw):
    object_of(raw, '作用域', ('id', 'cidr', 'gateway', 'ranges', 'reserved',
                             'lease_ticks', 'offer_ticks', 'hold_ticks'))
    key = text(raw['id'], '作用域编号')
    cidr = text(raw['cidr'], '作用域前缀')
    try:
        network = IPv4Network(cidr)
    except ValueError as exc:
        raise Invalid(f'{key}的 IPv4 前缀无效') from exc
    gateway = address(raw['gateway'], '网关')
    if not network.network_address < gateway < network.broadcast_address:
        raise Invalid(f'{key}的网关必须在可用主机范围内')
    ranges = []
    for pair in rows(raw['ranges'], '地址范围', 64):
        if len(rows(pair, '范围端点', 2)) != 2:
            raise Invalid('地址范围需要两个端点')
        low, high = [address(item, '范围端点') for item in pair]
        if not network.network_address < low <= high < network.broadcast_address or low <= gateway <= high:
            raise Invalid(f'{key}的范围越界、反向或包含网关')
        ranges.append((low, high))
    ranges.sort()
    if any(end >= next_start for (_, end), (next_start, _) in zip(ranges, ranges[1:])):
        raise Invalid(f'{key}的地址范围重叠')
    pairs = []
    for item in rows(raw['reserved'], '地址保留', MAX_POOL):
        object_of(item, '地址保留', ('ip', 'client'))
        pairs.append((address(item['ip'], '保留地址'), text(item['client'], '保留终端')))
    unique(pairs, lambda pair: pair[1], '保留终端')
    reserved = {ip: pair[1] for ip, pair in unique(pairs, lambda pair: pair[0], '保留地址').items()}
    scope = Scope(key, network, gateway, tuple(ranges), reserved,
                  integer(raw['lease_ticks'], '绑定时长', 1),
                  integer(raw['offer_ticks'], '提议时长', 1),
                  integer(raw['hold_ticks'], '隔离时长', 1))
    if scope.size > MAX_POOL:
        raise Invalid(f'{key}的池超过 {MAX_POOL} 个地址')
    if any(not scope.eligible(ip) for ip in reserved):
        raise Invalid(f'{key}有保留地址处于池外')
    return scope
