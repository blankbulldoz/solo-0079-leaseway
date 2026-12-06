from dataclasses import replace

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
    normalized = {'scope': key, **{field: candidate.as_dict()[field] for field in EDITABLE if field in updates}}
    return replace(recording, scopes={**recording.scopes, key: candidate}), normalized
