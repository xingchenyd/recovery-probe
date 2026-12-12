"""Portable sender/receiver boundary. All commands default to offline replay."""
from __future__ import annotations

import argparse
from itertools import combinations
from pathlib import Path

from .dispatch import (ENGINES, RECEIVERS, VARIANTS, cases, design, prepare,
                       read, save, send)
from .experiment import FROZEN, matched
from .investigate import receive
from .runtimes import digest, offline_environment


def envelope(variant, packet):
    plan = design()
    body = {"format": "two-notes-v1", "variant": variant,
            "fixtures": plan["hashes"], "sender_model": plan["sender_model"],
            "sender_runtime": plan["senders"][variant], "items": packet}
    return {**body, "sha256": digest(body)}


def validate(message):
    """Check integrity, schema and provenance of each note, not author identity."""
    variant, packet = message["variant"], message["items"]
    if message != envelope(variant, packet):
        raise ValueError("Unexpected fields, incompatible version or damaged packet")
    mapping = cases(variant)
    if packet.keys() != mapping.keys():
        raise ValueError("Task identifiers changed")
    for key, value in packet.items():
        task = mapping[key]
        if set(value) != {"brief", "notes"} or value["brief"] != task["brief"]:
            raise ValueError("Bad task description")
        if tuple(value["notes"]) not in combinations(task["history"], 2):
            raise ValueError("Only two verbatim notes in time order are allowed")
    return mapping


def archived(variant, role, model=None, runtime=None):
    return [r for r in read(FROZEN)["calls"]
            if r["variant"] == variant and r["role"] == role
            and (not model or r["model"] == model) and (not runtime or r["runtime"] == runtime)]


def decide(work, policy):
    """Keep the model output and the decision on the very same evidence side by side."""
    if policy not in ("agent", "rule"):
        raise ValueError("Unknown decision policy")
    items = {}
    for key, state in work.items():
        suggested = state["decision"]
        checked = matched(state["brief"], state["notes"], state["tools"])
        items[key] = dict(state, model_decision=suggested, rule_decision=checked,
                          disagreed=suggested != checked,
                          decision=checked if policy == "rule" else suggested)
    return items


def main():
    offline_environment()
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="role", required=True)
    producer = modes.add_parser("send")
    producer.add_argument("--variant", choices=VARIANTS, default="original")
    consumer = modes.add_parser("receive")
    consumer.add_argument("packet", type=Path)
    consumer.add_argument("--model", choices=RECEIVERS, default=RECEIVERS[0])
    consumer.add_argument("--runtime", choices=ENGINES, default=ENGINES[1])
    consumer.add_argument("--decision-policy", choices=("agent", "rule"), default="agent",
                          help="Choose the final decision after autonomous evidence collection")
    for sub in (producer, consumer):
        sub.add_argument("--out", type=Path, required=True)
        sub.add_argument("--live", type=Path, help="Opt into fresh model calls in a new receipt directory")
        sub.add_argument("--engines", action="store_true")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Output already exists")
    directory = prepare(args.live) if args.live else None
    engines = args.engines or bool(directory)
    calls = []
    if args.role == "send":
        replay = None if directory else archived(args.variant, "sender")
        result = envelope(args.variant, send(args.variant, directory, replay, calls, engines))
        validate(result)
    else:
        message = read(args.packet)
        cohort = validate(message)
        variant = message["variant"]
        replay = None if directory else archived(variant, "receiver", args.model, args.runtime)
        work = receive(message["items"], variant, args.model, args.runtime,
                       lambda key, name: field_lookup(cohort[key]["id"], name),
                       directory, replay, calls, engines)
        result = {"source_sha256": message["sha256"], "model": args.model,
                  "runtime": args.runtime, "decision_policy": args.decision_policy,
                  "items": decide(work, args.decision_policy)}
    if replay is not None and calls != replay:
        raise ValueError("Replay ended early")
    save(args.out, result)
    print(args.role, len(result["items"]), args.out, "live" if directory else "replay")


def field_lookup(cid, name):
    from .field import tool
    return tool(cid, name)


if __name__ == "__main__":
    main()
