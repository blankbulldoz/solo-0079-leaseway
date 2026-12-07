"""租径迁移命令行入口。

示例（可重复运行，相同输入产出相同规范内容）::

    python3 -m leaseway.migrate migrate \
      --leases examples/migration/campus-active.leases \
      --handover 2026-12-06T08:00:00Z \
      --mapping examples/migration/mapping.json \
      --after examples/migration/after-shift.json \
      --scopes examples/migration/scopes.json \
      --tick-seconds 60 \
      --out examples/migration/out/campus-active.json \
      --report examples/migration/out/campus-active.report.json

租约文件尾有半条声明时，报告写入 ``--report`` 并以退出码 2 拒绝确认；
缺映射/冲突地址会被保守隔离并在报告中列出，不影响录制生成。
"""

import argparse
import json
import sys
from pathlib import Path

from leaseway.archive.encoding import canonical, decode
from leaseway.errors import Invalid
from leaseway.migration.build import MigrationRejected, build_migration


def _read_json(path, label):
    try:
        return decode(Path(path).read_bytes())
    except FileNotFoundError as exc:
        raise Invalid(f'{label}不存在：{path}') from exc


def _write_json(path, data, canonical_form=False):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if canonical_form:
        target.write_bytes(canonical(data))
    else:
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
                           encoding='utf-8')


def build_parser():
    parser = argparse.ArgumentParser(
        prog='python3 -m leaseway.migrate',
        description='把 ISC dhcpd.leases 完整副本迁移为带起始状态的租径录制')
    sub = parser.add_subparsers(dest='command')
    migrate = sub.add_parser('migrate', help='执行迁移并写出录制与报告')
    migrate.add_argument('--leases', required=True, type=Path,
                         help='dhcpd.leases 完整副本路径')
    migrate.add_argument('--handover', required=True,
                         help='交班点 UTC，ISO 8601 带时区，如 2026-12-06T08:00:00Z')
    migrate.add_argument('--mapping', required=True, type=Path,
                         help='UID/MAC 到录制终端号的映射 JSON')
    migrate.add_argument('--after', required=True, type=Path,
                         help='交班后录制 JSON（租径 format 1 文档，含作用域/附着/事件）')
    migrate.add_argument('--scopes', type=Path,
                         help='可选：已有作用域数组或含 scopes 的录制；缺省使用 --after 内 scopes')
    migrate.add_argument('--tick-seconds', type=int, default=60,
                         help='一个离散刻度对应的秒数，用于把租约 UTC 剩余时间换为到期刻度（默认 60）')
    migrate.add_argument('--strict-mapping', action='store_true',
                         help='存在缺映射/身份冲突时也拒绝迁移（默认保守隔离并继续）')
    migrate.add_argument('--out', type=Path,
                         help='迁移后录制 JSON 输出路径；缺省写到标准输出')
    migrate.add_argument('--report', type=Path,
                         help='迁移报告 JSON 输出路径；使用 --out 时缺省为 <out>.report.json')
    migrate.add_argument('--canonical', action='store_true',
                         help='输出规范紧凑 JSON（SHA-256 即内容编号形式）')
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command != 'migrate':
        parser.print_help()
        return 2

    report_path = args.report
    if report_path is None and args.out is not None:
        report_path = args.out.with_name(args.out.stem + '.report.json')

    try:
        try:
            leases_bytes = args.leases.read_bytes()
        except FileNotFoundError as exc:
            raise Invalid(f'租约文件不存在：{args.leases}') from exc
        mapping_raw = _read_json(args.mapping, '映射文件')
        after_raw = _read_json(args.after, '交班后录制')
        scopes_raw = _read_json(args.scopes, '作用域文件') if args.scopes else None
        result = build_migration(
            leases_bytes=leases_bytes, leases_name=args.leases.name,
            handover=args.handover, tick_seconds=args.tick_seconds,
            mapping_raw=mapping_raw, after_raw=after_raw, scopes_raw=scopes_raw,
            strict_mapping=args.strict_mapping, mapping_name=args.mapping.name)
    except MigrationRejected as exc:
        if report_path:
            _write_json(report_path, exc.report)
        print(f'迁移被拒绝：{exc}', file=sys.stderr)
        if report_path:
            print(f'拒绝报告：{report_path}', file=sys.stderr)
        return 2
    except Invalid as exc:
        print(f'迁移输入无效：{exc}', file=sys.stderr)
        return 2

    if report_path:
        _write_json(report_path, result.report)
    stream = sys.stdout if args.out else sys.stderr
    if args.out:
        _write_json(args.out, result.raw, canonical_form=args.canonical)
        print(f'已生成迁移录制：{args.out}', file=stream)
    else:
        if args.canonical:
            sys.stdout.buffer.write(canonical(result.raw))
        else:
            sys.stdout.write(json.dumps(result.raw, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    counts = result.report['counts']
    findings = len(result.report['findings'])
    print(f"交班点 {result.report['handover_utc']} · 权威声明 {result.report['leases']['authoritative_ips']} 个 IP"
          f" · 起始状态 {result.report['seed_count']} 条 · 分类 {json.dumps(counts, ensure_ascii=False)}"
          f" · 发现 {findings} 项 · 状态 {result.report['status']}", file=stream)
    if report_path:
        print(f'迁移报告：{report_path}', file=stream)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
