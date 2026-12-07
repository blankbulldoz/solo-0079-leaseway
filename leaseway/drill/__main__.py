"""命令行运行离线交接演练。

示例：

    python3 -m leaseway.drill examples/handoff-drill.json --check
    python3 -m leaseway.drill examples/handoff-drill.json --md /tmp/handoff.md
    python3 -m leaseway.drill examples/handoff-drill.json --json /tmp/sequence.json
"""

import argparse
import json
import sys
from pathlib import Path

from leaseway.archive.encoding import canonical
from leaseway.drill import load_drill, render_markdown, run_checks, run_sequence
from leaseway.errors import Invalid

DEFAULT_SCENARIO = Path(__file__).resolve().parents[2] / 'examples' / 'handoff-drill.json'


def main(argv=None):
    parser = argparse.ArgumentParser(description='租径 DHCPv4 主备交接离线演练')
    parser.add_argument('scenario', type=Path, nargs='?', default=DEFAULT_SCENARIO,
                        help='交接工况 JSON（默认内置 examples/handoff-drill.json）')
    parser.add_argument('--md', type=Path, help='把 Markdown 交接报告写入文件')
    parser.add_argument('--json', type=Path, dest='json_out', help='把完整序列 JSON 写入文件')
    parser.add_argument('--stage', default='initial',
                        help='Markdown 使用的阶段 id（默认 initial；可选 after:B1/after:B2/after:B3）')
    parser.add_argument('--check', action='store_true',
                        help='运行内置验收：三类结果与三类归因必须同时成立')
    args = parser.parse_args(argv)

    try:
        raw = json.loads(args.scenario.read_text(encoding='utf-8'))
        scenario = load_drill(raw)
        sequence = run_sequence(scenario)
        if args.check:
            checks = run_checks(sequence)
            print(f'演练验收通过：{len(checks)} 项检查全部成立')
            for item in checks:
                print(f'  OK  {item["name"]}')
            print('DRILL_CHECK_OK')
        markdown = render_markdown(sequence, stage_id=args.stage)
        if args.md:
            args.md.write_text(markdown, encoding='utf-8')
            print(f'Markdown 报告已写入 {args.md}')
        elif not args.check:
            print(markdown)
        if args.json_out:
            args.json_out.write_bytes(canonical(sequence) + b'\n')
            print(f'序列 JSON 已写入 {args.json_out}', file=sys.stderr)
        return 0
    except (Invalid, ValueError, KeyError, AssertionError, OSError) as exc:
        print(f'交接演练失败：{exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
