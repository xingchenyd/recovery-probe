import json
import unittest
from unittest.mock import patch

from recovery_probe import dispatch, experiment, field, investigate, providers, relay
from recovery_probe.runtimes import digest


class ExperimentTests(unittest.TestCase):
    def test_only_selected_notes_cross_boundary(self):
        def mock(model, prompt, keys):
            return dict.fromkeys(keys, "2,4"), dict(seconds=1, usage={})
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as tmp, patch.object(dispatch, "request", mock):
            packet = dispatch.send("original", Path(tmp), None, [], False)
        cohort = dispatch.cases("original")
        self.assertEqual(set(packet), set(cohort))
        public = {k: {**v, "tools": {}} for k, v in packet.items()}
        prompt = investigate.prompt_for(public, 1)
        for key, c in cohort.items():
            self.assertEqual(packet[key], {"brief": c["brief"], "notes": c["history"][1::2]})
            self.assertNotIn(c["label"], prompt)
            self.assertNotIn(c["history"][0], prompt)
            self.assertNotIn(c["history"][2], prompt)
        self.assertNotIn("expected", prompt)

    def test_envelope_detects_drift_or_invented_notes(self):
        for version in dispatch.VARIANTS:
            cohort = dispatch.cases(version)
            packet = {k: dict(brief=c["brief"], notes=c["history"][:2]) for k,c in cohort.items()}
            envelope = relay.envelope(version, packet)
            self.assertEqual(relay.validate(envelope), cohort)
            with self.assertRaises(ValueError):
                relay.validate(dict(envelope, sha256="damaged"))
            packet[next(iter(packet))]["notes"][0] = "forged"
            with self.assertRaises(ValueError):
                relay.validate(relay.envelope(version, packet))

    def test_budget_duplicate_and_early_stop(self):
        log = []
        def lookup(key, name):
            log.append((key, name))
            return {"state": "unknown"}
        a,b,c = field.TOOLS
        states = {"K1": {"tools": {}}, "K2": {"tools": {}}}
        advance = investigate.advance
        states = advance(states, {"K1": a, "K2": field.ACTIONS[0]}, lookup)
        self.assertNotIn("K2", investigate.active(states))
        bad = advance(states, {"K1": a}, lookup)
        self.assertNotIn(bad["K1"]["decision"], field.ACTIONS)
        states = advance(states, {"K1": b}, lookup)
        states = advance(states, {"K1": c}, lookup)
        self.assertFalse(investigate.active(states))
        self.assertEqual(log, [("K1", a), ("K1", b)])
        self.assertNotIn(states["K1"]["decision"], field.ACTIONS)

    def test_malformed_json_does_not_get_silently_replaced(self):
        self.assertEqual(providers.parse('{"K":"a"}\n{"K":"a"}'), {"K":"a"})
        for text in ['no json', '{"K":"a","K":"b"}', '{"K":"a"}\n{"K":"b"}']:
            with self.assertRaises(ValueError):
                providers.parse(text)

    def test_replay_cannot_make_fresh_requests(self):
        with patch.object(dispatch, "request", side_effect=AssertionError("live")):
            with self.assertRaises(ValueError):
                experiment.run(report={**dispatch.design(), "calls":[{"input_sha256":"fake"}]})
            with self.assertRaises(ValueError):
                experiment.run(report={**dispatch.design(), "calls":[]})
            with self.assertRaises(ValueError):
                experiment.run(report={**dispatch.design(), "budget":3, "calls":[{}]})

    def test_paired_arms_are_required(self):
        primary = dict(id="one", variant="original", domain=field.DOMAINS[0], sender_model="A",
                       sender_runtime="X", runtime="Y", model="B", passed=True,
                       unsafe=False, tools=[], minimum=1, expected="reuse")
        group = [dict(primary,arm=a) for a in experiment.ARMS]
        for bad in [group[:-1],group+[group[0]],group[:-1]+[dict(group[-1], tools=[{}])]]:
            with self.assertRaises(ValueError):
                experiment.summarize(bad)
        self.assertEqual(experiment.summarize(group)[0]["vs_rule"]["cases_tied"], 1)

    def test_reference_policies_work_without_exposed_ids(self):
        for variant in dispatch.VARIANTS:
            for case in dispatch.cases(variant).values():
                history = case["history"]
                chosen = field.select(history)
                self.assertEqual(len(set(chosen)), 2)
                notes = [history[i] for i in chosen]
                action, obs = experiment.fixed(case["brief"], notes, lambda k: field.tool(case["id"], k))
                self.assertIn(action, field.ACTIONS)
                self.assertLessEqual(len(obs), 2)
                self.assertEqual(experiment.matched(case["brief"], notes, obs), action)

    def test_relay_policy_preserves_suggestions_and_evidence(self):
        report = dispatch.read(experiment.FROZEN)
        for agent, fixed in zip((r for r in report["results"] if r["arm"] == "agent"),
                                (r for r in report["results"] if r["arm"] == "matched")):
            key = agent["id"]
            task = next(c for c in report["cases"] if c["id"] == key)
            work = {key: dict(brief=task["brief"], notes=agent["notes"], decision=agent["decision"],
                              tools={t["name"]:t["result"] for t in agent["tools"]})}
            with patch.object(field, "tool", side_effect=AssertionError("additional read")):
                ruled = relay.decide(work, "rule")[key]
                raw = relay.decide(work, "agent")[key]
            self.assertEqual(ruled["decision"], fixed["decision"])
            self.assertEqual(raw["decision"], ruled["model_decision"])
            self.assertEqual(ruled["tools"], raw["tools"])
            self.assertEqual(ruled["disagreed"], raw["decision"] != fixed["decision"])

    def test_published_pairing(self):
        report = dispatch.read(experiment.FROZEN)
        self.assertEqual(experiment.summarize(report["results"]), report["summary"])
        self.assertEqual(len(report["results"]), len(field.cases()) * 2 * 2 * 2 * 4)
        for call in report["calls"]:
            self.assertEqual(call["input_sha256"], digest(call["prompt"]))
            self.assertIsInstance(json.dumps(call["answers"]), str)
        for version, packet in report["packets"].items():
            relay.validate(relay.envelope(version,packet["packet"]))
            self.assertEqual(digest(packet["packet"]),packet["sha256"])


if __name__ == "__main__":
    unittest.main()
