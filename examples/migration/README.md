# 旧 DHCP 租约迁移入口（r010）

把园区仍在运行的、**不启用故障转移**的 ISC DHCP 服务器的 `dhcpd.leases`
完整副本，迁移成租径的标准录制（`format: 1`）作为交班后的历史起点，再与
交班后录制拼接回放。迁移产物是普通租径录制：可导入工作台、参与候选双重
比较、封存为交接凭据并离线复算。

## 可重复运行的命令

```bash
python3 -m leaseway.migrate migrate \
  --leases examples/migration/campus-active.leases \
  --handover 2026-12-06T08:00:00Z \
  --mapping examples/migration/mapping.json \
  --after   examples/migration/after-shift.json \
  --scopes  examples/migration/scopes.json \
  --tick-seconds 60 \
  --out     examples/migration/out/campus-active.json \
  --report  examples/migration/out/campus-active.report.json
```

也可以用等价入口 `python3 -m leaseway.migration migrate ...`。相同输入
（含相同 UTC 交班点、相同 `tick-seconds`）产出规范内容完全一致的录制；
连续两次运行的输出字节相同。

输入五项：

| 输入 | 参数 | 说明 |
| --- | --- | --- |
| 租约文件完整副本 | `--leases` | 真实 ISC `dhcpd.leases` 文本；按文件顺序解析 `lease ip { ... }` 声明 |
| 交班点 | `--handover` | 必须带明确时区（`Z` 或 `+08:00`）；裸时间拒绝。租约内时间按 UTC 解释 |
| 身份映射 | `--mapping` | UID 或硬件地址 → 录制终端号（即交班后事件里的 `client` 字符串） |
| 已有作用域 | `--scopes` | 作用域数组，或含 `scopes` 的完整录制；缺省使用 `--after` 内的 `scopes` |
| 交班后录制 | `--after` | 租径 `format: 1` 录制 JSON，事件刻度以交班点为 tick 0 |

`tick-seconds` 把租约 `ends` 的 UTC 剩余秒数换算为账簿到期刻度
（`until = floor(剩余秒 / tick-seconds)`，至少 1）；样例用 60 秒/刻度，
交班后录制的 `lease_ticks=12` 与之同尺度。

程序化/HTTP 入口：`leaseway.migration.build_migration(...)`、
`leaseway.migration.migrate_payload(payload)`，以及 `POST /api/migrations`
（请求体字段为 `leases_text, handover, mapping, after`，可选
`scopes, tick_seconds, strict_mapping, leases_name, mapping_name`）。

## 解释与安全规则

* **重复 IP**：同一 IP 在文件中出现多条声明时，只采用最后一条**完整**
  声明；更早声明保留在报告 `entries[].declaration_chain` 和录制履历中。
* **文件尾半条声明**：未闭合的 `lease {` 块、只有 `lease ip` 表头、
  未闭合字符串或括号不配平，都会写入报告（`leases.truncated` /
  `leases.parse_errors` 与 `findings` 中的 `blocker`），命令以退出码 **2**
  拒绝确认迁移，不写出录制。见 `campus-truncated.leases` 与
  `out/campus-truncated.report.json`。
* **四类起始状态分清**（报告 `counts` 与每条 `classification`）：
  * `released`（`binding state free`）：不生成占用，只在地址履历留
    `migration_released` 来源行，地址可正常分配/复用；
  * `active_valid`（`active` 且 `ends` 晚于交班点）：生成 `bound`，
    `until` 由 UTC 剩余时间换算；
  * `ends_never`（`ends never`）：生成不到期 `bound`（回放用远端哨兵
    刻度，窗口内不会凭空到期）；
  * `abandoned`（`binding state abandoned`）：落为 `held` 隔离，
    `until=null`，**不**用文件时间编造释放/到期时刻。
  * 另有 `expired_at_handover`（active 但 `ends ≤ 交班点`）按无占用处理。
* **缺映射/冲突不静默可分配**：active/never/abandoned 声明的 MAC 与 UID
  都映射不到录制终端、MAC 与 UID 映射到不同终端、同一作用域同一终端
  对应多个有效绑定（保留文件序号最大的声明，其余隔离）、迁移绑定与保留
  属主不一致、未知 `binding state`、地址不在作用域前缀/池内——这些地址
  一律落为持久 `held` 或排除出账簿，并在报告 `findings` 中列出
  （`missing_mapping`、`identity_mismatch`、`duplicate_client`、
  `reserved_owner_mismatch`、`unsupported_state`、`not_in_pool`、
  `out_of_scope`）。`--strict-mapping` 可把身份类发现升级为拒绝。
* **履历可查来源**：每条 seed 在 tick 0 写入一条地址履历 Transition，
  `event` 为 `文件名#声明序号`（如 `campus-active.leases#6`）；录制的
  `migration.report.entries[].source` 与 seed 的 `source` 带文件
  SHA-256、声明序号、行号、原始 `starts/ends/binding state/MAC/UID`。
  地址查询 `GET /api/recordings/{id}/address?scope=campus&ip=...`
  返回 `transitions` 与 `seed_sources`。

## 样例如何验证续租与复用

`campus-active.leases`（样例 A）与 `campus-reuse.leases`（样例 B）使用
**同一交班点** `2026-12-06T08:00:00Z`、同一 `mapping.json`、同一
`after-shift.json`，唯一差异是 `192.0.2.10` 的最后一条声明：

| 交班后事件 | 样例 A（.10 最后声明 active，ends 09:30） | 样例 B（.10 最后声明 free，07:58 释放） |
| --- | --- | --- |
| `a01` tick1 `renew 屏-41 .10` | **ACK renewed**，until 13（来自声明 #6 的绑定） | **NAK no_matching_claim** |
| `a02` tick2 `discover 屏-41` | OFFER .10，原因 `existing`（复用持有地址） | OFFER .10，原因 `dynamic`（重新复用） |
| `a03` tick3 `select 屏-41 .10` | ACK `already_bound`，租期不变 | ACK `selected`，until 15 |
| `a04/a05` | 秤-07 复用 free 声明的 `.12` → OFFER/ACK | 同左 |
| `a09` | 盒-05 的 `ends never` `.11` 续租 → ACK until 20 | 同左 |
| `a10–a12` | 车-18 释放种子 `.14` 后 discover 重新拿回 `.14` | 同左 |
| `a06/a13` | abandoned `.13` 与缺映射 `.16` 始终隔离，池耗尽无答复 | 同左 |

证据核对也随之分化：同一份观察里 `a01=ack .10` 在 A 为 `confirmed`
（汇总 confirmed 4），在 B 为 `different`（confirmed 3、different 1）。

参考产物在 `out/`（由上面的命令生成；截断样例只生成
`campus-truncated.report.json`，退出码 2）。

## 进入原有比较与离线复核

1. 把 `out/campus-active.json` 用工作台“导入录制”或
   `POST /api/recordings` 导入；它与普通录制一样有 64 位规范摘要编号。
2. 地址池/履历/监听/候选比较全部可用；候选若把 seed 地址切出范围会被
   拒绝（与“保留越界拒绝候选”同一边界）。
3. 在候选页封存交接凭据，下载后可在任意空数据目录用
   `POST /api/handoffs/verify` 或 `Workspace.verify` 独立重算。
4. 向后兼容：`examples/migration/fixtures/yard-handoff-issued.json` 是
   用迁移功能之前的代码为 `examples/yard.json` 封存的交接凭据
   （recording_id `0653f419…0df0dcb`）；新代码仍验证通过，yard 录制
   编号与全部 26 个事件决策、证据汇总保持不变。

## 自动化验证

```bash
python3 -m unittest discover -s tests -v
```

`tests/test_migration.py` 共 27 个用例，覆盖解析、分类、冲突安全、
A/B 分化答复、履历来源、比较/交接复核、旧凭据编号、CLI 可重复性与
HTTP 入口。项目原有 10 项生产流程检查（`.project-runtime.json`）
在本分支全部通过；新增的 `migration-lease-import` 检查会直接运行该套件
（合计 11 项检查全部通过）。
