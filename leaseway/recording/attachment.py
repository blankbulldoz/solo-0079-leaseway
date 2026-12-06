from dataclasses import dataclass

from leaseway.errors import Invalid
from leaseway.recording.fields import address, flag, object_of, text


def attachment_key(raw):
    return str(address(raw['relay'], '中继地址')), text(raw['circuit'], '线路标识')


@dataclass(frozen=True)
class Attachment:
    key: tuple[str, str]
    scope: str
    enabled: bool

    def as_dict(self):
        return {'relay': self.key[0], 'circuit': self.key[1],
                'scope': self.scope, 'enabled': self.enabled}


def load_attachment(raw, scopes):
    object_of(raw, '中继附着', ('relay', 'circuit', 'scope', 'enabled'))
    scope = text(raw['scope'], '作用域编号')
    if scope not in scopes:
        raise Invalid(f'附着引用不存在的作用域 {scope}')
    return Attachment(attachment_key(raw), scope, flag(raw['enabled'], '附着开关'))


def resolve(attachments, key):
    attachment = attachments.get(key)
    if attachment is None:
        return None, 'unknown_attachment'
    if not attachment.enabled:
        return None, 'disabled_attachment'
    return attachment.scope, None
