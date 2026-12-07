from dataclasses import replace
from ipaddress import IPv4Address

from leaseway.errors import Invalid
from leaseway.recording.fields import object_of, text
from leaseway.recording.pool import load_scope

EDITABLE = ('ranges', 'reserved', 'lease_ticks', 'offer_ticks', 'hold_ticks')


def overlay(recording, raw):
    object_of(raw, '地址池改动', ('scope',), EDITABLE)
    key = text(raw['scope'], '作用域编号')
    if key not in recording.scopes:
        raise Invalid(f'候选指定了未知作用域 {key}')
    updates = {field: raw[field] for field in EDITABLE if field in raw}
    if not updates:
        raise Invalid('候选需改动至少一个池设置')
    candidate = load_scope({**recording.scopes[key].as_dict(), **updates})
    # 迁移起始状态是该作用域在交班点的真实水位；候选范围若把 seed 地址
    # （绑定或隔离）切掉，双侧重放会在不一致的起点上比较，按越界拒绝。
    for seed in recording.seed:
        if seed.scope != key:
            continue
        ip = IPv4Address(seed.ip)
        if ip not in candidate.network or not candidate.eligible(ip):
            raise Invalid(f'候选范围移除了迁移起始地址 {seed.ip}'
                          f'（来源 {seed.source_ref}），不能在该候选下重放迁移起点')
    normalized = {'scope': key, **{field: candidate.as_dict()[field] for field in EDITABLE if field in updates}}
    return replace(recording, scopes={**recording.scopes, key: candidate}), normalized
