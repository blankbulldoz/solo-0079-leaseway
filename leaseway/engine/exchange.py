from leaseway.engine.leases import Claim
from leaseway.engine.replies import Decision
from leaseway.engine.selection import offer_address
from leaseway.recording.attachment import resolve


def discover(event, scope, registry):
    ip, reason = offer_address(scope, registry, event.client)
    if ip is None:
        return Decision(event, scope.key, None, None, reason)
    claim = registry.get(scope.key, ip)
    effect = None
    if claim is None:
        claim = Claim('offered', event.client, event.tick + scope.offer_ticks, event.key)
        registry.put(event.tick, scope.key, ip, claim, 'discover', event.key)
        effect = 'offered'
    return Decision(event, scope.key, 'offer', str(ip), reason, claim.until, effect)


def apply_exchange(recording, registry, event):
    key, error = resolve(recording.attachments, event.attachment)
    if error:
        return Decision(event, None, None, None, error)
    scope = recording.scopes[key]
    if event.kind == 'discover':
        return discover(event, scope, registry)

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
        case _:
            bound = Claim('bound', event.client, event.tick + scope.lease_ticks, event.key)
            registry.put(event.tick, key, ip, bound, event.kind, event.key)
            reason = 'selected' if event.kind == 'select' else 'renewed'
            return Decision(event, key, 'ack', str(ip), reason, bound.until, 'bound')
