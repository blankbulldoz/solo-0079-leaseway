from collections import defaultdict
from dataclasses import dataclass

from leaseway.engine.leases import Claim
from leaseway.engine.registry import LeaseRegistry
from leaseway.engine.replies import Decision
from leaseway.recording.attachment import resolve


@dataclass
class ShrinkRun:
    decisions: list
    drained: dict
    remaining_at_deadline: dict
    registry: LeaseRegistry


def is_retiring(scope_key, key, ip, tick, retiring_at):
    return key == scope_key and tick >= retiring_at.get(ip, tick + 1)


def retire_offer(scope, registry, client, scope_key, retiring_at, tick):
    owned = registry.owned(scope.key, client)
    if owned is not None and not is_retiring(scope_key, scope.key, owned, tick, retiring_at):
        return owned, 'existing'
    reserved = scope.reservation_for(client)
    if reserved is not None:
        if registry.get(scope.key, reserved) is None:
            return reserved, 'reservation'
        return None, 'reservation_unavailable'
    for ip in scope.addresses():
        if (ip not in scope.reserved and registry.get(scope.key, ip) is None
                and not is_retiring(scope_key, scope.key, ip, tick, retiring_at)):
            return ip, 'dynamic'
    return None, 'exhausted'


def retire_discover(event, scope, registry, scope_key, retiring_at):
    ip, reason = retire_offer(scope, registry, event.client, scope_key, retiring_at, event.tick)
    if ip is None:
        return Decision(event, scope.key, None, None, reason)
    claim = registry.get(scope.key, ip)
    effect = None
    if claim is None:
        claim = Claim('offered', event.client, event.tick + scope.offer_ticks, event.key)
        registry.put(event.tick, scope.key, ip, claim, 'discover', event.key)
        effect = 'offered'
    return Decision(event, scope.key, 'offer', str(ip), reason, claim.until, effect)


def apply_retire(recording, registry, event, scope_key, retiring_at):
    key, error = resolve(recording.attachments, event.attachment)
    if error:
        return Decision(event, None, None, None, error)
    scope = recording.scopes[key]
    if event.kind == 'discover':
        return retire_discover(event, scope, registry, scope_key, retiring_at)

    ip = event.ip
    claim = registry.get(key, ip)
    allowed = {
        'select': ('offered', 'bound'), 'renew': ('bound',),
        'decline': ('offered', 'bound'), 'release': ('bound',),
    }[event.kind]
    negative = 'nak' if event.kind in ('select', 'renew') else None
    if not scope.eligible(ip):
        return Decision(event, key, negative, None, 'outside_pool')
    if claim is None or claim.client != event.client or claim.state not in allowed:
        return Decision(event, key, negative, None, 'no_matching_claim')

    match event.kind:
        case 'release':
            registry.put(event.tick, key, ip, None, event.kind, event.key)
            return Decision(event, key, None, None, 'released', lease_effect='released')
        case 'decline':
            held = Claim('held', event.client, event.tick + scope.hold_ticks, event.key)
            registry.put(event.tick, key, ip, held, event.kind, event.key)
            return Decision(event, key, None, None, 'quarantined', held.until, 'held')
        case 'select' if claim.state == 'bound':
            return Decision(event, key, 'ack', str(ip), 'already_bound', claim.until)
        case 'select' | 'renew' if is_retiring(scope_key, key, ip, event.tick, retiring_at):
            return Decision(event, key, 'nak', None, 'retiring')
        case _:
            bound = Claim('bound', event.client, event.tick + scope.lease_ticks, event.key)
            registry.put(event.tick, key, ip, bound, event.kind, event.key)
            reason = 'selected' if event.kind == 'select' else 'renewed'
            return Decision(event, key, 'ack', str(ip), reason, bound.until, 'bound')


def simulate(recording, plan, switches):
    scope_key = plan.scope
    retiring_at = {}
    batch_of = {}
    for batch in plan.batches:
        tick = switches.get(batch.key)
        if tick is None:
            continue
        for ip in batch.addresses:
            retiring_at[ip] = tick
            batch_of[str(ip)] = batch.key
    registry = LeaseRegistry(recording.scopes)
    positions = defaultdict(list)
    for event in recording.events:
        positions[event.tick].append(event)
    plan_ticks = sorted({batch.deadline for batch in plan.batches} | set(switches.values()))
    occupied = {batch.key: 0 for batch in plan.batches}
    drained, remaining, decisions = {}, {}, []
    cursor = 0
    event_ticks = iter(sorted(positions))
    plan_iter = iter(plan_ticks)
    next_event = next(event_ticks, None)
    next_plan = next(plan_iter, None)
    while True:
        candidates = [tick for tick in (registry.deadlines.next_tick(), next_event, next_plan)
                      if tick is not None]
        if not candidates:
            break
        tick = min(candidates)
        registry.expire(tick)
        for event in positions.get(tick, ()):
            decisions.append(apply_retire(recording, registry, event, scope_key, retiring_at))
        for row in registry.journal[cursor:]:
            cursor += 1
            if row.scope != scope_key:
                continue
            key = batch_of.get(row.ip)
            if key is not None:
                occupied[key] += (row.after is not None) - (row.before is not None)
        for batch in plan.batches:
            switch = switches.get(batch.key)
            if switch is None or tick < switch or batch.key in drained:
                continue
            if not occupied[batch.key]:
                drained[batch.key] = tick
        for batch in plan.batches:
            if tick == batch.deadline:
                remaining[batch.key] = [
                    {'ip': str(ip), **claim.as_dict()}
                    for ip in batch.addresses
                    if (claim := registry.get(scope_key, ip)) is not None]
        if next_event == tick:
            next_event = next(event_ticks, None)
        if next_plan == tick:
            next_plan = next(plan_iter, None)
    for batch in plan.batches:
        drained.setdefault(batch.key, None)
        remaining.setdefault(batch.key, [])
    return ShrinkRun(decisions, drained, remaining, registry)
