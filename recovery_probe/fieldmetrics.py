"""Paired, case-level and packet-matched comparisons. No model requests."""
from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
from statistics import median

from . import field
from .dispatch import VARIANTS, cases, read, save
from .experiment import FROZEN, fixed, run
from .runtimes import canonical


def describe(rows):
    return dict(n=len(rows), passed=sum(r["passed"] for r in rows),
                unsafe=sum(r["unsafe"] for r in rows), queries=sum(len(r["tools"]) for r in rows),
                minimal_success=sum(r["passed"] and len(r["tools"]) == r["minimum"] for r in rows))


def controls():
    """Same receiver policy with no notes, two recent notes, two selected notes, or full context."""
    data = {}
    cache = {}
    for variant in VARIANTS:
        rows = defaultdict(list)
        for c in cases(variant).values():
            h, cid = c["history"], c["id"]
            for label, notes in (("none", []), ("recent", h[-2:]),
                                 ("fixed", [h[i] for i in sorted(field.select(h))]), ("all", h)):
                action, obs = fixed(c["brief"], notes, lambda t: field.tool(cid, t))
                signature = (cid, action, canonical(obs))
                if signature not in cache:
                    cache[signature] = field.grade(cid, action, obs)
                rows[label].append(dict(**cache[signature], tools=obs, minimum=len(field.ideal(cid))))
        data[variant] = {k:describe(v) for k,v in rows.items()}
    return data


def agreement(rows, key):
    blocks = defaultdict(list)
    for r in rows:
        other = "runtime" if key == "model" else "model"
        blocks[r["id"], r["variant"], r[other]].append(r)
    measures = {"same_action":0, "same_tool_order":0, "same_pass":0}
    for group in blocks.values():
        a,b = group
        if a[key] == b[key] or a["notes"] != b["notes"]:
            raise ValueError("Receivers did not see matching packets")
        measures["same_action"] += a["decision"] == b["decision"]
        measures["same_tool_order"] += a["tools"] == b["tools"]
        measures["same_pass"] += a["passed"] == b["passed"]
    return {"paired": len(blocks), **measures}


def analyze(report):
    rows = report["results"]
    agents = [r for r in rows if r["arm"] == "agent"]
    calls = defaultdict(list)
    for call in report["calls"]:
        calls[call["model"]].append(call["seconds"])
    table, by_case = [], []
    for variant in VARIANTS:
        for model in report["receivers"]:
            for runtime in report["runtimes"]:
                group = [r for r in rows if r["variant"] == variant and r["model"] == model
                         and r["runtime"] == runtime]
                table.append(dict(variant=variant, model=model, runtime=runtime,
                                  sender_runtime=group[0]["sender_runtime"],
                                  arms={a:describe([r for r in group if r["arm"] == a])
                                        for a in ("rule","sender","matched","agent")}))
    for c in report["cases"]:
        group = [r for r in rows if r["id"] == c["id"]]
        values = {}
        for variant in VARIANTS:
            part = [r for r in group if r["variant"] == variant]
            values[variant] = {a:describe([r for r in part if r["arm"] == a])
                               for a in ("rule","sender","matched","agent")}
        by_case.append(dict(id=c["id"],domain=c["domain"],label=c["label"],counts=values))
    return {"distinct_cases":len(by_case), "controls":controls(), "routes":table, "cases":by_case,
            "across_models":agreement(agents, "model"), "across_runtimes":agreement(agents,"runtime"),
            "calls":{k:dict(n=len(v), median_batch_seconds=round(median(v),3)) for k,v in calls.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report",type=Path,default=FROZEN)
    parser.add_argument("--out",type=Path,default=Path("evidence/field-analysis.json"))
    parser.add_argument("--write",action="store_true")
    args=parser.parse_args()
    result = analyze(run(report=read(args.report)))
    if args.write:
        save(args.out,result)
    elif read(args.out)!=result:
        raise ValueError("Derived metrics do not match")
    print("Verified", args.out)


if __name__ == "__main__":
    main()
