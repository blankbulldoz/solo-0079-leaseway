from ipaddress import IPv4Address

from leaseway.archive.encoding import digest
from leaseway.engine.replay import replay
from leaseway.errors import Invalid
from leaseway.recording.fields import address, integer, object_of, rows, text, unique

MAX_GROUPS = 32
MAX_TERMINALS = 256
MAX_PLAN_RANGES = 64


class _Flow:
    """确定性 Dinic 最大流：节点与邻接表按固定顺序建立，重跑结果稳定。"""

    def __init__(self, size):
        self.size = size
        self.graph = [[] for _ in range(size)]

    def add_edge(self, source, target, capacity):
        forward = [target, capacity, len(self.graph[target])]
        backward = [source, 0, len(self.graph[source])]
        self.graph[source].append(forward)
        self.graph[target].append(backward)

    def max_flow(self, source, sink):
        total = 0
        while True:
            level = [-1] * self.size
            level[source] = 0
            queue = [source]
            head = 0
            while head < len(queue):
                node = queue[head]
                head += 1
                for target, capacity, _ in self.graph[node]:
                    if capacity > 0 and level[target] < 0:
                        level[target] = level[node] + 1
                        queue.append(target)
            if level[sink] < 0:
                return total
            next_edge = [0] * self.size

            def augment():
                # 沿分层图迭代找一条增广路，找到后整条路统一减少瓶颈余量。
                path_nodes = [source]
                path_edges = []
                while path_nodes:
                    node = path_nodes[-1]
                    if node == sink:
                        bottleneck = min(edge[1] for edge in path_edges)
                        for edge in path_edges:
                            edge[1] -= bottleneck
                            self.graph[edge[0]][edge[2]][1] += bottleneck
                        return bottleneck
                    advanced = False
                    while next_edge[node] < len(self.graph[node]):
                        edge = self.graph[node][next_edge[node]]
                        target, capacity, _ = edge
                        if capacity > 0 and level[target] == level[node] + 1:
                            path_nodes.append(target)
                            path_edges.append(edge)
                            advanced = True
                            break
                        next_edge[node] += 1
                    if not advanced:
                        next_edge[node] = 0
                        path_nodes.pop()
                        if path_edges:
                            path_edges.pop()
                        if path_nodes:
                            next_edge[path_nodes[-1]] += 1
                return 0

            while True:
                pushed = augment()
                if not pushed:
                    break
                total += pushed


def _plan_ranges(raw, scope):
    result = []
    for pair in rows(raw, '组地址范围', MAX_PLAN_RANGES):
        endpoints = rows(pair, '范围端点', 2)
        if len(endpoints) != 2:
            raise Invalid('组地址范围需要两个端点')
        low, high = (address(item, '组范围端点') for item in endpoints)
        if low > high or not scope.eligible(low) or not scope.eligible(high):
            raise Invalid('组地址范围必须落在作用域动态池内且端点顺序正确')
        result.append((low, high))
    if not result:
        raise Invalid('每个上线组至少需要一段地址范围')
    result.sort()
    if any(end >= next_start for (_, end), (next_start, _) in zip(result, result[1:])):
        raise Invalid('组地址范围不能重叠')
    return result


def _load_groups(raw, recording):
    group_rows = rows(raw, '上线组', MAX_GROUPS)
    if not group_rows:
        raise Invalid('至少需要一个上线组')
    groups = []
    for item in group_rows:
        object_of(item, '上线组', ('id', 'scope', 'ranges', 'demand', 'terminals'))
        key = text(item['id'], '上线组编号')
        scope_key = text(item['scope'], '作用域编号')
        if scope_key not in recording.scopes:
            raise Invalid(f'{key}指定了未知作用域 {scope_key}')
        scope = recording.scopes[scope_key]
        plan_ranges = _plan_ranges(item['ranges'], scope)
        demand = integer(item['demand'], '普通申请数量', 0, 100_000)
        terminals = []
        for terminal in rows(item['terminals'], '专属终端', MAX_TERMINALS):
            object_of(terminal, '专属终端', ('client',))
            client = text(terminal['client'], '专属终端名称')
            reserved_ip = scope.reservation_for(client)
            if reserved_ip is None:
                raise Invalid(f'{key}的专属终端 {client} 在 {scope_key} 没有保留地址')
            if not any(low <= reserved_ip <= high for low, high in plan_ranges):
                raise Invalid(f'{key}的可用范围不覆盖 {client} 的保留地址 {reserved_ip}')
            terminals.append({'client': client, 'ip': reserved_ip})
        groups.append({'id': key, 'scope': scope_key, 'ranges': plan_ranges,
                       'demand': demand, 'terminals': terminals})
    unique((group['id'] for group in groups), lambda value: value, '上线组编号')
    seen_terminals = set()
    for group in groups:
        for terminal in group['terminals']:
            marker = (group['scope'], terminal['client'])
            if marker in seen_terminals:
                raise Invalid(f'专属终端重复：{terminal["client"]}')
            seen_terminals.add(marker)
    return groups


def _split_segments(scope_key, group_ranges, blocked, reserved_numbers, scope):
    """按所有组范围的端点把地址轴切段；动态段剔除保留与已占用地址，保留地址各自成单例段。"""
    cuts = set()
    for ranges in group_ranges.values():
        for low, high in ranges:
            cuts.add(int(low))
            cuts.add(int(high) + 1)
    ordered = sorted(cuts)
    segments = []
    for start, end_exclusive in zip(ordered, ordered[1:]):
        if start >= end_exclusive:
            continue
        covering = tuple(group_id for group_id, ranges in group_ranges.items()
                         if any(int(low) <= start and end_exclusive - 1 <= int(high)
                                for low, high in ranges))
        if not covering:
            continue
        for number in range(start, end_exclusive):
            ip = IPv4Address(number)
            if number in reserved_numbers:
                if ip not in blocked:
                    segments.append({'scope': scope_key, 'numbers': [number],
                                     'groups': covering, 'reserved': True})
            elif ip not in blocked:
                segments.append({'scope': scope_key, 'numbers': [number],
                                 'groups': covering, 'reserved': False})
    return segments


def _items(groups):
    """把每组普通需求和每个专属终端申请分别算作一项，顺序固定。"""
    result = []
    for group in groups:
        result.append({'kind': 'dynamic', 'group': group['id'], 'scope': group['scope'],
                       'amount': group['demand'], 'label': f'{group["id"]} · 普通申请'})
        for terminal in group['terminals']:
            result.append({'kind': 'reserved', 'group': group['id'], 'scope': group['scope'],
                           'amount': 1, 'label': f'{group["id"]} · 专属终端 {terminal["client"]}',
                           'client': terminal['client'], 'ip': terminal['ip']})
    return result


def _item_segments(item, segment_index):
    if item['kind'] == 'reserved':
        if item['blocked']:
            return []
        index = segment_index['ip_segment'].get(item['ip_key'])
        return [] if index is None else [index]
    return [index for index, segment in enumerate(segment_index['segments'])
            if not segment['reserved'] and item['group'] in segment['groups']
            and segment['scope'] == item['scope']]


def _build_segments(groups, registry, recording):
    grouped_ranges = {}
    for group in groups:
        grouped_ranges.setdefault(group['scope'], {}).setdefault(group['id'], []).extend(group['ranges'])
    raw_segments = []
    for scope_key, per_group in grouped_ranges.items():
        scope = recording.scopes[scope_key]
        reserved_numbers = {int(ip) for ip in scope.reserved}
        raw_segments.extend(_split_segments(
            scope_key, per_group, registry.claims[scope_key], reserved_numbers, scope))
    # 相邻且覆盖组、作用域、保留属性一致的单 IP 段合并，控制最大流图规模。
    segments = []
    for segment in raw_segments:
        if segments:
            previous = segments[-1]
            contiguous = previous['numbers'][-1] + 1 == segment['numbers'][0]
            same_shape = (previous['scope'] == segment['scope']
                          and previous['reserved'] == segment['reserved']
                          and previous['groups'] == segment['groups'])
            if contiguous and same_shape:
                previous['numbers'].extend(segment['numbers'])
                continue
        segments.append({**segment, 'numbers': list(segment['numbers'])})
    index = {'segments': segments,
             'ip_segment': {(segment['scope'], number): offset
                            for offset, segment in enumerate(segments) for number in segment['numbers']}}
    return index


def _solve(items, segment_index):
    """对给定申请项集合做联合可行性判定，返回 (是否满足, 各普通项实际分到的地址)。"""
    segments = segment_index['segments']
    active = [item for item in items if item['amount'] > 0]
    segment_base = len(items)
    source = segment_base + len(segments)
    sink = source + 1
    flow = _Flow(sink + 1)
    item_index = {id(item): index for index, item in enumerate(items)}
    for index, segment in enumerate(segments):
        flow.add_edge(segment_base + index, sink, len(segment['numbers']))
    for item in active:
        node = item_index[id(item)]
        flow.add_edge(source, node, item['amount'])
        for index in _item_segments(item, segment_index):
            flow.add_edge(node, segment_base + index, item['amount'])
    total_demand = sum(item['amount'] for item in active)
    if total_demand == 0:
        return True, {}
    achieved = flow.max_flow(source, sink)
    # 段容量在多个申请项间共享，按段内游标依次取走实际占用，确保同一地址不会被分到两次。
    segment_cursor = [0] * len(segments)
    allocations = {}
    for item in active:
        if item['kind'] != 'dynamic':
            continue
        assigned = []
        for edge in flow.graph[item_index[id(item)]]:
            target, _, reverse_index = edge
            if not (segment_base <= target < source):
                continue
            used = flow.graph[target][reverse_index][1]
            if used:
                offset = target - segment_base
                start = segment_cursor[offset]
                segment_cursor[offset] = start + used
                assigned.extend(segments[offset]['numbers'][start:start + used])
        allocations[item['group']] = sorted(assigned)
    return achieved == total_demand, allocations


def _item_addresses(item, segments):
    if item['kind'] == 'reserved':
        return [] if item['blocked'] else [int(item['ip'])]
    return [number for segment in segments
            if not segment['reserved'] and segment['scope'] == item['scope']
            and item['group'] in segment['groups']
            for number in segment['numbers']]


def _shortage(items, segment_index):
    """求一个最小不足集合：整体不满足，但去掉其中任意一项即成立。

    逐项尝试移除：移除后仍不满足就永久移除；若移除后变得可行，说明该项是当前集合
    不可行的关键项，必须保留。最终每个保留项都被证明为关键项，故集合最小。
    """
    minimal = list(items)
    index = 0
    while index < len(minimal):
        item = minimal[index]
        trial = minimal[:index] + minimal[index + 1:]
        feasible, _ = _solve(trial, segment_index)
        if not feasible:
            minimal = trial
        else:
            index += 1
    union = set()
    demand = 0
    for item in minimal:
        demand += item['amount']
        union.update(_item_addresses(item, segment_index['segments']))
    return minimal, demand - len(union)


def _terminal_state(registry, scope_key, ip):
    claim = registry.get(scope_key, ip)
    return None if claim is None else claim.state


def plan_launch(recording, raw):
    object_of(raw, '上线规划', ('tick', 'groups'))
    tick = integer(raw['tick'], '规划刻度', 0, recording.horizon - 1)
    groups = _load_groups(raw['groups'], recording)
    run = replay(recording, through=tick)
    registry = run.registry

    segment_index = _build_segments(groups, registry, recording)
    segments = segment_index['segments']

    all_items = _items(groups)
    for item in all_items:
        item['blocked'] = False
        if item['kind'] == 'reserved':
            item['blocked'] = _terminal_state(registry, item['scope'], item['ip']) is not None
            item['ip_key'] = (item['scope'], int(item['ip']))

    feasible, allocations = _solve(all_items, segment_index)
    normalized_groups = [{
        'id': group['id'], 'scope': group['scope'],
        'ranges': [[str(low), str(high)] for low, high in group['ranges']],
        'demand': group['demand'],
        'terminals': [{'client': terminal['client'], 'ip': str(terminal['ip'])}
                      for terminal in group['terminals']],
    } for group in groups]
    normalized = {'tick': tick, 'groups': normalized_groups}

    report_groups = []
    for group in groups:
        dynamic_numbers = _item_addresses(
            next(item for item in all_items if item['kind'] == 'dynamic' and item['group'] == group['id']),
            segments)
        terminal_rows = []
        for terminal in group['terminals']:
            state = _terminal_state(registry, group['scope'], terminal['ip'])
            terminal_rows.append({'client': terminal['client'], 'ip': str(terminal['ip']),
                                  'state': state, 'usable': state is None})
        row = {'id': group['id'], 'scope': group['scope'], 'demand': group['demand'],
               'ranges': [[str(low), str(high)] for low, high in group['ranges']],
               'dynamic_available': [str(IPv4Address(number)) for number in dynamic_numbers],
               'dynamic_free': len(dynamic_numbers), 'terminals': terminal_rows}
        if feasible:
            row['allocation'] = [str(IPv4Address(number)) for number in allocations.get(group['id'], [])]
        report_groups.append(row)

    result = {'tick': tick, 'feasible': feasible,
              'plan_digest': digest(normalized), 'normalized_plan': normalized,
              'total_demand': sum(item['amount'] for item in all_items),
              'groups': report_groups}
    if not feasible:
        minimal, gap = _shortage(all_items, segment_index)
        result['shortage'] = {
            'gap': gap,
            'items': [{'kind': item['kind'], 'group': item['group'], 'scope': item['scope'],
                       'amount': item['amount'], 'label': item['label'],
                       'client': item.get('client'), 'ip': str(item['ip']) if 'ip' in item else None,
                       'usable_addresses': [str(IPv4Address(number))
                                            for number in _item_addresses(item, segments)]}
                      for item in minimal],
        }
    return result
