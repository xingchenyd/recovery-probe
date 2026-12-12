# v0.3.0 复现与二进程交接

[实验报告](EXPERIMENT.md) · [案例合同与验收](FIELD.md) · [完整观测、交接与模型答案](recovery_probe/static/field.json) · [统计表](evidence/field-summary.json) · [交接与一致性分析](evidence/field-analysis.json)

## 只看结果

下载本版本 ZIP，解压后打开 `evidence/index.html`，选择「自主取证」。可以在四种对照策略间切换，查看每单的交接记录、工具查询顺序和返回值。页面上的本地重跑仅执行早期确定性基准。跨域验证保留 v0.2.0 的冻结数据。

## 不使用模型的复现

在项目根目录运行以下命令。离线模式仅需 Python 标准库。建议使用本次实测的 Windows、Python 3.13.9，项目核心支持 Python 3.11 及以上。

```powershell
python -X utf8 -m recovery_probe.experiment
python -X utf8 -m recovery_probe.fieldmetrics
python -X utf8 -m unittest discover -s tests -v
```

第一条重建匿名输入，按每轮记录重新查询本地工具，验证终态、查询预算、配对及所有得分。第二条复核额外交接对照和逐例统计。离线验证可以发现记录和评分之间的不一致，无法验证历史调用来源、账户用量或服务端实际路由。

## 把两条记录传给另一个进程

```powershell
python -X utf8 -m recovery_probe.relay send --variant original --out runs/packet.json
python -X utf8 -m recovery_probe.relay receive runs/packet.json --model gpt-6.3-astra --runtime PydanticAI --out runs/work.json
```

第一个进程退出后，第二个进程只通过交接 JSON 接收前任选中的原文。也可以直接使用 [原始交接样本](evidence/handoff-original.json) 或 [改写交接样本](evidence/handoff-alternate.json)。`--out` 目标必须尚不存在。接手端仍需同一版本的业务工具和任务映射。文件附带 SHA-256 以核对内容一致性，不提供身份认证。接手模型只看到任务简述、交接原文和已查询的结果。仿真器拥有完整案例，用于校验交接原文、响应查询和评分。

### 自主调查，按规则裁决

下例重放 DeepSeek 在 PydanticAI 上的接手记录。模型决定如何调查，规则只使用该次调查取得的证据，不额外请求工具。命令仅生成本地决策文件，不向外部系统提交。

```powershell
python -X utf8 -m recovery_probe.relay receive evidence/handoff-alternate.json --runtime PydanticAI --model deepseek-v4.1-flash --decision-policy rule --out runs/checked.json
```

每项输出都保留 `model_decision`、`rule_decision`、`disagreed` 及实际选择的 `decision`。默认 `--decision-policy agent` 保留模型原始动作。设置为 `rule` 后，以规则为准，便于复核分歧。若前任漏传重要线索，规则也无法凭空补齐证据。

## 让两个 Agent 框架执行记录

以下安装使用隔离的环境，需要联网。`--engines` 只重放已有模型答案。

```powershell
python -m venv .venv-study
$py = ".\.venv-study\Scripts\python.exe"
& $py -m pip install -r integrations/study-requirements.txt
& $py -X utf8 -m recovery_probe.experiment --engines
& $py -X utf8 -m recovery_probe.relay receive evidence/handoff-alternate.json --model deepseek-v4.1-flash --runtime LangGraph --engines --out runs/graph.json
```

[运行时循环](recovery_probe/investigate.py) 的 LangGraph 路径按 `decide → apply` 循环，使用独立内存检查点。PydanticAI 路径使用 `FunctionModel` 和注册的 `investigate` 工具，最后由 `finish` 校验终态。两个适配器都以模型返回的逐项选择为准，在本地执行查询。模型通过 CLI 输出业务工具名，桥接层负责转成运行时操作。没有让远程模型直接访问本地文件或执行终端命令。

## 发起新的真实模型实验

**这一步会使用模型额度，可能产生费用。** 三个渠道都需要事先安装并完成自己的正常登录，模型可用性取决于当时的账户与地区。实验只发送合成业务文本。真实执行使用 [providers.py](recovery_probe/providers.py)、[v0.2 的 Codex 适配器](recovery_probe/runtimes.py) 和本地运行时。

| 角色 | 实测渠道 | 请求的模型 |
|---|---|---|
| 交接 | Antigravity CLI 1.5.27 | `claude-sonnet-5-5-low` |
| 接手 A | Codex CLI 0.177.1 | `gpt-6.3-astra` |
| 接手 B | CodeBuddy Code 2.190.0 | `deepseek-v4.1-flash` |

确保 `agy`、`codex` 和 `codebuddy` 在 PATH 中。若 Antigravity 或 CodeBuddy安装在自定义目录，可分别将 `FIELD_AGY` 与 `FIELD_CODEBUDDY` 设为本机可执行文件路径。Windows 的 npm CodeBuddy 包依赖 Node.js。只需离线运行时无需这些 CLI。

```powershell
& $py -X utf8 -m recovery_probe.experiment --live runs/trial01
& $py -X utf8 -m recovery_probe.experiment --engines --report runs/trial01/field.json
& $py -X utf8 -m recovery_probe.fieldmetrics --report runs/trial01/field.json --out runs/trial01/analysis.json --write
```

单次完整运行最多 26 个有效模型批次，交接 2 批、接手最多 24 批。正常执行最多 96 份自主接手轨迹，每单最多查询两次。可按相同参数恢复中断的运行，已完成批次会校验输入后复用。若 CLI 超时或格式校验失败，需要先处理该问题。完成的目录不会被覆盖。更换场景、工具、提示或模型后请另用新目录。新的模型输出不保证相同。

需要独立发起一次真实的跨进程接手时，使用不同的运行目录。下面只调用交接模型和一种接手模型。

```powershell
& $py -X utf8 -m recovery_probe.relay send --variant original --live runs/producer --out runs/transfer.json
& $py -X utf8 -m recovery_probe.relay receive runs/transfer.json --model deepseek-v4.1-flash --runtime PydanticAI --live runs/consumer --out runs/result.json
```

## 数据口径

- `cases` 有 12 个业务场景。`original` 和 `alternate` 指同一任务的两套交接前记录。每个版本分配独立匿名键，两个接手模型与两种运行时共用该版本的同一份交接。
- `calls` 是结构化调用凭据及合成业务提示。`input_sha256` 使用规范 JSON 字符串计算，详见 `runtimes.digest`。`packets` 只保留前任转交的两条原文及任务简述。`results` 记录动作和实际取证，不包含模型内部推理。`SHA256SUMS.txt` 使用原始文件字节。
- `rule` 从原文中选择两条并按固定规则接手。`sender` 只替换前任，接手仍用相同规则。`matched` 复用自主组已经查到的相同证据，固定规则若仍想追加查询则保守转人工或请求澄清。`agent` 由后任自主选工具并提交动作。
- 每个场景两种措辞、两个接手模型、两种接手运行时。确定性结果按接手组合重复用于逐对比较。执行与评分按相同的场景、动作及证据缓存，查询次数按每条策略轨迹计。固定规则无模型请求，工具调用数不代表整体成本。
- 各案例的可用工具、通过要求和对照实现见 [field.py](recovery_probe/field.py)。`ideal` 只供评估最少证据量和验收，未注入模型提示。
