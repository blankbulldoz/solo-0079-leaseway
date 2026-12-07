"""交割后备节点实际服务工况的确定性执行器。

策略约定（离线演练口径，报告中随结果给出原因码）：

- ``confirmed``：完整快照/水位记录或完整绑定凭据可证明且租期覆盖当前刻度，
  续租、重选都续用原地址；
- ``uncertain``：地址可能被旧节点在缺口期续期、但备节点没有最终租期证据。
  该地址对其他终端一律不分配；若持有线索的原终端本人来续租/重选，
  备节点可在同一地址上重新签发完整租期并转为备节点确认；
- ``conflicted``：仅有证据互相冲突且无完整记录仲裁，地址冻结，任何请求
  都得到明确原因的 NAK；
- 独占段声明范围内的空闲地址与普通动态地址一样可分配，选择时按池内顺序
  落到该段并打上 ``exclusive`` 标记。
"""

from dataclasses import dataclass

from leaseway.recording.attachment import resolve

from leaseway.drill.scenario import (
    TIER_CONFIRMED, TIER_CONFLICTED, TIER_FREE, TIER_QUARANTINED, TIER_UNCERTAIN,
)


@dataclass
class RuntimeBind:
    client: str
    until: int
    origin: str
    source_event: str | None


@dataclass
class RuntimeOffer:
    client: str
    until: int


@dataclass
class RuntimeHeld:
    client: str | None
    until: int


class DrillExecutor:
    def __init__(self, scenario, knowledge):
        self.scenario = scenario
        self.knowledge = knowledge
        self.recording = scenario.recording
        self.binds = {}
        self.offers = {}
        self.held = {}
        self.blocks = {}
        self.journal = []
        self.decisions = []
        self._seed()

    def _key(self, scope, ip):
        return scope, str(ip)

    def _seed(self):
        for disposition in self.knowledge.dispositions:
            key = self._key(disposition.scope, disposition.ip)
            if disposition.tier == TIER_CONFIRMED and disposition.client and disposition.until:
                source = None
                for basis in reversed(disposition.basis):
                    if basis.get('origin') in ('complete_event', 'evidence') and basis.get('ref'):
                        source = basis['ref']
                        break
                self.binds[key] = RuntimeBind(disposition.client, disposition.until,
                                              'evidenced', source)
            elif disposition.tier == TIER_QUARANTINED:
                claim = self.knowledge.known_run.registry.get(disposition.scope,
                                                              disposition.ip)
                until = claim.until if claim is not None else self.scenario.cutover_tick + 1
                self.held[key] = RuntimeHeld(disposition.client, until)
            elif disposition.tier in (TIER_UNCERTAIN, TIER_CONFLICTED):
                self.blocks[key] = disposition

    def _log(self, tick, scope, ip, cause, event, before=None, after=None):
        self.journal.append({'tick': tick, 'scope': scope, 'ip': str(ip), 'cause': cause,
                             'event': event, 'before': before, 'after': after})

    def expire(self, tick):
        for key in list(self.binds):
            bind = self.binds[key]
            if bind.until <= tick:
                self._log(tick, key[0], key[1], 'timeout', bind.source_event or 'clock',
                          after={'client': bind.client, 'until': bind.until})
                del self.binds[key]
        for key in list(self.offers):
            offer = self.offers[key]
            if offer.until <= tick:
                self._log(tick, key[0], key[1], 'offer_timeout', None,
                          after={'client': offer.client, 'until': offer.until})
                del self.offers[key]
        for key in list(self.held):
            held = self.held[key]
            if held.until <= tick:
                self._log(tick, key[0], key[1], 'hold_end', None,
                          after={'client': held.client, 'until': held.until})
                del self.held[key]

    def _pool_tag(self, scope_key, ip):
        disposition = self.knowledge.get(scope_key, ip)
        if disposition is not None and disposition.exclusive:
            return 'exclusive'
        for item in self.scenario.exclusive:
            if item.scope == scope_key and item.contains(ip):
                return 'exclusive'
        return 'shared'

    def _anchors(self, scope_key, event, ip=None):
        anchors = [{'kind': 'tick', 'scope': scope_key, 'tick': event.tick,
                    'event': event.key}]
        if ip is not None:
            anchors.append({'kind': 'address', 'scope': scope_key, 'ip': str(ip)})
        return anchors

    def _decision(self, event, scope_key, reply, ip, reason, until=None,
                  lease_effect=None, tier=None, pool=None, anchors=None):
        knowledge_tier = None
        if scope_key is not None and ip is not None:
            disposition = self.knowledge.get(scope_key, ip)
            if disposition is not None:
                knowledge_tier = disposition.tier
        row = {'event': event.as_dict(), 'scope': scope_key, 'reply': reply,
               'ip': str(ip) if ip is not None else None, 'reason': reason,
               'until': until, 'lease_effect': lease_effect,
               'tier': tier, 'knowledge_tier': knowledge_tier, 'pool': pool,
               'anchors': anchors or self._anchors(scope_key or '', event, ip)}
        self.decisions.append(row)
        return row

    def _owned_ip(self, scope_key, client):
        for (scope, ip), bind in self.binds.items():
            if scope == scope_key and bind.client == client:
                return ip, bind
        return None, None

    def choose(self, scope, event):
        scope_key = scope.key
        client = event.client
        owned_ip, bind = self._owned_ip(scope_key, client)
        if owned_ip is not None:
            return owned_ip, 'existing', bind.until, 'bind'
        reserved = scope.reservation_for(client)
        if reserved is not None:
            key = self._key(scope_key, reserved)
            if key in self.binds or key in self.offers or key in self.held or key in self.blocks:
                return None, 'reservation_unavailable', None, None
            return reserved, 'reservation', event.tick + scope.offer_ticks, 'offer'
        for ip in scope.addresses():
            if ip in scope.reserved:
                continue
            key = self._key(scope_key, ip)
            if key in self.binds or key in self.offers or key in self.held or key in self.blocks:
                continue
            reason = 'exclusive_dynamic' if self._pool_tag(scope_key, ip) == 'exclusive' else 'dynamic'
            return ip, reason, event.tick + scope.offer_ticks, 'offer'
        return None, 'exhausted', None, None

    def _discover(self, event, scope):
        ip, reason, until, kind = self.choose(scope, event)
        if ip is None:
            return self._decision(event, scope.key, None, None, reason)
        key = self._key(scope.key, ip)
        pool = self._pool_tag(scope.key, ip)
        if kind == 'bind':
            return self._decision(event, scope.key, 'offer', ip, reason, until,
                                  tier=TIER_CONFIRMED, pool=pool)
        self.offers[key] = RuntimeOffer(event.client, until)
        self._log(event.tick, scope.key, ip, 'discover', event.key,
                  after={'client': event.client, 'until': until})
        tier = self.knowledge.get(scope.key, ip).tier if self.knowledge.get(scope.key, ip) else TIER_FREE
        return self._decision(event, scope.key, 'offer', ip, reason, until, 'offered',
                              tier=tier, pool=pool)

    def _self_rebind(self, event, scope, disposition):
        """存疑地址的原终端本人请求：原地续用并由备节点签发完整租期。"""
        ip = event.ip
        until = event.tick + scope.lease_ticks
        key = self._key(scope.key, ip)
        self.blocks.pop(key, None)
        self.binds[key] = RuntimeBind(event.client, until, 'standby_self_rebind', event.key)
        self._log(event.tick, scope.key, ip, 'doubt_self_renewed', event.key,
                  before={'tier': disposition.tier, 'client': disposition.client},
                  after={'client': event.client, 'until': until})
        reason = 'doubt_self_renewed' if event.kind == 'renew' else 'doubt_self_rebound'
        return self._decision(event, scope.key, 'ack', ip, reason, until, 'bound',
                              tier=TIER_CONFIRMED, pool=self._pool_tag(scope.key, ip))

    def _handle(self, event):
        scope_key, error = resolve(self.recording.attachments, event.attachment)
        if error:
            return self._decision(event, None, None, None, error)
        scope = self.recording.scopes[scope_key]
        if event.kind == 'discover':
            return self._discover(event, scope)

        ip = event.ip
        key = self._key(scope_key, ip)
        pool = self._pool_tag(scope_key, ip)
        disposition = self.blocks.get(key)
        bind = self.binds.get(key)
        offer = self.offers.get(key)
        held = self.held.get(key)
        negative = 'nak' if event.kind in ('select', 'renew') else None

        if not scope.eligible(ip):
            return self._decision(event, scope_key, negative, ip, 'outside_pool', pool=pool)

        if event.kind == 'renew':
            if bind is not None and bind.client == event.client:
                until = event.tick + scope.lease_ticks
                self.binds[key] = RuntimeBind(event.client, until, 'standby_renew', event.key)
                self._log(event.tick, scope_key, ip, 'renew', event.key,
                          after={'client': event.client, 'until': until})
                return self._decision(event, scope_key, 'ack', ip, 'renewed', until, 'bound',
                                      tier=TIER_CONFIRMED, pool=pool)
            if disposition is not None and disposition.tier == TIER_UNCERTAIN \
                    and disposition.client == event.client:
                return self._self_rebind(event, scope, disposition)
            if disposition is not None and disposition.tier == TIER_CONFLICTED:
                return self._decision(event, scope_key, 'nak', ip, 'conflicted_occupancy',
                                      tier=TIER_CONFLICTED, pool=pool)
            if disposition is not None and disposition.tier == TIER_UNCERTAIN:
                return self._decision(event, scope_key, 'nak', ip, 'uncertain_occupancy',
                                      tier=TIER_UNCERTAIN, pool=pool)
            if held is not None:
                return self._decision(event, scope_key, 'nak', ip, 'quarantined',
                                      tier=TIER_QUARANTINED, pool=pool)
            return self._decision(event, scope_key, 'nak', ip, 'no_matching_claim', pool=pool)

        if event.kind == 'select':
            if bind is not None and bind.client == event.client:
                return self._decision(event, scope_key, 'ack', ip, 'already_bound',
                                       bind.until, 'bound', tier=TIER_CONFIRMED, pool=pool)
            if offer is not None and offer.client == event.client:
                until = event.tick + scope.lease_ticks
                del self.offers[key]
                self.binds[key] = RuntimeBind(event.client, until, 'standby_select', event.key)
                self._log(event.tick, scope_key, ip, 'select', event.key,
                          before={'state': 'offered', 'until': offer.until},
                          after={'client': event.client, 'until': until})
                return self._decision(event, scope_key, 'ack', ip, 'selected', until, 'bound',
                                      tier=TIER_CONFIRMED, pool=pool)
            if disposition is not None and disposition.tier == TIER_UNCERTAIN \
                    and disposition.client == event.client:
                return self._self_rebind(event, scope, disposition)
            if disposition is not None and disposition.tier == TIER_CONFLICTED:
                return self._decision(event, scope_key, 'nak', ip, 'conflicted_occupancy',
                                      tier=TIER_CONFLICTED, pool=pool)
            if disposition is not None and disposition.tier == TIER_UNCERTAIN:
                return self._decision(event, scope_key, 'nak', ip, 'uncertain_occupancy',
                                      tier=TIER_UNCERTAIN, pool=pool)
            if held is not None:
                return self._decision(event, scope_key, 'nak', ip, 'quarantined',
                                      tier=TIER_QUARANTINED, pool=pool)
            return self._decision(event, scope_key, 'nak', ip, 'no_matching_claim', pool=pool)

        if event.kind == 'release':
            if bind is not None and bind.client == event.client:
                del self.binds[key]
                self._log(event.tick, scope_key, ip, 'release', event.key,
                          before={'client': bind.client, 'until': bind.until})
                return self._decision(event, scope_key, None, ip, 'released',
                                      lease_effect='released', tier=TIER_FREE, pool=pool)
            if disposition is not None and disposition.tier == TIER_UNCERTAIN \
                    and disposition.client == event.client:
                self.blocks.pop(key, None)
                self._log(event.tick, scope_key, ip, 'release_doubt', event.key,
                          before={'tier': TIER_UNCERTAIN, 'client': disposition.client})
                return self._decision(event, scope_key, None, ip, 'released',
                                      lease_effect='released', tier=TIER_FREE, pool=pool)
            return self._decision(event, scope_key, None, ip, 'no_matching_claim', pool=pool)

        if event.kind == 'decline':
            if (offer is not None and offer.client == event.client) or \
               (bind is not None and bind.client == event.client):
                until = event.tick + scope.hold_ticks
                if key in self.offers:
                    del self.offers[key]
                if key in self.binds:
                    del self.binds[key]
                self.held[key] = RuntimeHeld(event.client, until)
                self._log(event.tick, scope_key, ip, 'decline', event.key,
                          after={'client': event.client, 'until': until})
                return self._decision(event, scope_key, None, ip, 'quarantined', until,
                                      'held', tier=TIER_QUARANTINED, pool=pool)
            return self._decision(event, scope_key, None, ip, 'no_matching_claim', pool=pool)

        return self._decision(event, scope_key, negative, ip, 'unsupported_kind')

    def run(self):
        current_tick = None
        for event in self.scenario.workload:
            if current_tick is None or event.tick != current_tick:
                self.expire(event.tick)
                current_tick = event.tick
            self._handle(event)
        return self.decisions
