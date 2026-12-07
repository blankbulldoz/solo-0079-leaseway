"""备节点在交割时刻的知识层。

备节点只用两类有证明的材料：

1. 快照刻度 ``S`` 的主节点状态，以及各作用域完整水位 ``W`` 以内的全部记录。
   把这些已知事件组成过滤后的录制，复用主回放引擎推进到交割刻度 ``C``，
   得到“完整记录可证明”的活绑定；
2. 水位之外收到的片段证据。片段不足以确定最终租期时产生 ``uncertain``
   存疑占用；互相矛盾且无完整记录仲裁时产生 ``conflicted`` 冻结。

独占段声明是控制面权威信息，不依赖记录水位；段内空闲地址照常可分配。
"""

from dataclasses import dataclass, field
from dataclasses import replace

from leaseway.engine.replay import replay
from leaseway.recording.attachment import resolve

from leaseway.drill.scenario import (
    TIER_CONFIRMED, TIER_CONFLICTED, TIER_FREE, TIER_QUARANTINED, TIER_UNCERTAIN,
)


@dataclass
class Disposition:
    scope: str
    ip: str
    tier: str
    exclusive: bool = False
    client: str | None = None
    until: int | None = None
    claimed_until: int | None = None
    reasons: list = field(default_factory=list)
    basis: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)

    def anchor(self, tick=None):
        anchor = {'scope': self.scope, 'ip': self.ip}
        if tick is not None:
            anchor['tick'] = tick
        return anchor

    def as_dict(self):
        return {'scope': self.scope, 'ip': self.ip, 'tier': self.tier,
                'exclusive': self.exclusive, 'client': self.client, 'until': self.until,
                'claimed_until': self.claimed_until, 'reasons': self.reasons,
                'basis': self.basis, 'conflicts': self.conflicts}


@dataclass
class Knowledge:
    watermarks: dict
    evidence_ids: tuple
    known_event_ids: set
    known_run: object
    snapshot_run: object
    dispositions: list
    by_key: dict

    def get(self, scope, ip):
        return self.by_key.get((scope, str(ip)))


def _event_scope(recording, event):
    key, _error = resolve(recording.attachments, event.attachment)
    return key


def known_events(scenario, watermarks):
    """快照以内全部事件 + 各作用域水位以内的后续事件。"""
    included, ids = [], set()
    for event in scenario.recording.events:
        scope = _event_scope(scenario.recording, event)
        if event.tick <= scenario.snapshot_tick:
            take = True
        elif scope is not None and event.tick <= watermarks.get(scope, scenario.snapshot_tick):
            take = True
        else:
            take = False
        if take:
            included.append(event)
            ids.add(event.key)
    return tuple(sorted(included, key=lambda item: item.position)), ids


def _last_transition(run, scope, ip):
    rows = [row for row in run.registry.journal if row.scope == scope and row.ip == str(ip)]
    return rows[-1] if rows else None


def _exclusive_for(scenario, scope, ip):
    for item in scenario.exclusive:
        if item.scope == scope and item.contains(ip):
            return item
    return None


def _fact(ref_origin, ref_id, tick, state, client, until, complete=False, source=None):
    return {'origin': ref_origin, 'ref': ref_id, 'tick': tick, 'state': state,
            'client': client, 'until': until, 'complete': complete, 'source': source}


def _evidence_facts(item):
    if item.kind == 'release_record':
        return [_fact('evidence', item.id, item.tick, 'released', item.client, None,
                      item.complete, item.source)]
    if item.kind == 'binding_record':
        state = 'bound' if item.until is not None else 'occupied_hint'
        return [_fact('evidence', item.id, item.tick, state, item.client, item.until,
                      item.complete, item.source)]
    return [_fact('evidence', item.id, item.tick, 'occupied_hint', item.client, None,
                  item.complete, item.source)]


def _contradiction(facts, cutover):
    """返回互相冲突的意见对；无冲突返回 None。"""
    opinions = []
    for fact in facts:
        if fact['state'] == 'released':
            opinions.append(('released', fact))
        elif fact['state'] == 'bound':
            live = fact['until'] is None or fact['until'] > cutover
            if live:
                opinions.append(('bound_live', fact))
        elif fact['state'] == 'occupied_hint':
            opinions.append(('hint', fact))
    released = [fact for kind, fact in opinions if kind == 'released']
    bound = [fact for kind, fact in opinions if kind == 'bound_live']
    conflicts = []
    for rel in released:
        for bnd in bound:
            conflicts.append({
                'type': 'release_vs_binding',
                'a': {'ref': rel['ref'], 'origin': rel['origin'], 'tick': rel['tick'],
                      'state': 'released', 'client': rel['client'], 'source': rel['source']},
                'b': {'ref': bnd['ref'], 'origin': bnd['origin'], 'tick': bnd['tick'],
                      'state': 'bound', 'client': bnd['client'], 'until': bnd['until'],
                      'source': bnd['source']},
            })
    bound_facts = bound
    for i, left in enumerate(bound_facts):
        for right in bound_facts[i + 1:]:
            if left['client'] and right['client'] and left['client'] != right['client']:
                conflicts.append({
                    'type': 'client_mismatch',
                    'a': {'ref': left['ref'], 'origin': left['origin'], 'tick': left['tick'],
                          'state': 'bound', 'client': left['client'], 'until': left['until'],
                          'source': left['source']},
                    'b': {'ref': right['ref'], 'origin': right['origin'], 'tick': right['tick'],
                          'state': 'bound', 'client': right['client'], 'until': right['until'],
                          'source': right['source']},
                })
    return conflicts or None


def build_knowledge(scenario, watermarks, evidence):
    recording = scenario.recording
    included, known_ids = known_events(scenario, watermarks)
    known_recording = replace(recording, events=included)
    known_run = replay(known_recording, through=scenario.cutover_tick)
    snapshot_run = replay(recording, through=scenario.snapshot_tick)

    evidence_by_key = {}
    for item in evidence:
        evidence_by_key.setdefault((item.scope, str(item.ip)), []).append(item)

    dispositions, by_key = [], {}
    for scope_key in sorted(recording.scopes):
        scope = recording.scopes[scope_key]
        snap_claims = snapshot_run.registry.claims[scope_key]
        for ip in scope.addresses():
            ip_text = str(ip)
            key = (scope_key, ip_text)
            claim = known_run.registry.get(scope_key, ip)
            last = _last_transition(known_run, scope_key, ip_text)
            evs = evidence_by_key.get(key, ())
            exclusive = _exclusive_for(scenario, scope_key, ip)

            basis = [{'origin': 'snapshot', 'tick': scenario.snapshot_tick,
                      'ref': None, 'label': f"主节点快照 @{scenario.snapshot_tick}"}]
            snap_claim = snap_claims.get(ip)
            if snap_claim is not None:
                basis[-1]['ref'] = snap_claim.event
                basis[-1]['state'] = snap_claim.state
                basis[-1]['client'] = snap_claim.client
            if last is not None:
                basis.append({'origin': 'complete_event', 'tick': last.tick,
                              'ref': last.event, 'cause': last.cause,
                              'state': last.after.state if last.after else None,
                              'client': (last.after.client if last.after else
                                         last.before.client if last.before else None),
                              'until': last.after.until if last.after else None})
            for item in evs:
                basis.append({'origin': 'evidence', 'tick': item.tick, 'ref': item.id,
                              'evidence_kind': item.kind, 'complete': item.complete,
                              'client': item.client, 'until': item.until,
                              'source': item.source, 'ref_event': item.ref_event})
            if exclusive is not None:
                basis.append({'origin': 'exclusive_decl', 'tick': exclusive.exclusive_from,
                              'ref': exclusive.notice_id or exclusive.notice,
                              'withdraw_tick': exclusive.withdraw_tick,
                              'notice': exclusive.notice})

            facts = []
            if claim is not None:
                facts.append(_fact('known_ledger', claim.event,
                                   last.tick if last else scenario.cutover_tick,
                                   claim.state, claim.client, claim.until))
            elif last is not None and last.after is None and last.cause in ('release', 'timeout'):
                facts.append(_fact('known_ledger', last.event, last.tick, 'released',
                                   last.before.client if last.before else None, None))
            for item in evs:
                facts.extend(_evidence_facts(item))

            complete_evidence = [item for item in evs if item.complete]
            if complete_evidence:
                # 多条完整记录彼此矛盾时同样冻结，不能静默取最新一条。
                complete_facts = [fact for item in complete_evidence
                                  for fact in _evidence_facts(item)]
                conflicts = _contradiction(complete_facts, scenario.cutover_tick)
            else:
                conflicts = _contradiction(facts, scenario.cutover_tick)

            reasons = []
            if conflicts:
                tier = TIER_CONFLICTED
                reasons.append('evidence_conflict')
            elif complete_evidence:
                authoritative = sorted(complete_evidence, key=lambda item: item.tick)[-1]
                if authoritative.kind == 'release_record':
                    tier = TIER_FREE
                    reasons.append('late_release_record')
                elif authoritative.until is not None and authoritative.until > scenario.cutover_tick:
                    tier = TIER_CONFIRMED
                    reasons.append('binding_proven_by_late_record')
                elif authoritative.until is not None:
                    tier = TIER_FREE
                    reasons.append('proven_lease_expired')
                else:
                    tier = TIER_UNCERTAIN
                    reasons.append('proven_record_without_term')
            elif claim is not None and claim.state == 'bound':
                tier = TIER_CONFIRMED
                reasons.append('complete_prefix_binding')
            elif claim is not None and claim.state == 'held':
                tier = TIER_QUARANTINED
                reasons.append('complete_prefix_quarantine')
            elif any(fact['state'] == 'occupied_hint' for fact in facts):
                tier = TIER_UNCERTAIN
                reasons.append('gap_occupancy_term_unknown')
            elif any(fact['state'] == 'bound' for fact in facts):
                # 只有非完整的带租期片段：租期未经完整记录证实，按存疑保护。
                tier = TIER_UNCERTAIN
                reasons.append('fragment_binding_unverified_term')
            else:
                tier = TIER_FREE

            client = None
            until = None
            claimed_until = None
            if tier == TIER_CONFIRMED:
                if claim is not None and claim.state == 'bound':
                    client, until = claim.client, claim.until
                elif complete_evidence:
                    proven = sorted(complete_evidence, key=lambda item: item.tick)[-1]
                    client, until = proven.client, proven.until
            elif tier == TIER_UNCERTAIN:
                hints = [item for item in evs if item.client]
                if hints:
                    client = hints[-1].client
                elif claim is not None:
                    client = claim.client
                term_bearing = [item for item in evs if item.until is not None]
                if term_bearing:
                    claimed_until = term_bearing[-1].until
            elif tier == TIER_CONFLICTED:
                clients = [fact['client'] for fact in facts if fact.get('client')]
                client = clients[-1] if clients else None

            disposition = Disposition(scope_key, ip_text, tier,
                                      exclusive=exclusive is not None, client=client,
                                      until=until, claimed_until=claimed_until,
                                      reasons=reasons, basis=basis,
                                      conflicts=conflicts or [])
            dispositions.append(disposition)
            by_key[key] = disposition

    evidence_ids = tuple(item.id for item in evidence)
    return Knowledge(watermarks=dict(watermarks), evidence_ids=evidence_ids,
                     known_event_ids=known_ids, known_run=known_run,
                     snapshot_run=snapshot_run, dispositions=dispositions, by_key=by_key)
