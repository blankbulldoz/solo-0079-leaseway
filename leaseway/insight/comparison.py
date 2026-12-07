from collections import Counter

from leaseway.engine.replay import replay
from leaseway.insight.capacity import extrema
from leaseway.insight.causes import (attachment_change, claim_at, claim_index,
                                     pool_change, support)
from leaseway.recording.attachment import resolve
from leaseway.recording.overlay import changed_lines, overlay

MAX_OCCUPANCY = 12
MAX_DEPTH = 6
MAX_ORIGINS = 60
MAX_PATHS = 3
CONFIG_FIELDS = ('kind', 'relay', 'circuit', 'scope', 'effect', 'from_scope', 'to_scope',
                 'from_enabled', 'to_enabled', 'fields')


def _view(transition):
    if transition is None:
        return {'state': 'free', 'client': None, 'until': None,
                'cause': None, 'event': None, 'tick': None}
    after = transition.after
    return {'state': after.state if after else 'free',
            'client': after.client if after else None,
            'until': after.until if after else None,
            'cause': transition.cause, 'event': transition.event,
            'tick': transition.tick}


def _addresses(scope, base_index, cand_index, decisions):
    seen = {ip for key, ip in base_index if key == scope}
    seen |= {ip for key, ip in cand_index if key == scope}
    priority = {str(ip) for ip in (decisions[0].event.ip, decisions[0].ip, decisions[1].ip)
                if ip is not None}
    seen |= priority
    return sorted(seen, key=lambda ip: (ip not in priority, ip))


def _occupancy(scope, before, after, base_index, cand_index):
    rows = []
    for ip in _addresses(scope, base_index, cand_index, (before, after)):
        base = _view(claim_at(base_index, scope, ip, before.event.tick, before.event.seq))
        cand = _view(claim_at(cand_index, scope, ip, before.event.tick, before.event.seq))
        if base == cand:
            continue
        rows.append({'kind': 'occupancy', 'direct': False, 'scope': scope, 'ip': ip,
                     'baseline': base, 'candidate': cand,
                     'sources': [{'side': 'baseline', **base},
                                 {'side': 'candidate', **cand}]})
        if len(rows) >= MAX_OCCUPANCY:
            break
    return rows


def _config_causes(recording, proposed, lines, pool_scopes, scopes, key):
    causes = []
    for scope in sorted(scopes):
        change = pool_change(recording, proposed, scope)
        if change:
            causes.append({'kind': 'pool', 'direct': True, 'support': 'config', **change})
    if key in lines:
        change = attachment_change(recording, proposed, key)
        if change:
            causes.append({'kind': 'attachment', 'direct': True, 'support': 'config',
                           'relay': key[0], 'circuit': key[1], **change})
    return causes


def _direct_of(row):
    return [cause for cause in row['causes'] if cause['direct']]


def _config_public(cause):
    return {field: cause[field] for field in CONFIG_FIELDS if field in cause}


def _config_identity(cause):
    if cause['kind'] == 'attachment':
        return (cause['kind'], cause['relay'], cause['circuit'], cause['effect'],
                cause['from_scope'], cause['to_scope'],
                cause['from_enabled'], cause['to_enabled'])
    return (cause['kind'], cause['scope'], tuple(cause['fields']),
            repr(cause['before']), repr(cause['after']))


def _attestation(recording, event, decision):
    """What the recording itself proves about this source's observed reply."""
    seen = recording.observations.get(event.key)
    if seen is not None:
        if decision is None:
            return 'baseline'
        return 'baseline' if (seen.reply, seen.ip) == (decision.reply, decision.ip) else 'conflicting'
    covered = support(recording, event)['coverage'] == 'covered'
    return 'coverage_only' if covered else 'none'


def _source_link(recording, proposed, line_changes, events, decisions, key, path):
    event = events[key]
    baseline = decisions.get(key)
    base_scope, base_problem = resolve(recording.attachments, event.attachment)
    cand_scope, cand_problem = resolve(proposed.attachments, event.attachment)
    # Coverage says the baseline watched this exchange; a reply observation says
    # what it carried. Without an observation the source stays unproven even
    # when its address change is visible in the baseline ledger.
    support_row = support(recording, event)
    attestation = _attestation(recording, event, baseline)
    change = line_changes.get(event.attachment)
    support_row['scope_changed'] = change is not None and change['from_scope'] != change['to_scope']
    support_row['attestation'] = attestation
    link = {'event': key, 'tick': event.tick, 'client': event.client,
            'kind': event.kind, 'relay': event.attachment[0], 'circuit': event.attachment[1],
            'baseline_scope': base_scope, 'candidate_scope': cand_scope,
            'baseline_problem': base_problem, 'candidate_problem': cand_problem,
            'baseline_reply': ({'reply': baseline.reply, 'ip': baseline.ip}
                               if baseline else None),
            'support': support_row, 'attested': attestation == 'baseline',
            'attestation': attestation,
            'direct': False, 'config': None, 'path': path}
    return link


def _trace(row, rows_by_event, recording, proposed, line_changes, events, decisions):
    links, seen = [], set()

    def visit(key, path):
        if len(path) > MAX_DEPTH or (key, tuple(path)) in seen:
            return
        seen.add((key, tuple(path)))
        chain = path + [key]
        link = _source_link(recording, proposed, line_changes, events, decisions, key, chain)
        child = rows_by_event.get(key)
        direct = _direct_of(child) if child else []
        if direct:
            link['direct'] = True
            link['config'] = [_config_public(cause) for cause in direct]
            links.append(link)
            return
        links.append(link)
        if not child:
            link['attribution'] = 'outside_recording'
            return
        if not child['source_events']:
            link['attribution'] = 'unresolved'
            return
        for source in child['source_events']:
            visit(source, chain)

    for source in row['source_events']:
        visit(source, [row['event']])

    # One row per source event; keep the shortest chain and list alternates.
    grouped = {}
    for link in links:
        current = grouped.get(link['event'])
        if current is None:
            link['paths'] = [link['path']]
            grouped[link['event']] = link
            continue
        if len(link['path']) < len(current['paths'][0]):
            link['paths'] = [*current['paths'], link['path']]
            grouped[link['event']] = link
        elif len(current['paths']) < MAX_PATHS:
            current['paths'].append(link['path'])
    result = [grouped[key] for key in sorted(grouped)]
    return result[:MAX_ORIGINS]


def _roots(rows):
    roots = {}
    for row in rows:
        for cause in _direct_of(row):
            identity = _config_identity(cause)
            if identity not in roots:
                roots[identity] = {**cause, 'affected': []}
            roots[identity]['affected'].append(row['event'])
    return list(roots.values())


def compare(recording, patch):
    proposed, normalized = overlay(recording, patch)
    old, new = replay(recording), replay(proposed)
    base_index, cand_index = claim_index(old), claim_index(new)
    events = {event.key: event for event in recording.events}
    lines = changed_lines(normalized)
    line_changes = {key: attachment_change(recording, proposed, key) for key in lines}
    pool_scopes = {normalized['scope']} if 'scope' in normalized else set()

    rows = []
    for before, after in zip(old.decisions, new.decisions, strict=True):
        if before == after:
            continue
        if (before.reply, before.ip) != (after.reply, after.ip):
            kind = 'reply'
        elif before.effect() != after.effect():
            kind = 'lease'
        else:
            kind = 'reason'
        causes = _config_causes(recording, proposed, lines, pool_scopes,
                                {scope for scope in (before.scope, after.scope) if scope},
                                before.event.attachment)
        own = line_changes.get(before.event.attachment)
        # Addresses in the scope this line moved from or to follow the line edit
        # itself. Other scopes are explained by occupancy carried by the change.
        skip = {own['from_scope'], own['to_scope']} if own and own['from_scope'] != own['to_scope'] else set()
        scopes = {scope for scope in (before.scope, after.scope) if scope} - skip
        for scope in sorted(scopes):
            causes.extend(_occupancy(scope, before, after, base_index, cand_index))
        rows.append({'event': before.event.key, 'tick': before.event.tick, 'kind': kind,
                     'scope_changed': before.scope != after.scope,
                     'before': before.as_dict(), 'after': after.as_dict(),
                     'causes': causes,
                     'source_events': sorted({source['event'] for cause in causes
                                              if cause['kind'] == 'occupancy'
                                              for source in cause['sources']
                                              if source['event']})})

    rows_by_event = {row['event']: row for row in rows}
    decisions = {decision.event.key: decision for decision in old.decisions}
    support_counts = Counter()
    for row in rows:
        row['origins'] = _trace(row, rows_by_event, recording, proposed,
                                line_changes, events, decisions)
        for origin in row['origins']:
            support_counts[origin['support']['attestation']] += 1
            if origin.get('attribution'):
                support_counts[origin['attribution']] += 1
            if origin['direct']:
                support_counts['rooted'] += 1
            support_counts['origins'] += 1

    return {'patch': normalized, 'count': dict(Counter(row['kind'] for row in rows)),
            'differences': rows, 'baseline': extrema(old.timeline),
            'candidate': extrema(new.timeline),
            'roots': _roots(rows), 'support': dict(support_counts)}
