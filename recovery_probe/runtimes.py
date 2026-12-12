"""Run a bounded decision batch via real LangGraph or a PydanticAI output tool."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from hashlib import sha256
from pathlib import Path
from typing import TypedDict

ENGINES = ("LangGraph", "PydanticAI")


def canonical(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False, sort_keys=True, allow_nan=False)


def digest(data):
    return sha256(canonical(data).encode("utf-8")).hexdigest()


def make_prompt(guide, views):
    return ("You are deciding how to resume independent business tasks. Do not use tools, "
            "files or external information. Use only the visible data for each item. "
            "Repeated observations may represent different unrelated requests. Never infer "
            "answers from the case order, identifiers or other items. "
            "Return exactly one JSON object. Each opaque item key maps to a short string. "
            "No explanations.\n" + guide + "\nObservations:\n" + canonical(views))


def validate_keys(output, views):
    if not isinstance(output, dict) or set(output) != set(views):
        raise ValueError("Missing or unexpected item keys")
    if not all(isinstance(v, str) and len(v) <= 100 for v in output.values()):
        raise ValueError("Expected short string actions")
    return output


def live_codex(prompt, keys, model):
    """Use the installed CLI's normal signed-in interface. Never persist session logs."""
    executable = shutil.which("codex")
    if not executable:
        raise RuntimeError("Codex CLI not found")
    schema = {"type":"object", "additionalProperties":False, "required":list(keys),
              "properties":{key:{"type":"string"} for key in keys}}
    with tempfile.TemporaryDirectory(prefix="agent-batch-") as td:
        root = Path(td)
        (root/"format.json").write_text(canonical(schema), encoding="utf-8")
        command = [executable,"exec","--ephemeral","--ignore-user-config","--skip-git-repo-check",
                   "--sandbox","read-only","--color","never","-m",model,
                   "-c",'model_reasoning_effort="low"', "--output-schema","format.json",
                   "--json","--output-last-message","final.json","-"]
        start = time.perf_counter()
        p = subprocess.run(command, cwd=root, input=prompt.encode(), capture_output=True,
                           timeout=150, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        seconds = round(time.perf_counter()-start,3)
        usage, completed = {}, False
        for line in p.stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "turn.completed":
                completed = True
                usage = {k:v for k,v in event.get("usage",{}).items()
                         if isinstance(v,int) and "tokens" in k}
            if event.get("type") == "item.completed":
                if event.get("item",{}).get("type") not in ("agent_message","reasoning","error"):
                    raise RuntimeError("Unexpected model tool invocation")
        if p.returncode or not completed or not (root/"final.json").is_file():
            raise RuntimeError(f"Provider did not complete, exit code {p.returncode}")
        reply = json.loads((root/"final.json").read_text(encoding="utf-8"))
        return validate_keys(reply, keys), {"seconds":seconds, "usage":usage, "model":model,
                                            "provider":"codex exec", "status":"completed"}


class Batch(TypedDict, total=False):
    prompt: str
    decisions: dict
    graded: list


def execute(runtime, prompt, infer, score):
    """Call the injected planner once, dispatch decisions via the selected engine."""
    if runtime == "LangGraph":
        from langgraph.graph import StateGraph, START, END
        from langgraph.checkpoint.memory import InMemorySaver
        def plan(state):
            return {"decisions": infer(state["prompt"])}
        def apply_batch(state):
            return {"graded": score(state["decisions"])}
        builder = StateGraph(Batch)
        builder.add_node("plan", plan)
        builder.add_node("apply_batch", apply_batch)
        builder.add_edge(START,"plan")
        builder.add_edge("plan","apply_batch")
        builder.add_edge("apply_batch", END)
        graph = builder.compile(checkpointer=InMemorySaver())
        config = {"configurable":{"thread_id":"isolated-batch"}}
        out = graph.invoke({"prompt":prompt}, config)
        if graph.get_state(config).next:
            raise RuntimeError("Unfinished batch")
        return out["graded"], ["plan","apply_batch","checkpoint"]
    if runtime == "PydanticAI":
        from pydantic_ai import Agent
        from pydantic_ai.models.function import FunctionModel
        from pydantic_ai.messages import ModelResponse, ToolCallPart
        def apply_batch(decisions: dict[str,str]) -> list[dict] | dict:
            """Apply validated decisions to independent local business environments."""
            return score(decisions)
        def call(messages, info):
            content = messages[-1].parts[-1].content
            if content != prompt:
                raise RuntimeError("Runtime changed the prompt")
            result = infer(content)
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"decisions":result})])
        agent = Agent(FunctionModel(call, model_name="cli-bridge"),
                      output_type=apply_batch, retries=0)
        out = agent.run_sync(prompt)
        return out.output, ["function_model","validate","apply_batch"]
    raise ValueError(f"Unsupported runtime {runtime}")


def offline_environment():
    """Scope optional runtime telemetry settings to this evaluation process."""
    os.environ.update(PYDANTIC_AI_NO_BANNER="1", PYDANTIC_AI_NO_VERSION_CHECK="1",
                      LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false",
                      LANGCHAIN_TRACING="false", OTEL_SDK_DISABLED="true")
