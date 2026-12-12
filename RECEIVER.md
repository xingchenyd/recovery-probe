# 接收端实验 · 同样超时，两种业务结果

[receiver.py](recovery_probe/receiver.py) 使用 Python 3.11+ 标准库和本地 SQLite，按申请预留商品。实验记录每次生效的预留明细，不扣减实际商品库存。每个独立场景使用一份全新数据库。实验不连接网络、支付或企业账户。

## 在项目根目录重跑

在 PowerShell 中运行以下命令。测试会创建临时数据库，结束时自动回收。

```powershell
python -B -X utf8 -m unittest discover -s tests -p test_receiver.py -v
```

下面这段 Python 可以单独观察可重复提交与幂等处理的区别。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from recovery_probe.receiver import Receiver

with TemporaryDirectory() as root:
    for mode in (False, True):
        for edge in ("before", "after"):
            db = Path(root) / f"{mode}-{edge}.sqlite"
            receiver = Receiver(db, idempotent=mode)
            timeout = receiver.crash("A", edge)
            first = receiver.receipt("A")
            retry = receiver.reserve("A", actor="staff")
            print(mode, edge, timeout, bool(first), retry["replayed"], len(receiver.rows()))
```

两种退出边界的调用方都收到相同的结果 `{"status": "timeout", "exit_code": 86}`。表中的预留数指同一申请 A 在一次直接重试后的已提交明细。

| 接收模式 | 子进程退出时机 | 重试前可查 A | 重试复用回执 | 最终预留数 |
|---|---|---|---|---|
| 普通写入 | 提交前 | 否 | 否 | 1 |
| 普通写入 | 提交后、回复前 | 是 | 否 | 2 |
| 按业务 ID 幂等 | 提交前 | 否 | 否 | 1 |
| 按业务 ID 幂等 | 提交后、回复前 | 是 | 是 | 1 |

## 为什么能形成可核验的对照

- **真实退出。** `crash` 为一次故障调用创建独立 Python 进程。该进程在预留写入事务内或事务提交后调用 `os._exit(86)`，不经过正常关闭连接的过程。父进程核实退出码、独立进程号和事务状态，再向调用者返回统一的超时结果。其他异常会单独抛出，不能伪装成一次成功的故障注入。
- **同一笔事务。** 预留明细同时是业务回执。接收端使用 `BEGIN IMMEDIATE` 依次执行重复检查、负载校验和实际写入。幂等模式下，操作 ID 另有唯一索引。每个数据库固定一种模式，避免在比较策略时悄悄改变接口能力。
- **独立身份。** `operation_id` 表示一笔逻辑申请。相同客户、商品、数量可以对应两笔合法申请 A 与 B。人工接手 A 时传入相同 ID 和 `actor="staff"`。如果已完成，幂等模式保留首次实际写入者。在两种模式下，已使用的 ID 若变更客户、商品或数量都会抛出 `PayloadConflict`。
- **可见性分层。** `matches(customer=..., sku=...)` 只返回客户、商品和数量。它无法区分同事处理了 A 还是 B。`receipt("A")` 返回 A 最早的已提交记录。普通写入模式可能出现多条重复明细，需由评分器用 `rows()` 检查全部记录。做盲测时需限制策略能调用的接口，绝不能把评分数据、注入边界或实验脚本内部诊断信号传给它。

## 实验边界

这个实验验证单个 SQLite 数据库内的进程中断、并发写入和记录恢复。超时提示由调用方根据明确的子进程退出信号模拟。每次正常操作打开并及时关闭独立连接，便于用 SQLite 的 `backup` 冻结不同故障分支。在已确认写入进程结束且没有其他写入者的受控环境中，可以通过数据库回读确定效果。生产接口查不到回执仍可能存在网络延迟、写入进行中或读取副本落后，不能仅凭空结果判定可以重试。这个样例不提供跨系统原子提交或真实库存守恒保证。
