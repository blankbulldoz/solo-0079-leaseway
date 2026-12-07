from leaseway.errors import Missing
from leaseway.pd.engine import pd_extrema, replay_pd
from leaseway.pd.supply import supply_report


def pool_for(recording, key):
    if key not in recording.prefixes:
        raise Missing(f'未找到聚合前缀 {key}')
    return recording.prefixes[key]


def active_holders(run, pool_key):
    return [claim.as_dict()
            for claim in sorted(run.registry.blocks[pool_key].values(),
                                key=lambda item: (int(item.network.network_address),
                                                   item.duid, item.iaid))]


def requested_lengths(recording, pool_key):
    return [event.length for event in recording.events
            if event.pool == pool_key and event.kind == 'request' and event.length is not None]


def pd_frame(recording, tick, pool_key):
    pool = pool_for(recording, pool_key)
    run = replay_pd(recording, through=tick)
    lengths = requested_lengths(recording, pool_key)
    return {
        'tick': tick,
        'pool': pool.as_dict(),
        'supply': supply_report(run.registry, pool_key, extra_lengths=lengths),
        'active': active_holders(run, pool_key),
        'exchanges': [decision.as_dict() for decision in run.decisions
                      if decision.pool == pool_key and decision.event.tick == tick],
    }


def pd_board(recording):
    run = replay_pd(recording)
    return {
        'family': 'dhcpv6-pd',
        'caption': recording.caption,
        'horizon': recording.horizon,
        'event_count': len(recording.events),
        'pools': [pool.as_dict() for _, pool in sorted(recording.prefixes.items())],
        'timeline': run.timeline,
        'extrema': pd_extrema(run.timeline),
        'decisions': [decision.as_dict() for decision in run.decisions],
    }


def identity_history(recording, duid, iaid, pool_key=None):
    run = replay_pd(recording)
    if pool_key is not None:
        pool_for(recording, pool_key)
    rows = []
    for row in run.registry.journal:
        if (row.duid, row.iaid) != (duid, iaid):
            continue
        if pool_key is not None and row.pool != pool_key:
            continue
        rows.append(row.as_dict())
    current = []
    for key, blocks in run.registry.blocks.items():
        if pool_key is not None and key != pool_key:
            continue
        for claim in blocks.values():
            if claim.duid == duid and claim.iaid == iaid:
                current.append(claim.as_dict())
    pools = sorted({row['pool'] for row in rows} | {item['pool'] for item in current})
    return {'duid': duid, 'iaid': iaid, 'pools': pools,
            'current': sorted(current, key=lambda item: (item['pool'], item['prefix'])),
            'transitions': rows}
