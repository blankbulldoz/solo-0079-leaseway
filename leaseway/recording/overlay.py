from dataclasses import replace

from leaseway.errors import Invalid
from leaseway.recording.attachment import attachment_key, load_attachment
from leaseway.recording.fields import object_of, rows, text
from leaseway.recording.pool import load_scope

POOL_FIELDS = ('ranges', 'reserved', 'lease_ticks', 'offer_ticks', 'hold_ticks')
EDITABLE = ('scope',) + POOL_FIELDS + ('attachment', 'attachments')


def _attachment_edits(raw, recording):
    """Validate line edits and return {key: Attachment | None for unchanged}."""
    items = []
    if 'attachment' in raw:
        items.append(raw['attachment'])
    if 'attachments' in raw:
        items.extend(rows(raw['attachments'], '线路改动', 256))
    edited = {}
    for item in items:
        object_of(item, '线路改动', ('relay', 'circuit'), ('scope', 'enabled'))
        key = attachment_key(item)
        existing = recording.attachments.get(key)
        if existing is None:
            raise Invalid(f'候选引用了未知线路 {key[0]} / {key[1]}')
        if key in edited:
            raise Invalid(f'候选重复改动线路 {key[0]} / {key[1]}')
        if 'scope' not in item and 'enabled' not in item:
            raise Invalid('线路改动需提供作用域或开关')
        values = {'scope': item.get('scope', existing.scope),
                  'enabled': item.get('enabled', existing.enabled)}
        if values['scope'] == existing.scope and values['enabled'] == existing.enabled:
            edited[key] = None
            continue
        edited[key] = load_attachment({'relay': key[0], 'circuit': key[1], **values},
                                      recording.scopes)
    return edited


def overlay(recording, raw):
    object_of(raw, '候选改动', (), EDITABLE)
    pool_fields = [field for field in POOL_FIELDS if field in raw]
    if 'scope' in raw and not pool_fields:
        raise Invalid('候选作用域需同时改动池设置；线路改动请用 attachment')
    if pool_fields and 'scope' not in raw:
        raise Invalid('候选池改动需指定作用域')

    scopes, normalized = dict(recording.scopes), {}
    if pool_fields:
        key = text(raw['scope'], '作用域编号')
        if key not in recording.scopes:
            raise Invalid(f'候选指定了未知作用域 {key}')
        updates = {field: raw[field] for field in pool_fields}
        candidate = load_scope({**recording.scopes[key].as_dict(), **updates})
        scopes[key] = candidate
        normalized['scope'] = key
        normalized.update({field: candidate.as_dict()[field] for field in pool_fields})

    attachments = dict(recording.attachments)
    edits = _attachment_edits(raw, recording)
    moved = sorted(key for key, value in edits.items() if value is not None)
    if moved:
        attachments.update({key: edits[key] for key in moved})
        normalized['attachments'] = [attachments[key].as_dict() for key in moved]
    idle = sorted(f'{key[0]} / {key[1]}' for key, value in edits.items() if value is None)
    if idle and not normalized:
        raise Invalid(f'候选线路与现值相同：{"; ".join(idle)}')

    if not normalized:
        raise Invalid('候选需改动至少一个池设置或线路')
    return replace(recording, scopes=scopes, attachments=attachments), normalized


def changed_lines(normalized):
    return {(item['relay'], item['circuit']) for item in normalized.get('attachments', ())}
