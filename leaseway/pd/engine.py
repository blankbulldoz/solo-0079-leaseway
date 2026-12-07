from collections import defaultdict
from dataclasses import dataclass, replace
from heapq import heappop, heappush
from itertools import count
from ipaddress import IPv6Network

from leaseway.pd.supply import occupied_intervals, lowest_fit, supply_row


@dataclass(frozen=True)
class Delegation:
    """一块已委派前缀的当前账簿状态；state 为 preferred 或 deprecated。"""

    duid: str
    iaid: int
    pool: str
    block: str
    length: int
    granted_at: int
    preferred_until: int
    valid_until: int
    state: str
    event: str
    renewed_at: int | None = None

    @property
    def identity(self):
        return self.duid, self.iaid

    @property
    def network(self):
        return IPv6Network(self.block, strict=True)

    def as_dict(self):
        return {'duid': self.duid, 'iaid': self.iaid, 'pool': self.pool,
                'prefix': self.block, 'length': self.length, 'state': self.state,
                'granted_at': self.granted_at, 'renewed_at': self.renewed_at,
                'preferred_until': self.preferred_until, 'valid_until': self.valid_until,
                'reusable_at': self.valid_until, 'event': self.event}


@dataclass(frozen=True)
class PdTransition:
    tick: int
    pool: str
    block: str
    duid: str
    iaid: int
    before: Delegation | None
    after: Delegation | None
    cause: str
    event: str

    def as_dict(self):
        return {'tick': self.tick, 'pool': self.pool, 'block': self.block,
                'duid': self.duid, 'iaid': self.iaid, 'cause': self.cause,
                'event': self.event,
                'before': self.before.as_dict() if self.before else None,
                'after': self.after.as_dict() if self.after else None}


@dataclass(frozen=True)
class PdDecision:
    event: object
    pool: str | None
    reply: str | None
    prefix: str | None
    length: int | None
    reason: str
    preferred_until: int | None = None
    valid_until: int | None = None
    effect: str | None = None

    def as_dict(self):
        return {'event': self.event.as_dict(), 'pool': self.pool, 'reply': self.reply,
                'prefix': self.prefix, 'length': self.length, 'reason': self.reason,
                'preferred_until': self.preferred_until, 'valid_until': self.valid_until,
                'lease_effect': self.effect}


class PdDeadlines:
    """每个委派块两条定时边界：首选截止（转弃用）与有效截止（真正可复用）。"""

    def __init__(self):
        self.entries = []
        self.serial = count()

    def schedule(self, claim):
        heappush(self.entries, (claim.preferred_until, next(self.serial),
                                claim.pool, claim.block, claim, 'preferred'))
        heappush(self.entries, (claim.valid_until, next(self.serial),
                                claim.pool, claim.block, claim, 'valid'))

    def next_tick(self):
        return self.entries[0][0] if self.entries else None


class PdRegistry:
    def __init__(self, pools):
        self.pools = pools
        self.blocks = {key: {} for key in pools}
        self.owners = {key: {} for key in pools}
        self.deadlines = PdDeadlines()
        self.journal = []

    def get(self, pool, block):
        return self.blocks[pool].get(block)

    def owned_block(self, pool, identity):
        block = self.owners[pool].get(identity)
        return self.blocks[pool].get(block) if block else None

    def put(self, tick, pool, block, after, cause, event):
        before = self.blocks[pool].get(block)
        if before is not None:
            self.owners[pool].pop(before.identity, None)
        if after is None:
            del self.blocks[pool][block]
        else:
            self.blocks[pool][block] = after
            self.owners[pool][after.identity] = block
            self.deadlines.schedule(after)
        identity = (after.identity if after is not None
                    else (before.identity if before is not None else (None, None)))
        self.journal.append(PdTransition(tick, pool, block, identity[0], identity[1],
                                        before, after, cause, event))

    def expire(self, tick):
        while self.deadlines.entries and self.deadlines.entries[0][0] <= tick:
            at, _, pool, block, claim, phase = heappop(self.deadlines.entries)
            current = self.get(pool, block)
            if current is not claim:
                continue
            if phase == 'valid' or claim.preferred_until >= claim.valid_until:
                # 有效边界到达：块确实失效，同刻度后续申请即可复用。
                self.put(at, pool, block, None, 'valid_expiry', claim.event)
            elif phase == 'preferred' and current.state == 'preferred':
                # 越过首选期限但仍在有效期：转弃用，继续占住前缀。
                deprecated = replace(current, state='deprecated')
                self.put(at, pool, block, deprecated, 'preferred_expiry', claim.event)


def _handle_request(pool, registry, event):
    existing = registry.owned_block(pool.key, event.identity)
    if existing is not None:
        return PdDecision(event, pool.key, 'delegate', existing.block, existing.length,
                           'existing', existing.preferred_until, existing.valid_until,
                           'existing')
    occupied = occupied_intervals(registry, pool.key)
    start = lowest_fit(pool, occupied, event.length)
    if start is None:
        row = supply_row(registry, pool.key, event.length)
        return PdDecision(event, pool.key, 'nak', None, event.length,
                          row['state'], None, None, None)
    block = str(IPv6Network((start, event.length), strict=False))
    claim = Delegation(event.duid, event.iaid, pool.key, block, event.length,
                       event.tick, event.tick + pool.preferred_ticks,
                       event.tick + pool.valid_ticks, 'preferred', event.key)
    registry.put(event.tick, pool.key, block, claim, 'request', event.key)
    return PdDecision(event, pool.key, 'delegate', block, event.length, 'granted',
                      claim.preferred_until, claim.valid_until, 'granted')


def apply_pd_event(recording, registry, event):
    pool = recording.prefixes[event.pool]
    if event.kind == 'request':
        return _handle_request(pool, registry, event)

    claim = registry.owned_block(pool.key, event.identity)
    if claim is None:
        reply = 'nak' if event.kind == 'renew' else None
        return PdDecision(event, pool.key, reply,
                          str(event.prefix) if event.prefix else None,
                          event.length, 'no_matching_delegation')
    if str(event.prefix) != claim.block:
        reply = 'nak' if event.kind == 'renew' else None
        return PdDecision(event, pool.key, reply, str(event.prefix),
                          event.prefix.prefixlen if event.prefix else None,
                          'prefix_mismatch')

    if event.kind == 'release':
        registry.put(event.tick, pool.key, claim.block, None, 'release', event.key)
        return PdDecision(event, pool.key, None, claim.block, claim.length,
                          'released', None, None, 'released')

    renewed = replace(claim, state='preferred', renewed_at=event.tick,
                      preferred_until=event.tick + pool.preferred_ticks,
                      valid_until=event.tick + pool.valid_ticks, event=event.key)
    registry.put(event.tick, pool.key, claim.block, renewed, 'renew', event.key)
    return PdDecision(event, pool.key, 'ack', claim.block, claim.length, 'renewed',
                      renewed.preferred_until, renewed.valid_until, 'renewed')


def sample_pd(registry, tick, timeline, initial=False, changed=()):
    keys = registry.pools if initial else sorted(set(changed))
    for key in keys:
        claims = registry.blocks[key].values()
        wire = {'tick': tick,
                'preferred': sum(1 for item in claims if item.state == 'preferred'),
                'deprecated': sum(1 for item in claims if item.state == 'deprecated')}
        if not timeline[key] or any(timeline[key][-1][field] != value
                                    for field, value in wire.items()):
            timeline[key].append(wire)


@dataclass
class PdRun:
    recording: object
    decisions: list
    registry: PdRegistry
    timeline: dict


def replay_pd(recording, through=None):
    finish = recording.horizon - 1 if through is None else through
    registry = PdRegistry(recording.prefixes)
    positions = defaultdict(list)
    for event in recording.events:
        if event.tick > finish:
            break
        positions[event.tick].append(event)
    ticks = iter(sorted({0, finish, *positions}))
    pending = next(ticks)
    timeline = {key: [] for key in recording.prefixes}
    decisions = []
    while pending is not None:
        deadline = registry.deadlines.next_tick()
        tick = pending if deadline is None else min(pending, deadline)
        start = len(registry.journal)
        registry.expire(tick)
        for event in positions.get(tick, ()):
            decisions.append(apply_pd_event(recording, registry, event))
        sample_pd(registry, tick, timeline, initial=tick == 0,
                  changed=(row.pool for row in registry.journal[start:]))
        if tick == pending:
            pending = next(ticks, None)
    return PdRun(recording, decisions, registry, timeline)


def pd_extrema(timeline):
    result = {}
    for key, rows in timeline.items():
        totals = [row['preferred'] + row['deprecated'] for row in rows]
        result[key] = {
            'peak_delegations': max(totals, default=0),
            'peak_deprecated': max((row['deprecated'] for row in rows), default=0),
            'first_deprecated_tick': next((row['tick'] for row in rows
                                           if row['deprecated'] > 0), None),
        }
    return result
