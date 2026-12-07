# 租径 Leaseway

租径是一个离线 HTML + Python DHCPv4 租约复盘台。它帮助园区网络值班员从已归一化的中继录制中核对地址提议、绑定、续期、释放、拒用、过期、地址容量、终端跨作用域移动和监听证据。候选地址池可与原录制在相同事件顺序下双重重放，交接件带有内容摘要，可脱离原进程复核。

## 启动

```bash
python3 -m leaseway --port 8179 --data .leaseway-data
```

打开 `http://127.0.0.1:8179/`，点击“打开园区示例”。服务只监听本机，数据目录可换为任意本地路径。项目只用 Python 标准库和浏览器原生模块。

## 录制格式

示例输入在 `examples/yard.json`。核心字段是 `scopes`、`attachments`、`events`、`windows` 和 `observations`。录制窗口为 `[0,horizon)`，事件由 `tick`、`seq` 全序。地址池范围、作用域 CIDR、中继线路和保留地址在导入时校验。监听覆盖范围也是半开区间。导入成功后会在数据目录中以规范 JSON 和 SHA-256 摘要保存。

## 换网合并

`examples/identities.json` 把两份已能分别回放的录制放进共同刻度：`examples/yard.json` 来自接入控制器（偏移 0），`examples/night.json` 来自客户端标识（偏移 26）。清单的 `devices[].tickets` 在 `[start,end)` 内把来源标签判给一台物理设备，同一设备可同时持有两个作用域的工单，同一标签也可在不同时段归于不同设备。

打开“换网合并示例”或在侧栏选择合并清单。合并工作面按每段真实租约的有效期列出可确认身份、仍无凭证片段、旧地址实际释放时刻、地址换主，以及同一来源同一标签的互斥工单。冲突不选边，双方工单与命中租约的履历都保留。工单覆盖表把每个标签的空白时段单独列出。来源编号、事件数、决策数和重放摘要保持各自录制原样，可点击“复核来源编号与重放”重新计算。

示例里还能看到两类边界：`cid-9a1` 在 31–38 刻度被两张互斥工单判给两台设备，冲突片段保留两边的工单与命中租约；同一标签在 40 刻度之后由“旧标识回收机”接替，归入设备 `recycled-9a1` 的新租约，因此同一标签跨设备的重用与同刻冲突是分开呈现的。

## 工作面

- 地址池显示指定刻度的容量构成、地址履历和交换结果。
- 中继附着显示未知、停用和正确附着的处理原因，并列出跨作用域绑定。
- 监听证据只在有覆盖时把未观测到的预期答复标为缺失，覆盖外显示未知。
- 候选改动支持作用域动态范围、保留规则和租期参数，分别重放基线和候选并输出差异。结果可封存为交接凭据，并在独立入口重新加载和复算。

## HTTP 入口

`GET /api/recordings`、`POST /api/recordings`、`GET /api/recordings/{id}/board`、`GET /api/recordings/{id}/frame?scope=loom&tick=5`、`GET /api/recordings/{id}/address?scope=loom&ip=192.0.2.10`、`GET /api/recordings/{id}/relays`、`GET /api/recordings/{id}/evidence`、`POST /api/recordings/{id}/compare`、`POST /api/recordings/{id}/handoffs` 和 `POST /api/handoffs/verify`。

合并入口：`GET /api/identities`、`POST /api/identities`、`GET /api/identities/{id}/merge`、`GET /api/identities/{id}/verify` 和 `POST /api/identities/verify`。

## 验证边界

生产流程验证使用示例录制、真实 HTTP 请求、浏览器工作面入口、候选双重重放及交接复核。正式自动化测试套件留待后续开发，`.project-runtime.json` 中标记为 `deferred`。
