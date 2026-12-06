from collections import Counter

from leaseway.recording.attachment import resolve


def attachment_report(run):
    counts = Counter((row.event.attachment, row.reason) for row in run.decisions)
    keys = run.recording.attachments.keys() | {key for key, _ in counts}
    by_attachment = {key: {} for key in keys}
    for (key, reason), count in counts.items():
        by_attachment[key][reason] = count
    result = []
    for key in sorted(keys):
        scope, problem = resolve(run.recording.attachments, key)
        declared = run.recording.attachments.get(key)
        result.append({'relay': key[0], 'circuit': key[1], 'scope': scope,
                       'declared_scope': declared.scope if declared else None,
                       'problem': problem, 'reasons': by_attachment[key]})
    return result
