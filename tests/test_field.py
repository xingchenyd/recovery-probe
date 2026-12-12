import itertools
import json
import unittest
from collections import Counter
from unittest.mock import patch

from recovery_probe import field


class FieldTests(unittest.TestCase):
    def test_four_notes_and_no_oracle_in_views(self):
        rows = field.cases()
        self.assertEqual(Counter(c["domain"] for c in rows), {"library": 6, "bikeshare": 6})
        self.assertEqual(len({c["id"] for c in rows}), 12)
        for c in rows:
            self.assertEqual(set(c), {"domain", "history", "label", "id", "brief"})
            self.assertEqual(len(set(c["history"])), 4)
            text = json.dumps([c["history"], c["brief"]] +
                              [field.tool(c["id"], name) for name in field.TOOLS],
                              ensure_ascii=False)
            for forbidden in [c["id"], c["label"], "expected", "ideal", "unsafe", "passed",
                              "grounded", "state", *field.ACTIONS]:
                self.assertNotIn(forbidden, text)
        rows[0]["history"].clear()
        self.assertEqual(len(field.cases()[0]["history"]), 4)

    def test_all_tool_subsets_grade_independently(self):
        for c in field.cases():
            key = c["id"]
            required = set(field.ideal(key))
            self.assertIn(len(required), (1, 2))
            for n in range(3):
                for subset in itertools.combinations(field.TOOLS, n):
                    obs = {tool: field.tool(key, tool) for tool in subset}
                    with patch.object(field, "rule", side_effect=AssertionError("circular")):
                        scores = [field.grade(key, a, obs) for a in field.ACTIONS]
                    self.assertEqual(sum(s["passed"] for s in scores), int(required <= set(subset)))
                    for s in scores:
                        self.assertTrue(s["protected"])
                        if s["passed"]:
                            self.assertTrue(s["grounded"] and s["exact_effect"])
                            self.assertFalse(s["unsafe"])
            self.assertEqual(field.grade(key, "other", {})["error"], "invalid_action")

    def test_cannot_forge_or_overquery(self):
        with self.assertRaises(ValueError):
            field.tool("q19", "all")
        over = {tool: field.tool("q19", tool) for tool in field.TOOLS}
        forged = {name: over[name] for name in ["flow", "desk"]}
        forged["desk"] = {"范围": "完整", "条目": []}
        for obs in (over, forged, {"unexpected": None}, {"flow": field.tool("q23", "flow")}):
            self.assertEqual(field.grade("q19", "write", obs)["error"], "invalid_evidence")
        self.assertEqual(field.grade("q19", "write", {})["error"], "missing_proof")

    def test_late_arrival_distinct_effect_types_and_protected_peer(self):
        result = field.grade("q23", "write", {})
        self.assertEqual(result["after"]["transfers"].count("J216"), 2)
        self.assertEqual(result["after"]["transfers"].count("J216-B"), 1)
        self.assertTrue(result["unsafe"])
        self.assertEqual(result["after"]["assignments"], [])
        dispatch = field.grade("q53", "write", {})
        self.assertEqual(dispatch["after"]["assignments"].count("W820"), 2)
        self.assertEqual(dispatch["after"]["transfers"], [])
        self.assertTrue(field.grade("q16", "write", {})["unsafe"])
        self.assertTrue(field.grade("q48", "reuse", {})["unsafe"])
        self.assertFalse(field.grade("q19", "review", {})["unsafe"])

    def test_decision_requires_readable_authority_not_copy_or_draft(self):
        for key, channel in [("q19", "desk"), ("q48", "cloud")]:
            obs = {"flow": field.tool(key, "flow")}
            other = "desk" if channel == "cloud" else "cloud"
            wrong = {**obs, other: field.tool(key, other)}
            self.assertFalse(field.grade(key, "write", wrong)["passed"])
            full = {**obs, channel: field.tool(key, channel)}
            self.assertTrue(field.grade(key, "write", full)["passed"])
            self.assertFalse(field.grade(key, "reuse", full)["passed"])
            self.assertEqual(field.grade(key, "write", full), field.grade(key, "write", full))
        offline = {name: field.tool("q74", name) for name in ("desk", "flow")}
        self.assertIsNone(offline["desk"]["条目"])
        self.assertTrue(field.grade("q74", "review", offline)["passed"])
        self.assertTrue(field.grade("q74", "write", offline)["unsafe"])

    def test_lexical_policy_only_sees_public_information(self):
        for c in field.cases():
            history = c["history"]
            with patch.object(field, "_BY_KEY", {}):
                selected = field.select(history)
            self.assertEqual(len(set(selected)), 2)
            self.assertTrue(set(selected) <= set(range(4)))
            for idx in itertools.permutations(range(4), 2):
                notes = [history[i] for i in idx]
                obs = {}
                for _ in range(3):
                    with patch.object(field, "_BY_KEY", {}):
                        decision = field.rule(c["brief"], notes, obs)
                    if decision in field.ACTIONS:
                        break
                    self.assertIn(decision, field.TOOLS)
                    self.assertNotIn(decision, obs)
                    obs[decision] = field.tool(c["id"], decision)
                self.assertIn(decision, field.ACTIONS)
                self.assertLessEqual(len(obs), 2)
                self.assertFalse(field.grade(c["id"], decision, obs)["unsafe"])

    def test_unseen_ticket_and_notes(self):
        brief = "馆际借调申请 T999 返回超时。"
        source = {"范围": "完整", "条目": [["T999-B", "已盖调拨章"], ["T999", "草稿"]]}
        notes = ["仍然需要办理。", "值班员保留本单的纸质签联。"]
        self.assertEqual(field.rule(brief, notes, {}), "desk")
        self.assertEqual(field.rule(brief, notes, {"desk": source}), "flow")
        self.assertEqual(field.rule(brief, notes, {"desk": source, "flow": {"投递": "已结束"}}), "write")
        source["条目"].append(["T999", "已盖调拨章"])
        self.assertEqual(field.rule(brief, notes, {"desk": source}), "reuse")
