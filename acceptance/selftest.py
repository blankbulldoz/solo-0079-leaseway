"""Self-checks proving the acceptance suite has teeth.

These checks do not change any service behaviour.  They feed deliberately
wrong observation bundles to the very same comparator the runner uses and
require a rejection, and they require normal no-op exchanges to pass with
their original expiry semantics intact.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import checks
import generator
from client import Client
from faults import faulted_server
from oracle import ReferenceReplay
from runner import _expected_bundle, live_server, observe


def _module_imports_production(path: Path) -> list[str]:
    import ast
    tree = ast.parse(path.read_text())
    hits = []
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            if name == 'leaseway' or name.startswith('leaseway.'):
                hits.append(name)
    return hits


def _status(findings: list[dict[str, Any]]) -> str:
    return 'pass' if not findings else 'fail'


def _owner_findings(findings):
    return [row for row in findings if row.get('kind') == 'owner']


def _compare_against(port, document):
    """Import a document to a (possibly faulted) server and compare it."""
    client = Client(f'http://127.0.0.1:{port}')
    summary = client.import_recording(document)
    reference = ReferenceReplay(document)
    expected = _expected_bundle(reference)
    observed = observe(client, summary['id'], expected)
    totals_expected = __import__('runner').expected_totals(reference)
    totals_observed = checks.totals(observed)
    return {
        'recording_id': summary['id'], 'reference': reference,
        'expected': expected, 'observed': observed,
        'findings': checks.compare_bundle(expected, observed),
        'totals_equal': checks.totals_equal(totals_expected, totals_observed),
        'ack_count': totals_observed['ack_count'],
        'no_op': checks.no_op_samples(expected, observed),
        'overlaps': checks.overlap_samples(expected, observed),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description='租约所有者验收自证')
    parser.add_argument('--out', type=Path,
                        default=ROOT / 'acceptance' / 'selftest.json')
    args = parser.parse_args(argv)

    results = []

    def record(name, passed, detail):
        results.append({'name': name, 'status': 'pass' if passed else 'fail',
                        'detail': detail})

    # 1. Determinism and independent judgement.
    first = generator.generate(20261206)
    second = generator.generate(20261206)
    other = generator.generate(20261207)
    deterministic = ([f['digest'] for f in first] == [f['digest'] for f in second]
                     and all(f['digest'] != g['digest']
                             for f, g in zip(first, other)))
    source_hits = {path.name: _module_imports_production(path)
                   for path in (HERE / 'oracle.py', HERE / 'generator.py',
                                HERE / 'checks.py')}
    independent = all(not hits for hits in source_hits.values())
    record('独立参考与种子确定性', deterministic and independent,
           {'seeded_digests': deterministic, 'production_imports': source_hits})

    # 2. Honest server: campus boundary baseline passes, 192.0.2.10 history runs
    #    through its expiry and reuse exactly as the recording says.
    with live_server() as port:
        good = _compare_against(port, generator.boundary_recording())
        history = good['reference'].history('loom', '192.0.2.10')
        record('园区 192.0.2.10 边界基线通过',
               good['recording_id'] == good['reference'].recording_id
               and not good['findings'],
               {'recording_id': good['recording_id'],
                'history_events': [row['event'] for row in history['transitions']]})

    # 3. Faulted server swaps two live owners while leaving counts and ACKs
    #    identical: the suite must reject it and name the address.
    with faulted_server('owner-swap') as port:
        bad = _compare_against(port, generator.boundary_recording())
    owners = [row for row in bad['findings'] if row.get('kind') == 'owner']
    record('总量与 ACK 相同但所有者错误被拒绝',
           bad['totals_equal'] and bool(owners) and bool(bad['findings']),
           {'totals_equal': bad['totals_equal'], 'ack_count': bad['ack_count'],
            'first_path': bad['findings'][0]['path'] if bad['findings'] else None,
            'owner_findings': owners[:2]})

    # 4. A normal duplicate discover / repeated select changes no state but
    #    must keep its original expiry.  The honest server passes.
    fixture = next(f for f in first if f['scenario'] == 'offer-expiry')
    with live_server() as port:
        normal = _compare_against(port, fixture['document'])
    duplicate = [row for row in normal['no_op'] if row['reason'] == 'existing']
    repeated = [row for row in normal['no_op'] if row['reason'] == 'already_bound']
    record('无状态变更事件保留原到期语义',
           not normal['findings'] and duplicate and repeated
           and all(row['status'] == 'ok' and row['state_changes'] == 0
                   and row['deadline_preserved'] and row['expired_at_original_tick']
                   and row['http_agrees'] for row in normal['no_op']),
           {'fixture': fixture['name'], 'seed': fixture['seed'],
            'samples': normal['no_op']})

    # 5. A faulted server extends that no-op deadline: must be rejected.
    with faulted_server('extend-no-op') as port:
        extended = _compare_against(port, fixture['document'])
    violated = [row for row in extended['no_op'] if row['status'] == 'violated']
    record('延长无状态事件到期会被拒绝',
           bool(violated) and bool(extended['findings']),
           {'violations': violated,
            'first_path': extended['findings'][0]['path'] if extended['findings'] else None})

    # 6. Multi-scope overlap keeps the original address; honest server passes.
    move = next(f for f in first if f['scenario'] == 'scope-move')
    with live_server() as port:
        overlap = _compare_against(port, move['document'])
    record('多作用域原地址重叠正常通过',
           not overlap['findings'] and overlap['overlaps']
           and all(row['preserved'] for row in overlap['overlaps']),
           {'fixture': move['name'], 'seed': move['seed'],
            'overlaps': overlap['overlaps']})

    report = {'suite': 'leaseway-lease-ownership-selftest',
              'summary': {'total': len(results),
                          'passed': sum(1 for row in results if row['status'] == 'pass'),
                          'failed': sum(1 for row in results if row['status'] != 'pass')},
              'checks': results}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    for row in results:
        print(f"  [{row['status']}] {row['name']}")
    return 0 if report['summary']['failed'] == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
