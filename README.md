# 租径 Leaseway

租径是一个离线 HTML + Python DHCPv4 租约复盘台。它帮助园区网络值班员从已归一化的中继录制中核对地址提议、绑定、续期、释放、拒用、过期、地址容量、终端跨作用域移动和监听证据。候选地址池可与原录制在相同事件顺序下双重重放，交接件带有内容摘要，可脱离原进程复核。

## 启动

```bash
python3 -m leaseway --port 8179 --data .leaseway-data
```

打开 `http://127.0.0.1:8179/`，点击“打开园区示例”。服务只监听本机，数据目录可换为任意本地路径。项目只用 Python 标准库和浏览器原生模块。

DHCPv6 前缀委派（PD）是**独立入口**：打开 `http://127.0.0.1:8179/pd/`（DHCPv4 页头也有“DHCPv6 前缀委派入口”链接，PD 页可返回 DHCPv4）。它与 DHCPv4 共用同一进程、内容库和交互模式，但录制格式、`pd-recordings/` 内容组、`/api/pd/...` API 与 `/pd/` 页面相互独立，不收发报文，只复盘归一化的申请、续期、释放语义。

## DHCPv6 前缀委派

PD 录制顶层为 `{"format":1,"family":"dhcpv6-pd","caption":...,"horizon":N,"prefixes":[...],"events":[...]}`。`prefixes` 是上游聚合前缀（`cidr` 必须是规范 IPv6 前缀），带 `preferred_ticks`、`valid_ticks`（有效期限 ≥ 首选期限）和可选 `lengths`（供给表固定列出的长度）。事件按 `(tick,seq)` 全序，同刻度先处理到期再按序处理事件；身份键是 `(duid, iaid)`：

- `request`：`{id,tick,seq,kind:"request",duid,iaid,pool,length}`，在聚合内取数值最低、按长度对齐且不与任何有效占用重叠的块；不同客户端可申请不同长度。
- `renew`：`{...,kind:"renew",duid,iaid,pool,prefix}`，只续同一 DUID+IAID 持有的相符块，从续租刻度重置首选/有效两段期限并恢复“首选中”。
- `release`：`{...,kind:"release",duid,iaid,pool,prefix}`，立即归还块。

越过首选期限但未过有效期限的委派状态为“已过首选·仍有效”，仍占住前缀（父块/子块重叠都拒绝）；到达有效刻度才真正失效，且到期先于同刻事件，同刻度后续申请可复用。页面供给表逐长度给出 `可委派/总数`、受占用网格块数和状态徽章：`仍可委派`、`空位聚不成大块`（有空闲地址但切不出对齐大块，`fragmented`）、`空间已用完`（`exhausted`）。DUID+IAID 明细页展示当前持有与完整边界履历（申请、首选转弃用刻度、续租、释放、有效到期可复用刻度及源事件）；点击持有表行可直接跳转查询。

两个内置演练（PD 页头按钮直接打开，也可在导入后从录制下拉切换）：

- **大块碎片演练 `examples/pd-fragment.json`**（聚合 `2001:db8:b000::/56`，首选 5 / 有效 15）：t0 以 16 个 `/60` 申请按每 4 格一组填满四个 `/58` 大格，t1 释放 12 个临时块，只在每个 `/58` 大格留下一个稀疏 `/60` 锚点。t8 的 `/58` 申请得到 `fragmented` 拒绝而 `/60` 还有 12 块；t10 续租 A0、t13 释放 A2 改变后续结果；t14 大网乙取得 Q2，t15 两个锚点同刻有效到期后大网丙复用 Q1，t16 大网丁取得 Q3，t20 大网丙在首选截止同刻续租，t25 A0 到期后大网戊复用 Q0；t27 四个 `/58` 全被大块占满，同一长度从 `fragmented` 变为 `exhausted`。
- **`/32` 稀疏样本 `examples/pd-sparse32.json`**（聚合 `2001:db8::/32`）：只有 5 个稀疏 `/48` 委派，供给表精确核算到 `/64` 的 2³² 网格（区间计数、不枚举）；t20 释放 `2001:db8:3::/48` 后，t30 的 `/56` 申请落到 `2001:db8:3::/56`，可拖刻度查帧并逐档比较剩余供给。

PD HTTP 入口：`GET /api/pd/recordings`、`POST /api/pd/recordings`、`GET /api/pd/recordings/{id}/board`、`GET /api/pd/recordings/{id}/frame?pool=agg&tick=8`、`GET /api/pd/recordings/{id}/delegation?duid=...&iaid=1100[&pool=agg]`。

PD 验收（45 项断言，含真实 HTTP 与 DHCPv4 回归）：

```bash
python3 scripts/verify_pd.py
```

重新生成并自检两个 PD 示例：`python3 scripts/build_pd_examples.py`。

## 录制格式

示例输入在 `examples/yard.json`。核心字段是 `scopes`、`attachments`、`events`、`windows` 和 `observations`。录制窗口为 `[0,horizon)`，事件由 `tick`、`seq` 全序。地址池范围、作用域 CIDR、中继线路和保留地址在导入时校验。监听覆盖范围也是半开区间。导入成功后会在数据目录中以规范 JSON 和 SHA-256 摘要保存。

## 工作面

- 地址池显示指定刻度的容量构成、地址履历和交换结果。
- 中继附着显示未知、停用和正确附着的处理原因，并列出跨作用域绑定。
- 监听证据只在有覆盖时把未观测到的预期答复标为缺失，覆盖外显示未知。
- 候选改动支持作用域动态范围、保留规则和租期参数，分别重放基线和候选并输出差异。结果可封存为交接凭据，并在独立入口重新加载和复算。

## HTTP 入口

`GET /api/recordings`、`POST /api/recordings`、`GET /api/recordings/{id}/board`、`GET /api/recordings/{id}/frame?scope=loom&tick=5`、`GET /api/recordings/{id}/address?scope=loom&ip=192.0.2.10`、`GET /api/recordings/{id}/relays`、`GET /api/recordings/{id}/evidence`、`POST /api/recordings/{id}/compare`、`POST /api/recordings/{id}/handoffs` 和 `POST /api/handoffs/verify`。DHCPv6 PD 使用独立的 `/api/pd/recordings` 命名空间，见上节。

## 验证边界

生产流程验证使用示例录制、真实 HTTP 请求、浏览器工作面入口、候选双重重放及交接复核。`.project-runtime.json` 登记的 10 项 DHCPv4 工作流检查全部保持通过；DHCPv6 PD 另有 `python3 scripts/verify_pd.py`（45 项断言，覆盖演练弧线、供给分类、校验拒绝路径、PD HTTP 入口与 DHCPv4 回归），并用真实 Chromium 对 `/pd/` 完成了点击演练、刻度拖动、明细跳转和 `/` 原工作面回归（无控制台错误）。正式自动化测试套件留待后续开发，`.project-runtime.json` 中标记为 `deferred`。
