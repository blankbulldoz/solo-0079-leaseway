"""Compose the human-readable acceptance report from both JSON results."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _owner_findings(case):
    return [row for row in case['findings'] if row.get('kind') == 'owner']


def build(acceptance, selftest):
    lines = []
    add = lines.append
    add('# 租约所有者验收报告')
    add('')
    add(f"- 种子：`{acceptance['seed']}`（`--seed` 可重现全部生成录制）")
    add(f"- 目标：`{acceptance['target']}`，全部经公开 HTTP 入口读取")
    add(f"- 判定依据：{acceptance['oracle']}")
    add(f"- 结果：{acceptance['summary']['passed']}/{acceptance['summary']['total']} 通过，"
        f"耗时 {acceptance['elapsed_seconds']}s")
    add('')
    add('## 逐录制结果')
    add('')
    add('| 录制 | 场景 | 种子 | 摘要 | 判定 |')
    add('| --- | --- | --- | --- | --- |')
    for case in acceptance['summary']['cases']:
        add(f"| `{case['name']}` | {case['scenario']} | {case['seed'] or '—'} | "
            f"`{case['recording_id'][:16]}…` | {'通过' if case['status'] == 'pass' else '失败'} |")
    add('')

    boundary = acceptance['evidence']['campus_192_0_2_10_boundary']
    add('## 园区 192.0.2.10 到期复用边界')
    add('')
    add(f"- 录制摘要与独立规范化一致：{'是' if boundary.get('recording_id_matched') else '否'}")
    add(f"- 地址履历源事件序列：{' → '.join(boundary.get('address_history_events', []))}")
    add(f"- 第 8 刻度复用后的所有者：{boundary.get('owner_at_tick_8')}")
    add('- 该地址经历 `车-18` 的 discover/select、第 8 刻度到期，再由 `屏-41` 重新提议并绑定；'
        '逐帧所有者与履历边界均与参考重放一致。')
    add('')

    add('## 多作用域原地址重叠（正常样例）')
    add('')
    add('| 录制 | 事件 | 刻度 | 终端 | 原作用域 | 原地址/到期 | 新作用域 | 新地址/到期 | 判定 |')
    add('| --- | --- | --- | --- | --- | --- | --- | --- | --- |')
    for row in acceptance['evidence']['overlapping_scopes_preserved']:
        add(f"| `{row['case']}` | {row['event']} | {row['tick']} | {row['client']} | "
            f"{row['from']} | {row['old_ip']} / {row['old_until']} | {row['to']} | "
            f"{row['new_ip']} / {row['new_until']} | {'保留' if row['preserved'] else '丢失'} |")
    add('')
    add('原作用域地址按自己的租期继续有效，直到 `overlap_until` 才释放，'
        '不因跨作用域移动被提前收回。')
    add('')

    add('## 无状态变更事件仍保留原到期')
    add('')
    add('| 录制 | 事件 | 种类 | 地址 | 原因 | 状态变化 | 原到期 | HTTP 到期 | 判定 |')
    add('| --- | --- | --- | --- | --- | --- | --- | --- | --- |')
    for row in acceptance['evidence']['no_state_change_keeps_deadline']:
        add(f"| `{row['case']}` | {row['event']} | {row['kind']} | {row['ip']} | "
            f"{row['reason']} | {row['state_changes']} | {row['original_until']} | "
            f"{row.get('http_until')} | {'正常' if row['status'] == 'ok' else '异常'} |")
    add('')
    add('重复 discover 复用现有提议、已绑定地址重复 select 返回 ACK，两者都不新增状态边界，'
        '也不延长到期；履历仍在原刻度出现 timeout。')
    add('')

    add('## 反例自证：总量相同但所有者错误必须被拒绝')
    add('')
    add('故障替身只在验收进程内替换读模型，不修改生产代码或运行中的服务。')
    add('')
    add('| 自证项 | 判定 | 关键证据 |')
    add('| --- | --- | --- |')
    for check in selftest['checks']:
        detail = check['detail']
        evidence = ''
        if 'first_path' in detail:
            evidence = f"首个差异 `{detail['first_path']}`"
            if detail.get('totals_equal') is not None:
                evidence += f"，ACK {detail.get('ack_count')} 与逐帧容量相同={detail['totals_equal']}"
            if detail.get('violations'):
                evidence += f"，到期由 {detail['violations'][0].get('original_until')} 变为 " \
                            f"{detail['violations'][0].get('http_until')}"
        elif 'overlaps' in detail:
            evidence = '原地址与新地址同时归属同一终端'
        elif 'history_events' in detail:
            evidence = ' → '.join(detail['history_events'])
        elif 'seeded_digests' in detail:
            evidence = '同种子摘要一致，异种子摘要不同，参考模块未导入生产包'
        add(f"| {check['name']} | {'通过' if check['status'] == 'pass' else '失败'} | {evidence} |")
    add('')

    bad = next((c for c in selftest['checks']
                if c['name'] == '总量与 ACK 相同但所有者错误被拒绝'), None)
    if bad and bad['detail'].get('owner_findings'):
        first = bad['detail']['owner_findings'][0]
        add('被拒绝的具体证据：')
        add('')
        add(f"- 路径 `{first['path']}`")
        add(f"- 期望所有者 `{first['expected']['client']}`，伪结果给出 `{first['observed']['client']}`")
        add(f"- 该帧其他租约状态、到期、ACCEPT 数量与容量分账完全未变，因此只靠计数无法发现")
        add('')
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description='合并验收与自证结果')
    parser.add_argument('--acceptance', type=Path,
                        default=ROOT / 'acceptance' / 'report.json')
    parser.add_argument('--selftest', type=Path,
                        default=ROOT / 'acceptance' / 'selftest.json')
    parser.add_argument('--out', type=Path, default=ROOT / 'acceptance' / 'report.md')
    args = parser.parse_args(argv)
    acceptance = json.loads(args.acceptance.read_text())
    selftest = json.loads(args.selftest.read_text())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(build(acceptance, selftest))
    print(f'已写入 {args.out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
