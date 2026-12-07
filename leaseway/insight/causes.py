from bisect import bisect_left


def position_of(run):
    return {event.key: event.position for event in run.recording.events}


def claim_index(run):
    """Per address, ordered state entries usable as 'claim just before (tick,seq)'."""
    index = {}
    positions = position_of(run)
    for row in run.registry.journal:
        order = -1 if row.cause == 'timeout' else positions[row.event][1]
        index.setdefault((row.scope, row.ip), []).append((row.tick, order, row))
    for entries in index.values():
        entries.sort(key=lambda item: (item[0], item[1]))
    return index


def claim_at(index, scope, ip, tick, seq):
    entries = index.get((scope, str(ip)))
    if not entries:
        return None
    slot = bisect_left(entries, (tick, seq))
    return entries[slot - 1][2] if slot else None


def support(recording, event):
    spans = sorted(window for window in recording.windows
                   if window.attachment == event.attachment)
    covered = any(span.start <= event.tick < span.end for span in spans)
    seen = recording.observations.get(event.key)
    return {'relay': event.attachment[0], 'circuit': event.attachment[1],
            'tick': event.tick,
            'coverage': 'observed' if seen else 'covered' if covered else 'outside',
            'observation': seen.as_dict() if seen else None}


def attachment_change(recording, proposed, key):
    before = recording.attachments.get(key)
    after = proposed.attachments.get(key)
    if before is None or after is None or before == after:
        return None
    change = {'from_scope': before.scope, 'to_scope': after.scope,
              'from_enabled': before.enabled, 'to_enabled': after.enabled}
    if before.scope != after.scope:
        change['effect'] = 'scope'
    elif before.enabled != after.enabled:
        change['effect'] = 'enable' if after.enabled else 'disable'
    else:
        return None
    return change


def pool_change(recording, proposed, scope):
    before, after = recording.scopes.get(scope), proposed.scopes.get(scope)
    if before is None or after is None:
        return None
    fields = [field for field in ('ranges', 'reserved', 'lease_ticks', 'offer_ticks', 'hold_ticks')
              if before.as_dict()[field] != after.as_dict()[field]]
    return None if not fields else {
        'scope': scope, 'fields': fields,
        'before': {field: before.as_dict()[field] for field in fields},
        'after': {field: after.as_dict()[field] for field in fields},
    }
