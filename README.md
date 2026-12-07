# 租径 Leaseway

租径是一个离线 HTML + Python DHCPv4 租约复盘台。它帮助园区网络值班员从已归一化的中继录制中核对地址提议、绑定、续期、释放、拒用、过期、地址容量、终端跨作用域移动和监听证据。候选地址池可与原录制在相同事件顺序下双重重放，交接件带有内容摘要，可脱离原进程复核。

## 启动

```bash
python3 -m leaseway --port 8179 --data .leaseway-data
```

打开 `http://127.0.0.1:8179/`，点击“打开园区示例”。服务只监听本机，数据目录可换为任意本地路径。项目只用 Python 标准库和浏览器原生模块。

## 录制格式

示例输入在 `examples/yard.json`。核心字段是 `scopes`、`attachments`、`events`、`windows` 和 `observations`。录制窗口为 `[0,horizon)`，事件由 `tick`、`seq` 全序。地址池范围、作用域 CIDR、中继线路和保留地址在导入时校验。监听覆盖范围也是半开区间。导入成功后会在数据目录中以规范 JSON 和 SHA-256 摘要保存。

## 工作面

- 地址池显示指定刻度的容量构成、地址履历和交换结果。
- 中继附着显示未知、停用和正确附着的处理原因，并列出跨作用域绑定。
- 监听证据只在有覆盖时把未观测到的预期答复标为缺失，覆盖外显示未知。
- 候选改动支持作用域动态范围、保留规则和租期参数，分别重放基线和候选并输出差异。结果可封存为交接凭据，并在独立入口重新加载和复算。

## 旧 dhcpd.leases 迁移

园区旧的无故障转移 ISC DHCP 服务器可把 `dhcpd.leases` 完整副本迁为带交班起点的录制，再回放交班后交换。入口：

```bash
python3 -m leaseway.migrate migrate \
  --leases examples/migration/campus-active.leases \
  --handover 2026-12-06T08:00:00Z \
  --mapping examples/migration/mapping.json \
  --after examples/migration/after-shift.json \
  --scopes examples/migration/scopes.json \
  --out migrated.json --report migrated.report.json
```

同一 IP 按最后一条完整声明解释；文件尾半条声明会报告并以退出码 2 拒绝确认。迁移分清已释放、交班时有效绑定、`ends never` 与 `abandoned`；缺映射或冲突地址保守隔离，不会变成可分配，隔离不编造释放时间。每条起始状态都带租约声明引用（文件 SHA-256、序号、行号），地址履历可追到来源。产物是标准 `format: 1` 录制，可直接导入工作台、参与候选比较和交接凭据复核。完整样例（A 续租 / B 复用对照、截断样例、映射、报告）与 26 个自动化用例见 `examples/migration/README.md` 和 `tests/test_migration.py`，HTTP 入口为 `POST /api/migrations`，浏览器“租约迁移”页可粘贴执行。

## HTTP 入口

`GET /api/recordings`、`POST /api/recordings`、`GET /api/recordings/{id}/board`、`GET /api/recordings/{id}/frame?scope=loom&tick=5`、`GET /api/recordings/{id}/address?scope=loom&ip=192.0.2.10`、`GET /api/recordings/{id}/relays`、`GET /api/recordings/{id}/evidence`、`POST /api/recordings/{id}/compare`、`POST /api/recordings/{id}/handoffs`、`POST /api/handoffs/verify` 和 `POST /api/migrations`。

## 验证边界

生产流程验证使用示例录制、真实 HTTP 请求、浏览器工作面入口、候选双重重放及交接复核。`python3 -m unittest discover -s tests` 覆盖旧租约迁移的解析、分类、安全隔离、A/B 答复分化、履历来源、比较与离线复核及向后编号兼容；`.project-runtime.json` 中的 10 项工作流检查全部通过。浏览器端到端人工核对仍按既有方式进行。
