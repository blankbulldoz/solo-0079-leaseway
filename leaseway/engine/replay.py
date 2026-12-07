from collections import defaultdict
from dataclasses import dataclass

from leaseway.engine.exchange import apply_exchange
from leaseway.engine.registry import LeaseRegistry
from leaseway.engine.seed import apply_seed
from leaseway.insight.capacity import sample


@dataclass
class Run:
    recording: object
    decisions: list
    registry: LeaseRegistry
    timeline: dict
    moves: list


def replay(recording, through=None):
    finish = recording.horizon - 1 if through is None else through
    registry = LeaseRegistry(recording.scopes)
    apply_seed(registry, recording.seed)
    positions = defaultdict(list)
    for event in recording.events:
        if event.tick > finish:
            break
        positions[event.tick].append(event)
    ticks = iter(sorted({0, finish, *positions}))
    pending = next(ticks)
    timeline = {key: [] for key in recording.scopes}
    decisions, moves = [], []
    previous_scope = {}
    while pending is not None:
        deadline = registry.deadlines.next_tick()
        tick = pending if deadline is None else min(pending, deadline)
        start = len(registry.journal)
        registry.expire(tick)
        for event in positions.get(tick, ()):
            decision = apply_exchange(recording, registry, event)
            decisions.append(decision)
            if decision.reply != 'ack':
                continue
            prior = previous_scope.get(event.client)
            scope = decision.scope
            if event.kind == 'select':
                if prior and prior != scope:
                    old_ip = registry.owned(prior, event.client)
                    old_claim = registry.get(prior, old_ip)
                    overlap = old_claim if old_claim and old_claim.state == 'bound' else None
                    moves.append({'event': event.key, 'tick': tick, 'client': event.client,
                                  'from': prior, 'to': scope, 'new_ip': decision.ip,
                                  'old_ip': str(old_ip) if overlap else None,
                                  'overlap_until': overlap.until if overlap else None})
                previous_scope[event.client] = scope
        sample(registry, tick, timeline, initial=tick == 0,
               changed=(row.scope for row in registry.journal[start:]))
        if tick == pending:
            pending = next(ticks, None)
    return Run(recording, decisions, registry, timeline, moves)
