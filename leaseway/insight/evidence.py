from bisect import bisect_right
from collections import Counter, defaultdict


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


def listening_report(run):
    spans_by_key = coverage(run.recording.windows)
    rows, counts = [], Counter()
    for decision in run.decisions:
        event = decision.event
        spans = spans_by_key.get(event.attachment, ())
        index = bisect_right(spans, (event.tick, run.recording.horizon + 1)) - 1
        covered = index >= 0 and event.tick < spans[index][1]
        seen = run.recording.observations.get(event.key)
        if seen:
            if not decision.reply:
                status = 'unexpected'
            elif (seen.reply, seen.ip) == (decision.reply, decision.ip):
                status = 'confirmed'
            else:
                status = 'different'
        elif not decision.reply:
            status = 'no_reply'
        else:
            status = 'missing' if covered else 'unknown'
        counts[status] += 1
        rows.append({'event': event.key, 'tick': event.tick, 'seq': event.seq,
                     'relay': event.attachment[0], 'circuit': event.attachment[1],
                     'expected': decision.reply, 'ip': decision.ip, 'covered': covered,
                     'observed': seen.as_dict() if seen else None, 'status': status})
    return {'summary': dict(counts), 'rows': rows}
