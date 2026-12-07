from dataclasses import dataclass
from itertools import combinations

from leaseway.errors import Invalid
from leaseway.recording.attachment import load_attachment
from leaseway.recording.events import load_event
from leaseway.recording.fields import integer, object_of, rows, text, unique
from leaseway.recording.listening import load_observation, load_window
from leaseway.recording.pool import load_scope
from leaseway.recording.seed import load_migration_meta, load_seed


@dataclass(frozen=True)
class Recording:
    caption: str
    horizon: int
    scopes: dict
    attachments: dict
    events: tuple
    windows: tuple
    observations: dict
    seed: tuple = ()
    migration: dict | None = None

    def as_dict(self):
        result = {
            'format': 1, 'caption': self.caption, 'horizon': self.horizon,
            'scopes': [scope.as_dict() for _, scope in sorted(self.scopes.items())],
            'attachments': [item.as_dict() for _, item in sorted(self.attachments.items())],
            'events': [item.as_dict() for item in self.events],
            'windows': [item.as_dict() for item in self.windows],
            'observations': [item.as_dict() for _, item in sorted(self.observations.items())],
        }
        # 旧格式录制没有 seed/migration：输出必须与历史规范 JSON 逐键一致，
        # 已发出的交接凭据才能按原编号复算。
        if self.seed:
            result['seed'] = [item.as_dict() for item in self.seed]
        if self.migration is not None:
            result['migration'] = self.migration
        return result


def load_recording(raw):
    object_of(raw, '录制', ('format', 'caption', 'horizon', 'scopes', 'attachments',
                           'events', 'windows', 'observations'),
              ('seed', 'migration'))
    integer(raw['format'], '录制格式', 1, 1)
    horizon = integer(raw['horizon'], '录制跨度', 1)
    caption = text(raw['caption'], '录制名称')
    scopes = unique((load_scope(item) for item in rows(raw['scopes'], '作用域', 32)),
                    lambda item: item.key, '作用域编号')
    if not scopes:
        raise Invalid('录制至少需要一个作用域')
    for first, second in combinations(scopes.values(), 2):
        if first.network.overlaps(second.network):
            raise Invalid(f'{first.key} 与 {second.key} 的前缀重叠')
    attachments = unique((load_attachment(item, scopes)
                          for item in rows(raw['attachments'], '中继附着', 256)),
                         lambda item: item.key, '附着键')
    events = tuple(sorted((load_event(item, horizon) for item in rows(raw['events'], '事件', 8000)),
                          key=lambda item: item.position))
    event_map = unique(events, lambda item: item.key, '事件编号')
    unique(events, lambda item: item.position, '事件位置')
    windows = tuple(sorted({load_window(item, horizon)
                            for item in rows(raw['windows'], '监听窗口', 2000)}))
    observations = unique((load_observation(item, event_map)
                           for item in rows(raw['observations'], '答复观察', 8000)),
                          lambda item: item.event, '观察事件')
    seed = load_seed(raw.get('seed'), scopes) if 'seed' in raw else ()
    migration = load_migration_meta(raw.get('migration')) if 'migration' in raw else None
    return Recording(caption, horizon, scopes, attachments, events, windows,
                     observations, seed, migration)
