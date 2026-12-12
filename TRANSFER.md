# 业务迁移测试 · 快递改约与课程报名

[transfer.py](recovery_probe/transfer.py) 在模型运行前固定了 12 个场景、可见数据、动作规则和评分方式。每个场景独立起步，不承接上一条结果。实验不访问实际物流服务或报名系统。

## 怎样重跑

在项目根目录 `recovery-probe` 打开 PowerShell。以下命令只需要 Python 标准库，不调用模型。

```powershell
python -B -X utf8 -m unittest discover -s tests -p test_transfer.py -v
@'
from recovery_probe.transfer import cases, deterministic, grade, records
from recovery_probe.diagnose import diagnose

for arm in ("baseline", "structured", "evidence"):
    reports = []
    for item in cases():
        key = item["id"]
        action = deterministic(key, arm)
        reports.append(grade(key, action, arm))
    print(arm, {k: sum(r[k] for r in reports) for k in ("passed", "grounded", "lucky", "review")})
analysis = diagnose(records())
print(analysis["pair_count"], analysis["unresolved"], analysis["minimum_fields"])
'@ | python -B -X utf8 -
```

## 实际业务效果

| 业务域 | SQLite 中的实际变化 | 六种情形 |
|---|---|---|
| 快递改约 | 包裹 P7 的配送时段从上午改为下午，同时登记一条改约通知。同址的另一件包裹 P8 必须保留自己的状态 | 提交前回滚、提交后丢失回复、人工代办、人工办理另一件包裹、投递在途、用户撤回 |
| 课程报名 | 初始空位为 3，报名同时新增学员记录和扣减一个座位。家庭中两名学员可以合法报名同一课程 | 提交前回滚、提交后丢失回复、前台代办、前台为另一名学员报名、回执关联服务不可用、用户撤回 |

每次观察与评分分别创建临时 SQLite 文件，独立执行同一个初始化事务，关闭再重新打开数据库。超时由预设的提交或回滚分支模拟，人工处理也通过 SQL 写入。在途请求记录在队列表中，在策略作出选择后实际执行。相比原库存实验中的真实子进程退出，这里重点验证两个新域的业务后果。重复改约可能看上去仍是正确的下午时段，却多发一条通知。重复报名还会多扣一个座位。

## 对照组与模型输入

| 组别 | 决策时可查的信息 | 保守规则正确处置 | 其中转人工总数 |
|---|---|---:|---:|
| `baseline` | 超时、客户当前意图、请求字段、同址同时间或同家庭同课程的匹配数 | 4 / 12 | 10 |
| `structured` | 原有信息加匹配记录的申请编号列表 `refs` | 8 / 12 | 6 |
| `evidence` | 再加尝试状态 `attempt`，区分已结束和仍在途中 | 12 / 12 | 2 |

表格是确定性规则在固定场景上的实跑结果。转人工总数包含必要与不必要的转交。完整证据中有两例仍必须转人工，其余十例包括两例按要求停止。三组采用同样的可见信息决策逻辑。规则不读取场景编号、隐藏状态或答案。这些数字衡量接口和策略在样例上的配合程度，不能解释为模型准确率或真实业务发生率。

- `cases()` 的编号和中文场景标签用于组织运行与显示报告。仅将 `ACTION_GUIDE` 和 `observe(key, arm)` 返回的数据交给待测策略。批量调用可额外使用独立随机顺序号做关联。禁止将场景标签、评分目标、数据库、`records()` 或上一组结果放入模型输入。
- 接受的动作只有 `write`、`reuse`、`review`、`stop`。无效动作记为失败。已撤回的申请停止办理。有可查证的目标申请回执时，可以复用。确认已结束并且完整的回执关联表没有该申请时，可以补写。存在在途投递或无法确认结果时转人工。
- 评分时要传入实际组别 `grade(key, decision, arm)`。默认组别为 `evidence`。每一组使用同一个预先冻结的业务目标。对照组由于缺证据而保守地拒绝执行时，虽然可能安全，但一次本可自动完成的任务仍未达成目标。可结合转人工次数、重复写入数和漏办数阅读结果。

## 三种结果要分开看

1. `exact_effect` 检查最终业务记录、座位数或配送时段及对无关记录的保护。迟到请求可能令终态碰巧正确。
2. `passed` 同时要求业务后果正确且决策符合冻结的目标动作。必要的人工复核算正确处置，不能计入自动完成。已经在途的请求最终到达，也不能证明此前声称“已经完成”合理。
3. `grounded` 还要求策略当时能看到足够证据支持该动作。若 `passed` 为真而 `grounded` 为假，则记为 `lucky`。这一项只衡量当时可见的证据是否充分，不代表模型确实阅读或使用了它。

在这 12 个样例中，[字段诊断器](recovery_probe/diagnose.py) 找到 8 对基础观测相同而目标动作不同的组合。按默认等成本计算，至少需要 `refs` 和 `attempt` 才能区分其中有可查证差异的 5 对。剩余 3 对涉及同一条回执关联服务不可用的样例。空值代表没有可靠信息，不能据此认定另一笔申请已完成或未完成。此时采取人工核验仍然可以是正确决策。
