from dataclasses import dataclass
from itertools import combinations

from leaseway.errors import Invalid
from leaseway.pd.aggregate import MAX_EVENTS, MAX_PREFIXES, load_aggregate
from leaseway.pd.events import load_pd_event
from leaseway.recording.fields import integer, object_of, rows, text, unique

FAMILY = 'dhcpv6-pd'


@dataclass(frozen=True)
class PdRecording:
    caption: str
    horizon: int
    prefixes: dict
    events: tuple

    @property
    def pools(self):
        return self.prefixes

    def as_dict(self):
        return {
            'format': 1,
            'family': FAMILY,
            'caption': self.caption,
            'horizon': self.horizon,
            'prefixes': [item.as_dict() for _, item in sorted(self.prefixes.items())],
            'events': [item.as_dict() for item in self.events],
        }


def load_pd_recording(raw):
    object_of(raw, '前缀委派录制', ('format', 'family', 'caption', 'horizon', 'prefixes', 'events'))
    integer(raw['format'], '录制格式', 1, 1)
    if raw['family'] != FAMILY:
        raise Invalid(f'该入口只接受 family={FAMILY} 的前缀委派录制')
    horizon = integer(raw['horizon'], '录制跨度', 1)
    caption = text(raw['caption'], '录制名称')
    prefixes = unique((load_aggregate(item)
                       for item in rows(raw['prefixes'], '聚合前缀', MAX_PREFIXES)),
                      lambda item: item.key, '聚合前缀编号')
    for first, second in combinations(prefixes.values(), 2):
        if first.network.overlaps(second.network):
            raise Invalid(f'{first.key} 与 {second.key} 的聚合前缀重叠')
    events = tuple(sorted((load_pd_event(item, horizon, prefixes)
                          for item in rows(raw['events'], '委派事件', MAX_EVENTS)),
                         key=lambda item: item.position))
    unique(events, lambda item: item.key, '事件编号')
    unique(events, lambda item: item.position, '事件位置')
    if not events:
        raise Invalid('录制至少需要一个委派事件')
    return PdRecording(caption, horizon, prefixes, events)
