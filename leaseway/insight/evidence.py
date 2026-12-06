from bisect import bisect_right
from collections import Counter, defaultdict

from leaseway.insight.matching import analyse, left_state, right_state


def coverage(windows):
    merged = defaultdict(list)
    for window in windows:
        spans = merged[window.attachment]
        if spans and window.start <= spans[-1][1]:
            start, end = spans[-1]
            spans[-1] = start, max(end, window.end)
        else:
            spans.append((window.start, window.end))
    return merged


def is_covered(spans_by_key, event, horizon):
    spans = spans_by_key.get(event.attachment, ())
    index = bisect_right(spans, (event.tick, horizon + 1)) - 1
    return index >= 0 and event.tick < spans[index][1]


def compatible(capture, decision):
    """Whether a batch reply could belong to the expected exchange.

    Missing address or client identity imposes no constraint; the reply type
    and attachment always do.
    """
    event = decision.event
    if capture.attachment != event.attachment:
        return False
    if not capture.start <= event.tick <= capture.end:
        return False
    if capture.reply != decision.reply:
        return False
    if capture.ip is not None and capture.ip != decision.ip:
        return False
    if capture.client is not None and capture.client != event.client:
        return False
    return True


def batch_report(run):
    """Pair batch replies with expected exchanges on each relay line.

    Event-keyed observations are assigned first and occupy their exchange;
    batch replies only compete for the remaining expected exchanges.  Replies
    and exchanges pair one-to-one, and missing address or client identity is
    simply an unconstrained field.  A maximum pairing is computed per relay
    line and the alternating reachability of that graph decides every
    exchange:

    * ``confirmed`` -- matched in every maximum pairing,
    * ``possible``  -- compatible, but some maximum pairing leaves it unmatched,
    * ``no_evidence`` -- no compatible capture.

    A capture compatible with nothing is ``unpaired``.  Captures and lines are
    labelled deterministically from their content, so shuffling input order
    cannot change any verdict.
    """
    captures = sorted(run.recording.captures, key=lambda item: item.sort_key)
    labels = ['b%02d' % (index + 1) for index in range(len(captures))]
    free = [decision for decision in run.decisions
            if decision.reply is not None and decision.event.key not in run.recording.observations]
    adjacency = [[] for _ in captures]
    compatible_exchanges = [[] for _ in captures]
    exchange_edges = {}
    for right, decision in enumerate(free):
        exchange_edges[decision.event.key] = right
        for left, capture in enumerate(captures):
            if compatible(capture, decision):
                adjacency[left].append(right)
                compatible_exchanges[left].append(decision.event.key)
    result = analyse(adjacency, len(free))
    exchange_state = {}
    for right, decision in enumerate(free):
        exchange_state[decision.event.key] = right_state(result, right)

    capture_rows = []
    counts = Counter()
    for left, capture in enumerate(captures):
        status = left_state(result, left)
        counts[status] += 1
        capture_rows.append({
            **capture.as_dict(), 'batch': labels[left], 'status': status,
            'compatible': compatible_exchanges[left],
            'compatible_count': len(compatible_exchanges[left]),
        })

    lines = sorted({capture.attachment for capture in captures})
    summaries = []
    for key in lines:
        line_free = [decision for decision in free if decision.event.attachment == key]
        matched = sum(1 for decision in line_free
                       if result['pair_right'][exchange_edges[decision.event.key]] != -1)
        line_states = Counter(exchange_state[decision.event.key] for decision in line_free)
        line_captures = Counter(row['status'] for row in capture_rows
                                if row['relay'] == key[0] and row['circuit'] == key[1])
        summaries.append({
            'relay': key[0], 'circuit': key[1],
            'captures': sum(line_captures.values()),
            'exchanges': len(line_free),
            'confirmed': line_states['confirmed'],
            'possible': line_states['possible'],
            'unpaired_replies': line_captures['unpaired'],
            'shortfall': len(line_free) - matched,
        })
    return {'summary': dict(counts), 'rows': capture_rows, 'lines': summaries,
            'exchanges': exchange_state, 'shortfall': sum(item['shortfall'] for item in summaries)}


def listening_report(run):
    spans_by_key = coverage(run.recording.windows)
    horizon = run.recording.horizon
    batches = batch_report(run) if run.recording.captures else None
    verdicts = batches['exchanges'] if batches else {}
    candidates = {}
    if batches:
        for row in batches['rows']:
            for event in row['compatible']:
                candidates.setdefault(event, []).append(row['batch'])
    rows, counts = [], Counter()
    for decision in run.decisions:
        event = decision.event
        covered = is_covered(spans_by_key, event, horizon)
        seen = run.recording.observations.get(event.key)
        via = None
        if seen:
            via = 'observation'
            if not decision.reply:
                status = 'unexpected'
            elif (seen.reply, seen.ip) == (decision.reply, decision.ip):
                status = 'confirmed'
            else:
                status = 'different'
        elif decision.reply is None:
            status = 'no_reply'
        elif batches and event.key in verdicts:
            via = 'batch'
            verdict = verdicts[event.key]
            if verdict == 'confirmed':
                status = 'confirmed'
            elif verdict == 'possible':
                status = 'possible'
            elif covered:
                status = 'missing'
            else:
                status = 'unknown'
        else:
            status = 'missing' if covered else 'unknown'
        counts[status] += 1
        rows.append({'event': event.key, 'tick': event.tick, 'seq': event.seq,
                     'relay': event.attachment[0], 'circuit': event.attachment[1],
                     'expected': decision.reply, 'ip': decision.ip, 'covered': covered,
                     'observed': seen.as_dict() if seen else None, 'status': status,
                     'via': via, 'candidates': candidates.get(event.key, [])})
    report = {'summary': dict(counts), 'rows': rows}
    if batches:
        report['summary'].update({'unpaired': batches['summary'].get('unpaired', 0),
                                  'shortfall': batches['shortfall']})
        report['shortfall'] = batches['shortfall']
        report['captures'] = batches['rows']
        report['lines'] = batches['lines']
    return report
