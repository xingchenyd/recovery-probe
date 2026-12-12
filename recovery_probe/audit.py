"""Reconstruct the public inputs, regrade both studies and count paired outcomes."""
from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
from statistics import median

from . import study
from .control import METRICS, plan
from .runtimes import digest


def stats(rows):
    return {**study.count(rows), **{k: sum(int(r[k]) for r in rows) for k in METRICS}}


def per_case(left, right):
    """Compare mean pass rates on each unique case, never pooling repeats as new cases."""
    def index(rows):
        data = defaultdict(dict)
        for r in rows:
            key = (r["runtime"], r["repeat"])
            if key in data[r["id"]]:
                raise ValueError("Duplicate condition")
            data[r["id"]][key] = r
        return data
    a, b = index(left), index(right)
    if a.keys() != b.keys() or not a:
        raise ValueError("Missing paired cases")
    wins = losses = same = paired = 0
    for key, group in a.items():
        if group.keys() != b[key].keys():
            raise ValueError("Missing paired decisions")
        delta = 0
        for condition, row in group.items():
            after = b[key][condition]
            if row["expected"] != after["expected"]:
                raise ValueError("Mismatched target")
            delta += int(after["passed"]) - int(row["passed"])
            same += row["decision"] == after["decision"]
            paired += 1
        wins += delta > 0
        losses += delta < 0
    return dict(cases=len(a), improved=wins, tied=len(a)-wins-losses, worse=losses,
                identical_decisions=same, paired_decisions=paired)


def summarize(main, prose):
    for k in ("model", "versions", "cli", "fixture_sha256"):
        if main[k] != prose[k]:
            raise ValueError("Unmatched experiments")
    if main["protocol"] != study.PROTOCOL or prose["protocol"] != study.PROSE or prose["repeats"] != 1:
        raise ValueError("Expected the primary study and single prose follow-up")
    rows, control = main["results"], prose["results"]
    arms = {a: [r for r in rows if r["arm"] == a] for a in study.ARMS}
    first = [r for r in arms["evidence"] if r["repeat"] == 1]
    data = {"follow_up": per_case(first, control), "prose": stats(control),
            "vs_evidence": {a: per_case(arms[a], arms["evidence"]) for a in study.ARMS[:-1]},
            "arms": {}, "calls": {}}
    inputs = {}
    for name, report in (("primary", main), ("secondary", prose)):
        calls = report["calls"]
        data["calls"][name] = dict(
            completed=len(calls), median_seconds=median(c["seconds"] for c in calls),
            input_tokens=sum(c["usage"]["input_tokens"] for c in calls),
            output_tokens=sum(c["usage"]["output_tokens"] for c in calls))
        for call in calls:
            key = call["input_sha256"]
            if key not in inputs:
                _, _, prompt = study.batch(call["domain"], call["arm"], call["repeat"],
                                           prose=name == "secondary")
                if digest(prompt) != key:
                    raise ValueError("Input mismatch")
                inputs[key] = {"study": name, "domain": call["domain"], "arm": call["arm"],
                               "repeat": call["repeat"], "prompt": prompt}
    for arm, group in arms.items():
        rules = []
        for domain in study.DOMAINS:
            mapping, views, _ = study.batch(domain, arm, 1)
            actions = {k: plan(v) for k, v in views.items()}
            rules.extend(study.grade(mapping, actions, "view_only", arm, 1))
        observed = defaultdict(set)
        for row in group:
            observed[row["id"]].add(row["decision"])
        decisions = {r["id"]: r["decision"] for r in rules}
        data["arms"][arm] = {
            "model": stats(group), "same_view_rule": stats(rules),
            "action_agreement_with_rule": sum(r["decision"] == decisions[r["id"]] for r in group),
            "stable_cases": sum(len(v) == 1 for v in observed.values()),
            "rule_decisions": decisions,
            "by_repeat": {str(i): stats([r for r in group if r["repeat"] == i])
                          for i in range(1, main["repeats"] + 1)}}
    return {"transfer-summary.json": data, "transfer-inputs.json": inputs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Regenerate the two audit files")
    parser.add_argument("--out", type=Path, default=Path("evidence"))
    args = parser.parse_args()
    primary = study.read(study.FROZEN)
    prose = study.read(study.FROZEN.with_name("prose.json"))
    for report in (primary, prose):
        study.verify(report)
    for name, data in summarize(primary, prose).items():
        dest = args.out / name
        if args.write:
            study.save(dest, data)
        elif study.read(dest) != data:
            raise ValueError(f"Audit differs: {dest}")
        print("Verified", dest)


if __name__ == "__main__":
    main()
