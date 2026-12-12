"""Paired domain transfer study. Offline verification is the default."""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import inspect
import json
import random
import subprocess
from pathlib import Path
from importlib.metadata import version
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import transfer as fixture
from .prose import describe
from .runtimes import (ENGINES, digest, execute, live_codex, make_prompt,
                       offline_environment, validate_keys)

ARMS = ("baseline", "structured", "evidence")
DOMAINS = tuple(dict.fromkeys(c["domain"] for c in fixture.cases()))
MODEL = "gpt-6.3-astra"
FROZEN = Path(__file__).with_name("static") / "transfer.json"
PROTOCOL = "paired-transfer-v1"
PROSE = "evidence-prose-v1"
RECOVERY = "arm" in inspect.signature(fixture.grade).parameters


def batch(domain, arm, repeat, *, prose=False):
    rows = [c for c in fixture.cases() if c["domain"] == domain]
    rng = random.Random(f"{PROTOCOL}|{domain}|{repeat}")
    rng.shuffle(rows)
    mapping = {f"K{n}":c for c, n in zip(rows, rng.sample(range(1000,9999), len(rows)))}
    views = {k:fixture.observe(c["id"], arm) for k,c in mapping.items()}
    if prose:
        if arm != "evidence":
            raise ValueError("The prose control requires full evidence")
        views = {key:describe(view) for key,view in views.items()}
    return mapping, views, make_prompt(fixture.ACTION_GUIDE, views)


def grade(mapping, decisions, runtime, arm, repeat):
    out = []
    for key, case in mapping.items():
        action = decisions[key]
        args = [case["id"], action] + ([arm] if RECOVERY else [])
        evaluation = fixture.grade(*args)
        out.append({**case, "runtime":runtime, "arm":arm, "repeat":repeat, "key":key,
                    "decision":action, **evaluation})
    return out


def rule_control():
    out = []
    for domain in DOMAINS:
        mapping, _, _ = batch(domain, "evidence", 0)
        actions = {key:fixture.deterministic(c["id"]) for key,c in mapping.items()}
        out.extend(grade(mapping, actions, "local", "rule", 0) if not RECOVERY else
                   [dict(r,arm="rule") for r in grade(mapping, actions,"local","evidence",0)])
    return out


def cell(runtime, domain, arm, repeat, model, *, receipt=None, via_engine=True, prose=False):
    mapping, views, prompt = batch(domain, arm, repeat, prose=prose)
    payload = dict(runtime=runtime, domain=domain, arm=arm, repeat=repeat, model=model,
                   input_sha256=digest(prompt), keys={k:c["id"] for k,c in mapping.items()})
    if receipt is not None and any(receipt.get(k)!=v for k,v in payload.items()):
        raise ValueError(f"Input or condition mismatch for {runtime} {domain} {arm} {repeat}")

    def infer(content):
        if content != prompt or "answers" in payload:
            raise RuntimeError("Unexpected prompt or repeated inference")
        if receipt is None:
            result, meta = live_codex(content, list(views), model)
        else:
            result = validate_keys(receipt["answers"], views)
            meta = {k:receipt[k] for k in ("status","provider","seconds","usage")}
        payload.update(meta, answers=result)
        return result

    def apply(result):
        return grade(mapping, validate_keys(result, views), runtime, arm, repeat)

    if via_engine:
        rows, steps = execute(runtime, prompt, infer, apply)
        payload["steps"] = steps
    else:
        rows = apply(infer(prompt))
        payload["steps"] = receipt["steps"]
    if len(rows) != len(views):
        raise RuntimeError("Partial output")
    return {"call":payload,"rows":rows}


def design(repeats, prose=False):
    # Interleave domains, runtime order and arm order. Same opaque keys in a paired block.
    for rep in range(1, repeats+1):
        for i, domain in enumerate(DOMAINS):
            for arm in (ARMS if (rep+i)%2 else ARMS[::-1]):
                if prose and arm != "evidence":
                    continue
                for runtime in (ENGINES if (rep+i)%2 else ENGINES[::-1]):
                    yield runtime, domain, arm, rep


def count(rows):
    return {"total":len(rows), "passed":sum(bool(r["passed"]) for r in rows),
            "failures":dict(Counter(r["error"] for r in rows if not r["passed"]))}


def summarize(rows):
    model_rows = [row for row in rows if row["arm"] in ARMS]
    results = []
    for scope, name in [("all","all"), *(("runtime",e) for e in ENGINES),
                        *(("domain",d) for d in DOMAINS)]:
        subset = [r for r in model_rows if scope=="all" or r[scope]==name]
        indexed = {a:{(r["id"],r["runtime"],r["repeat"]):r for r in subset if r["arm"]==a}
                   for a in ARMS}
        current = indexed["evidence"]
        if any(current.keys()!=v.keys() for v in indexed.values()):
            raise ValueError("Missing paired decision")
        comparisons = {}
        for a in ARMS[:-1]:
            prior = indexed[a]
            comparisons[a] = {
                "gained":sum(int(current[k]["passed"] and not prior[k]["passed"]) for k in current),
                "lost":sum(int(prior[k]["passed"] and not current[k]["passed"]) for k in current)}
        results.append({"scope":name,"arms":{a:count(list(rs.values())) for a,rs in indexed.items()},
                        "vs_evidence":comparisons})
    return {"model":results, "rule":count([r for r in rows if r["arm"]=="rule"])}


def save(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n",encoding="utf-8",newline="\n")
    temp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def live(out, model=MODEL, repeats=2, workers=1, prose=False):
    if (out/"transfer.json").exists():
        raise ValueError("Choose a new run folder")
    out.mkdir(parents=True,exist_ok=True)
    schedule = list(design(repeats, prose))
    manifest = {"model":model, "protocol":PROSE if prose else PROTOCOL, "repeats":repeats,
                "schedule":schedule, "versions":{k:version(k) for k in ("langgraph","pydantic-ai-slim")},
                "cli":subprocess.check_output(["codex","--version"],text=True).strip(),
                "fixture_sha256":digest(Path(fixture.__file__).read_text(encoding="utf-8"))}
    if (out/"plan.json").exists() and digest(read(out/"plan.json")) != digest(manifest):
        raise ValueError("Existing run protocol changed")
    save(out/"plan.json",manifest)

    def run_one(job):
        runtime, domain, arm, rep = job
        case = out / f"{runtime}-{domain}-{arm}-{rep}.json"
        if case.exists():
            cached = read(case)
            if cached != cell(*job,model,receipt=cached["call"],via_engine=False,prose=prose):
                raise ValueError("Invalid batch on resume")
            return cached
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            result = cell(*job, model, prose=prose)
            save(case,result)
            print("completed", *job, result["call"]["seconds"], flush=True)
            return result
        finally:
            loop.close()
            asyncio.set_event_loop(None)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        runs = list(pool.map(run_one,schedule))
    rows = [r for result in runs for r in result["rows"]]
    if not prose:
        rows.extend(rule_control())
    report = {**manifest, "generated":dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
              "calls":[r["call"] for r in runs],"results":rows,"summary":count(rows) if prose else summarize(rows)}
    save(out/"transfer.json", report)
    return report


def verify(report, engines=False):
    if report["protocol"] not in (PROTOCOL, PROSE) or report["repeats"] not in range(1,11):
        raise ValueError("Unknown study protocol")
    prose = report["protocol"] == PROSE
    expected = list(design(report["repeats"], prose))
    if digest(report["schedule"])!=digest(expected) or len(report["calls"])!=len(expected):
        raise ValueError("Incomplete run")
    if report["fixture_sha256"]!=digest(Path(fixture.__file__).read_text(encoding="utf-8")):
        raise ValueError("Task version drift")
    rows = []
    for task, call in zip(expected, report["calls"]):
        if call["status"]!="completed" or call["provider"]!="codex exec":
            raise ValueError("Missing provider receipt")
        result = cell(*task,report["model"],receipt=call,via_engine=engines,prose=prose)
        if result["call"]!=call:
            raise ValueError("Call mismatch")
        rows.extend(result["rows"])
    if not prose:
        rows.extend(rule_control())
    if rows!=report["results"] or (count(rows) if prose else summarize(rows))!=report["summary"]:
        raise ValueError("Offline replay differed from published outcomes")
    return True


def main():
    offline_environment()
    parser=argparse.ArgumentParser(description="Fresh model calls require explicit --live")
    parser.add_argument("--live", type=Path, metavar="RUN_FOLDER")
    parser.add_argument("--prose",action="store_true",help="With --live, render the same evidence as text")
    parser.add_argument("--report",type=Path,default=FROZEN)
    parser.add_argument("--engines",action="store_true",help="Route recorded decisions through both installed runtimes")
    parser.add_argument("--model",default=MODEL)
    parser.add_argument("--repeats",type=int,choices=range(1,11),default=2)
    parser.add_argument("--workers",type=int,choices=(1,2,3),default=1)
    args=parser.parse_args()
    if args.live is not None:
        report=live(args.live,args.model,args.repeats,args.workers,args.prose)
    else:
        if args.prose:
            parser.error("--prose requires --live, use --report to verify an existing control")
        report=read(args.report)
        verify(report,args.engines)
        print("Offline replay matched. No new inference.")
    print(json.dumps(report["summary"],ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
