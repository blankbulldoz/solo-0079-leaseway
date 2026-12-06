from collections import Counter

from leaseway.engine.replay import replay
from leaseway.insight.capacity import extrema
from leaseway.recording.overlay import overlay


def compare(recording, patch):
    proposed, normalized = overlay(recording, patch)
    old, new = replay(recording), replay(proposed)
    differences, counts = [], Counter()
    for before, after in zip(old.decisions, new.decisions, strict=True):
        if before == after:
            continue
        if (before.reply, before.ip) != (after.reply, after.ip):
            kind = 'reply'
        elif before.effect() != after.effect():
            kind = 'lease'
        else:
            kind = 'reason'
        differences.append({'event': before.event.key, 'tick': before.event.tick, 'kind': kind,
                            'before': before.as_dict(), 'after': after.as_dict()})
        counts[kind] += 1
    return {'patch': normalized, 'count': dict(counts), 'differences': differences,
            'baseline': extrema(old.timeline), 'candidate': extrema(new.timeline)}
