"""Comparison and invariant checks for the Leaseway acceptance suite.

Findings are ordered so the first entry is the first divergence a reviewer
would see when walking frames and then addresses.  Every finding carries a
stable JSON path that can be used to reproduce the case.
"""
from __future__ import annotations

MAX_FINDINGS = 40


def _walk(path, expected, observed, findings, kind=None):
    if len(findings) >= MAX_FINDINGS:
        return
    if type(expected) is not type(observed):
        if not (isinstance(expected, (int, float)) and isinstance(observed, (int, float))):
            findings.append({'path': path, 'kind': kind or 'type',
                             'expected': expected, 'observed': observed})
            return
    if isinstance(expected, dict):
        missing = sorted(set(expected) - set(observed))
        extra = sorted(set(observed) - set(expected))
        if missing or extra:
            findings.append({'path': path, 'kind': kind or 'shape',
                             'expected': {'missing_in_observed': missing,
                                          'extra_in_observed': extra},
                             'observed': {}})
        for name in sorted(set(expected) & set(observed)):
            _walk(f'{path}.{name}', expected[name], observed[name], findings, kind)
        return
    if isinstance(expected, list):
        if len(expected) != len(observed):
            findings.append({'path': path, 'kind': kind or 'length',
                             'expected': len(expected), 'observed': len(observed)})
        for index, (left, right) in enumerate(zip(expected, observed)):
            _walk(f'{path}[{index}]', left, right, findings, kind)
        return
    if expected != observed:
        findings.append({'path': path, 'kind': kind or 'value',
                         'expected': expected, 'observed': observed})


def compare_active(path, expected, observed, findings):
    """Compare active rows by address so an owner swap is named precisely."""
    if not isinstance(observed, list):
        findings.append({'path': path, 'kind': 'shape', 'expected': 'list',
                         'observed': observed})
        return
    left = {row.get('ip'): row for row in expected}
    right = {row.get('ip'): row for row in observed}
    for ip in sorted(set(left) | set(right)):
        if ip not in right:
            findings.append({'path': f'{path}[ip={ip}]', 'kind': 'address-missing',
                             'expected': left[ip], 'observed': None})
            continue
        if ip not in left:
            findings.append({'path': f'{path}[ip={ip}]', 'kind': 'address-extra',
                             'expected': None, 'observed': right[ip]})
            continue
        before, after = left[ip], right[ip]
        lease_fields = ('state', 'until', 'event', 'reserved')
        if all(before.get(name) == after.get(name) for name in lease_fields):
            if before.get('client') != after.get('client'):
                findings.append({'path': f'{path}[ip={ip}]', 'kind': 'owner',
                                 'expected': {'client': before.get('client')},
                                 'observed': {'client': after.get('client')},
                                 'detail': f'{ip} 的租约状态和到期相同，但所有者不同'})
            continue
        findings.append({'path': f'{path}[ip={ip}]', 'kind': 'lease-state',
                         'expected': before, 'observed': after})
    if len(findings) >= MAX_FINDINGS:
        return
    if len(left) != len(right):
        findings.append({'path': f'{path}.count', 'kind': 'total',
                         'expected': len(left), 'observed': len(right)})


def compare_transitions(path, expected, observed, findings):
    """Compare address histories, calling out owner drift on the same boundary."""
    if not isinstance(observed, list):
        findings.append({'path': path, 'kind': 'shape', 'expected': 'list',
                         'observed': observed})
        return
    if len(expected) != len(observed):
        findings.append({'path': path, 'kind': 'length',
                         'expected': len(expected), 'observed': len(observed)})
    for index, (before, after) in enumerate(zip(expected, observed)):
        row_path = f'{path}[{index}]'
        for name in ('tick', 'cause', 'event'):
            if before.get(name) != after.get(name):
                findings.append({'path': f'{row_path}.{name}', 'kind': 'boundary',
                                 'expected': before.get(name), 'observed': after.get(name)})
        for side in ('before', 'after'):
            left, right = before.get(side), after.get(side)
            if left == right:
                continue
            if isinstance(left, dict) and isinstance(right, dict):
                if all(left.get(name) == right.get(name)
                       for name in ('state', 'until', 'event')):
                    if left.get('client') != right.get('client'):
                        findings.append({'path': f'{row_path}.{side}', 'kind': 'owner',
                                         'expected': {'client': left.get('client')},
                                        'observed': {'client': right.get('client')}})
                        continue
                _walk(f'{row_path}.{side}', left, right, findings)
            else:
                findings.append({'path': f'{row_path}.{side}', 'kind': 'state',
                                 'expected': left, 'observed': right})
        if len(findings) >= MAX_FINDINGS:
            return


def compare_bundle(expected, observed):
    """Compare a whole observation bundle against the independent oracle."""
    findings = []
    summary = ('caption', 'horizon', 'event_count', 'scopes')
    _walk('board', {name: expected['board'][name] for name in summary},
          {name: observed['board'].get(name) for name in summary}, findings)
    _walk('board.decisions', expected['board']['decisions'],
          observed['board'].get('decisions'), findings)
    _walk('board.timeline', expected['board']['timeline'],
          observed['board'].get('timeline'), findings)
    _walk('board.extrema', expected['board']['extrema'],
          observed['board'].get('extrema'), findings)
    _walk('board.moves', expected['board']['moves'],
          observed['board'].get('moves'), findings)
    for scope in sorted(expected['frames']):
        for tick, frame_expected in sorted(expected['frames'][scope].items()):
            frame_observed = observed['frames'].get(scope, {}).get(tick)
            path = f'frames.{scope}.t{tick}'
            if frame_observed is None:
                findings.append({'path': path, 'kind': 'missing', 'expected': True,
                                 'observed': None})
                continue
            _walk(f'{path}.scope', frame_expected['scope'], frame_observed.get('scope'),
                  findings)
            _walk(f'{path}.capacity', frame_expected['capacity'],
                  frame_observed.get('capacity'), findings)
            compare_active(f'{path}.active', frame_expected['active'],
                           frame_observed.get('active'), findings)
            _walk(f'{path}.exchanges', frame_expected['exchanges'],
                  frame_observed.get('exchanges'), findings)
    for scope, ip in sorted(expected['addresses']):
        history_observed = observed['addresses'].get(scope, {}).get(ip)
        path = f'addresses.{scope}.{ip}'
        if history_observed is None:
            findings.append({'path': path, 'kind': 'missing', 'expected': True,
                             'observed': None})
            continue
        for name in ('scope', 'ip', 'eligible', 'reserved', 'current'):
            _walk(f'{path}.{name}', expected['addresses'][(scope, ip)][name],
                  history_observed.get(name), findings)
        compare_transitions(f'{path}.transitions',
                            expected['addresses'][(scope, ip)]['transitions'],
                            history_observed.get('transitions', []), findings)
    _walk('relays', expected['relays'], observed.get('relays'), findings)
    _walk('evidence.summary', expected['evidence']['summary'],
          (observed.get('evidence') or {}).get('summary'), findings)
    _walk('evidence.rows', expected['evidence']['rows'],
          (observed.get('evidence') or {}).get('rows'), findings)
    return findings[:MAX_FINDINGS]


def totals(observed):
    """Totals a broken replay can still get right: ACK count and held counts."""
    board = observed['board']
    ack = sum(1 for row in board.get('decisions', []) if row.get('reply') == 'ack')
    per_tick = {}
    for scope, frames in observed['frames'].items():
        for tick, frame in frames.items():
            capacity = frame.get('capacity') or {}
            per_tick[f'{scope}.t{tick}'] = {
                'bound': capacity.get('bound'),
                'offered': capacity.get('offered'),
                'held': capacity.get('held'),
                'active': len(frame.get('active') or []),
            }
    return {'ack_count': ack, 'per_frame': per_tick}


def totals_equal(expected_totals, observed_totals):
    return expected_totals == observed_totals


def no_op_samples(expected, observed):
    """Verify exchanges that intentionally change no state keep their deadline.

    These are normal events: a repeated discover reuses the live offer and a
    repeated select on a bound address ACKs, neither of which may extend the
    claim.  The address history must show no new transition for that event and
    the original timeout must still happen at the original tick.
    """
    rows = []
    decisions = expected['board']['decisions']
    leases = {}
    for decision in decisions:
        event = decision['event']
        ip = decision.get('ip')
        if decision.get('reply') not in ('offer', 'ack') or not ip:
            continue
        if decision.get('lease_effect') is not None:
            leases[ip] = {
                'event': event['id'], 'tick': event['tick'], 'ip': ip,
                'until': decision.get('until'), 'reason': decision.get('reason'),
            }
            continue
        if decision.get('reason') not in ('existing', 'already_bound'):
            continue
        row = {'event': event['id'], 'tick': event['tick'], 'kind': event['kind'],
               'ip': ip, 'reason': decision.get('reason'),
               'observed_until': decision.get('until')}
        original = leases.get(ip)
        if not original:
            row['status'] = 'no-prior-claim'
            rows.append(row)
            continue
        history = expected['addresses'].get((decision['scope'], ip), {})
        changes = [item for item in history.get('transitions', [])
                   if item.get('event') == event['id']]
        row['state_changes'] = len(changes)
        row['original_until'] = original['until']
        row['deadline_preserved'] = decision.get('until') == original['until']
        later = [item for item in history.get('transitions', [])
                 if item.get('cause') == 'timeout' and item.get('tick') == original['until']]
        row['expired_at_original_tick'] = bool(later)
        row['status'] = 'ok' if (not changes and row['deadline_preserved']
                                 and row['expired_at_original_tick']) else 'violated'
        rows.append(row)
    # Observed side must agree on the decision deadline for the same event.
    observed_decisions = {row['event']['id']: row
                          for row in observed['board'].get('decisions', [])}
    for row in rows:
        seen = observed_decisions.get(row['event'])
        row['http_until'] = seen.get('until') if seen else None
        row['http_agrees'] = seen is not None and seen.get('until') == row['observed_until']
        if not row['http_agrees'] and row['status'] == 'ok':
            # The HTTP replay extended a deadline that should not have moved.
            row['status'] = 'violated'
    return rows


def overlap_samples(expected, observed):
    """Old-scope overlaps that must pass: both addresses stay owned."""
    rows = []
    for move in expected['board']['moves']:
        if move.get('old_ip') is None:
            continue
        tick = move['tick']
        old = expected['frames'][move['from']].get(tick, {})
        new = expected['frames'][move['to']].get(tick, {})
        old_owner = next((row for row in old.get('active', [])
                          if row['ip'] == move['old_ip']), None)
        new_owner = next((row for row in new.get('active', [])
                          if row['ip'] == move['new_ip']), None)
        rows.append({
            'event': move['event'], 'tick': tick, 'client': move['client'],
            'from': move['from'], 'to': move['to'],
            'old_ip': move['old_ip'], 'old_owner': old_owner.get('client') if old_owner else None,
            'old_until': old_owner.get('until') if old_owner else None,
            'new_ip': move['new_ip'], 'new_owner': new_owner.get('client') if new_owner else None,
            'new_until': new_owner.get('until') if new_owner else None,
            'overlap_until': move.get('overlap_until'),
            'preserved': bool(old_owner and new_owner
                              and old_owner.get('client') == move['client']
                              and new_owner.get('client') == move['client']
                              and old_owner.get('until') == move.get('overlap_until')),
        })
    return rows
