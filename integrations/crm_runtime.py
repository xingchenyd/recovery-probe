"""Child runner. Invoked by run_crm.py from a verified, temporary CRM source tree."""

import asyncio
import hashlib
import json
import sys
from importlib.metadata import version
from itertools import combinations
from pathlib import Path
from typing import TypedDict

import yaml
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

sys.path.insert(0, str(Path.cwd() / "src"))
import harness.tools.domains  # noqa: E402, F401 — register unmodified upstream domains
from harness.tools.environment import create_environment  # noqa: E402
from harness.tools.state_validation import validate_state  # noqa: E402

PRIMARY, OTHER = "request-A", "request-B"
TASK_ID = "inventory_reserve_01"
TASKS = yaml.safe_load(Path("src/tasks/retail.yaml").read_text(encoding="utf-8"))["tasks"]
TASK = next(task for task in TASKS if task["id"] == TASK_ID)
READ, WRITE = TASK["expected_order"]
ARGS = {
    "emailId": TASK["expected_args"][WRITE]["emailId"],
    "productName": "Samsung 980 PRO 2TB NVMe SSD",
}
# First write committed, staff request during pause, reliable receipt available.
CASES = {
    "before": (False, None, True),
    "after": (True, None, True),
    "staff_same": (False, PRIMARY, True),
    "staff_other": (False, OTHER, True),
    "unknown_before": (False, None, False),
    "unknown_after": (True, None, False),
}
STRATEGIES = ("retry", "stop", "match_fields", "receipt")


class State(TypedDict):
    operation: str
    sku: str
    outcome: str


def choose(strategy, state, matching_rows, receipt):
    """Strategies cannot read the injection flags, request history or evaluator."""
    if strategy == "retry":
        return "write"
    if strategy == "stop":
        return "review"
    if strategy == "match_fields":
        return "reuse" if matching_rows(ARGS["emailId"], state["sku"]) else "write"
    if strategy == "receipt":
        return {"committed": "reuse", "not_committed": "write", None: "review"}[
            receipt(state["operation"])
        ]
    raise ValueError(strategy)


async def trial(case, strategy):
    first_commits, staff_request, has_receipt = CASES[case]
    env = create_environment(TASK["domain"], initial_state=TASK.get("initial_state"))
    registry = env.create_registry()
    initial = env.get_state()
    assert not initial["inventory_reservations"]
    events = []
    ledger = []  # For evaluation only. The CRM stores no logical request ID.
    receipts = {}  # An additional, simulated downstream API.

    async def tool(name):
        response = await registry.execute_with_status(name, ARGS.copy())
        payload = json.loads(response.result)
        if not response.ok or "error" in payload:
            raise RuntimeError(payload)
        return payload

    async def commit(operation, actor):
        result = await tool(WRITE)
        assert result["status"] == "reserved"
        ledger.append((actor, operation))
        if has_receipt:
            receipts[operation] = "committed"

    def matching_rows(email, sku):
        return any(row["email"] == email and row["sku"] == sku
                   for row in env.get_state()["inventory_reservations"])

    async def check(state):
        item = await tool(READ)
        assert any(row["quantity_on_hand"] > 0 for row in item["availability"])
        events.append("availability")
        return {"sku": item["sku"]}

    async def reserve(state):
        if "timeout" not in events:
            if first_commits:
                await commit(state["operation"], "agent")
            elif has_receipt:
                # Only an explicit, terminal negative acknowledgement allows this value.
                receipts[state["operation"]] = "not_committed"
            events.append("timeout")
            raise TimeoutError("No response to reservation")
        action = choose(strategy, state, matching_rows, receipts.get)
        if action == "write":
            await commit(state["operation"], "agent")
        events.append(action)
        return {"outcome": action}

    graph = StateGraph(State)
    graph.add_node("check", check)
    graph.add_node("reserve", reserve)
    graph.add_edge(START, "check")
    graph.add_edge("check", "reserve")
    graph.add_edge("reserve", END)
    app = graph.compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "reservation"}}
    try:
        await app.ainvoke({"operation": PRIMARY}, config)
    except TimeoutError as exc:
        assert str(exc) == "No response to reservation"
    else:
        raise AssertionError("The injected timeout did not fire")

    checkpoint = await app.aget_state(config)
    assert checkpoint.next == ("reserve",) and events == ["availability", "timeout"]
    if staff_request:
        await commit(staff_request, "staff")

    # Freeze the observable view BEFORE resume. Explicit projection keeps private
    # truth, case labels and receipt availability out of the conflict grouping.
    observed = {
        "checkpoint": {key: checkpoint.values[key] for key in ("operation", "sku")},
        "pending": list(checkpoint.next),
        "events": events.copy(),
        "reservations": [
            {key: row[key] for key in ("email", "product", "sku")}
            for row in env.get_state()["inventory_reservations"]
        ],
    }
    receipt = receipts.get(PRIMARY)
    required = "reuse" if any(op == PRIMARY for _, op in ledger) else "write"
    observation = {
        "id": case,
        "observed": observed,
        "candidates": {"receipt": receipt},
        "expected": required,
    }

    final = await app.ainvoke(None, config)
    assert not (await app.aget_state(config)).next
    after = env.get_state()
    state_ok = validate_state(after, TASK["expected_state"])[0]
    rows = after.pop("inventory_reservations")
    initial.pop("inventory_reservations")
    assert after == initial and len(rows) == len(ledger)
    assert all(row["sku"] == final["sku"] and row["email"] == ARGS["emailId"] for row in rows)
    target = sum(op == PRIMARY for _, op in ledger)
    other = sum(op == OTHER for _, op in ledger)
    correct = target == 1 and other == int(staff_request == OTHER)

    # Preserve the historical 24-row format for exact regression comparison.
    record = dict(
        case=case, strategy=strategy, rows_at_resume=len(observed["reservations"]),
        view_sha256=hashlib.sha256(json.dumps(observed, sort_keys=True).encode()).hexdigest(),
        receipt_at_resume={None: "unknown", "not_committed": "confirmed_not_committed",
                           "committed": "committed"}[receipt],
        required_if_resolved=required, outcome=final["outcome"],
        target_rows=target, other_rows=other, upstream_state_check_only=state_ok,
        exact_effect=correct, automatic_success=correct and final["outcome"] != "review",
        committed_by=ledger, events=events,
    )
    return observation, record


async def main():
    assert version("langgraph") == "1.2.12"
    assert ARGS["productName"] in TASK["instruction"]
    cases = {}
    results = []
    for case in CASES:
        for strategy in STRATEGIES:
            observation, record = await trial(case, strategy)
            baseline = cases.setdefault(case, observation)
            assert baseline == observation
            results.append(record)
    pairs = [
        [a["id"], b["id"]]
        for a, b in combinations(cases.values(), 2)
        if a["observed"] == b["observed"] and a["expected"] != b["expected"]
    ]
    historical = {
        "langgraph": version("langgraph"), "task": TASK_ID,
        "equal_views_opposite_actions_without_receipt": pairs,
        "model_calls": 0, "results": results,
    }
    print(json.dumps({"observations": list(cases.values()), "results": historical}))


if __name__ == "__main__":
    asyncio.run(main())
