# 租径 Leaseway

租径是一个离线 HTML + Python DHCPv4 租约复盘台。它帮助园区网络值班员从已归一化的中继录制中核对地址提议、绑定、续期、释放、拒用、过期、地址容量、终端跨作用域移动和监听证据。候选地址池可与原录制在相同事件顺序下双重重放，交接件带有内容摘要，可脱离原进程复核。

## 启动

```bash
python3 -m leaseway --port 8179 --data .leaseway-data
```

打开 `http://127.0.0.1:8179/`，点击“打开园区示例”。服务只监听本机，数据目录可换为任意本地路径。项目只用 Python 标准库和浏览器原生模块。

## 录制格式

示例输入在 `examples/yard.json`，批次监听示例在 `examples/batches.json`。核心字段是 `scopes`、`attachments`、`events`、`windows`、`observations`，以及可选的 `captures`。录制窗口为 `[0,horizon)`，事件由 `tick`、`seq` 全序。

`captures` 表示攒成批次才落盘的监听答复。每条给出中继线路、闭区间 `[start,end]`、回复类型，地址与终端标识可省略；省略的字段不参与兼容判定。带 `event` 的 `observations` 先占定对应交换，批次答复只与其余预期交换一对一配对；地址或身份缺失时只按已知字段比较。同一线路内的交叠批次按每条线路各算一次最大配对，并据交替可达性给出与输入顺序无关的结论：最大配对里都确认的交换为“确认”，只被部分最大配对覆盖的为“只能算可能”，兼容不到任何批次且覆盖内的为“缺失”，覆盖外为“未知”，兼容不到任何交换的批次为“无法配对”。地址池范围、作用域 CIDR、中继线路和保留地址在导入时校验。监听覆盖范围也是半开区间。导入成功后会在数据目录中以规范 JSON 和 SHA-256 摘要保存。

## 工作面

- 地址池显示指定刻度的容量构成、地址履历和交换结果。
- 中继附着显示未知、停用和正确附着的处理原因，并列出跨作用域绑定。
- 监听证据只在有覆盖时把未观测到的预期答复标为缺失，覆盖外显示未知；批次答复额外列出每条回复的兼容交换、每条线路的配对摘要和证据缺口。
- 候选改动支持作用域动态范围、保留规则和租期参数，分别重放基线和候选并输出差异。结果可封存为交接凭据，并在独立入口重新加载和复算。

## HTTP 入口

`GET /api/recordings`、`POST /api/recordings`、`GET /api/recordings/{id}/board`、`GET /api/recordings/{id}/frame?scope=loom&tick=5`、`GET /api/recordings/{id}/address?scope=loom&ip=192.0.2.10`、`GET /api/recordings/{id}/relays`、`GET /api/recordings/{id}/evidence`（含 `captures` 与 `lines` 批次摘要）、`POST /api/recordings/{id}/compare`、`POST /api/recordings/{id}/handoffs` 和 `POST /api/handoffs/verify`。

## 验证边界

生产流程验证使用示例录制、真实 HTTP 请求、浏览器工作面入口、候选双重重放及交接复核。正式自动化测试套件留待后续开发，`.project-runtime.json` 中标记为 `deferred`。
