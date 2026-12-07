"""ISC DHCP 租约文件 → 租径录制的可重复迁移入口。

公共 API：

* :func:`build_migration` —— 字节/字典输入，返回 :class:`MigrationResult`；
* :func:`migrate_payload` —— HTTP/JSON 请求体入口；
* :func:`parse_lease_file` —— 低层 dhcpd.leases 解析；
* :class:`MigrationRejected` —— 半条声明或结构错误时携带报告抛出。

命令行：``python3 -m leaseway.migrate migrate ...``。
"""

from leaseway.migration.build import (
    MigrationRejected,
    MigrationResult,
    build_migration,
    migrate_payload,
)
from leaseway.migration.identities import load_mapping, normalize_mac, normalize_uid
from leaseway.migration.leases import LeaseFile, parse_lease_file
from leaseway.migration.timeutil import parse_utc

__all__ = [
    'build_migration', 'migrate_payload', 'MigrationRejected', 'MigrationResult',
    'parse_lease_file', 'LeaseFile', 'load_mapping', 'normalize_mac', 'normalize_uid',
    'parse_utc',
]
