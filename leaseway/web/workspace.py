from leaseway.archive.encoding import digest
from leaseway.archive.handoff import package, verify
from leaseway.archive.store import ContentStore
from leaseway.engine.replay import replay
from leaseway.identity.link import analyze, verify as verify_identities
from leaseway.identity.manifest import load_manifest, manifest_dict
from leaseway.insight.addresses import address_history
from leaseway.insight.capacity import extrema
from leaseway.insight.comparison import compare
from leaseway.insight.evidence import listening_report
from leaseway.insight.frames import frame
from leaseway.insight.relays import attachment_report
from leaseway.recording.document import load_recording
from leaseway.recording.fields import address, integer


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

    def seal(self, key, patch):
        packet = package(self.recording(key), patch)
        return {'id': self.store.save('handoffs', packet), 'content_id': packet['content_id']}

    def handoff(self, key):
        return self.store.read('handoffs', key)

    @staticmethod
    def verify(packet):
        return verify(packet)

    def import_identities(self, raw):
        manifest = load_manifest(raw)
        key = self.store.save('identities', manifest_dict(manifest))
        return self.identity_summary(key, manifest)

    def catalogue_identities(self):
        return [self.identity_summary(key, self.identity_manifest(key))
                for key in self.store.list('identities')]

    def identity_manifest(self, key):
        return load_manifest(self.store.read('identities', key))

    @staticmethod
    def identity_summary(key, manifest):
        return {'id': key, 'caption': manifest.caption, 'horizon': manifest.horizon,
                'sources': [{'id': source.id, 'source': source.source, 'offset': source.offset,
                             'window': [source.offset, source.end],
                             'caption': source.recording.caption,
                             'content_id': digest(source.recording.as_dict())}
                            for source in manifest.sources],
                'device_count': len(manifest.devices), 'ticket_count': len(manifest.tickets)}

    def identities(self, key):
        manifest = self.identity_manifest(key)
        result, _ = analyze(manifest)
        return {**self.identity_summary(key, manifest), **result}

    def check_identities(self, key):
        return verify_identities(self.identity_manifest(key))

    @staticmethod
    def verify_identities(packet):
        return verify_identities(load_manifest(packet))
