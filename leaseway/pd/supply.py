"""对齐前缀块的最低位分配与分长度供给核算。

所有占用都是同一聚合前缀内两两不重叠的对齐 IPv6 块；寿命状态
（首选 / 已弃用仍有效）不影响占用，只有释放或真正到期才把块还回。
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class OccupiedBlock:
    start: int
    end: int
    length: int
    block: str


def occupied_intervals(registry, pool_key):
    """当前仍占住前缀的块区间（首选与弃用都算），按起点排序。"""
    pool = registry.pools[pool_key]
    result = []
    for delegation in registry.blocks[pool_key].values():
        network = delegation.network
        start = int(network.network_address)
        result.append(OccupiedBlock(
            start, start + (1 << (128 - delegation.length)),
            delegation.length, delegation.block))
    result.sort(key=lambda item: (item.start, item.end))
    return result


def _aligned_count_in_gap(gap_start, gap_end, unit):
    """区间 [gap_start, gap_end) 内能完整放下的、长度 unit 的对齐块数。"""
    first = ((gap_start + unit - 1) // unit) * unit
    if first + unit > gap_end:
        return 0
    return (gap_end - first) // unit


def gap_free_space(pool, occupied):
    free = pool.span
    for item in occupied:
        free -= item.end - item.start
    return max(0, free)


def available_blocks(pool, occupied, length):
    """可分配的 length 对齐块数量（不枚举巨大网格，按空隙计数）。"""
    unit = pool.block_unit(length)
    count = 0
    cursor = pool.base
    for item in occupied:
        count += _aligned_count_in_gap(cursor, min(item.start, pool.base + pool.span), unit)
        cursor = max(cursor, item.end)
    count += _aligned_count_in_gap(cursor, pool.base + pool.span, unit)
    return count


def lowest_fit(pool, occupied, length):
    """返回最低位、能完整避开占用的 length 对齐块起点；没有则 None。"""
    unit = pool.block_unit(length)
    limit = pool.base + pool.span
    candidate = pool.base  # 聚合基址对任意更长委派长度都对齐
    for item in occupied:
        if candidate + unit <= item.start:
            return candidate
        if candidate < item.end:
            candidate = ((item.end + unit - 1) // unit) * unit
        if candidate + unit > limit:
            return None
    if candidate + unit <= limit:
        return candidate
    return None


def classify(pool, occupied, length, available):
    """零可分配块时区分空间用完与空位碎片化。"""
    if available > 0:
        return 'allocatable'
    if gap_free_space(pool, occupied) >= pool.block_unit(length):
        return 'fragmented'
    return 'exhausted'


def supply_row(registry, pool_key, length):
    pool = registry.pools[pool_key]
    occupied = occupied_intervals(registry, pool_key)
    total = pool.total_blocks(length)
    available = available_blocks(pool, occupied, length)
    held_same_length = sum(1 for claim in registry.blocks[pool_key].values()
                           if claim.length == length)
    state = classify(pool, occupied, length, available)
    return {
        'length': length,
        'cidr_suffix': f'/{length}',
        'total_blocks': total,
        'available_blocks': available,
        'blocked_blocks': total - available,
        'held_same_length': held_same_length,
        'free_addresses': gap_free_space(pool, occupied),
        'state': state,
    }


def supply_report(registry, pool_key, extra_lengths=()):
    pool = registry.pools[pool_key]
    lengths = set(pool.lengths) | set(extra_lengths)
    return [supply_row(registry, pool_key, length)
            for length in sorted(lengths, reverse=True)]
