"""r010 迁移入口的可重复验证套件（标准库 unittest）。

运行：

    python3 -m unittest discover -s tests -v

覆盖：真实 ISC 格式解析（重复 IP 取最后完整声明、尾半声明拒绝、
ends never / active / free / abandoned 分类、UID/MAC 映射与冲突）、
同一交班点两种起始状态产生不同续租/复用答复、履历来源、迁移录制进入
比较与离线凭据复核、原 yard 录制编号与已发出交接凭据不变、CLI 与 HTTP 入口。
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from leaseway.archive.encoding import canonical, digest  # noqa: E402
from leaseway.errors import Invalid  # noqa: E402
from leaseway.engine.replay import replay  # noqa: E402
from leaseway.insight.addresses import address_history  # noqa: E402
from leaseway.insight.evidence import listening_report  # noqa: E402
from leaseway.insight.frames import frame  # noqa: E402
from leaseway.migration.build import MigrationRejected, build_migration  # noqa: E402
from leaseway.migration.identities import load_mapping, normalize_mac, normalize_uid  # noqa: E402
from leaseway.migration.leases import parse_lease_file  # noqa: E402
from leaseway.recording.document import load_recording  # noqa: E402
from leaseway.web.server import make_server  # noqa: E402
from leaseway.web.workspace import Workspace  # noqa: E402

FIX = REPO / 'examples' / 'migration'
HANDOVER = '2026-12-06T08:00:00Z'


def fixture(name):
    return (FIX / name).read_bytes()


def migration_kwargs(leases_name='campus-active.leases', leases_bytes=None, **over):
    kwargs = dict(
        leases_bytes=fixture(leases_name) if leases_bytes is None else leases_bytes,
        leases_name=leases_name,
        handover=HANDOVER, tick_seconds=60,
        mapping_raw=json.loads(fixture('mapping.json')),
        after_raw=json.loads(fixture('after-shift.json')),
        scopes_raw=json.loads(fixture('scopes.json')),
    )
    kwargs.update(over)
    return kwargs


def decision_map(run):
    return {d.event.key: d for d in run.decisions}


class ParserTests(unittest.TestCase):
    def test_real_format_classifies_and_last_complete_wins(self):
        parsed = parse_lease_file(fixture('campus-active.leases').decode())
        self.assertEqual([], parsed.parse_errors)
        self.assertEqual([], parsed.truncated)
        self.assertEqual(7, len(parsed.declarations))
        by_ip = {d.ip: d for d in parsed.authoritative()}
        self.assertEqual(6, len(by_ip))
        # 192.0.2.10 出现两次：权威是序号 6 的新声明，不是序号 1 的旧声明。
        ten = by_ip['192.0.2.10']
        self.assertEqual(6, ten.index)
        self.assertEqual('active', ten.binding_state)
        self.assertEqual('00:1a:2b:3c:4d:01', ten.hardware)
        self.assertEqual('01001a2b3c4d01', ten.uid_hex)
        self.assertEqual('2026-12-06T09:30:00Z',
                         ten.ends_utc.strftime('%Y-%m-%dT%H:%M:%SZ'))
        chain = [d.index for d in parsed.declarations_for('192.0.2.10')]
        self.assertEqual([1, 6], chain)
        # ends never
        eleven = by_ip['192.0.2.11']
        self.assertTrue(eleven.ends_never)
        self.assertIsNone(eleven.ends_utc)
        self.assertEqual('01001a2b3c4d02', eleven.uid_hex)
        # released / abandoned
        self.assertEqual('free', by_ip['192.0.2.12'].binding_state)
        abandoned = by_ip['192.0.2.13']
        self.assertEqual('abandoned', abandoned.binding_state)
        # ISC 八进制转义 UID（盒-29）被正确还原为十六进制
        self.assertEqual('01001a2b3c4d04', abandoned.uid_hex)
        # 顶层 server-duid 被跳过，不计入 lease 块
        self.assertEqual(0, parsed.skipped_blocks)

    def test_truncated_tail_is_reported(self):
        parsed = parse_lease_file(fixture('campus-truncated.leases').decode())
        self.assertEqual(1, len(parsed.truncated))
        half = parsed.truncated[0]
        self.assertEqual('192.0.2.20', half.ip)
        self.assertEqual('lease_block_unterminated', half.reason)
        self.assertIn('93', str(half.line))
        # 完整的 7 条声明仍然可解析
        self.assertEqual(7, len(parsed.declarations))
        with self.assertRaises(MigrationRejected) as ctx:
            build_migration(**migration_kwargs(leases_name='campus-truncated.leases'))
        report = ctx.exception.report
        self.assertEqual('rejected', report['status'])
        self.assertTrue(any(f['code'] == 'truncated_declaration' for f in report['findings']))

    def test_header_only_half_declaration(self):
        text = '# comment\nlease 10.0.0.9\n'
        parsed = parse_lease_file(text)
        self.assertEqual(1, len(parsed.truncated))
        self.assertEqual('lease_block_unopened', parsed.truncated[0].reason)
        self.assertEqual('10.0.0.9', parsed.truncated[0].ip)

    def test_unterminated_string_is_error(self):
        with self.assertRaises(Invalid):
            parse_lease_file('lease 10.0.0.1 { client-hostname "oops; }\n')

    def test_identity_normalization_forms(self):
        self.assertEqual('00:1a:2b:3c:4d:01', normalize_mac('00-1A-2B-3C-4D-01'))
        self.assertEqual('00:1a:2b:3c:4d:01', normalize_mac('001a.2b3c.4d01'))
        self.assertEqual('00:1a:2b:3c:4d:01', normalize_mac('001a2b3c4d01'))
        self.assertEqual('01001a2b3c4d01', normalize_uid('01:00:1a:2b:3c:4d:01'))
        self.assertEqual('01001a2b3c4d01', normalize_uid('0x01001a2b3c4d01'))
        self.assertEqual('01001a2b3c4d04', normalize_uid('\\001\\000\\032+<M\\004'))
        with self.assertRaises(Invalid):
            normalize_mac('not-a-mac')

    def test_mapping_conflict_and_flat_form(self):
        bad = {'terminals': [
            {'client': 'A', 'mac': '00:11:22:33:44:55'},
            {'client': 'B', 'mac': '00:11:22:33:44:55'},
        ]}
        with self.assertRaises(Invalid):
            load_mapping(bad)
        flat = load_mapping({'00:11:22:33:44:55': '屏-41', '01001122334455': '屏-41'})
        client, conflicts = flat.resolve('00:11:22:33:44:55', '01001122334455')
        self.assertEqual('屏-41', client)
        self.assertEqual([], conflicts)
        table = load_mapping(migration_kwargs()['mapping_raw'])
        client, _ = table.resolve('00:1a:2b:3c:4d:04', '01001a2b3c4d04')
        self.assertEqual('盒-29', client)
        client, conflicts = table.resolve('00:1a:2b:3c:4d:01', '01001a2b3c4d02')
        self.assertIsNone(client)
        self.assertEqual(1, len(conflicts))


class MigrationBuildTests(unittest.TestCase):
    def test_variant_a_classification_and_seed(self):
        result = build_migration(**migration_kwargs())
        report = result.report
        self.assertEqual('migrated_with_findings', report['status'])
        self.assertEqual(6, report['seed_count'])
        counts = report['counts']
        self.assertEqual(2, counts['active_valid'])
        self.assertEqual(1, counts['ends_never'])
        self.assertEqual(1, counts['released'])
        self.assertEqual(1, counts['abandoned'])
        self.assertEqual(1, counts['unmapped_binding'])
        seeds = {(s['scope'], s['ip']): s for s in result.raw['seed']}
        self.assertEqual('bound', seeds[('campus', '192.0.2.10')]['state'])
        self.assertEqual('屏-41', seeds[('campus', '192.0.2.10')]['client'])
        self.assertEqual(90, seeds[('campus', '192.0.2.10')]['until'])
        self.assertEqual('campus-active.leases#6',
                         seeds[('campus', '192.0.2.10')]['source_ref'])
        never = seeds[('campus', '192.0.2.11')]
        self.assertEqual('bound', never['state'])
        self.assertIsNone(never['until'])  # ends never 不编造到期
        abandoned = seeds[('campus', '192.0.2.13')]
        self.assertEqual('held', abandoned['state'])
        self.assertIsNone(abandoned['until'])  # abandoned 不编造释放时间
        unmapped = seeds[('campus', '192.0.2.16')]
        self.assertEqual('held', unmapped['state'])
        self.assertIsNone(unmapped['client'])
        released = seeds[('campus', '192.0.2.12')]
        self.assertEqual('absent', released['state'])
        # 输出必须是可直接导入的合法录制
        recording = load_recording(result.raw)
        self.assertEqual(13, len(recording.events))
        self.assertEqual(result.recording.as_dict(), recording.as_dict())

    def test_handover_requires_explicit_utc(self):
        with self.assertRaises(Invalid):
            build_migration(**migration_kwargs(handover='2026-12-06 08:00:00'))
        # 带偏移的同一时刻等价于 Z
        result = build_migration(**migration_kwargs(handover='2026-12-06T09:00:00+01:00'))
        ten = next(s for s in result.raw['seed'] if s['ip'] == '192.0.2.10')
        self.assertEqual(90, ten['until'])

    def test_repeatable_same_input_same_content(self):
        first = build_migration(**migration_kwargs()).raw
        second = build_migration(**migration_kwargs()).raw
        self.assertEqual(canonical(first), canonical(second))

    def test_scopes_file_can_stand_alone(self):
        kwargs = migration_kwargs()
        kwargs['scopes_raw'] = None
        result_embedded = build_migration(**kwargs)
        result_file = build_migration(**migration_kwargs())
        self.assertEqual(canonical(result_embedded.raw), canonical(result_file.raw))

    def test_strict_mapping_rejects_unmapped(self):
        with self.assertRaises(MigrationRejected) as ctx:
            build_migration(**migration_kwargs(strict_mapping=True))
        self.assertEqual('rejected', ctx.exception.report['status'])

    def test_identity_conflict_holds_address(self):
        leases = (
            'lease 192.0.2.10 {\n'
            '  starts 0 2026/12/06 07:00:00;\n'
            '  ends 0 2026/12/06 09:00:00;\n'
            '  binding state active;\n'
            '  hardware ethernet 00:1a:2b:3c:4d:01;\n'
            '  uid "01001a2b3c4d02";\n'
            '}\n'
        ).encode()
        mapping = {'terminals': [
            {'client': '屏-41', 'mac': '00:1a:2b:3c:4d:01'},
            {'client': '盒-05', 'uid': '01001a2b3c4d02'},
        ]}
        result = build_migration(**migration_kwargs(
            leases_bytes=leases, leases_name='conflict.leases', mapping_raw=mapping))
        seed = next(s for s in result.raw['seed'] if s['ip'] == '192.0.2.10')
        self.assertEqual('held', seed['state'])
        self.assertEqual('identity_conflict', seed['classification'])
        self.assertTrue(any(f['code'] == 'identity_mismatch' for f in result.report['findings']))

    def test_duplicate_client_collision_keeps_newest_and_holds_loser(self):
        leases = (
            'lease 192.0.2.10 {\n'
            '  starts 0 2026/12/06 07:00:00; ends 0 2026/12/06 09:00:00;\n'
            '  binding state active; hardware ethernet 00:1a:2b:3c:4d:01;\n'
            '}\n'
            'lease 192.0.2.11 {\n'
            '  starts 0 2026/12/06 07:30:00; ends 0 2026/12/06 09:30:00;\n'
            '  binding state active; hardware ethernet 00:1a:2b:3c:4d:01;\n'
            '}\n'
        ).encode()
        mapping = {'terminals': [{'client': '屏-41', 'mac': '00:1a:2b:3c:4d:01'}]}
        result = build_migration(**migration_kwargs(
            leases_bytes=leases, leases_name='dup.leases', mapping_raw=mapping))
        seeds = {s['ip']: s for s in result.raw['seed']}
        self.assertEqual('bound', seeds['192.0.2.11']['state'])  # 序号更大者保留
        self.assertEqual('held', seeds['192.0.2.10']['state'])   # 冲突的旧地址隔离
        self.assertEqual('duplicate_client', seeds['192.0.2.10']['classification'])
        self.assertTrue(any(f['code'] == 'duplicate_client' for f in result.report['findings']))

    def test_out_of_scope_ip_not_booked(self):
        leases = b'lease 10.9.9.9 {\n  binding state active;\n  ends never;\n}\n'
        result = build_migration(**migration_kwargs(
            leases_bytes=leases, leases_name='outer.leases'))
        self.assertEqual([], result.raw['seed'])
        self.assertTrue(any(f['code'] == 'out_of_scope' for f in result.report['findings']))

    def test_unterminated_string_rejects_with_report(self):
        bad = b'lease 192.0.2.10 {\n  client-hostname "oops;\n}\n'
        with self.assertRaises(MigrationRejected) as ctx:
            build_migration(**migration_kwargs(
                leases_bytes=bad, leases_name='bad-string.leases'))
        self.assertEqual('rejected', ctx.exception.report['status'])
        self.assertTrue(ctx.exception.report['leases']['parse_errors'])


class DivergentReplayTests(unittest.TestCase):
    """同一交班点、同一交班后录制：A（.10 有效绑定）与 B（.10 已释放）
    必须在相同事件上产生不同答复，并覆盖续租与复用。"""

    @classmethod
    def setUpClass(cls):
        cls.a = load_recording(build_migration(**migration_kwargs('campus-active.leases')).raw)
        cls.b = load_recording(build_migration(**migration_kwargs('campus-reuse.leases')).raw)
        cls.run_a = replay(cls.a)
        cls.run_b = replay(cls.b)
        cls.da = decision_map(cls.run_a)
        cls.db = decision_map(cls.run_b)

    def test_renewal_diverges_at_same_handover(self):
        self.assertEqual(('ack', '192.0.2.10', 'renewed', 13),
                         (self.da['a01'].reply, str(self.da['a01'].ip),
                          self.da['a01'].reason, self.da['a01'].until))
        self.assertEqual(('nak', None, 'no_matching_claim', None),
                         (self.db['a01'].reply, self.db['a01'].ip,
                          self.db['a01'].reason, self.db['a01'].until))

    def test_discover_existing_vs_dynamic_reuse(self):
        self.assertEqual(('offer', '192.0.2.10', 'existing'),
                         (self.da['a02'].reply, str(self.da['a02'].ip), self.da['a02'].reason))
        self.assertEqual(('offer', '192.0.2.10', 'dynamic'),
                         (self.db['a02'].reply, str(self.db['a02'].ip), self.db['a02'].reason))
        self.assertEqual('selected', self.db['a03'].reason)
        self.assertEqual('already_bound', self.da['a03'].reason)

    def test_released_address_is_reused(self):
        # 秤-07 的 .12 在两份租约中都是 free 声明 → 交班后 discover 复用 .12
        self.assertEqual(('offer', '192.0.2.12', 'dynamic'),
                         (self.da['a04'].reply, str(self.da['a04'].ip), self.da['a04'].reason))
        self.assertEqual('ack', self.da['a05'].reply)
        # 车-18 释放种子绑定 .14 后，discover 重新拿到 .14
        self.assertEqual('released', self.da['a10'].reason)
        self.assertEqual(('offer', '192.0.2.14', 'dynamic'),
                         (self.da['a11'].reply, str(self.da['a11'].ip), self.da['a11'].reason))
        self.assertEqual('ack', self.da['a12'].reply)

    def test_never_lease_renews_and_quarantine_never_allocates(self):
        self.assertEqual(('ack', '192.0.2.11', 'renewed', 20),
                         (self.da['a09'].reply, str(self.da['a09'].ip),
                          self.da['a09'].reason, self.da['a09'].until))
        # abandoned .13 与缺映射 .16 始终不可分配：两次耗尽，且没有任何答复给出它们
        self.assertEqual('exhausted', self.da['a06'].reason)
        self.assertEqual('exhausted', self.da['a13'].reason)
        offered_ips = {str(d.ip) for d in self.run_a.decisions if d.reply == 'offer'}
        self.assertNotIn('192.0.2.13', offered_ips)
        self.assertNotIn('192.0.2.16', offered_ips)
        active_tick0 = {row['ip']: row for row in frame(self.a, 0, 'campus')['active']}
        self.assertEqual('held', active_tick0['192.0.2.13']['state'])
        self.assertEqual('held', active_tick0['192.0.2.16']['state'])

    def test_capacity_starting_ledger_differs(self):
        cap_a = frame(self.a, 0, 'campus')['capacity']
        cap_b = frame(self.b, 0, 'campus')['capacity']
        self.assertEqual({'size': 7, 'bound': 3, 'offered': 0, 'held': 2,
                          'reserved_idle': 1, 'free': 1}, cap_a)
        self.assertEqual(2, cap_b['bound'])
        self.assertEqual(2, cap_b['free'])

    def test_history_traces_source_declaration(self):
        hist_a = address_history(self.run_a, 'campus', '192.0.2.10')
        seed_row = hist_a['transitions'][0]
        self.assertEqual(0, seed_row['tick'])
        self.assertEqual('migration_active_valid', seed_row['cause'])
        self.assertEqual('campus-active.leases#6', seed_row['event'])
        self.assertEqual('bound', seed_row['after']['state'])
        self.assertEqual('campus-active.leases', hist_a['seed_sources'][0]['source']['file'])
        self.assertEqual(6, hist_a['seed_sources'][0]['source']['declaration'])
        hist_b = address_history(self.run_b, 'campus', '192.0.2.10')
        self.assertEqual('migration_released', hist_b['transitions'][0]['cause'])
        self.assertEqual('campus-reuse.leases#6', hist_b['transitions'][0]['event'])
        # abandoned 地址履历只引用废弃声明，且隔离到期刻度是不编造的远端哨兵
        hist13 = address_history(self.run_a, 'campus', '192.0.2.13')
        self.assertEqual(['migration_abandoned'], [t['cause'] for t in hist13['transitions']])
        self.assertEqual('held', hist13['current']['state'])
        self.assertGreater(hist13['current']['until'], 10**11)

    def test_evidence_diverges_for_same_observation(self):
        ev_a = listening_report(self.run_a)['summary']
        ev_b = listening_report(self.run_b)['summary']
        self.assertEqual({'confirmed': 4, 'missing': 4, 'no_reply': 3, 'unknown': 2}, ev_a)
        self.assertEqual(3, ev_b['confirmed'])
        rows_b = {row['event']: row for row in listening_report(self.run_b)['rows']}
        self.assertEqual('different', rows_b['a01']['status'])


class IntegrationTests(unittest.TestCase):
    def test_migrated_recording_enters_compare_and_handoff_recheck(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(directory)
            result = build_migration(**migration_kwargs())
            key = workspace.import_recording(result.raw)['id']
            comparison = workspace.compare(key, {'scope': 'campus', 'lease_ticks': 20})
            self.assertTrue(comparison['differences'])
            sealed = workspace.seal(key, {'scope': 'campus', 'lease_ticks': 20})
            packet = workspace.handoff(sealed['id'])
            with tempfile.TemporaryDirectory() as clean:
                verified = Workspace(clean).verify(packet)
            self.assertTrue(verified['verified'])
            self.assertEqual(packet['recording_id'], digest(result.recording.as_dict()))
            # 候选范围切掉迁移起始地址（保留 .15 但切掉 seed held 的 .16）必须拒绝
            with self.assertRaises(Invalid):
                workspace.compare(key, {'scope': 'campus', 'ranges': [['192.0.2.10', '192.0.2.15']]})

    def test_legacy_yard_recording_and_issued_credential_keep_numbering(self):
        yard_raw = json.loads((REPO / 'examples' / 'yard.json').read_text())
        yard = load_recording(yard_raw)
        self.assertEqual(
            '0653f419d279db6e369587052d39c9cd4c03b4e9446f790434e1ca3580df0dcb',
            digest(yard.as_dict()))
        self.assertEqual(26, len(replay(yard).decisions))
        evidence = listening_report(replay(yard))['summary']
        self.assertEqual({'confirmed': 5, 'missing': 11, 'no_reply': 5,
                          'different': 1, 'unknown': 3, 'unexpected': 1}, evidence)
        packet = json.loads((FIX / 'fixtures' / 'yard-handoff-issued.json').read_text())
        with tempfile.TemporaryDirectory() as directory:
            verified = Workspace(directory).verify(packet)
        self.assertTrue(verified['verified'])
        self.assertEqual('0653f419d279db6e369587052d39c9cd4c03b4e9446f790434e1ca3580df0dcb',
                         verified['recording_id'])


class CliAndHttpTests(unittest.TestCase):
    def _run_cli_in(self, directory, leases='campus-active.leases', module='leaseway.migrate',
                    extra=(), expect=0):
        out = Path(directory) / f'migrated-{leases}.json'
        report = Path(directory) / f'report-{leases}.json'
        cmd = [sys.executable, '-m', module, 'migrate',
               '--leases', str(FIX / leases),
               '--handover', HANDOVER,
               '--mapping', str(FIX / 'mapping.json'),
               '--after', str(FIX / 'after-shift.json'),
               '--scopes', str(FIX / 'scopes.json'),
               '--tick-seconds', '60',
               '--out', str(out), '--report', str(report), *extra]
        env = {**os.environ, 'PYTHONPATH': str(REPO)}
        proc = subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True)
        self.assertEqual(expect, proc.returncode, proc.stderr + proc.stdout)
        return out, report, proc

    def test_cli_repeatable(self):
        with tempfile.TemporaryDirectory() as directory:
            out1, _, _ = self._run_cli_in(directory)
            out_b = Path(directory) / 'second.json'
            cmd = [sys.executable, '-m', 'leaseway.migrate', 'migrate',
                   '--leases', str(FIX / 'campus-active.leases'), '--handover', HANDOVER,
                   '--mapping', str(FIX / 'mapping.json'), '--after', str(FIX / 'after-shift.json'),
                   '--scopes', str(FIX / 'scopes.json'), '--tick-seconds', '60',
                   '--out', str(out_b), '--report', str(Path(directory) / 'r2.json')]
            env = {**os.environ, 'PYTHONPATH': str(REPO)}
            proc = subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True)
            self.assertEqual(0, proc.returncode, proc.stderr + proc.stdout)
            self.assertTrue(out1.exists())
            self.assertEqual(out1.read_bytes(), out_b.read_bytes())
            recording = load_recording(json.loads(out1.read_text()))
            self.assertEqual(13, len(recording.events))

    def test_cli_truncated_rejects_with_report(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'should-not-exist.json'
            report = Path(directory) / 'reject.json'
            cmd = [sys.executable, '-m', 'leaseway.migration', 'migrate',
                   '--leases', str(FIX / 'campus-truncated.leases'),
                   '--handover', HANDOVER,
                   '--mapping', str(FIX / 'mapping.json'),
                   '--after', str(FIX / 'after-shift.json'),
                   '--out', str(out), '--report', str(report)]
            env = {**os.environ, 'PYTHONPATH': str(REPO)}
            proc = subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True)
            self.assertEqual(2, proc.returncode, proc.stdout)
            self.assertFalse(out.exists())
            rejected = json.loads(report.read_text())
            self.assertEqual('rejected', rejected['status'])
            self.assertEqual('lease_block_unterminated',
                             rejected['leases']['truncated'][0]['reason'])

    def test_http_migration_endpoint(self):
        payload = {
            'leases_text': fixture('campus-active.leases').decode(),
            'handover': HANDOVER,
            'mapping': json.loads(fixture('mapping.json')),
            'after': json.loads(fixture('after-shift.json')),
        }
        with tempfile.TemporaryDirectory() as directory:
            server = make_server('127.0.0.1', 0, directory)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f'http://127.0.0.1:{server.server_port}'

                def post(path, body):
                    request = urllib.request.Request(
                        base + path, json.dumps(body).encode(),
                        {'Content-Type': 'application/json'})
                    try:
                        with urllib.request.urlopen(request, timeout=5) as response:
                            return response.code, json.load(response)
                    except urllib.error.HTTPError as error:
                        return error.code, json.load(error)

                code, value = post('/api/migrations', payload)
                self.assertEqual(200, code, value)
                self.assertEqual('migrated_with_findings', value['report']['status'])
                self.assertEqual(6, value['report']['seed_count'])
                # 迁移结果可直接经原有导入入口进入工作台
                code, imported = post('/api/recordings', value['recording'])
                self.assertEqual(201, code, imported)
                key = imported['id']
                with urllib.request.urlopen(f'{base}/api/recordings/{key}/board', timeout=5) as response:
                    board = json.load(response)
                self.assertEqual(13, board['event_count'])
                # 半条声明经 HTTP 也返回带报告的 400
                bad = {**payload, 'leases_text': fixture('campus-truncated.leases').decode()}
                code, rejected = post('/api/migrations', bad)
                self.assertEqual(400, code)
                self.assertEqual('rejected', rejected['report']['status'])
            finally:
                server.shutdown()
                thread.join(timeout=2)
                server.server_close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
