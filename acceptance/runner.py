"""Leaseway ownership acceptance runner.

Starts a real Leaseway HTTP server in a temporary data directory, imports the
campus boundary recording plus seeded synthetic fixtures through the public
API, then checks every frame and every address against the independent oracle.

The runner never mutates a running service and never writes outside its own
temporary directories; it exits non-zero when any case diverges.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import checks
import generator
from client import Client
from oracle import ReferenceReplay


def _load_server():
    """Import the production server lazily so the oracle stays independent."""
    sys.path.insert(0, str(ROOT))
    from leaseway.web.server import make_server
    return make_server


@contextmanager
def live_server():
    make_server = _load_server()
    with TemporaryDirectory(prefix='leaseway-acceptance-') as directory:
        server = make_server('127.0.0.1', 0, directory)
        # Silence access logs for this instance only, without touching the
        # production handler class.
        server.RequestHandlerClass = type(
            'QuietHandler', (server.RequestHandlerClass,),
            {'log_message': lambda *arguments: None})
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


@dataclass
class CaseResult:
    name: str
    scenario: str
    seed: int | None
    recording_id: str
    status: str
    findings: list[dict[str, Any]] = field(default_factory=list)
    totals: dict[str, Any] = field(default_factory=dict)
    no_op: list[dict[str, Any]] = field(default_factory=list)
    overlaps: list[dict[str, Any]] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def wire(self):
        return {'name': self.name, 'scenario': self.scenario, 'seed': self.seed,
                'recording_id': self.recording_id, 'status': self.status,
                'findings': self.findings, 'totals': self.totals,
                'no_op': self.no_op, 'overlaps': self.overlaps, 'details': self.details}


def _expected_bundle(reference: ReferenceReplay):
    scopes = sorted(reference.scopes)
    return {
        'board': {
            'caption': reference.raw['caption'], 'horizon': reference.horizon,
            'event_count': len(reference.events), 'scopes': reference.normalized['scopes'],
            'decisions': [decision.wire() for decision in reference.decisions],
            'timeline': reference.timeline, 'extrema': reference.extrema(),
            'moves': reference.moves,
        },
        'frames': {scope: {tick: reference.frame(tick, scope)
                           for tick in range(reference.horizon)} for scope in scopes},
        'addresses': {(scope, ip): reference.history(scope, ip)
                      for scope in scopes
                      for ip in (reference.ip_text(v)
                                 for v in reference.scopes[scope].addresses())},
        'relays': reference.relays(),
        'evidence': reference.evidence(),
    }


def _summary_mismatches(expected, observed):
    rows = []
    for name in ('caption', 'horizon', 'event_count'):
        if observed.get(name) != expected.get(name):
            rows.append({'path': f'board.{name}', 'expected': expected.get(name),
                         'observed': observed.get(name)})
    if observed.get('scopes') != expected.get('scopes'):
        rows.append({'path': 'board.scopes', 'expected': expected.get('scopes'),
                     'observed': observed.get('scopes')})
    return rows


def observe(client: Client, key: str, expected, with_addresses=True):
    observed = {'board': client.board(key),
                'relays': client.relays(key),
                'evidence': client.evidence(key),
                'frames': {}, 'addresses': {}}
    for scope in sorted(expected['frames']):
        observed['frames'][scope] = {
            tick: client.frame(key, scope, tick)
            for tick in sorted(expected['frames'][scope])}
    if with_addresses:
        for scope, ip in sorted(expected['addresses']):
            observed['addresses'].setdefault(scope, {})[ip] = \
                client.address(key, scope, ip)
    return observed


def expected_totals(reference: ReferenceReplay):
    frames = {f'{scope}.t{tick}': {
        'bound': reference.frame(tick, scope)['capacity']['bound'],
        'offered': reference.frame(tick, scope)['capacity']['offered'],
        'held': reference.frame(tick, scope)['capacity']['held'],
        'active': len(reference.active_at(scope, tick)),
    } for scope in reference.scopes for tick in range(reference.horizon)}
    return {'ack_count': reference.ack_count(), 'per_frame': frames}


def run_case(client, name, document, scenario, seed):
    summary = client.import_recording(document)
    key = summary['id']
    reference = ReferenceReplay(document)
    expected = _expected_bundle(reference)
    observed = observe(client, key, expected)
    findings = []
    # Prepend an early-import divergence so a wrong recording identity is
    # caught before the per-frame checks.
    findings.extend(_summary_mismatches(expected['board'], observed['board']))
    findings.extend(checks.compare_bundle(expected, observed))
    observed_totals = checks.totals(observed)
    expected_totals_value = expected_totals(reference)
    no_op = checks.no_op_samples(expected, observed)
    overlaps = checks.overlap_samples(expected, observed)
    violations = []
    for row in no_op:
        if row['status'] == 'violated':
            violations.append({'path': f'no_op.{row["event"]}',
                               'expected': f'到 {row.get("original_until")} 到期',
                               'observed': row})
    for row in overlaps:
        if not row['preserved']:
            violations.append({'path': f'overlap.{row["event"]}',
                               'expected': f'{row["old_ip"]} 仍归 {row["client"]}',
                               'observed': row})
    findings.extend(violations)
    status = 'pass' if not findings else 'fail'
    result = CaseResult(
        name=name, scenario=scenario, seed=seed, recording_id=key, status=status,
        findings=findings,
        totals={'equal': checks.totals_equal(expected_totals_value, observed_totals),
                'ack_count': reference.ack_count(),
                'expected_digest': __import__('oracle').digest(expected_totals_value),
                'observed_digest': __import__('oracle').digest(observed_totals)},
        no_op=no_op, overlaps=overlaps,
        details={'recording_id_matched': reference.recording_id == key,
                 'ack_count': reference.ack_count()})
    return result, reference, expected, observed


def main(argv=None):
    parser = argparse.ArgumentParser(description='Leaseway 租约所有者验收')
    parser.add_argument('--seed', type=int, default=generator.DEFAULT_SEED,
                        help='生成小录制的种子，默认 %(default)s')
    parser.add_argument('--out', type=Path, default=ROOT / 'acceptance' / 'report.json',
                        help='报告 JSON 输出路径')
    parser.add_argument('--base-url', help='检查已在运行的外部实例，而非临时启动')
    parser.add_argument('--fixtures-out', type=Path,
                        help='可选：把生成的录制写入该目录，便于复现')
    args = parser.parse_args(argv)

    fixtures = generator.generate(args.seed)
    if args.fixtures_out:
        args.fixtures_out.mkdir(parents=True, exist_ok=True)
        for fixture in fixtures:
            (args.fixtures_out / f'{fixture["name"]}.json').write_text(
                json.dumps(fixture['document'], ensure_ascii=False, indent=2))
    started = time.time()
    results = []

    @contextmanager
    def target():
        if args.base_url:
            yield Client(args.base_url)
        else:
            with live_server() as port:
                yield Client(f'http://127.0.0.1:{port}')

    with target() as client:
        # 1. Campus recording, 192.0.2.10 expiry-and-reuse boundary.
        boundary = generator.boundary_recording()
        result, reference, expected, observed = run_case(
            client, 'campus-boundary-192.0.2.10', boundary, 'campus-boundary', None)
        history = reference.history('loom', '192.0.2.10')
        result.details.update({
            'address_history_events': [row['event'] for row in history['transitions']],
            'owner_at_tick_8': next((row['client'] for row in
                                     reference.active_at('loom', 8)
                                     if row['ip'] == '192.0.2.10'), None),
        })
        results.append(result)
        # 2. Seeded synthetic fixtures.
        for fixture in fixtures:
            result, *_ = run_case(client, fixture['name'], fixture['document'],
                                  fixture['scenario'], fixture['seed'])
            results.append(result)

    elapsed = round(time.time() - started, 3)
    report = build_report(args.seed, results, elapsed, args.base_url)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print_summary(report)
    return 0 if report['summary']['failed'] == 0 else 1


def build_report(seed, results, elapsed, base_url):
    failing = [result for result in results if result.status != 'pass']
    totals_same_owner_wrong = []
    no_op_examples = []
    overlap_pass = []
    for result in results:
        if result.totals.get('equal') and any(
                finding['kind'] == 'owner' for finding in result.findings):
            totals_same_owner_wrong.append(result.name)
        for row in result.no_op:
            if row['status'] == 'ok':
                no_op_examples.append({'case': result.name, **row})
        for row in result.overlaps:
            if row['preserved']:
                overlap_pass.append({'case': result.name, **row})
    return {
        'suite': 'leaseway-lease-ownership',
        'seed': seed,
        'elapsed_seconds': elapsed,
        'target': base_url or 'temporary-local-server',
        'oracle': 'acceptance/oracle.py（独立参考重放，不导入租径生产模块）',
        'reproduce': {
            'command': f'python3 -m acceptance.runner --seed {seed} --fixtures-out fixtures',
            'note': '同一 --seed 重新生成全部录制；报告中的 path 可定位首个不一致。',
        },
        'summary': {
            'total': len(results),
            'passed': len(results) - len(failing),
            'failed': len(failing),
            'cases': [{'name': result.name, 'scenario': result.scenario,
                       'seed': result.seed, 'status': result.status,
                       'recording_id': result.recording_id,
                       'finding_count': len(result.findings),
                       'reproduce': (f'python3 -m acceptance.runner --seed {seed} '
                                     f'--fixtures-out fixtures  # {result.name} '
                                     f'种子 {result.seed}') if result.status != 'pass' else None}
                      for result in results],
        },
        'evidence': {
            'campus_192_0_2_10_boundary': next(
                (result.details for result in results
                 if result.name == 'campus-boundary-192.0.2.10'), {}),
            'overlapping_scopes_preserved': overlap_pass,
            'no_state_change_keeps_deadline': no_op_examples,
            'totals_equal_but_owner_wrong': totals_same_owner_wrong,
        },
        'cases': [result.wire() for result in results],
    }


def print_summary(report):
    summary = report['summary']
    print(f"租约所有者验收 · 种子 {report['seed']} · "
          f"{summary['passed']}/{summary['total']} 通过 · "
          f"{report['elapsed_seconds']}s")
    for case in summary['cases']:
        mark = '通过' if case['status'] == 'pass' else '失败'
        print(f"  [{mark}] {case['name']} ({case['scenario']}, "
              f"种子 {case['seed']}) 记录 {case['recording_id'][:12]}… "
              f"差异 {case['finding_count']}")
    failing = [result for result in report['cases'] if result['status'] != 'pass']
    if failing:
        print('\n首个不一致：')
        for result in failing[:1]:
            print(f"  {result['name']} · 种子 {result['seed']}")
            for finding in result['findings'][:5]:
                print(f"    {finding['path']}: 期望 {finding['expected']!r} "
                      f"实际 {finding['observed']!r}")
    equal = sum(1 for case in report['cases'] if case['totals']['equal'])
    print(f"容量分账逐帧摘要一致：{equal}/{len(report['cases'])}")
    if report['evidence']['totals_equal_but_owner_wrong']:
        print('\n总量相同但所有者错误：' +
              '、'.join(report['evidence']['totals_equal_but_owner_wrong']))


if __name__ == '__main__':
    raise SystemExit(main())
