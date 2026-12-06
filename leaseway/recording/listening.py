from dataclasses import dataclass

from leaseway.errors import Invalid
from leaseway.recording.attachment import attachment_key
from leaseway.recording.fields import address, integer, object_of, text

CAPTURE_LIMIT = 2000


@dataclass(frozen=True, order=True)
class Window:
    attachment: tuple[str, str]
    start: int
    end: int

    def as_dict(self):
        return {'relay': self.attachment[0], 'circuit': self.attachment[1],
                'start': self.start, 'end': self.end}


@dataclass(frozen=True)
class Observation:
    event: str
    reply: str
    ip: str | None

    def as_dict(self):
        return {'event': self.event, 'reply': self.reply, 'ip': self.ip}


@dataclass(frozen=True)
class Capture:
    """One reply written into a listening batch, without an exact tick.

    ``start``/``end`` form a closed interval: the reply may have been heard at
    any tick in ``[start, end]``.  Address and client identity are optional;
    absent fields simply do not constrain compatibility.
    """

    attachment: tuple[str, str]
    start: int
    end: int
    reply: str
    ip: str | None
    client: str | None

    @property
    def sort_key(self):
        return (self.attachment, self.start, self.end, self.reply,
                self.ip or '', self.client or '')

    def as_dict(self):
        result = {'relay': self.attachment[0], 'circuit': self.attachment[1],
                  'start': self.start, 'end': self.end, 'reply': self.reply, 'ip': self.ip}
        if self.client is not None:
            result['client'] = self.client
        return result


def load_window(raw, horizon):
    object_of(raw, '监听窗口', ('relay', 'circuit', 'start', 'end'))
    start = integer(raw['start'], '监听起点', 0, horizon - 1)
    end = integer(raw['end'], '监听终点', start + 1, horizon)
    return Window(attachment_key(raw), start, end)


def window_covers(window, tick):
    return window.start <= tick < window.end


def load_observation(raw, events):
    object_of(raw, '答复观察', ('event', 'reply', 'ip'))
    event = text(raw['event'], '所见事件')
    if event not in events:
        raise Invalid(f'答复引用未知事件 {event}')
    reply = raw['reply']
    if reply not in ('ack', 'nak', 'offer'):
        raise Invalid('观察需为 ack、nak 或 offer')
    ip = None if raw['ip'] is None else str(address(raw['ip'], '所见地址'))
    if (reply == 'nak') != (ip is None):
        raise Invalid('仅 nak 的观察地址为空')
    return Observation(event, reply, ip)


def load_capture(raw, horizon):
    object_of(raw, '批次答复', ('relay', 'circuit', 'start', 'end', 'reply'),
              ('ip', 'client'))
    start = integer(raw['start'], '答复区间起点', 0, horizon - 1)
    end = integer(raw['end'], '答复区间终点', start, horizon - 1)
    reply = raw['reply']
    if reply not in ('ack', 'nak', 'offer'):
        raise Invalid('批次答复需为 ack、nak 或 offer')
    ip = None if raw.get('ip') is None else str(address(raw['ip'], '批次答复地址'))
    if reply == 'nak' and ip is not None:
        raise Invalid('nak 批次答复不能带地址')
    client = None if raw.get('client') is None else text(raw['client'], '批次答复终端')
    return Capture(attachment_key(raw), start, end, reply, ip, client)
