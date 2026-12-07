# 租约所有者验收

针对「容量和 ACK 数都对，地址却记到了错误终端」这一专门问题，本目录提供一套
可单独运行的验收。它不修改服务行为，只用公开 HTTP 入口读取结果，用独立参考
重放判定。

## 运行

```bash
python3 -m acceptance                 # 验收 + 自证 + 生成 report.md
python3 -m acceptance.runner          # 只跑验收，输出 report.json
python3 -m acceptance.selftest        # 只跑反例自证，输出 selftest.json
python3 -m acceptance.runner --base-url http://127.0.0.1:8179   # 核对已运行实例
```

退出码为 0 表示全部通过。`--seed N` 重现同一批生成录制；报告中的 `path` 指向
首个不一致。`--fixtures-out DIR` 把生成的录制落盘，便于手工复查。

## 判定方式

- `oracle.py` 是独立参考重放：只依据 `PROJECT_SPEC.md` 的规则用标准库重写，
  不导入 `leaseway`。测试自证会检查这一点。
- `generator.py` 生成小录制：重叠续租截止、提议过期、隔离/释放、跨作用域移动，
  以及混合边界。同种子逐字节可重现。
- `client.py` 只走 `GET /api/recordings/{id}/board|frame|address|relays|evidence`
  与 `POST /api/recordings`。
- `checks.py` 逐帧、逐地址比较。所有者错位会与「状态和到期也变了」分开报告；
  同一地址同一租约边界只换终端时记为 `owner`。
- `selftest.py` 用 `faults.py` 里只在验收进程内生效的故障替身，证明
  「总量与 ACK 完全相同但所有者错误」会被拒绝，也证明把无状态事件的到期拉长
  会被拒绝。

## 正常样例

- 园区录制中 `192.0.2.10` 在第 8 刻度到期并被 `屏-41` 复用；逐帧所有者、
  履历边界、源事件都在报告里列明。
- 多作用域移动时原地址按自己的租期继续归属原终端，`overlaps` 证据要求
  原地址与新地址同时存在且到期未变。
- 重复 discover 复用提议、已绑定地址重复 select，两者都不产生状态变化，
  但必须保留原到期并在原刻度 timeout。
