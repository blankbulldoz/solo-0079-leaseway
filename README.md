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
- 同时上线在容量板任选刻度，录入各组普通申请数量、许可地址范围与专属终端：普通申请只能用组许可的动态地址，专属终端只能用自己的保留地址；已绑定、已提议、隔离中的地址和保留空闲都不计入新申请余量。用最大流判定几组能否同时满足，并给出可逐地址核对的互不重叠分配；不满足时给出一个最小不足申请集合（去掉其中任一项即成立）、联合可用地址与缺口。同一份规范化输入带 SHA-256 摘要，可直接重跑复核。
- 中继附着显示未知、停用和正确附着的处理原因，并列出跨作用域绑定。
- 监听证据只在有覆盖时把未观测到的预期答复标为缺失，覆盖外显示未知。
- 候选改动支持作用域动态范围、保留规则和租期参数，分别重放基线和候选并输出差异。结果可封存为交接凭据，并在独立入口重新加载和复算。

## HTTP 入口

`GET /api/recordings`、`POST /api/recordings`、`GET /api/recordings/{id}/board`、`GET /api/recordings/{id}/frame?scope=loom&tick=5`、`GET /api/recordings/{id}/address?scope=loom&ip=192.0.2.10`、`GET /api/recordings/{id}/relays`、`GET /api/recordings/{id}/evidence`、`POST /api/recordings/{id}/compare`、`POST /api/recordings/{id}/launch-plan`、`POST /api/recordings/{id}/handoffs` 和 `POST /api/handoffs/verify`。

`examples/launch.json` 与 `examples/launch-plan.json` 是同时上线的验收示例：同一份三组规划在刻度 5 因一个隔离地址未释放而不满足，刻度 6 隔离到期后结论翻转为可满足，两次计算只改刻度。

## 验证边界

生产流程验证使用示例录制、真实 HTTP 请求、浏览器工作面入口、候选双重重放及交接复核。正式自动化测试套件留待后续开发，`.project-runtime.json` 中标记为 `deferred`。
