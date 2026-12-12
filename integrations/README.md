# 在 LangGraph 上重跑 Salesforce 库存预留任务

这项可选实验调用 [CRM-Agent-Bench 原版库存工具](https://github.com/salesforce-misc/crm-agent-bench/blob/cdf4f2083b89acbe692a0a8fbf9fb840d5328029/src/harness/tools/domains/csm.py#L1003-L1058)，使用 LangGraph 1.2.12 的真实状态图和 `InMemorySaver` 检查点。它在同一进程里主动抛出超时，再用同一线程恢复预留节点。6 种中断情形分别配合 4 种策略，合计 24 次独立运行。每次从新的合成零售环境开始。

**这项实验检验恢复行为。** 模型调用为零。人工操作、回执接口和超时均由本地代码模拟。没有生产 CRM、真实网络断连、实际货物扣减或跨进程持久化。它只使用 [inventory_reserve_01](https://github.com/salesforce-misc/crm-agent-bench/blob/cdf4f2083b89acbe692a0a8fbf9fb840d5328029/src/tasks/retail.yaml#L1782-L1809) 一题，无法据此推算整个基准或实际部署的故障率。

## 复现实验

以下命令在 `recovery-probe` 根目录运行，推荐 Python 3.13。先核对随项目附带的 [结果](evidence/results.json) 和 [可见信息](evidence/observations.json)。此命令只需标准库，无需联网。

```powershell
python -X utf8 integrations/run_crm.py --verify-only
```

实际重跑用下一条命令。依赖版本完全吻合时复用当前 Python 环境。否则会在系统临时目录新建虚拟环境并从 PyPI 安装 [锁定版本](requirements.txt)，需联网。运行后自动回收临时目录。默认写入 `integrations/runs/时间戳/`，也可以用 `--output` 指定尚不存在的新目录。所有输出在历史结果校验通过后生成，原始证据始终保留。

```powershell
python -X utf8 integrations/run_crm.py
```

如需高频重跑，可先自行准备一次隔离环境。下面的 Windows PowerShell 命令将环境放入系统临时目录。安装依赖之后，`--offline` 可防止脚本尝试下载，版本不符时直接报错。

```powershell
$envDir = Join-Path $env:TEMP ("recovery-crm-" + [guid]::NewGuid())
python -m venv $envDir
$py = Join-Path $envDir "Scripts\python.exe"
& $py -m pip install --only-binary=:all: -r integrations/requirements.txt
& $py -X utf8 integrations/run_crm.py --offline
& $py -B -X utf8 -m unittest discover -s integrations -v
```

测试集包含 6 项检查，覆盖归档损坏、结果篡改、评分信息泄漏、未知回执、列表断言的局限，以及实际运行时重跑。在未安装相应依赖的环境中，仅最后一项跳过。

## 如何解释两个输出文件

- [results.json](evidence/results.json) 保存 24 条完整记录及私有评分台账。运行时只给每个策略开放声明的查询。策略分别采取直接补写、全部转人工、按客户和商品查重、查询模拟业务回执。
- [observations.json](evidence/observations.json) 每个情形保留一条恢复前的输入。四种策略必须产生相同的决策前快照。适配器在恢复节点之前就提取快照，之后才验证结果。

| 字段 | 用途 |
|---|---|
| `id` | 离线定位情形，不能参与决策 |
| `observed` | 检查点值、待执行节点、已观察到的事件、模拟查询返回的客户和商品预留记录 |
| `candidates.receipt` | 模拟下游按申请查询的回执。`committed` 为已提交，`not_committed` 为确定未提交，`null` 为无法得知。不能把查空直接当成确定未提交 |
| `expected` | 私有台账推导出的最终所需操作，`write` 为补写、`reuse` 为复用。仅供事后评分。证据不足时策略可交给人工，此时不计自动完成 |

主项目可通过以下调用读取实验结果。

```python
import json
from pathlib import Path
from recovery_probe.diagnose import diagnose

rows = json.loads(Path("integrations/evidence/observations.json").read_text(encoding="utf-8"))
report = diagnose(rows)
print(report["pair_count"], report["field_coverage"], report["unresolved"])
```

**预期有 3 对冲突，其中 2 对可用回执区分，1 对仍然缺少证据。** `staff_other` 是同事办理了另一笔同商品请求，当前申请仍需补写。`unknown_after` 是本次预留已成功但没有可查回执。它们呈现相同的库存记录，分别需要补写和复用。分析器要求双方均有可靠且不同的证据，因此保留该冲突。三个冲突都涉及 `staff_other`，彼此不独立。

原题对预留列表的终态要求为至少一条。直接重试导致同一申请出现两条记录，或按客户和商品查重误把另一笔申请当作本次成功，都可能通过这项单独的终态检查。这里没有调用完整的模型评测器。

## 版本及来源

随包 [上游 Git 源码归档](source/crm-agent-bench-cdf4f20.zip) 来自 [Salesforce CRM-Agent-Bench](https://github.com/salesforce-misc/crm-agent-bench/tree/cdf4f2083b89acbe692a0a8fbf9fb840d5328029)，提交 `cdf4f2083b89acbe692a0a8fbf9fb840d5328029`。归档未修改，内部保留 `LICENSE.txt` 与 `NOTICE.txt`。Copyright (c) 2026 Salesforce, Inc. Apache License 2.0。此适配器与派生故障测试独立于上游。

| 校验对象 | SHA-256 |
|---|---|
| Git 归档 | `f2ab463dd36bbd274d98bd862df6b2ddfecef6bf0990ed01abe804bfd687945f` |
| 首轮 24 组原始结果，Windows CRLF 格式 | `9c73e4124767b959c604289c962a20fd7d74517f013477f3df5c25dd9da7b645` |
| 可见观测文件，UTF-8 LF 格式 | `869c6ea94fc51ef7521a29e4164c392f52c172096427bef36c95dd5d9787ba7a` |

运行器校验源码归档摘要、Git 提交、许可文件、原始 24 组结果摘要和全部 6 条结构化观测。历史结果中的 `view_sha256` 使用带空格的排序 JSON。主分析器使用紧凑的排序 JSON，跨两份输出比较内容时应先统一序列化格式。
