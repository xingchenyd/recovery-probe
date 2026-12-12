"""Run or reproduce the v0.3.0 paired cross-agent experiment."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from . import field
from .dispatch import (STATIC, VARIANTS, SENDER, RECEIVERS, ENGINES, cases,
                       design, prepare, read, save, send)
from .investigate import receive
from .runtimes import canonical, digest, offline_environment

ARMS = ("rule", "sender", "matched", "agent")
FROZEN = STATIC / "field.json"


def fixed(brief, notes, lookup):
    observations = {}
    for _ in range(3):
        name = field.rule(brief, notes, observations)
        if name in field.ACTIONS:
            return name, observations
        if len(observations) >= 2 or name in observations or name not in field.TOOLS:
            raise ValueError("Invalid rule policy")
        observations[name] = lookup(name)
    raise RuntimeError("Incomplete policy")


def matched(brief, notes, observations):
    """No further reads in the observation-matched arm. Abstain on a request for more data."""
    action = field.rule(brief, notes, observations)
    if action in field.TOOLS:
        return "review" if "review" in field.ACTIONS else "ask"
    return action


def evaluate(cohort, packets, work, variant, model, runtime, cache):
    rows = []
    for key, task in cohort.items():
        cid = task["id"]
        brief, history = task["brief"], task["history"]
        chosen = [history[i] for i in sorted(field.select(history))]
        notes = packets[key]["notes"]
        state = work[key]
        if state["notes"] != notes or state["brief"] != brief:
            raise ValueError("Packet changed")
        observations = state["tools"]

        def lookup(name):
            return field.tool(cid, name)

        for arm in ARMS:
            handoff = chosen if arm == "rule" else notes
            if arm in ("rule", "sender"):
                action, seen = fixed(brief, handoff, lookup)
            elif arm == "matched":
                action, seen = matched(brief, notes, observations), observations
            else:
                action, seen = state["decision"], observations
            signature = (cid, action, canonical(seen))
            if signature not in cache:
                cache[signature] = field.grade(cid, action, seen)
            traces = [{"name": name, "result": result} for name, result in seen.items()]
            rows.append(dict(id=cid, domain=task["domain"], variant=variant, arm=arm,
                             sender_model=SENDER, sender_runtime=design()["senders"][variant],
                             model=model, runtime=runtime, history=history, notes=handoff,
                             tools=traces, decision=action, minimum=len(field.ideal(cid)),
                             **cache[signature]))
    return rows


def compare(groups, previous, current):
    """Compare the same case, wording, sender and receiver. Cluster by original case ID."""
    delta = Counter()
    gains = losses = 0
    for pair in groups:
        d = int(pair[current]["passed"]) - int(pair[previous]["passed"])
        delta[pair[current]["id"]] += d
        gains += d > 0
        losses += d < 0
    return dict(gained=gains, lost=losses, tied=len(groups)-gains-losses,
                cases_improved=sum(d > 0 for d in delta.values()),
                cases_worse=sum(d < 0 for d in delta.values()),
                cases_tied=sum(d == 0 for d in delta.values()))


def summarize(rows):
    pairs = {}
    for r in rows:
        key = tuple(r[k] for k in ("id","domain","variant","sender_model","sender_runtime","model","runtime"))
        group = pairs.setdefault(key, {})
        if r["arm"] in group:
            raise ValueError("Duplicate arm")
        group[r["arm"]] = r
    for g in pairs.values():
        if set(g) != set(ARMS) or len({r["expected"] for r in g.values()}) != 1:
            raise ValueError("Incomplete or inconsistent pair")
        if g["matched"]["tools"] != g["agent"]["tools"]:
            raise ValueError("Unmatched evidence")
    out = []
    for scope, choices in (("all", ["all"]), ("domain", field.DOMAINS), ("variant", VARIANTS),
                           ("runtime", ENGINES), ("model", RECEIVERS), ("cross_runtime", [True,False])):
        for choice in choices:
            def included(r):
                if scope == "cross_runtime":
                    return (r["runtime"] != r["sender_runtime"]) == choice
                return scope == "all" or r[scope] == choice
            subset = [g for g in pairs.values() if included(g["agent"])]
            arms = {}
            for a in ARMS:
                records = [g[a] for g in subset]
                arms[a] = dict(n=len(records), passed=sum(r["passed"] for r in records),
                               queries=sum(len(r["tools"]) for r in records),
                               unsafe=sum(r["unsafe"] for r in records),
                               optimal=sum(r["passed"] and len(r["tools"]) == r["minimum"] for r in records),
                               failures=dict(Counter(r["error"] for r in records if not r["passed"])))
            out.append(dict(scope=scope, value=choice, arms=arms,
                            vs_rule=compare(subset,"rule","agent"),
                            handoff=compare(subset,"rule","sender"),
                            retrieval=compare(subset,"sender","matched"),
                            decision=compare(subset,"matched","agent")))
    return out


def run(directory=None, report=None, engines=False):
    if (directory is None) == (report is None):
        raise ValueError("Provide exactly one of a live folder or a recorded experiment")
    manifest = design()
    if report is not None:
        if not isinstance(report.get("calls"), list) or not report["calls"]:
            raise ValueError("Missing recorded calls")
        if any(report.get(k) != v for k,v in manifest.items()):
            raise ValueError("Frozen scenarios or protocol changed")
        replay = report["calls"]
    else:
        if (directory/"field.json").exists():
            raise ValueError("Select a new directory")
        prepare(directory)
        replay, engines = None, True
    calls, rows, packets_by_variant, cache = [], [], {}, {}
    for i, variant in enumerate(VARIANTS):
        cohort = cases(variant)
        packet = send(variant, directory, replay, calls, engines)
        packets_by_variant[variant] = dict(packet=packet, sha256=digest(packet))

        def lookup(key, name):
            return field.tool(cohort[key]["id"], name)

        for j, model in enumerate(RECEIVERS):
            for runtime in (ENGINES if (i+j)%2 == 0 else ENGINES[::-1]):
                work = receive(packet, variant, model, runtime, lookup, directory, replay, calls, engines)
                rows.extend(evaluate(cohort, packet, work, variant, model, runtime, cache))
    output = dict(**manifest, cases=field.cases(), packets=packets_by_variant,
                  calls=calls, results=rows, summary=summarize(rows))
    if report is not None:
        if canonical(output) != canonical(report):
            raise ValueError("Replay differs from the archived experiment")
    else:
        save(directory / "field.json", output)
    return output


def main():
    offline_environment()
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", type=Path, help="New paid or quota-consuming requests. Use a fresh folder.")
    mode.add_argument("--report", type=Path, default=FROZEN)
    parser.add_argument("--engines", action="store_true", help="Replay with the installed agent engines")
    args = parser.parse_args()
    if args.live is not None:
        output = run(directory=args.live)
    else:
        output = run(report=read(args.report), engines=args.engines)
        print("Offline verification passed without model calls.")
    print(json.dumps(output["summary"][0], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
