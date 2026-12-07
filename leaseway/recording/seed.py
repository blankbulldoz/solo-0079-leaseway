"""录制的可选迁移初始状态（seed）。

普通录制从空账簿回放；由 ``dhcpd.leases`` 迁移生成的录制携带 ``seed``：
交班点（tick 0）已经存在的地址状态。每条 seed 都带 ``source_ref`` 与
``source`` 定位到租约文件中的具体声明，地址履历因此可以追到起始状态来源。

``state`` 与账簿状态机对齐：

* ``bound`` —— 交班时仍有效的绑定；``until=null`` 表示 ``ends never``；
* ``held`` —— 隔离（``abandoned`` 或缺失映射/冲突的保守扣留）；
  ``until=null`` 表示不在本录制窗口内编造到期时间；
* ``absent`` —— 已释放或交班时已到期：不放回 Claim，只留一条来源履历。
"""

from dataclasses import dataclass
from ipaddress import IPv4Address

from leaseway.errors import Invalid
from leaseway.recording.fields import address, integer, object_of, text

SEED_STATES = ('bound', 'held', 'absent')

# 与 engine.seed.NEVER_TICK 保持一致；null until 在回放时换成本哨兵。
NEVER_UNTIL = 10**12


@dataclass(frozen=True)
class SeedEntry:
    scope: str
    ip: str
    state: str
    source_ref: str
    classification: str | None = None
    client: str | None = None
    until: int | None = None
    cause: str = 'migration_seed'
    source: dict | None = None

    def as_dict(self):
        result = {
            'scope': self.scope, 'ip': self.ip, 'state': self.state,
            'source_ref': self.source_ref, 'cause': self.cause,
        }
        if self.classification is not None:
            result['classification'] = self.classification
        if self.client is not None:
            result['client'] = self.client
        if self.until is not None:
            result['until'] = self.until
        if self.source is not None:
            result['source'] = self.source
        return result


def load_seed(raw, scopes):
    if raw is None:
        return ()
    if not isinstance(raw, list) or len(raw) > 4096:
        raise Invalid('迁移初始状态 seed 必须是不超过 4096 项的数组')
    entries = []
    seen = set()
    for position, item in enumerate(raw, 1):
        object_of(item, f'seed[{position}]',
                  ('scope', 'ip', 'state', 'source_ref'),
                  ('classification', 'client', 'until', 'cause', 'source'))
        scope_key = text(item['scope'], f'seed[{position}]作用域')
        if scope_key not in scopes:
            raise Invalid(f'seed[{position}]引用不存在的作用域 {scope_key}')
        ip = str(address(item['ip'], f'seed[{position}]地址'))
        if IPv4Address(ip) not in scopes[scope_key].network:
            raise Invalid(f'seed[{position}]地址 {ip} 不属于作用域 {scope_key} 的前缀')
        state = text(item['state'], f'seed[{position}]状态')
        if state not in SEED_STATES:
            raise Invalid(f'seed[{position}]状态需为 bound、held 或 absent')
        ref = text(item['source_ref'], f'seed[{position}]来源引用')
        cause = text(item['cause'], f'seed[{position}]履历原因') if 'cause' in item else 'migration_seed'
        classification = (text(item['classification'], f'seed[{position}]分类')
                          if 'classification' in item else None)
        client = None
        if item.get('client') is not None:
            client = text(item['client'], f'seed[{position}]终端')
        until = None
        if item.get('until') is not None:
            until = integer(item['until'], f'seed[{position}]到期刻度', 0, NEVER_UNTIL)
        if state == 'absent' and until is not None:
            raise Invalid(f'seed[{position}] absent 状态不能携带到期刻度')
        if 'source' in item and item['source'] is not None and not isinstance(item['source'], dict):
            raise Invalid(f'seed[{position}]来源必须是对象')
        key = (scope_key, ip)
        if key in seen:
            raise Invalid(f'迁移初始状态在同一作用域重复地址：{scope_key} {ip}')
        seen.add(key)
        entries.append(SeedEntry(scope_key, ip, state, ref, classification, client,
                                 until, cause, dict(item['source']) if item.get('source') else None))
    return tuple(entries)


def load_migration_meta(raw):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise Invalid('迁移元数据 migration 必须是对象')
    if raw.get('kind') != 'isc-dhcpd-leases-v1':
        raise Invalid('migration.kind 必须是 isc-dhcpd-leases-v1')
    handover = raw.get('handover_utc')
    if not isinstance(handover, str) or not handover.strip():
        raise Invalid('migration.handover_utc 必须是明确的 UTC 时间字符串')
    return dict(raw)
