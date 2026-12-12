"""Immutable handoff packets and strictly matched inference receipts."""
from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path
from . import field
from .providers import PROVIDERS, SENDER, RECEIVERS, request
from .runtimes import ENGINES, canonical, digest, execute, validate_keys
from .study import read, save

STATIC = Path(__file__).with_name("static")
VARIANTS = ("original", "alternate")
PROTOCOL = "field-v1"


def cases(variant):
    rows = field.cases()
    if variant == "alternate":
        rewrites = read(STATIC / "alternate.json")
        if set(rewrites) != {r["id"] for r in rows}:
            raise ValueError("Incomplete alternate set")
        rows = [dict(c, history=rewrites[c["id"]]) for c in rows]
    elif variant != "original":
        raise ValueError("Unknown variant")
    if any(len(c["history"]) != 4 for c in rows):
        raise ValueError("Require four events")
    rng = random.Random(PROTOCOL + "|" + field.DOMAINS[0] + "|" + variant)
    rng.shuffle(rows)
    return dict(zip([f"K{i}" for i in rng.sample(range(1000, 10000), len(rows))], rows))


def design():
    return {"version": "0.3.0", "protocol": PROTOCOL, "budget": 2, "slots": 2,
            "senders": dict(zip(VARIANTS, ENGINES)), "sender_model": SENDER,
            "receivers": list(RECEIVERS), "runtimes": list(ENGINES),
            "hashes": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in (Path(field.__file__), STATIC / "alternate.json")}}


def ask(directory, replay, calls, variant, role, phase, model, runtime, prompt, keys):
    identity = dict(variant=variant, role=role, phase=phase, model=model,
                    runtime=runtime, provider=PROVIDERS[model], input_sha256=digest(prompt),
                    prompt=prompt, status="completed")
    key = "-".join((variant, role, runtime, model, str(phase)))
    path = directory / (key + ".json") if directory else None
    if replay is not None:
        if len(calls) >= len(replay):
            raise ValueError("Incomplete replay")
        receipt = replay[len(calls)]
    elif path and path.exists():
        receipt = read(path)
    else:
        if not path:
            raise RuntimeError("No live run directory")
        result, meta = request(model, prompt, keys)
        receipt = {**identity, **meta, "answers": result}
        save(path, receipt)
        print("completed", key, len(keys), receipt["seconds"], flush=True)
    if any(receipt.get(k) != v for k, v in identity.items()):
        raise ValueError("Receipt differs from schedule or reconstructed input")
    result = validate_keys(receipt["answers"], keys)
    calls.append(receipt)
    return result


def instructions():
    return ("这是合成业务决策。各项互相独立，不能共享信息或根据编号推断答案。"
            "禁止调用外部工具、访问文件或联网。只输出一个JSON对象，每个K编号对应一个短字符串，"
            "不得漏项，不要解释。业务约定：" + field.GUIDE + " 可用调查工具：" + canonical(field.TOOLS))


def send(variant, directory, replay, calls, engines):
    runtime = design()["senders"][variant]
    mapping = cases(variant)
    views = {k: [v["brief"], {str(i): s for i, s in enumerate(v["history"], 1)}]
             for k, v in mapping.items()}
    prompt = (instructions() + " 你是前任Agent，只能从每单按时间排列的4条记录中选择两条交接给后任。"
              "后任只会收到任务简述和这两条原文。选最有助于决定调查方向的两条，不做最终决策。"
              '值为两个不同的1至4数字，用英文逗号连接，按时间排序，例如"1,3"。待办：' + canonical(views))

    def infer(content):
        if content != prompt:
            raise RuntimeError("Unexpected handoff input")
        return ask(directory, replay, calls, variant, "sender", 0, SENDER, runtime, prompt, views)

    def packet(result):
        packets = {}
        for key, indexes in result.items():
            digits = [int(i)-1 for i in re.findall(r"[1-4]", indexes)]
            if len(set(digits)) != 2 or len(digits) != 2 or not re.fullmatch(r"[\s1-4,，\[\]]+", indexes):
                raise ValueError(f"Invalid handoff at {key}")
            packets[key] = {"brief": mapping[key]["brief"],
                            "notes": [mapping[key]["history"][i] for i in sorted(digits)]}
        return packets

    packets = execute(runtime, prompt, infer, packet)[0] if engines else packet(infer(prompt))
    # Force the receiving agent to consume only the serialized handoff, never the sender context.
    return json.loads(canonical(packets))


def prepare(directory):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "plan.json"
    if path.exists() and read(path) != design():
        raise ValueError("Protocol drift, choose an empty run folder")
    save(path, design())
    return directory
