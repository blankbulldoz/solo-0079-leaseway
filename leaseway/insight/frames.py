from leaseway.engine.replay import replay
from leaseway.insight.addresses import active, scope_for
from leaseway.insight.capacity import snapshot


def frame(recording, tick, key):
    scope = scope_for(recording, key)
    run = replay(recording, through=tick)
    return {'tick': tick, 'scope': scope.as_dict(), 'capacity': snapshot(run.registry, key),
            'active': active(run, key),
            'exchanges': [decision.as_dict() for decision in run.decisions
                          if decision.scope == key and decision.event.tick == tick]}
