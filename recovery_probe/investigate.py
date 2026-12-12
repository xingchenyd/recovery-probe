"""A bounded model / observation loop with two native execution paths."""
from __future__ import annotations

import json
from typing import TypedDict
from . import field
from .dispatch import instructions, ask
from .runtimes import canonical, validate_keys


class Batch(TypedDict, total=False):
    items: dict
    turn: int
    choices: dict


def active(items):
    return {k: v for k,v in items.items() if "decision" not in v}


def advance(items, choices, lookup):
    """The only boundary at which the runtime may execute a business tool."""
    validate_keys(choices, active(items))
    updated = {}
    for k, state in items.items():
        if "decision" in state:
            updated[k] = state
            continue
        name = choices[k].strip()
        seen = state["tools"]
        if name in field.TOOLS and name not in seen and len(seen) < 2:
            updated[k] = {**state, "tools": {**seen, name: lookup(k, name)}}
        else:
            # Keep invalid output for scoring, never fall back to a hidden policy.
            updated[k] = {**state, "decision": name}
    return updated


def prompt_for(items, turn):
    options = list(field.ACTIONS)
    if turn < 3:
        options += list(field.TOOLS)
    return (instructions() + " 你是独立接手Agent。每单仅可依据brief、前任按时间筛选的两条notes和已查tools。"
            "每个编号本轮只返回一个字符串。需要进一步调查就选一个尚未查询的工具名，系统会执行并返回结果。"
            "已有充分证据应立即给最终动作。每单最多查两个不同工具，禁止重复查询。"
            "只输出下列英文值之一，不能附带解释或参数：" + canonical(options)
            + f"。第{turn}轮。所有待决编号：" + canonical(active(items)))


def run_graph(items, plan, step):
    from langgraph.graph import StateGraph, START, END
    from langgraph.checkpoint.memory import InMemorySaver

    def decide(state):
        return {"choices": plan(state["items"], state["turn"])}

    def apply(state):
        return {"items": step(state["items"], state["choices"]), "turn": state["turn"]+1}

    graph = StateGraph(Batch)
    graph.add_node("decide", decide)
    graph.add_node("apply", apply)
    graph.add_edge(START, "decide")
    graph.add_edge("decide", "apply")
    graph.add_conditional_edges("apply", lambda s: "decide" if active(s["items"]) else END,
                                ["decide", END])
    app = graph.compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "isolated-receiver"}, "recursion_limit": 9}
    result = app.invoke({"items": items, "turn": 1}, config)
    if app.get_state(config).next:
        raise RuntimeError("Graph ended with pending work")
    return result["items"]


def run_agent(items, plan, step):
    from pydantic_ai import Agent
    from pydantic_ai.models.function import FunctionModel
    from pydantic_ai.messages import ModelResponse, ToolCallPart

    state = items
    turn = 1

    def investigate(choices: dict[str, str]) -> str:
        """Execute each selected query and return the new public observations."""
        nonlocal state, turn
        state = step(state, choices)
        turn += 1
        return canonical(active(state))

    def finish(choices: dict[str, str]) -> dict:
        """Finalize remaining items without further investigation."""
        result = step(state, choices)
        if active(result):
            raise RuntimeError("Unfinished output")
        return result

    def bridge(messages, info):
        if json.loads(messages[-1].parts[-1].content) != active(state):
            raise RuntimeError("Tool results diverged")
        choices = plan(state, turn)
        more = any(v.strip() in field.TOOLS and v.strip() not in state[k]["tools"]
                   and len(state[k]["tools"]) < 2 for k, v in choices.items())
        tool = "investigate" if more else info.output_tools[0].name
        return ModelResponse(parts=[ToolCallPart(tool, {"choices": choices})])

    agent = Agent(FunctionModel(bridge, model_name="field-cli"), tools=[investigate],
                  output_type=finish, retries=0)
    return agent.run_sync(canonical(items)).output


def receive(packets, variant, model, runtime, lookup, directory, replay, calls, engines):
    items = {key: {**packet, "tools": {}} for key, packet in packets.items()}

    def plan(state, turn):
        if turn > 3:
            raise RuntimeError("Out of budget")
        return ask(directory, replay, calls, variant, "receiver", turn, model, runtime,
                   prompt_for(state, turn), active(state))

    def step(state, choices):
        return advance(state, choices, lookup)

    if not engines:
        for turn in range(1, 4):
            items = step(items, plan(items, turn))
            if not active(items):
                return items
        raise RuntimeError("Incomplete replay")
    if runtime == "LangGraph":
        return run_graph(items, plan, step)
    if runtime == "PydanticAI":
        return run_agent(items, plan, step)
    raise ValueError("Unknown runtime")
