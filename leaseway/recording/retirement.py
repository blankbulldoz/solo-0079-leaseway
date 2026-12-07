from collections import defaultdict
from dataclasses import dataclass

from leaseway.errors import Invalid
from leaseway.recording.fields import address, integer, object_of, rows, text, unique

MAX_BATCHES = 16
MAX_BATCH_ADDRESSES = 64
MAX_PLAN_ADDRESSES = 512
MAX_PROTECTED = 64
MAX_COMBINATIONS = 4_000_000


@dataclass(frozen=True)
class Batch:
    key: str
    addresses: tuple
    window: tuple
    deadline: int
    depends_on: tuple

    @property
    def size(self):
        return len(self.addresses)

    def as_dict(self):
        return {'id': self.key, 'addresses': [str(ip) for ip in self.addresses],
                'window': list(self.window), 'deadline': self.deadline,
                'depends_on': list(self.depends_on)}


@dataclass(frozen=True)
class Plan:
    scope: str
    per_tick_cap: int
    protected: tuple
    batches: tuple

    def as_dict(self):
        return {'scope': self.scope, 'per_tick_cap': self.per_tick_cap,
                'protected': list(self.protected),
                'batches': [batch.as_dict() for batch in self.batches]}


def load_batch(raw, scope, horizon):
    object_of(raw, '退池批次', ('id', 'addresses', 'window', 'deadline'), ('depends_on',))
    key = text(raw['id'], '批次编号')
    endpoints = rows(raw['window'], '切换窗口', 2)
    if len(endpoints) != 2:
        raise Invalid(f'批次 {key} 的切换窗口需要两个端点')
    low = integer(endpoints[0], '切换窗口起点', 0, horizon - 1)
    high = integer(endpoints[1], '切换窗口终点', 0, horizon - 1)
    if low > high:
        raise Invalid(f'批次 {key} 的切换窗口反向')
    deadline = integer(raw['deadline'], '退池截止刻度', 0, horizon - 1)
    addresses = []
    for item in rows(raw['addresses'], '批次地址', MAX_BATCH_ADDRESSES):
        ip = address(item, '退池地址')
        if not scope.eligible(ip):
            raise Invalid(f'{ip} 不在 {scope.key} 的动态池内')
        if ip in scope.reserved:
            raise Invalid(f'{ip} 是保留地址，不参与退池')
        addresses.append(ip)
    if not addresses:
        raise Invalid(f'批次 {key} 至少需要一个退池地址')
    addresses = tuple(sorted(unique(addresses, lambda ip: ip, '退池地址')))
    depends_on = tuple(sorted(unique((text(item, '依赖批次')
                                      for item in rows(raw.get('depends_on', []), '依赖批次', MAX_BATCHES)),
                                     lambda item: item, '依赖批次')))
    return Batch(key, addresses, (low, high), deadline, depends_on)


def load_plan(recording, raw):
    object_of(raw, '退池计划', ('scope', 'per_tick_cap', 'batches'), ('protected',))
    key = text(raw['scope'], '作用域编号')
    if key not in recording.scopes:
        raise Invalid(f'退池计划指定了未知作用域 {key}')
    scope = recording.scopes[key]
    cap = integer(raw['per_tick_cap'], '每刻度退池上限', 1, 4096)
    protected = tuple(sorted(unique((text(item, '受保护终端')
                                     for item in rows(raw.get('protected', []), '受保护终端', MAX_PROTECTED)),
                                    lambda item: item, '受保护终端')))
    batches = {}
    for item in rows(raw['batches'], '退池批次', MAX_BATCHES):
        batch = load_batch(item, scope, recording.horizon)
        if batch.key in batches:
            raise Invalid(f'退池批次重复：{batch.key}')
        batches[batch.key] = batch
    if not batches:
        raise Invalid('退池计划至少需要一个批次')
    held = {}
    for batch in batches.values():
        for ip in batch.addresses:
            if ip in held:
                raise Invalid(f'退池地址 {ip} 同时出现在批次 {held[ip]} 与 {batch.key}')
            held[ip] = batch.key
    if len(held) > MAX_PLAN_ADDRESSES:
        raise Invalid(f'退池地址总数超过 {MAX_PLAN_ADDRESSES}')
    for batch in batches.values():
        for parent in batch.depends_on:
            if parent not in batches:
                raise Invalid(f'批次 {batch.key} 依赖未知批次 {parent}')
            if parent == batch.key:
                raise Invalid(f'批次 {batch.key} 不能依赖自身')
    check_acyclic(batches)
    combinations = 1
    for batch in batches.values():
        combinations *= batch.window[1] - batch.window[0] + 1
        if combinations > MAX_COMBINATIONS:
            raise Invalid('切换窗口组合过大，请收窄允许切换区间')
    return Plan(key, cap, protected, tuple(sorted(batches.values(), key=lambda batch: batch.key)))


def check_acyclic(batches):
    indegree = {key: 0 for key in batches}
    children = defaultdict(list)
    for batch in batches.values():
        for parent in batch.depends_on:
            indegree[batch.key] += 1
            children[parent].append(batch.key)
    queue = sorted(key for key, degree in indegree.items() if not degree)
    seen = 0
    while queue:
        key = queue.pop()
        seen += 1
        for child in children[key]:
            indegree[child] -= 1
            if not indegree[child]:
                queue.append(child)
    if seen != len(batches):
        raise Invalid('批次依赖存在循环')
