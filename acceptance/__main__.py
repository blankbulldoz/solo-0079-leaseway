"""One-command entry: acceptance, self-check, and readable report."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import runner
import selftest
import summary


def main(argv=None):
    parser = argparse.ArgumentParser(description='运行租约所有者验收、自证并生成报告')
    parser.add_argument('--seed', type=int, default=None,
                        help='生成小录制的种子；默认沿用 runner 的默认种子')
    parser.add_argument('--base-url', help='检查已在运行的外部实例，而非临时启动')
    parser.add_argument('--out-dir', type=Path, default=HERE,
                        help='报告与生成的录制输出目录，默认 acceptance/')
    args = parser.parse_args(argv)
    out_dir = args.out_dir
    report = out_dir / 'report.json'
    self_report = out_dir / 'selftest.json'
    markdown = out_dir / 'report.md'

    runner_args = ['--out', str(report)]
    if args.seed is not None:
        runner_args += ['--seed', str(args.seed)]
    if args.base_url:
        runner_args += ['--base-url', args.base_url]
    status = runner.main(runner_args)
    selftest_status = selftest.main(['--out', str(self_report)])
    summary.main(['--acceptance', str(report), '--selftest', str(self_report),
                  '--out', str(markdown)])
    return 0 if status == 0 and selftest_status == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
