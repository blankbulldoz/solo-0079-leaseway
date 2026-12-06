def snapshot(registry, key):
    scope = registry.scopes[key]
    counts = registry.counts[key]
    reserved_idle = sum(ip not in registry.claims[key] for ip in scope.reserved)
    return {'size': scope.size, 'bound': counts['bound'], 'offered': counts['offered'],
            'held': counts['held'], 'reserved_idle': reserved_idle,
            'free': scope.size - sum(counts.values()) - reserved_idle}


def sample(registry, tick, timeline, initial=False, changed=()):
    keys = registry.scopes if initial else sorted(set(changed))
    for key in keys:
        wire = snapshot(registry, key)
        if not timeline[key] or any(timeline[key][-1][field] != value for field, value in wire.items()):
            timeline[key].append({'tick': tick, **wire})


def extrema(timeline):
    return {key: {
        'min_free': min(row['free'] for row in data),
        'peak_bound': max(row['bound'] for row in data),
        'exhausted_from': next((row['tick'] for row in data if row['free'] == 0), None),
    } for key, data in timeline.items()}
