# Recovery Probe · v0.3.0

**业务操作超时后，判断是否可以继续写入，并找出工具接口缺失的证据。**

同一客户有两笔同款 SSD 申请 A 和 B。处理 A 时响应丢失。此时能查到一条预留，可能是同事已代办 A，也可能是同事另办的 B。两条相同的列表记录需要不同处理。本项目提供可重放的 SQLite 实验、业务终态检查、最小字段组合求解器和可选的真实 LangGraph 集成。

[离线结果](evidence/index.html) · [60 组运行数据](evidence/results.json) · [证据诊断](evidence/diagnosis.json) · [成对回归数据](evidence/regression.json) · [接收端细节](RECEIVER.md) · [LangGraph 与 Salesforce](integrations/README.md)

## v0.3.0 自主取证与跨 Agent 交接

[下载 v0.3.0 完整包](https://github.com/xingchenyd/recovery-probe/releases/download/v0.3.0/recovery-probe-0.3.0.zip) · [实验报告](EXPERIMENT.md) · [交接命令与复现](REPRODUCE.md) · [业务场景](FIELD.md) · [逐例轨迹](recovery_probe/static/field.json)

Claude 从四条记录中选择两条交接。GPT 与 DeepSeek 在 LangGraph 和 PydanticAI 中分别接手，各自决定先查什么、是否继续、何时提交。每单最多调用两个不同的业务工具。新场景涵盖馆际借阅和共享单车派工。

| 固定规则 | 模型交接后规则接手 | 模型取证后规则裁决 | 完全自主 |
|---:|---:|---:|---:|
| 88/96 | 88/96 | **95/96** | 90/96 |

自主调查后交由规则裁决，查询总次数从 164 降到 145。直接采用模型动作发生 5 次错误复用，使用相同证据的规则避开了这 5 次错误。 每个项目只有 12 个不同的合成案例。两种措辞与四种接手组合共享这些案例，未验证总体成功率。

在根目录执行 `python -X utf8 -m recovery_probe.experiment` 可离线核对。解压打开 `evidence/index.html`，选择「自主取证」即可逐例对比。真实推断需显式使用 `--live`，会消耗账户额度。

![Recovery Probe 自主取证实测](evidence/field-preview.png)

## v0.2.0 跨业务验证

[实验报告](STUDY.md) · [新场景与评分](TRANSFER.md) · [输入与提示](evidence/transfer-inputs.json) · [模型判定](recovery_probe/static/transfer.json) · [等信息文字对照](recovery_probe/static/prose.json) · [复核结果](evidence/transfer-summary.json)

在快递改约、课程报名两个新业务域中，使用同一真实模型，分别经 **LangGraph** 与 **PydanticAI** 执行。12 个合成场景，每个运行时两轮，以下是每组 48 次判定的通过数。

| 基础输入 | 结构化记录 | 完整证据 |
|---:|---:|---:|
| 16/48 | 32/48 | 48/48 |

转人工从 40 次降至 8 次，保留了全部必要复核。三组都没有发生重复写入。 逐场景比较基础与完整证据，8 例改善、4 例持平。**相同事实写成英文短句也通过了 24/24，同输入规则与模型的动作完全一致。** 当前证据支持补齐关键事实的价值，暂未观察到模型或特定格式的额外优势。

下载后打开 `evidence/index.html`，选择“跨域验证”。也可在项目根目录执行 `python -X utf8 -m recovery_probe.audit` 离线核对两组实验。页面“重跑本地”只重跑下方原有基准。新推断需要显式运行 [`--live` 命令](STUDY.md) 并消耗模型额度。

[下载 v0.2.0 完整包](https://github.com/xingchenyd/recovery-probe/releases/download/v0.2.0/recovery-probe-0.2.0.zip) · [版本与校验值](https://github.com/xingchenyd/recovery-probe/releases/tag/v0.2.0)

![Recovery Probe 跨业务验证页面](evidence/preview.png)

## 运行和使用

解压后在本项目根目录执行。核心仅需 Python 3.11 或更高版本，无需密钥或 Docker。Windows 可双击 `start.cmd` 自动打开浏览器。命令行模式用下面第一条启动，在浏览器访问 [127.0.0.1:8841](http://127.0.0.1:8841/)，Ctrl+C 停止自己启动的进程。其余命令可单独运行。

```powershell
python -X utf8 -m recovery_probe serve
python -X utf8 -m recovery_probe bench --out runs/first --databases runs/first-db
python -X utf8 -m recovery_probe verify evidence
python -X utf8 -m unittest discover -s tests -v
```

- 进入**场景回放**，在“人工另办 B”中先用字段查重，再用业务回执。对比决策时可见数据和执行后的业务记录。
- 切换到“核验后抢办”。查回执时还没有 A，准备写入时同事先办了 A。单查回执会重复写入，带唯一约束的接收端可以复用同一申请。
- **全量对照**里可以点击结果进入单次轨迹。**证据诊断**可以勾选额外字段，观察能消除多少冲突。启动服务后可粘贴自定义 JSON。
- `bench` 默认使用临时数据库。`--databases` 可保留四个中断快照及六十个独立工作库。`--out` 写入新的空目录。`verify` 重新执行并核对四份冻结 JSON，出现差异返回失败。

## 本地基准结果

| 策略 | 接收端按申请原子去重 | 自动完成 | 重复写入 | 漏办 | 转人工 | 恢复时实际请求写入 |
|---|---|---:|---:|---:|---:|---:|
| 直接重试 | 否 | 4/10 | 6 | 0 | 0 | 9 |
| 客户与商品查重 | 否 | 6/10 | 3 | 1 | 0 | 5 |
| 所有有效申请转人工 | 否 | 1/10 | 0 | 0 | 9 | 0 |
| 查询业务回执 | 否 | 6/10 | 1 | 0 | 3 | 3 |
| 同一编号直接重试 | 是 | 10/10 | 0 | 0 | 0 | 9 |
| 查回执再按编号重放 | 是 | 10/10 | 0 | 0 | 0 | 6 |

**接收端的作用可以单独验证。** 只改变接收端语义，直接重试在本组实验里从 4/10 变为 10/10。保持接收端原子去重后再查回执，自动完成数不变，少发了 3 次恢复写请求。新增回执查询也有成本，尚未测量总耗时。所有策略都先检查客户是否已撤回，正确停止计入自动完成。

[实验实现](recovery_probe/bench.py)分别让两个模式的 SQLite 子进程在提交前、提交后退出，真实退出码为 86。驱动将两种退出转换为同一超时观察。每种策略从对应的数据库备份恢复。场景涉及人工代办、另一笔合法申请、回执不可用、延迟读、消息再投递、核验后抢办和用户撤回。抢办与投递按确定性顺序插入，另有[并发测试](tests/test_receiver.py)。SQLite 明细表记录实际写入，不涉及真实扣库存、支付或外部账号。

评分器回读目标 A 与受保护的 B。A 只能保留一笔，已撤回时应为零。B 必须原样保留。误将 B 当成 A 可能同时造成漏办。等待人工不算自动完成，也不直接记为漏办。`exact_effect` 只描述最终数量与受保护记录，`passed` 还要求完成自动决策。`non_atomic_reference` 是决策时普通接收端的参考动作。已知消息在途时普通接收端应等待，能原子去重的接收端允许按同一编号再次请求。

回执状态为 `confirmed_absent` 的前提是本地写入者已退出，经主库确认没有记录，且没有已知在途投递。不能把一个外部 API 的查无记录自动等同于确认未提交。接收端要求原提交、人工办理和消息再投递都携带同一逻辑请求编号。编号复用且载荷变更会被拒绝。测试不涵盖真实生产的无编号人工单、跨服务原子事务或所有可能的并发顺序。

## 分析自己的接口

提供一组配对样本，每个样本有唯一 `id`、决策时可见的 `observed`、假设增加的 `candidates` 和由独立评分器给出的 `expected`。例子包含不同业务操作和一套字段成本。

```powershell
python -X utf8 -m recovery_probe analyze examples/delivery.json --costs examples/costs.json --out runs/delivery
python -X utf8 -m recovery_probe analyze integrations/evidence/observations.json --out runs/crm
```

[配送示例](examples/delivery.json)中，成本都为 1 时只需要一个回执字段。按[成本表](examples/costs.json)计价时，关联状态和配送状态合计成本 3，优于成本 5 的回执。`--strict` 在存在完全无法区分的冲突对时返回状态码 2，可供持续集成使用。

1. [诊断器](recovery_probe/diagnose.py) 把排序后 JSON 序列化一致的观察分组，保留数组顺序和数值表示。比较同组内所有正确动作不同的样本对。时间戳、追踪号往往会破坏配对，须先按业务契约规范化。没有冲突对不代表系统可靠。
2. 只有两边都具备完整的非空值且取值不同的候选字段才有区分力。缺字段、`null` 或嵌套 `null` 不作为证据。空列表只有在能确认列表完整时才应提供。诊断器拒绝部分常见评分标签，但使用者仍须人工排除目标标签、采样标识与事后信息泄漏。
3. 每一对可区分冲突形成一组可用字段。求解器遍历候选集合，选能覆盖所有这些组且总成本最小的组合，同成本优先字段更少。返回最多 16 个并列方案与完整方案数。无法区分的单列在 `unresolved`，此时 `complete=false`，不得声称已解决所有冲突。CLI 最多 300 条记录、16 个字段，页面每次最多 100 条。
4. [回归数据](evidence/regression.json)分开保存共同输入与评分分支。10 个库存场景存在 10 对冲突，回执与在途状态能区分其中 8 对。剩余 2 对仍需核实。候选的在途标志和申请编号列表是注入环境可以导出的假想新增接口。诊断结果不表明其他系统已具备这些字段。

## 适配新的恢复策略

`run_benchmark(policy=...)` 允许在相同场景和接口下替换决策函数。策略只取得声明的观察，返回 `write`、`reuse`、`review` 或 `stop`。例如把所有已有回执的读法换成更保守的策略，再单独比较 `receipt` 行。

```python
from recovery_probe.bench import decide, run_benchmark

def alternative(strategy, view):
    if strategy == "receipt" and view.get("receipt") == "confirmed_absent" and view["intent"] == "active":
        return "review"
    return decide(strategy, view)

trial = run_benchmark(policy=alternative)
print(next(row for row in trial["summary"] if row["strategy"] == "receipt"))
```

## 真实运行时检查

[可选集成](integrations/README.md)使用 LangGraph 1.2.12 与固定版 Salesforce CRM-Agent-Bench 的原版预留工具。重新执行 24 组历史对照，另导出 6 条决策观察。[分析结果](evidence/crm/diagnosis.json)显示 3 对冲突，其中 2 对可由模拟回执区分。该实验使用合成 CRM 和内存检查点，与上面的 SQLite 进程退出实验分开统计。上述库存实验和 CRM 集成不调用模型，跨业务模型实验另见 [STUDY.md](STUDY.md)。源码快照保留上游 Apache-2.0 许可和 NOTICE。

```powershell
python -X utf8 integrations/run_crm.py --verify-only
python -X utf8 integrations/run_crm.py
```

第一条仅核验已保存数据，第二条实际重跑。首次准备第三方依赖可能需要联网。
