"""Independent reference model for Leaseway DHCPv4 lease ownership.

This module is the acceptance oracle.  It re-implements the documented replay
and read-model semantics from the project specification using only the Python
standard library, without importing any ``leaseway`` production module.
"""
from __future__ import annotations

import hashlib
import heapq
import json
from dataclasses import dataclass
from ipaddress import IPv4Address
from itertools import count
from typing import Any


def canonical(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def digest(data: Any) -> str:
    return hashlib.sha256(canonical(data)).hexdigest()


def _ip(text: str) -> int:
    return int(IPv4Address(text))


def _ipstr(value: int) -> str:
    return str(IPv4Address(value))


@dataclass(frozen=True)
class Claim:
    state: str
    client: str
    until: int
    event: str
    token: int

    def wire(self) -> dict[str, Any]:
        return {'state': self.state, 'client': self.client,
                'until': self.until, 'event': self.event}


@dataclass
class Scope:
    key: str
    cidr: str
    gateway: str
    ranges: tuple[tuple[int, int], ...]
    reserved: dict[int, str]
    lease_ticks: int
    offer_ticks: int
    hold_ticks: int
    size: int

    def contains(self, ip: int) -> bool:
        return any(low <= ip <= high for low, high in self.ranges)

    def addresses(self):
        for low, high in self.ranges:
            for value in range(low, high + 1):
                yield value

    def reservation_for(self, client: str):
        for ip, owner in self.reserved.items():
            if owner == client:
                return ip
        return None

    def wire(self) -> dict[str, Any]:
        return {
            'id': self.key, 'cidr': self.cidr, 'gateway': self.gateway,
            'ranges': [[_ipstr(low), _ipstr(high)] for low, high in self.ranges],
            'reserved': [{'ip': _ipstr(ip), 'client': client}
                         for ip, client in sorted(self.reserved.items())],
            'lease_ticks': self.lease_ticks, 'offer_ticks': self.offer_ticks,
            'hold_ticks': self.hold_ticks,
        }


@dataclass
class Decision:
    event: dict[str, Any]
    scope: str | None
    reply: str | None
    ip: str | None
    reason: str
    until: int | None = None
    lease_effect: str | None = None

    def wire(self) -> dict[str, Any]:
        return {'event': self.event, 'scope': self.scope, 'reply': self.reply,
                'ip': self.ip, 'reason': self.reason, 'until': self.until,
                'lease_effect': self.lease_effect}


def normalize(raw: dict[str, Any]) -> dict[str, Any]:
    """Canonical recording JSON, mirroring the documented content format."""
    scopes = []
    seen = set()
    for item in raw['scopes']:
        key = item['id']
        if key in seen:
            raise ValueError(f'duplicate scope {key}')
        seen.add(key)
        ranges = sorted((_ip(a), _ip(b)) for a, b in item['ranges'])
        reserved = sorted((_ip(entry['ip']), entry['client']) for entry in item['reserved'])
        scopes.append({
            'id': key, 'cidr': item['cidr'], 'gateway': item['gateway'],
            'ranges': [[_ipstr(a), _ipstr(b)] for a, b in ranges],
            'reserved': [{'ip': _ipstr(ip), 'client': client} for ip, client in reserved],
            'lease_ticks': item['lease_ticks'], 'offer_ticks': item['offer_ticks'],
            'hold_ticks': item['hold_ticks'],
        })
    scopes.sort(key=lambda item: item['id'])
    attachments = []
    for item in raw['attachments']:
        attachments.append({'relay': item['relay'], 'circuit': item['circuit'],
                            'scope': item['scope'], 'enabled': item['enabled']})
    attachments.sort(key=lambda item: (item['relay'], item['circuit']))
    events = []
    for item in raw['events']:
        wire = {'id': item['id'], 'tick': item['tick'], 'seq': item['seq'],
                'kind': item['kind'], 'client': item['client'],
                'relay': item['relay'], 'circuit': item['circuit']}
        if item['kind'] != 'discover':
            wire['ip'] = item['ip']
        events.append(wire)
    events.sort(key=lambda item: (item['tick'], item['seq']))
    windows = sorted({(item['relay'], item['circuit'], item['start'], item['end'])
                      for item in raw['windows']}, key=lambda w: (w[0], w[1], w[2], w[3]))
    observations = []
    for item in raw['observations']:
        observations.append({'event': item['event'], 'reply': item['reply'], 'ip': item['ip']})
    observations.sort(key=lambda item: item['event'])
    return {'format': 1, 'caption': raw['caption'], 'horizon': raw['horizon'],
            'scopes': scopes, 'attachments': attachments, 'events': events,
            'windows': [{'relay': r, 'circuit': c, 'start': s, 'end': e}
                        for r, c, s, e in windows],
            'observations': observations}


def normalized_digest(raw: dict[str, Any]) -> str:
    return digest(normalize(raw))


class ReferenceReplay:
    """Whole-recording replay with per-tick snapshots and read models."""

    def __init__(self, raw: dict[str, Any]):
        self.raw = raw
        self.normalized = normalize(raw)
        self.recording_id = digest(self.normalized)
        self.horizon = raw['horizon']
        self.scopes: dict[str, Scope] = {}
        for source in raw['scopes']:
            ranges = tuple(sorted((_ip(a), _ip(b)) for a, b in source['ranges']))
            self.scopes[source['id']] = Scope(
                source['id'], source['cidr'], source['gateway'], ranges,
                {_ip(item['ip']): item['client'] for item in source['reserved']},
                source['lease_ticks'], source['offer_ticks'], source['hold_ticks'],
                sum(high - low + 1 for low, high in ranges))
        self.attachments: dict[tuple[str, str], tuple[str, bool]] = {
            (item['relay'], item['circuit']): (item['scope'], item['enabled'])
            for item in raw['attachments']}
        self.windows = tuple(sorted(
            {(item['relay'], item['circuit'], item['start'], item['end'])
             for item in raw['windows']}))
        self.observations = {item['event']: item for item in raw['observations']}
        self.events = sorted(raw['events'], key=lambda e: (e['tick'], e['seq']))
        self.claims: dict[str, dict[int, Claim]] = {key: {} for key in self.scopes}
        self.owners: dict[str, dict[str, int]] = {key: {} for key in self.scopes}
        self.counts = {key: {'bound': 0, 'offered': 0, 'held': 0} for key in self.scopes}
        self.heap: list[tuple[int, int, str, int, Claim]] = []
        self.serial = count(1)
        self.journal: list[dict[str, Any]] = []
        self.decisions: list[Decision] = []
        self.moves: list[dict[str, Any]] = []
        self.timeline: dict[str, list[dict[str, Any]]] = {key: [] for key in self.scopes}
        self.snapshots: dict[int, dict[str, Any]] = {}
        self.event_transitions: dict[str, list[int]] = {}
        self._previous_scope: dict[str, str] = {}
        self._run()
        self._expand_snapshots()

    # -- registry ---------------------------------------------------------
    def _resolve(self, event):
        key = (event['relay'], event['circuit'])
        declared = self.attachments.get(key)
        if declared is None:
            return None, 'unknown_attachment'
        scope, enabled = declared
        if not enabled:
            return None, 'disabled_attachment'
        return scope, None

    def _get(self, scope, ip):
        return self.claims[scope].get(ip)

    def _put(self, tick, scope, ip, claim, cause, event):
        before = self._get(scope, ip)
        if before is not None:
            self.counts[scope][before.state] -= 1
            if before.state != 'held':
                self.owners[scope].pop(before.client, None)
        if claim is None:
            del self.claims[scope][ip]
        else:
            self.claims[scope][ip] = claim
            self.counts[scope][claim.state] += 1
            if claim.state != 'held':
                self.owners[scope][claim.client] = ip
            heapq.heappush(self.heap, (claim.until, claim.token, scope, ip, claim))
        self.journal.append({
            'tick': tick, 'scope': scope, 'ip': _ipstr(ip),
            'before': before.wire() if before else None,
            'after': claim.wire() if claim else None,
            'cause': cause, 'event': event,
        })

    def _expire(self, tick):
        while self.heap and self.heap[0][0] <= tick:
            until, _, scope, ip, claim = heapq.heappop(self.heap)
            if self._get(scope, ip) is claim:
                self._put(until, scope, ip, None, 'timeout', claim.event)

    # -- exchange ---------------------------------------------------------
    def _offer(self, scope, client):
        owned = self.owners[scope.key].get(client)
        if owned is not None:
            return owned, 'existing'
        reserved = scope.reservation_for(client)
        if reserved is not None:
            if self._get(scope.key, reserved) is None:
                return reserved, 'reservation'
            return None, 'reservation_unavailable'
        for ip in scope.addresses():
            if ip not in scope.reserved and self._get(scope.key, ip) is None:
                return ip, 'dynamic'
        return None, 'exhausted'

    def _discover(self, event, scope):
        ip, reason = self._offer(scope, event['client'])
        if ip is None:
            self.decisions.append(Decision(event, scope.key, None, None, reason))
            return
        claim = self._get(scope.key, ip)
        effect = None
        if claim is None:
            claim = Claim('offered', event['client'], event['tick'] + scope.offer_ticks,
                          event['id'], next(self.serial))
            self._put(event['tick'], scope.key, ip, claim, 'discover', event['id'])
            effect = 'offered'
        self.decisions.append(Decision(event, scope.key, 'offer', _ipstr(ip), reason,
                                       claim.until, effect))

    def _exchange(self, event):
        key, error = self._resolve(event)
        if error:
            self.decisions.append(Decision(event, None, None, None, error))
            return
        scope = self.scopes[key]
        if event['kind'] == 'discover':
            self._discover(event, scope)
            return
        ip = _ip(event['ip'])
        claim = self._get(key, ip)
        allowed = {'select': ('offered', 'bound'), 'renew': ('bound',),
                   'decline': ('offered', 'bound'), 'release': ('bound',)}[event['kind']]
        negative = 'nak' if event['kind'] in ('select', 'renew') else None
        if not scope.contains(ip):
            self.decisions.append(Decision(event, key, negative, None, 'outside_pool'))
            return
        if claim is None or claim.client != event['client'] or claim.state not in allowed:
            self.decisions.append(Decision(event, key, negative, None, 'no_matching_claim'))
            return
        kind = event['kind']
        if kind == 'release':
            self._put(event['tick'], key, ip, None, 'release', event['id'])
            self.decisions.append(Decision(event, key, None, None, 'released',
                                           lease_effect='released'))
        elif kind == 'decline':
            held = Claim('held', event['client'], event['tick'] + scope.hold_ticks,
                         event['id'], next(self.serial))
            self._put(event['tick'], key, ip, held, 'decline', event['id'])
            self.decisions.append(Decision(event, key, None, None, 'quarantined',
                                           held.until, 'held'))
        elif kind == 'select' and claim.state == 'bound':
            self.decisions.append(Decision(event, key, 'ack', _ipstr(ip),
                                           'already_bound', claim.until))
        else:
            bound = Claim('bound', event['client'], event['tick'] + scope.lease_ticks,
                          event['id'], next(self.serial))
            self._put(event['tick'], key, ip, bound, kind, event['id'])
            reason = 'selected' if kind == 'select' else 'renewed'
            self.decisions.append(Decision(event, key, 'ack', _ipstr(ip), reason,
                                           bound.until, 'bound'))

    # -- snapshots ----------------------------------------------------------
    def _snapshot(self, scope):
        claims = self.claims[scope]
        reserved_idle = sum(ip not in claims for ip in self.scopes[scope].reserved)
        return {'size': self.scopes[scope].size,
                'bound': self.counts[scope]['bound'],
                'offered': self.counts[scope]['offered'],
                'held': self.counts[scope]['held'],
                'reserved_idle': reserved_idle,
                'free': self.scopes[scope].size - sum(self.counts[scope].values())
                        - reserved_idle}

    def _active(self, scope):
        result = []
        for ip, claim in sorted(self.claims[scope].items()):
            row = {'ip': _ipstr(ip), **claim.wire(),
                   'reserved': self.scopes[scope].reserved.get(ip)}
            result.append(row)
        return result

    def _take_snapshot(self, tick, initial, changed):
        keys = list(self.scopes) if initial else sorted(set(changed))
        for key in keys:
            wire = self._snapshot(key)
            if not self.timeline[key] or any(
                    self.timeline[key][-1][name] != value for name, value in wire.items()):
                self.timeline[key].append({'tick': tick, **wire})
        self.snapshots[tick] = {
            'active': {key: self._active(key) for key in self.scopes},
            'capacity': {key: self._snapshot(key) for key in self.scopes},
        }

    def _run(self):
        positions: dict[int, list[dict[str, Any]]] = {}
        for event in self.events:
            if event['tick'] > self.horizon - 1:
                continue
            positions.setdefault(event['tick'], []).append(event)
        ticks = iter(sorted({0, self.horizon - 1, *positions}))
        pending = next(ticks)
        while pending is not None:
            deadline = self.heap[0][0] if self.heap else None
            tick = pending if deadline is None else min(pending, deadline)
            start = len(self.journal)
            self._expire(tick)
            for event in positions.get(tick, ()):
                before = len(self.journal)
                self._exchange(event)
                self.event_transitions[event['id']] = list(range(before, len(self.journal)))
                decision = self.decisions[-1]
                if decision.reply != 'ack':
                    continue
                prior = self._previous_scope.get(event['client'])
                scope = decision.scope
                if event['kind'] == 'select' and prior and prior != scope:
                    old_ip = self.owners[prior].get(event['client'])
                    old_claim = self._get(prior, old_ip) if old_ip is not None else None
                    overlap = old_claim if old_claim and old_claim.state == 'bound' else None
                    self.moves.append({'event': event['id'], 'tick': tick,
                                       'client': event['client'], 'from': prior, 'to': scope,
                                       'new_ip': decision.ip,
                                       'old_ip': _ipstr(old_ip) if overlap else None,
                                       'overlap_until': overlap.until if overlap else None})
                self._previous_scope[event['client']] = scope
            self._take_snapshot(tick, tick == 0,
                                (row['scope'] for row in self.journal[start:]))
            if tick == pending:
                pending = next(ticks, None)

    def _expand_snapshots(self):
        latest = None
        for tick in range(self.horizon + 1):
            if tick in self.snapshots:
                latest = self.snapshots[tick]
            self.snapshots[tick] = latest

    # -- public read models ------------------------------------------------
    def active_at(self, scope, tick):
        return self.snapshots[tick]['active'][scope]

    def capacity_at(self, scope, tick):
        return self.snapshots[tick]['capacity'][scope]

    def exchanges_at(self, scope, tick):
        return [decision.wire() for decision in self.decisions
                if decision.scope == scope and decision.event['tick'] == tick]

    def history(self, scope, ip_text):
        ip = _ip(ip_text)
        scope_model = self.scopes[scope]
        current = self._get(scope, ip)
        return {'scope': scope, 'ip': _ipstr(ip), 'eligible': scope_model.contains(ip),
                'reserved': scope_model.reserved.get(ip),
                'current': current.wire() if current else None,
                'transitions': [row for row in self.journal
                                if row['scope'] == scope and row['ip'] == _ipstr(ip)]}

    @staticmethod
    def ip_text(value: int) -> str:
        return _ipstr(value)

    def frame(self, tick, scope):
        return {'tick': tick, 'scope': self.scopes[scope].wire(),
                'capacity': self.capacity_at(scope, tick),
                'active': self.active_at(scope, tick),
                'exchanges': self.exchanges_at(scope, tick)}

    def extrema(self):
        return {key: {
            'min_free': min(row['free'] for row in data),
            'peak_bound': max(row['bound'] for row in data),
            'exhausted_from': next((row['tick'] for row in data if row['free'] == 0), None),
        } for key, data in self.timeline.items()}

    def relays(self):
        counts: dict[tuple[tuple[str, str], str], int] = {}
        for decision in self.decisions:
            attachment = (decision.event['relay'], decision.event['circuit'])
            key = (attachment, decision.reason)
            counts[key] = counts.get(key, 0) + 1
        keys = set(self.attachments) | {key for key, _ in counts}
        result = []
        for key in sorted(keys):
            reasons = {}
            for (attachment, reason), number in counts.items():
                if attachment == key:
                    reasons[reason] = number
            scope, problem = self._resolve({'relay': key[0], 'circuit': key[1]})
            declared = self.attachments.get(key)
            result.append({'relay': key[0], 'circuit': key[1], 'scope': scope,
                           'declared_scope': declared[0] if declared else None,
                           'problem': problem, 'reasons': reasons})
        return result

    def _coverage(self):
        merged: dict[tuple[str, str], list[tuple[int, int]]] = {}
        for relay, circuit, start, end in self.windows:
            spans = merged.setdefault((relay, circuit), [])
            if spans and start <= spans[-1][1]:
                spans[-1] = spans[-1][0], max(spans[-1][1], end)
            else:
                spans.append((start, end))
        return merged

    def evidence(self):
        from bisect import bisect_right
        spans_by_key = self._coverage()
        rows, summary = [], {}
        for decision in self.decisions:
            event = decision.event
            attachment = (event['relay'], event['circuit'])
            spans = spans_by_key.get(attachment, ())
            index = bisect_right(spans, (event['tick'], self.horizon + 1)) - 1
            covered = index >= 0 and event['tick'] < spans[index][1]
            seen = self.observations.get(event['id'])
            if seen:
                if not decision.reply:
                    status = 'unexpected'
                elif (seen['reply'], seen['ip']) == (decision.reply, decision.ip):
                    status = 'confirmed'
                else:
                    status = 'different'
            elif not decision.reply:
                status = 'no_reply'
            else:
                status = 'missing' if covered else 'unknown'
            summary[status] = summary.get(status, 0) + 1
            rows.append({'event': event['id'], 'tick': event['tick'], 'seq': event['seq'],
                         'relay': event['relay'], 'circuit': event['circuit'],
                         'expected': decision.reply, 'ip': decision.ip, 'covered': covered,
                         'observed': seen, 'status': status})
        return {'summary': summary, 'rows': rows}

    # -- acceptance helpers ------------------------------------------------
    def ack_count(self):
        return sum(1 for decision in self.decisions if decision.reply == 'ack')

    def reply_counts(self):
        counts: dict[str, int] = {}
        for decision in self.decisions:
            name = decision.reply or decision.reason
            counts[name] = counts.get(name, 0) + 1
        return counts

    def expected_bundle(self):
        scopes = sorted(self.scopes)
        bundle = {'recording_id': self.recording_id,
                  'ack_count': self.ack_count(),
                  'frames': [self.frame(tick, scope) for scope in scopes
                             for tick in range(self.horizon)],
                  'addresses': [self.history(scope, _ipstr(ip))
                                for scope in scopes
                                for ip in self.scopes[scope].addresses()],
                  'decisions': [decision.wire() for decision in self.decisions],
                  'timeline': self.timeline,
                  'moves': self.moves}
        return bundle
