from leaseway.archive.handoff import package, verify
from leaseway.archive.store import ContentStore
from leaseway.drill import load_drill, run_sequence, run_stage
from leaseway.drill.runner import diff_reports
from leaseway.engine.replay import replay
from leaseway.errors import Invalid
from leaseway.insight.addresses import address_history
from leaseway.insight.capacity import extrema
from leaseway.insight.comparison import compare
from leaseway.insight.evidence import listening_report
from leaseway.insight.frames import frame
from leaseway.insight.relays import attachment_report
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

    def seal(self, key, patch):
        packet = package(self.recording(key), patch)
        return {'id': self.store.save('handoffs', packet), 'content_id': packet['content_id']}

    def handoff(self, key):
        return self.store.read('handoffs', key)

    @staticmethod
    def verify(packet):
        return verify(packet)

    def run_drill(self, payload):
        """运行离线主备交接工况。

        请求体可以直接是工况 JSON，或 ``{"scenario": <工况>, "applied_batches": [...]}``。
        不带 ``applied_batches`` 时返回初始视图与全部迟到批次阶段的完整序列；
        带批次列表时返回该累计阶段及其相对上一阶段的归因变化。
        """
        if isinstance(payload, dict) and payload.get('kind') == 'handoff_drill':
            scenario_raw, applied = payload, ()
        elif isinstance(payload, dict) and isinstance(payload.get('scenario'), dict):
            scenario_raw = payload['scenario']
            applied = tuple(payload.get('applied_batches') or ())
            if not all(isinstance(batch_id, str) for batch_id in applied):
                raise Invalid('applied_batches 必须是批次编号字符串数组')
        else:
            raise Invalid('交接演练请求需提供工况对象或 {"scenario": ...}')
        scenario = load_drill(scenario_raw)
        if not applied:
            return run_sequence(scenario)
        known = {batch.id for batch in scenario.batches}
        unknown = [batch_id for batch_id in applied if batch_id not in known]
        if unknown:
            raise Invalid(f'未知迟到记录批次：{", ".join(unknown)}')
        current = run_stage(scenario, applied)
        previous = run_stage(scenario, applied[:-1])
        last_batch = next(batch for batch in scenario.batches if batch.id == applied[-1])
        changes = diff_reports(previous, current, last_batch)
        return {'mode': 'stage', 'drill': scenario.as_meta(),
                'applied_batches': list(applied), 'report': current, 'changes': changes}
