from leaseway.archive.store import ContentStore
from leaseway.pd.document import load_pd_recording
from leaseway.pd.read import identity_history, pd_board, pd_frame
from leaseway.recording.fields import integer, text


class PdWorkspace:
    """DHCPv6 前缀委派录制的独立内容入口，与 DHCPv4 录制分目录存放。"""

    GROUP = 'pd-recordings'

    def __init__(self, root):
        self.store = ContentStore(root)

    def import_recording(self, raw):
        recording = load_pd_recording(raw)
        key = self.store.save(self.GROUP, recording.as_dict())
        return self.summary(key, recording)

    @staticmethod
    def summary(key, recording):
        return {'id': key, 'family': 'dhcpv6-pd', 'caption': recording.caption,
                'horizon': recording.horizon, 'event_count': len(recording.events),
                'pools': [pool.as_dict() for _, pool in sorted(recording.prefixes.items())]}

    def catalogue(self):
        return [self.summary(key, self.recording(key))
                for key in self.store.list(self.GROUP)]

    def recording(self, key):
        return load_pd_recording(self.store.read(self.GROUP, key))

    def board(self, key):
        return pd_board(self.recording(key))

    def inspect(self, key, tick, pool):
        recording = self.recording(key)
        tick = integer(tick, '帧刻度', 0, recording.horizon - 1)
        return pd_frame(recording, tick, pool)

    def delegation(self, key, duid, iaid, pool=None):
        return identity_history(self.recording(key), text(duid, 'DUID'),
                                integer(iaid, 'IAID', 0, 0xFFFFFFFF), pool)
