"""把 ISC dhcpd.leases 与交班后录制拼成带起始状态的 Leaseway 录制。

安全不变量：

* 同一 IP 只采用文件中最后一条**完整**声明；文件尾半条声明/词法错误
  抛 :class:`MigrationRejected`，不产出可确认的迁移录制；
* 已释放（free）与交班时已过期的 active 不生成 Claim，只留来源履历；
* 交班时仍有效的 active 生成 bound，``ends never`` 生成不到期 bound；
* abandoned、缺映射、身份冲突、同作用域同终端重复绑定、保留属主冲突
  一律落为 persistent held（隔离），绝不会悄悄进入可分配集合；
* 隔离不使用租约文件里的时间编造释放/到期时刻（until=null）。
"""

import copy
import hashlib
import math
from dataclasses import dataclass, field
from ipaddress import IPv4Address

from leaseway.archive.encoding import canonical, digest
from leaseway.errors import Invalid
from leaseway.migration.identities import load_mapping
from leaseway.migration.leases import parse_lease_file
from leaseway.migration.timeutil import iso_utc, parse_utc
from leaseway.recording.document import load_recording

TICK_SECONDS_DEFAULT = 60

# 分类 -> (seed state, cause)
CLASSIFICATION_PLAN = {
    'active_valid': ('bound', 'migration_active_valid'),
    'ends_never': ('bound', 'migration_ends_never'),
    'released': ('absent', 'migration_released'),
    'expired_at_handover': ('absent', 'migration_expired'),
    'abandoned': ('held', 'migration_abandoned'),
    'unmapped_binding': ('held', 'migration_unmapped'),
    'identity_conflict': ('held', 'migration_conflict'),
    'duplicate_client': ('held', 'migration_conflict'),
    'reserved_owner_conflict': ('held', 'migration_conflict'),
    'unsupported_state': ('held', 'migration_unresolved'),
    'out_of_scope': (None, None),
    'not_in_pool': (None, None),
}

FINDING_MESSAGES = {
    'truncated_declaration': '租约文件尾部存在半条声明，必须提供完整副本后才能确认迁移',
    'parse_error': '租约文件存在无法解析的结构',
    'missing_mapping': '声明中的 UID/MAC 没有映射到录制终端号，地址已保守隔离',
    'identity_mismatch': '同一声明的 MAC 与 UID 映射到不同终端，地址已保守隔离',
    'duplicate_client': '同一作用域内同一录制终端对应多个有效绑定，后写入声明之外的地址已隔离',
    'reserved_owner_mismatch': '迁移绑定与作用域保留属主不一致，地址已保守隔离',
    'unsupported_state': '遇到模型不支持的 binding state，地址已保守隔离',
    'not_in_pool': '租约地址不在任何作用域的动态范围/保留内，未迁入账簿',
    'out_of_scope': '租约地址不属于任何已提供作用域的前缀，未迁入账簿',
}


class MigrationRejected(Invalid):
    def __init__(self, message, report):
        super().__init__(message)
        self.report = report


@dataclass
class MigrationResult:
    raw: dict
    recording: object
    report: dict


@dataclass
class Plan:
    ip: str
    declaration: object
    scope_key: str | None
    classification: str
    client: str | None = None
    until: int | None = None
    remaining_seconds: int | None = None
    findings: list = field(default_factory=list)
    seed_state: str | None = None
    cause: str | None = None

    def to_entry(self, file_name, sha256):
        source = self.declaration.source_locator(file_name, sha256)
        ref = f'{file_name}#{self.declaration.index}'
        return {
            'ip': self.ip, 'scope': self.scope_key, 'ref': ref,
            'declaration': self.declaration.index,
            'classification': self.classification,
            'seed_state': self.seed_state, 'cause': self.cause,
            'client': self.client, 'until_tick': self.until,
            'remaining_seconds': self.remaining_seconds,
            'binding_state': self.declaration.binding_state,
            'ends_utc': source['ends_utc'], 'ends_never': self.declaration.ends_never,
            'hardware': self.declaration.hardware, 'uid_hex': self.declaration.uid_hex,
            'line': self.declaration.header_line, 'findings': self.findings,
        }


def _finding(code, severity, ip, ref, message=None, **extra):
    row = {'code': code, 'severity': severity, 'ip': ip, 'ref': ref,
           'message': message or FINDING_MESSAGES.get(code, code)}
    row.update(extra)
    return row


def _scope_for(scopes, ip):
    address = IPv4Address(ip)
    for key, scope in scopes.items():
        if address in scope.network:
            return scope
    return None


def _classify(decl, handover, tick_seconds, table, scopes, findings, leases_name):
    """返回单个权威声明的 Plan（尚未做跨地址终端冲突裁决）。"""
    ip = decl.ip
    ref = f'{leases_name}#{decl.index}'
    scope = _scope_for(scopes, ip)
    if scope is None:
        findings.append(_finding('out_of_scope', 'warning', ip, ref,
                                 detail=f'{ip} 不在任何作用域前缀内'))
        return Plan(ip, decl, None, 'out_of_scope', findings=[])
    if not scope.eligible(IPv4Address(ip)) and ip not in scope.reserved:
        findings.append(_finding('not_in_pool', 'warning', ip, ref,
                                 detail=f'{ip} 属于 {scope.key} 前缀但不在动态范围或保留中'))
        return Plan(ip, decl, scope.key, 'not_in_pool', findings=[])

    client, conflicts = table.resolve(decl.hardware, decl.uid_hex)
    for conflict in conflicts:
        findings.append(_finding('identity_mismatch', 'warning', ip, ref, detail=conflict))

    state = decl.binding_state
    if state == 'free':
        return Plan(ip, decl, scope.key, 'released', client=client,
                    seed_state='absent', cause=CLASSIFICATION_PLAN['released'][1])

    if state == 'abandoned':
        if client is None and not conflicts:
            findings.append(_finding('missing_mapping', 'warning', ip, ref,
                                     detail='abandoned 声明缺少可映射身份',
                                     hardware=decl.hardware, uid_hex=decl.uid_hex))
        return Plan(ip, decl, scope.key, 'abandoned', client=client, until=None,
                    seed_state='held', cause=CLASSIFICATION_PLAN['abandoned'][1])

    if state == 'active':
        if decl.ends_never:
            classification = 'ends_never'
            until = None
            remaining = None
        elif decl.ends_utc is not None:
            remaining = int(math.floor((decl.ends_utc - handover).total_seconds()))
            if remaining <= 0:
                return Plan(ip, decl, scope.key, 'expired_at_handover', client=client,
                            remaining_seconds=remaining, seed_state='absent',
                            cause=CLASSIFICATION_PLAN['expired_at_handover'][1])
            classification = 'active_valid'
            until = max(1, remaining // tick_seconds)
        else:
            # active 但既无 ends never 也无可解析时间：不能假设仍有效，保守隔离。
            findings.append(_finding('parse_error', 'warning', ip, ref,
                                     detail='active 声明缺少 ends 时间'))
            return Plan(ip, decl, scope.key, 'unsupported_state', client=client,
                        seed_state='held', cause=CLASSIFICATION_PLAN['unsupported_state'][1])

        if conflicts:
            return Plan(ip, decl, scope.key, 'identity_conflict', client=None, until=None,
                        seed_state='held', cause=CLASSIFICATION_PLAN['identity_conflict'][1])
        if client is None:
            findings.append(_finding('missing_mapping', 'warning', ip, ref,
                                     detail=f'{classification} 声明（{ip}）的 UID/MAC 未映射到录制终端号',
                                     hardware=decl.hardware, uid_hex=decl.uid_hex))
            return Plan(ip, decl, scope.key, 'unmapped_binding', client=None, until=None,
                        seed_state='held', cause=CLASSIFICATION_PLAN['unmapped_binding'][1])
        return Plan(ip, decl, scope.key, classification, client=client, until=until,
                    remaining_seconds=remaining,
                    seed_state='bound', cause=CLASSIFICATION_PLAN[classification][1])

    findings.append(_finding('unsupported_state', 'warning', ip, ref,
                             detail=f'binding state={state!r} 不在迁移支持集合'))
    return Plan(ip, decl, scope.key, 'unsupported_state', client=client, until=None,
                seed_state='held', cause=CLASSIFICATION_PLAN['unsupported_state'][1])


def build_migration(*, leases_bytes, leases_name='dhcpd.leases',
                    handover, tick_seconds=TICK_SECONDS_DEFAULT,
                    mapping_raw, after_raw, scopes_raw=None,
                    strict_mapping=False, mapping_name=None):
    if not isinstance(leases_bytes, (bytes, bytearray)):
        raise Invalid('租约文件内容必须以字节提供')
    if not isinstance(tick_seconds, int) or type(tick_seconds) is not int \
            or not 1 <= tick_seconds <= 86400:
        raise Invalid('tick_seconds 需为 1–86400 的整数')
    handover = parse_utc(handover) if isinstance(handover, str) else handover
    leases_sha = hashlib.sha256(bytes(leases_bytes)).hexdigest()
    try:
        leases_text = bytes(leases_bytes).decode('utf-8')
    except UnicodeDecodeError as exc:
        raise Invalid('租约文件必须是 UTF-8 文本') from exc

    try:
        lease_file = parse_lease_file(leases_text)
    except Invalid as exc:
        # 词法层失败（如未闭合字符串）同样属于不完整/不可信副本：报告并拒绝确认。
        report = {
            'format': 'leaseway-migration-report/1', 'status': 'rejected',
            'reason': 'unparseable_leases_copy', 'strict_mapping': strict_mapping,
            'handover_utc': iso_utc(handover), 'tick_seconds': tick_seconds,
            'leases': {'file': leases_name, 'sha256': leases_sha,
                       'bytes': len(leases_text.encode('utf-8')),
                       'complete_declarations': 0, 'authoritative_ips': 0,
                       'skipped_other_blocks': 0, 'truncated': [],
                       'parse_errors': [str(exc)]},
            'mapping': {'file': mapping_name}, 'counts': {}, 'seed_count': 0,
            'findings': [_finding('parse_error', 'blocker', None, None, detail=str(exc))],
            'entries': [],
        }
        raise MigrationRejected(f'租约文件无法完整解析，已报告并拒绝确认迁移：{exc}', report) from exc
    truncated_rows = [item.as_dict() for item in lease_file.truncated]
    rejection_report = {
        'format': 'leaseway-migration-report/1',
        'status': 'rejected', 'reason': 'incomplete_leases_copy',
        'strict_mapping': strict_mapping,
        'handover_utc': iso_utc(handover), 'tick_seconds': tick_seconds,
        'leases': {'file': leases_name, 'sha256': leases_sha,
                   'bytes': len(leases_text.encode('utf-8')),
                   'complete_declarations': len(lease_file.declarations),
                   'authoritative_ips': len(lease_file.authoritative()),
                   'skipped_other_blocks': lease_file.skipped_blocks,
                   'truncated': truncated_rows, 'parse_errors': lease_file.parse_errors},
        'mapping': {'file': mapping_name}, 'counts': {}, 'seed_count': 0,
        'findings': [_finding('truncated_declaration', 'blocker', item.ip,
                              f'{leases_name}:line:{item.line}', detail=item.detail)
                     for item in lease_file.truncated]
                    + [_finding('parse_error', 'blocker', None, None, detail=error)
                       for error in lease_file.parse_errors],
        'entries': [],
    }
    if lease_file.truncated or lease_file.parse_errors:
        raise MigrationRejected(
            '租约文件尾部存在半条声明或结构错误，已报告并拒绝确认迁移；请提供完整副本',
            rejection_report)

    table = load_mapping(mapping_raw)
    mapping_sha = digest(mapping_raw)

    if not isinstance(after_raw, dict):
        raise Invalid('交班后录制必须是 JSON 对象')
    if 'seed' in after_raw or 'migration' in after_raw:
        raise Invalid('交班后录制不能已包含 seed/migration；迁移起点只能来自租约文件')
    base = copy.deepcopy(after_raw)
    if scopes_raw is not None:
        if isinstance(scopes_raw, dict) and isinstance(scopes_raw.get('scopes'), list):
            base['scopes'] = copy.deepcopy(scopes_raw['scopes'])
        elif isinstance(scopes_raw, list):
            base['scopes'] = copy.deepcopy(scopes_raw)
        else:
            raise Invalid('作用域输入需为作用域数组或含 scopes 数组的录制对象')
    after_recording = load_recording(base)

    findings = []
    plans = []
    for decl in lease_file.authoritative():
        plans.append(_classify(decl, handover, tick_seconds, table,
                               after_recording.scopes, findings, leases_name))

    # 同作用域同一录制终端出现多个有效绑定：按声明序号（文件追加顺序）保留最新者，
    # 其余地址转隔离并报告冲突。
    bound_groups = {}
    for plan in plans:
        if plan.seed_state == 'bound' and plan.client:
            bound_groups.setdefault((plan.scope_key, plan.client), []).append(plan)
    for group in bound_groups.values():
        if len(group) <= 1:
            continue
        winner = max(group, key=lambda p: (p.declaration.index,
                                           p.declaration.ends_utc or handover))
        refs = [f'{leases_name}#{p.declaration.index}' for p in group]
        for plan in group:
            if plan is winner:
                continue
            plan.classification = 'duplicate_client'
            plan.seed_state = 'held'
            plan.cause = CLASSIFICATION_PLAN['duplicate_client'][1]
            plan.until = None
            findings.append(_finding(
                'duplicate_client', 'warning', plan.ip,
                f'{leases_name}#{plan.declaration.index}',
                detail=f'终端 {plan.client} 在 {plan.scope_key} 同时绑定 '
                       + '、'.join(p.ip for p in group)
                       + f'；保留最新声明 {winner.ip}（{leases_name}#{winner.declaration.index}）',
                winner_ref=f'{leases_name}#{winner.declaration.index}', refs=refs))

    # 保留地址属主与迁移绑定不一致时保守隔离。
    for plan in plans:
        if plan.seed_state != 'bound':
            continue
        scope = after_recording.scopes[plan.scope_key]
        owner = scope.reserved.get(IPv4Address(plan.ip))
        if owner is not None and owner != plan.client:
            plan.classification = 'reserved_owner_conflict'
            plan.seed_state = 'held'
            plan.cause = CLASSIFICATION_PLAN['reserved_owner_conflict'][1]
            plan.until = None
            findings.append(_finding(
                'reserved_owner_mismatch', 'warning', plan.ip,
                f'{leases_name}#{plan.declaration.index}',
                detail=f'{plan.ip} 保留给 {owner}，租约声明映射到 {plan.client}'))

    if strict_mapping and any(item['severity'] == 'warning'
                               and item['code'] in ('missing_mapping', 'identity_mismatch',
                                                    'duplicate_client', 'reserved_owner_mismatch',
                                                    'unsupported_state')
                               for item in findings):
        report = _build_report(status='rejected', handover=handover, tick_seconds=tick_seconds,
                               leases_name=leases_name, leases_sha=leases_sha,
                               lease_file=lease_file, table=table, mapping_name=mapping_name,
                               mapping_sha=mapping_sha, plans=plans, findings=findings,
                               strict_mapping=strict_mapping)
        raise MigrationRejected('严格映射模式下存在缺失映射或身份冲突，已拒绝确认迁移', report)

    seed_entries = []
    report_entries = []
    for plan in sorted(plans, key=lambda p: (p.scope_key or '', int(IPv4Address(p.ip)))):
        entry = plan.to_entry(leases_name, leases_sha)
        # 补上同 IP 的被取代声明链，便于履历核对“最后一条完整声明”。
        chain = [f'{leases_name}#{d.index}' for d in lease_file.declarations_for(plan.ip)]
        entry['declaration_chain'] = chain
        report_entries.append(entry)
        if plan.seed_state in ('bound', 'held', 'absent') and plan.scope_key:
            source = plan.declaration.source_locator(leases_name, leases_sha)
            seed_entries.append({
                'scope': plan.scope_key, 'ip': plan.ip, 'state': plan.seed_state,
                'classification': plan.classification,
                'client': plan.client if plan.seed_state == 'bound' else plan.client,
                'until': plan.until,
                'cause': plan.cause,
                'source_ref': f'{leases_name}#{plan.declaration.index}',
                'source': source,
            })

    counts = {}
    for plan in plans:
        counts[plan.classification] = counts.get(plan.classification, 0) + 1
    warning_count = sum(1 for item in findings if item['severity'] == 'warning')
    status = 'migrated_with_findings' if warning_count else 'migrated'
    report = _build_report(status=status, handover=handover, tick_seconds=tick_seconds,
                           leases_name=leases_name, leases_sha=leases_sha,
                           lease_file=lease_file, table=table, mapping_name=mapping_name,
                           mapping_sha=mapping_sha, plans=plans, findings=findings,
                           strict_mapping=strict_mapping, counts=counts,
                           entries=report_entries, seed_count=len(seed_entries))

    output = copy.deepcopy(after_raw)
    output['seed'] = seed_entries
    output['migration'] = {
        'kind': 'isc-dhcpd-leases-v1',
        'handover_utc': iso_utc(handover),
        'tick_seconds': tick_seconds,
        'leases_file': leases_name,
        'leases_sha256': leases_sha,
        'mapping_file': mapping_name,
        'mapping_sha256': mapping_sha,
        'report': report,
    }
    final_recording = load_recording(output)
    return MigrationResult(raw=output, recording=final_recording, report=report)


def _build_report(*, status, handover, tick_seconds, leases_name, leases_sha,
                  lease_file, table, mapping_name, mapping_sha, plans, findings,
                  strict_mapping, counts=None, entries=None, seed_count=None):
    return {
        'format': 'leaseway-migration-report/1',
        'status': status,
        'strict_mapping': strict_mapping,
        'handover_utc': iso_utc(handover),
        'tick_seconds': tick_seconds,
        'leases': {
            'file': leases_name, 'sha256': leases_sha,
            'bytes': len(lease_file.text.encode('utf-8')),
            'complete_declarations': len(lease_file.declarations),
            'authoritative_ips': len(lease_file.authoritative()),
            'skipped_other_blocks': lease_file.skipped_blocks,
            'truncated': [item.as_dict() for item in lease_file.truncated],
            'parse_errors': lease_file.parse_errors,
        },
        'mapping': {'file': mapping_name, 'sha256': mapping_sha, **table.stats()},
        'counts': counts or {},
        'seed_count': seed_count if seed_count is not None else 0,
        'findings': findings,
        'entries': entries or [plan.to_entry(leases_name, leases_sha) for plan in plans],
    }


def migrate_payload(payload):
    """HTTP/JSON 入口：请求体内联租约文本、映射与交班后录制。"""
    from leaseway.recording.fields import object_of
    object_of(payload, '迁移请求',
              ('leases_text', 'handover', 'mapping', 'after'),
              ('scopes', 'tick_seconds', 'strict_mapping', 'leases_name', 'mapping_name'))
    leases_text = payload['leases_text']
    if not isinstance(leases_text, str):
        raise Invalid('leases_text 必须是租约文件全文文本')
    return build_migration(
        leases_bytes=leases_text.encode('utf-8'),
        leases_name=payload.get('leases_name', 'dhcpd.leases'),
        handover=payload['handover'],
        tick_seconds=payload.get('tick_seconds', TICK_SECONDS_DEFAULT),
        mapping_raw=payload['mapping'],
        after_raw=payload['after'],
        scopes_raw=payload.get('scopes'),
        strict_mapping=bool(payload.get('strict_mapping', False)),
        mapping_name=payload.get('mapping_name'),
    )
