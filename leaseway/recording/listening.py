from dataclasses import dataclass

from leaseway.errors import Invalid
from leaseway.recording.attachment import attachment_key
from leaseway.recording.fields import address, integer, object_of, text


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


def load_window(raw, horizon):
    object_of(raw, '监听窗口', ('relay', 'circuit', 'start', 'end'))
    start = integer(raw['start'], '监听起点', 0, horizon - 1)
    end = integer(raw['end'], '监听终点', start + 1, horizon)
    return Window(attachment_key(raw), start, end)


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
