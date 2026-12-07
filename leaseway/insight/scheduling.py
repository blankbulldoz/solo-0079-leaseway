from collections import Counter, defaultdict

from leaseway.engine.replay import replay
from leaseway.engine.retire import simulate
from leaseway.errors import Invalid
from leaseway.recording.retirement import load_plan

EVALUATION_BUDGET = 10_000
ISOLATION_BUDGET = 20_000
FAR = 1 << 30


def schedule_retirement(recording, raw):
    plan = load_plan(recording, raw)
    baseline = replay(recording)
    protected = [decision for decision in baseline.decisions
                 if decision.event.client in plan.protected
                 and decision.event.kind in ('select', 'renew') and decision.reply == 'ack']
    found = search(recording, plan, protected)
    if found is not None:
        switches, run, completion = found
        return scheduled_report(plan, baseline, protected, switches, run, completion)
    return infeasible_report(recording, plan, protected)


def protected_misses(run, protected):
    by_event = {decision.event.key: decision for decision in run.decisions}
    return [base for base in protected if by_event[base.event.key].reply != 'ack']


def evaluate(run, plan, protected):
    missed = protected_misses(run, protected)
    drained = {batch.key: run.drained[batch.key] for batch in plan.batches}
    late = {key: tick for key, tick in drained.items() if tick is None}
    completion = max(drained.values()) if not late else None
    ok = not missed and not late and all(
        drained[batch.key] <= batch.deadline for batch in plan.batches)
    return ok, completion, missed


def search(recording, plan, protected):
    batches = plan.batches
    parents = {batch.key: batch.depends_on for batch in batches}
    children = defaultdict(list)
    for batch in batches:
        for parent in batch.depends_on:
            children[parent].append(batch.key)
    best = {'completion': None, 'switches': None, 'run': None}
    usage = defaultdict(int)
    assignment = {}
    evaluations = 0

    def dfs(index, max_switch):
        nonlocal evaluations
        if best['completion'] is not None and max_switch >= best['completion']:
            return
        if index == len(batches):
            run = simulate(recording, plan, assignment)
            evaluations += 1
            if evaluations > EVALUATION_BUDGET:
                raise Invalid('排期组合过多，请收窄切换窗口或减少批次')
            ok, completion, _ = evaluate(run, plan, protected)
            if ok and (best['completion'] is None or completion < best['completion']
                       or (completion == best['completion']
                           and vector(assignment, batches) < vector(best['switches'], batches))):
                best.update(completion=completion, switches=dict(assignment), run=run)
            return
        batch = batches[index]
        for tick in range(batch.window[0], batch.window[1] + 1):
            if usage[tick] + batch.size > plan.per_tick_cap:
                continue
            if any(parent in assignment and tick <= assignment[parent]
                   for parent in parents[batch.key]):
                continue
            if any(child in assignment and assignment[child] <= tick
                   for child in children[batch.key]):
                continue
            assignment[batch.key] = tick
            usage[tick] += batch.size
            dfs(index + 1, max(max_switch, tick))
            usage[tick] -= batch.size
            del assignment[batch.key]

    dfs(0, -1)
    if best['switches'] is None:
        return None
    return best['switches'], best['run'], best['completion']


def vector(assignment, batches):
    return tuple(assignment[batch.key] for batch in batches)


def scheduled_report(plan, baseline, protected, switches, run, completion):
    by_event = {decision.event.key: decision for decision in run.decisions}
    schedule = [{'batch': batch.key, 'size': batch.size,
                 'addresses': [str(ip) for ip in batch.addresses],
                 'window': list(batch.window), 'deadline': batch.deadline,
                 'depends_on': list(batch.depends_on), 'switch': switches[batch.key],
                 'drained': run.drained[batch.key]}
                for batch in plan.batches]
    protected_rows = [{'event': base.event.key, 'tick': base.event.tick, 'kind': base.event.kind,
                       'client': base.event.client,
                       'reply': by_event[base.event.key].reply,
                       'ip': by_event[base.event.key].ip}
                      for base in protected]
    return {'status': 'scheduled', 'scope': plan.scope, 'plan': plan.as_dict(),
            'completion': completion, 'per_tick_cap': plan.per_tick_cap,
            'schedule': schedule, 'protected': protected_rows,
            'changed': changed_exchanges(baseline, run)}


def changed_exchanges(baseline, run):
    after = {decision.event.key: decision for decision in run.decisions}
    rows, counts = [], Counter()
    for before in baseline.decisions:
        new = after[before.event.key]
        if before == new:
            continue
        if (before.reply, before.ip) != (new.reply, new.ip):
            kind = 'reply'
        elif before.effect() != new.effect():
            kind = 'lease'
        else:
            kind = 'reason'
        counts[kind] += 1
        rows.append({'event': before.event.key, 'tick': before.event.tick, 'kind': kind,
                     'client': before.event.client, 'op': before.event.kind,
                     'before': {'reply': before.reply, 'ip': before.ip, 'reason': before.reason},
                     'after': {'reply': new.reply, 'ip': new.ip, 'reason': new.reason}})
    return {'count': dict(counts), 'exchanges': rows}


def constraint_assignment(plan):
    batches = plan.batches
    parents = {batch.key: batch.depends_on for batch in batches}
    children = defaultdict(list)
    for batch in batches:
        for parent in batch.depends_on:
            children[parent].append(batch.key)
    usage = defaultdict(int)
    assignment = {}

    def dfs(index):
        if index == len(batches):
            return True
        batch = batches[index]
        for tick in range(batch.window[0], batch.window[1] + 1):
            if usage[tick] + batch.size > plan.per_tick_cap:
                continue
            if any(parent in assignment and tick <= assignment[parent]
                   for parent in parents[batch.key]):
                continue
            if any(child in assignment and assignment[child] <= tick
                   for child in children[batch.key]):
                continue
            assignment[batch.key] = tick
            usage[tick] += batch.size
            if dfs(index + 1):
                return True
            usage[tick] -= batch.size
            del assignment[batch.key]
        return False

    return dict(assignment) if dfs(0) else None


def earliest_switches(plan):
    batches = {batch.key: batch for batch in plan.batches}
    indegree = {key: len(batch.depends_on) for key, batch in batches.items()}
    children = defaultdict(list)
    for batch in plan.batches:
        for parent in batch.depends_on:
            children[parent].append(batch.key)
    queue = sorted(key for key, degree in indegree.items() if not degree)
    earliest = {}
    while queue:
        key = queue.pop(0)
        start = batches[key].window[0]
        for parent in batches[key].depends_on:
            start = max(start, earliest[parent] + 1)
        earliest[key] = start
        for child in sorted(children[key]):
            indegree[child] -= 1
            if not indegree[child]:
                queue.append(child)
    return earliest


def infeasible_report(recording, plan, protected):
    isolation, blockers = [], []
    probes = [0]
    for batch in plan.batches:
        row = {'batch': batch.key, 'size': batch.size, 'window': list(batch.window),
               'deadline': batch.deadline, 'depends_on': list(batch.depends_on)}
        if batch.size > plan.per_tick_cap:
            row['feasible'] = False
            blockers.append({'kind': 'capacity', 'batch': batch.key,
                             'detail': f'批次 {batch.key} 一次退 {batch.size} 个地址，'
                                       f'超过每刻度上限 {plan.per_tick_cap}',
                             'addresses': [str(ip) for ip in batch.addresses], 'events': []})
            isolation.append(row)
            continue
        width = batch.window[1] - batch.window[0] + 1
        if probes[0] + width > ISOLATION_BUDGET:
            row['feasible'] = None
            isolation.append(row)
            continue
        probes[0] += width
        feasible, representative = None, None
        for tick in range(batch.window[0], batch.window[1] + 1):
            run = simulate(recording, plan, {batch.key: tick})
            missed = protected_misses(run, protected)
            drained = run.drained[batch.key]
            if not missed and drained is not None and drained <= batch.deadline:
                feasible = (tick, drained)
                break
            score = (len(missed), drained if drained is not None else FAR, tick)
            if representative is None or score < representative[0]:
                representative = (score, tick, run, missed, drained)
        if feasible:
            row.update(feasible=True, switch=feasible[0], drained=feasible[1])
        else:
            _, tick, run, missed, drained = representative
            row.update(feasible=False, switch=tick, drained=drained)
            blockers.append({'kind': 'batch', 'batch': batch.key,
                             'detail': f'批次 {batch.key} 在窗口 [{batch.window[0]}, {batch.window[1]}] '
                                       f'内任意切换都无法在截止 {batch.deadline} 前合规退池',
                             'switch': tick,
                             'addresses': run.remaining_at_deadline[batch.key],
                             'events': [event_row(base) for base in missed]})
        isolation.append(row)
    attempt = None
    switches = constraint_assignment(plan)
    if switches is None:
        earliest = earliest_switches(plan)
        choked = [{'batch': batch.key, 'earliest': earliest[batch.key],
                   'window': list(batch.window)}
                  for batch in plan.batches if earliest[batch.key] > batch.window[1]]
        blockers.append({'kind': 'dependency', 'batch': None,
                         'detail': '切换窗口、批间依赖与每刻度上限无法同时满足',
                         'addresses': [], 'events': [], 'choked': choked})
    else:
        run = simulate(recording, plan, switches)
        schedule = []
        for batch in plan.batches:
            drained = run.drained[batch.key]
            on_time = drained is not None and drained <= batch.deadline
            schedule.append({'batch': batch.key, 'switch': switches[batch.key],
                             'drained': drained, 'deadline': batch.deadline, 'ok': on_time})
        missed = [event_row(base) for base in protected_misses(run, protected)]
        attempt = {'schedule': schedule, 'protected_missed': missed}
        if not any(row['kind'] in ('batch', 'capacity') for row in blockers):
            late = [row for row in schedule if not row['ok']]
            blockers.append({'kind': 'coupling', 'batch': None,
                             'detail': '各批单独均可退池，但联合排期受依赖、每刻度上限'
                                       '或地址挤占制约',
                             'addresses': [item for row in late
                                           for item in run.remaining_at_deadline[row['batch']]],
                             'events': missed})
    return {'status': 'infeasible', 'scope': plan.scope, 'plan': plan.as_dict(),
            'blockers': blockers, 'isolation': isolation, 'attempt': attempt}


def event_row(decision):
    event = decision.event
    return {'event': event.key, 'tick': event.tick, 'kind': event.kind, 'client': event.client}
