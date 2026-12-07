from leaseway.archive.handoff import package, verify
from leaseway.archive.store import ContentStore
from leaseway.engine.replay import replay
from leaseway.insight.addresses import address_history
from leaseway.insight.capacity import extrema
from leaseway.insight.comparison import compare
from leaseway.insight.evidence import listening_report
from leaseway.insight.frames import frame
from leaseway.insight.relays import attachment_report
from leaseway.migration.build import migrate_payload
from leaseway.recording.document import load_recording
from leaseway.recording.fields import address, integer, object_of


class Workspace:
    def __init__(self, root):
        self.store = ContentStore(root)

    def import_recording(self, raw):
        recording = load_recording(raw)
        key = self.store.save('recordings', recording.as_dict())
        return self.summary(key, recording)

    @staticmethod
    def summary(key, recording):
        return {'id': key, 'caption': recording.caption, 'horizon': recording.horizon,
                'event_count': len(recording.events),
                'scopes': [scope.as_dict() for _, scope in sorted(recording.scopes.items())]}

    def catalogue(self):
        return [self.summary(key, self.recording(key)) for key in self.store.list('recordings')]

    def recording(self, key):
        return load_recording(self.store.read('recordings', key))

    def board(self, key):
        recording = self.recording(key)
        run = replay(recording)
        return {**self.summary(key, recording), 'timeline': run.timeline,
                'extrema': extrema(run.timeline), 'moves': run.moves,
                'decisions': [row.as_dict() for row in run.decisions]}

    def inspect(self, key, tick, scope):
        recording = self.recording(key)
        tick = integer(tick, '帧刻度', 0, recording.horizon - 1)
        return frame(recording, tick, scope)

    def history(self, key, scope, ip):
        return address_history(replay(self.recording(key)), scope, address(ip, '查询地址'))

    def relays(self, key):
        return attachment_report(replay(self.recording(key)))

    def evidence(self, key):
        return listening_report(replay(self.recording(key)))

    def compare(self, key, patch):
        return compare(self.recording(key), patch)

    def migrate(self, payload):
        result = migrate_payload(payload)
        return {'recording': result.raw, 'report': result.report}

    def seal(self, key, patch):
        packet = package(self.recording(key), patch)
        return {'id': self.store.save('handoffs', packet), 'content_id': packet['content_id']}

    def handoff(self, key):
        return self.store.read('handoffs', key)

    @staticmethod
    def verify(packet):
        return verify(packet)
