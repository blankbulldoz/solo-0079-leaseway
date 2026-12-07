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
- 主备交接离线工况用快照刻度、各作用域完整接收水位、备节点独占段和片段证据，排演交割后的续租、新申请与释放；报告区分安全续租、存疑占用、冲突冻结和独占段新分配，补入迟到批次后逐批重跑并把变化归因为水位扩大、绑定证实或冲突仲裁，刻度与地址均可点回地址池帧和履历。

## 主备交接演练

内置可运行工况 `examples/handoff-drill.json`（含完整基础录制，三个作用域、三个迟到批次）：

```bash
# 内置验收：初始视图同时出现安全续租 / 存疑占用 / 冲突冻结 / 独占段新分配，
# 外来终端拿不到存疑或冲突地址，且 B1/B2/B3 分别触发三类归因
python3 -m leaseway.drill examples/handoff-drill.json --check
# 输出 Markdown 交接报告与完整阶段序列 JSON（--stage 可选 initial/after:B1/after:B2/after:B3）
python3 -m leaseway.drill examples/handoff-drill.json --md handoff-report.md --json sequence.json
```

启动工作台后打开「主备交接」页，会自动载入内置演练；也可用页内入口载入自己的工况 JSON。报告中的刻度芯片跳到对应作用域帧，地址芯片跳到地址履历。程序化入口：`POST /api/drills/run`，请求体为工况对象或 `{"scenario": {...}, "applied_batches": [...]}`；静态示例在 `/examples/handoff-drill.json`。

## HTTP 入口

`GET /api/recordings`、`POST /api/recordings`、`GET /api/recordings/{id}/board`、`GET /api/recordings/{id}/frame?scope=loom&tick=5`、`GET /api/recordings/{id}/address?scope=loom&ip=192.0.2.10`、`GET /api/recordings/{id}/relays`、`GET /api/recordings/{id}/evidence`、`POST /api/recordings/{id}/compare`、`POST /api/recordings/{id}/handoffs`、`POST /api/handoffs/verify` 和 `POST /api/drills/run`（静态工况 `/examples/handoff-drill.json`）。

## 验证边界

生产流程验证使用示例录制、真实 HTTP 请求、浏览器工作面入口、候选双重重放及交接复核。正式自动化测试套件留待后续开发，`.project-runtime.json` 中标记为 `deferred`。
