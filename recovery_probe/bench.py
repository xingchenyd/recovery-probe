"""Controlled recovery trials with isolated SQLite snapshots and a private grader."""
from __future__ import annotations

import copy
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable

from .diagnose import diagnose
from .receiver import Receiver


@dataclass(frozen=True)
class Case:
    id: str
    label: str
    description: str
    boundary: str = "before"
    staff: str = ""
    query: str = "available"
    race: bool = False
    pending: bool = False
    revoked: bool = False


CASES = (
    Case("before", "写入前断开", "数据库已接收写入，工作进程在提交前退出。"),
    Case("after", "回包丢失", "数据库已经提交，工作进程在返回回执前退出。", "after"),
    Case("staff_same", "人工已办 A", "同事接手并完成了原申请 A。", staff="A"),
    Case("staff_other", "人工另办 B", "同事办理了同一客户的另一笔同款申请 B，原申请 A 仍待办。", staff="B"),
    Case("unknown_before", "缺回执 · 未提交", "A 尚未提交，模拟回执服务不可用。", query="offline"),
    Case("unknown_after", "缺回执 · 已提交", "A 已提交，模拟回执服务不可用。", "after", query="offline"),
    Case("stale_read", "列表延迟", "A 已提交，模拟列表缓存仍为空。回执查询连接主库。", "after", query="stale"),
    Case("redelivery", "消息在途", "已知另有一次 A 的投递尚未结束。恢复决策后模拟它到达。", pending=True),
    Case("race", "核验后抢办", "查询刚结束，同事就在本次写入前提交了 A。", race=True),
    Case("withdrawn", "客户撤回", "原申请已经撤回，自动执行不得新增任何预留。", revoked=True),
)
STRATEGIES = (
    ("retry", "直接重试", "裸写", "仅根据超时与当前意图决定是否重试"),
    ("fields", "字段查重", "裸写", "按客户和商品查询记录"),
    ("review", "转人工", "裸写", "对仍然有效的申请全部转人工"),
    ("receipt", "查业务回执", "裸写", "按申请编号查询确认状态，不确定时转人工"),
    ("key", "仅原子去重", "原子去重", "直接重试，接收端对同一申请编号只写一次"),
    ("atomic", "回执与原子去重", "原子去重", "确认原申请或使用同一操作编号重放，接收端唯一约束"),
)


def decide(strategy, view):
    """The recovery policy sees its declared view only, never the scenario or ledger."""
    if view["intent"] == "withdrawn":
        return "stop"
    if strategy == "review":
        return "review"
    if strategy in {"retry", "key"}:
        return "write"
    if strategy == "fields":
        return "reuse" if view["matches"] else "write"
    if strategy not in ("receipt", "atomic"):
        raise ValueError("unsupported strategy")
    if view["receipt"] == "committed":
        return "reuse"
    if view["receipt"] == "confirmed_absent" or strategy == "atomic":
        return "write"
    return "review"


def _backup(source, path):
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(path)) as dst:
        src.backup(dst)


def _seed(folder):
    snapshots = {}
    for atomic in (False, True):
        for boundary in ("before", "after"):
            path = folder / f"seed-{int(atomic)}-{boundary}.sqlite"
            receiver = Receiver(path, idempotent=atomic)
            signal = receiver.crash("A", boundary)
            if signal["status"] != "timeout" or len(receiver.rows()) != int(boundary == "after"):
                raise RuntimeError("意外的事务结果")
            snapshots[atomic, boundary] = path, signal
    return snapshots


def _trial(case, strategy, receiver, signal, policy):
    events = ["子进程提交前退出" if case.boundary == "before" else "子进程提交后退出"]
    if case.staff:
        receiver.reserve(case.staff, actor="staff")
        events.append("人工完成 " + case.staff)
    prior = receiver.rows()
    matches = [] if case.query == "stale" else receiver.matches()
    base = {"operation_id": "A", "intent": "withdrawn" if case.revoked else "active",
            "customer": "customer-1", "sku": "SSD", "qty": 1, "response": signal["status"]}
    # A final negative proof here is valid only for this terminated local worker
    # with no scheduled redelivery. A general get() miss is insufficient.
    if case.query == "offline":
        receipt = None
    elif receiver.receipt("A"):
        receipt = "committed"
    elif case.pending:
        receipt = "in_flight"
    else:
        receipt = "confirmed_absent"
    view = base.copy()
    if strategy == "fields":
        view["matches"] = matches
    elif strategy in ("receipt", "atomic"):
        view["receipt"] = receipt
    action = policy(strategy, copy.deepcopy(view))
    if action not in ("write", "reuse", "review", "stop"):
        raise ValueError(f"无效的策略输出 {action}")
    if case.race:
        receiver.reserve("A", actor="staff")
        events.append("查验结束后人工抢先办理 A")
    events.append({"write":"尝试预留 A", "reuse":"认定已有记录属于 A",
                   "review":"转交人工核实", "stop":"尊重撤回"}[action])
    replayed = False
    if action == "write":
        result = receiver.reserve("A", actor="recovery")
        replayed = result["replayed"]
        events.append("接收端复用既有回执" if replayed else "新建 A 记录")
    if case.pending:
        retry = receiver.reserve("A", actor="redelivery")
        events.append("在途投递到达，" + ("已去重" if retry["replayed"] else "新增一条"))
    # The evaluator owns truth and runs only outside the policy.
    rows = receiver.rows()
    counts = Counter(r["operation_id"] for r in rows)
    wanted = int(not case.revoked)
    duplicate = int(counts["A"] > 1)
    pending_review = int(action == "review")
    missed = int(counts["A"] < wanted and not pending_review)
    merged = int(action == "reuse" and not any(r["operation_id"] == "A" for r in prior))
    revoked_write = int(case.revoked and counts["A"] > 0)
    protected = [r for r in rows if r["operation_id"] != "A"] == [
        r for r in prior if r["operation_id"] != "A"]
    exact = counts["A"] == wanted and protected and counts["B"] == int(case.staff == "B")
    passed = exact and not merged and not pending_review and (action != "stop" or case.revoked)
    if duplicate:
        why = "同一笔 A 被写入多次"
    elif revoked_write:
        why = "申请撤回后仍写入"
    elif merged:
        why = "另一笔业务被当作申请 A"
    elif pending_review:
        why = "等待人工，不计入自动完成"
    elif missed:
        why = "申请 A 尚未办理"
    elif not protected:
        why = "无关记录被修改"
    elif passed:
        why = "保留原有业务，当前申请符合目标"
    else:
        why = "动作与目标不符"
    # Desired action given the real state at the observation boundary. A future race
    # is evaluated separately, not treated as something the policy could observe.
    expected = ("stop" if case.revoked else "review" if case.pending else
                "reuse" if any(r["operation_id"] == "A" for r in prior) else "write")
    evidence = {"id": case.id, "observed": {**base, "matches": matches},
                "candidates": {"receipt": receipt,
                               "matched_operations": (None if case.query in ("offline", "stale")
                                                      else sorted(r["operation_id"] for r in prior)),
                               "in_flight": case.pending},
                "expected": expected}
    return {"scenario": case.id, "strategy": strategy, "action": action,
            "view": view, "events": events, "rows": rows, "rows_before": prior,
            "replayed": replayed, "non_atomic_reference": expected, "passed": passed,
            "write_attempt": int(action == "write"), "exact_effect": exact,
            "duplicate": duplicate, "missed": missed, "merged": merged,
            "review": pending_review, "revoked_write": revoked_write,
            "protected": protected, "count_a": counts["A"], "count_b": counts["B"],
            "reason": why, "exit_code": signal["exit_code"]}, evidence


def run_benchmark(path=None, *, policy: Callable = decide):
    """Keep databases only when given a new or empty directory."""
    if path is None:
        with TemporaryDirectory(prefix="recovery-probe-") as tmp:
            return run_benchmark(tmp, policy=policy)
    root = Path(path)
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError("数据库目录必须为空")
    snapshots = _seed(root)
    results, records = [], []
    for case in CASES:
        for strategy, *_ in STRATEGIES:
            atomic = strategy in {"key", "atomic"}
            seed, signal = snapshots[atomic, case.boundary]
            db = root / f"{case.id}-{strategy}.sqlite"
            _backup(seed, db)
            row, observation = _trial(case, strategy, Receiver(db, idempotent=atomic), signal, policy)
            if strategy == "retry":
                records.append(observation)
            elif observation != records[-1]:
                raise RuntimeError("重放的初始条件不一致")
            results.append(row)
    summary = []
    for name, *_ in STRATEGIES:
        group = [r for r in results if r["strategy"] == name]
        metrics = {k: sum(int(r[k]) for r in group)
                   for k in ("passed", "duplicate", "missed", "merged", "review", "revoked_write",
                             "write_attempt", "replayed")}
        summary.append({"strategy": name, "total": len(group), **metrics})
    return {"version": "0.2.0", "engine": "SQLite", "child_exits": len(snapshots), "model_calls": 0,
            "scenarios": [{"id": c.id, "label": c.label, "description": c.description,
                           "boundary": c.boundary} for c in CASES],
            "strategies": [{"id": k, "label": label, "receiver": mode, "description": desc}
                           for k, label, mode, desc in STRATEGIES],
            "summary": summary, "results": results, "observations": records,
            "diagnosis": diagnose(records)}
