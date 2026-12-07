"""把迁移初始状态装入租约账簿。

seed 在回放主循环之前、tick 0 之前写入，因此：

* tick 0 的容量采样能看到起始绑定/隔离；
* 每条 seed 都在账簿履历里留一条 tick=0 的 Transition，``event`` 是
  租约声明引用（如 ``dhcpd.leases#6``），地址履历可直接追到来源声明；
* 持久隔离/``ends never`` 使用远超录制跨度的哨兵刻度，不在窗口内凭空到期；
* 后续 renew/release/decline/过期仍走原有状态机，不另开分支。
"""

from ipaddress import IPv4Address

from leaseway.engine.leases import Claim
from leaseway.recording.seed import NEVER_UNTIL


def apply_seed(registry, seed):
    for entry in seed:
        # 引擎账簿以 IPv4Address 为地址键（事件侧 event.ip 同型），
        # seed 文档里是字符串，装入时归一，否则 renew/select 会查不到起始绑定。
        ip = IPv4Address(entry.ip)
        if entry.state == 'absent':
            claim = None
        else:
            until = entry.until if entry.until is not None else NEVER_UNTIL
            client = entry.client or f'lease:{entry.source_ref}'
            claim = Claim(entry.state, client, until, entry.source_ref)
        registry.put(0, entry.scope, ip, claim, entry.cause, entry.source_ref)
