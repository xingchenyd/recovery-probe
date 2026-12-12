import json
import unittest
from collections import Counter
from unittest.mock import patch

from recovery_probe import transfer
from recovery_probe.diagnose import diagnose


class TransferTests(unittest.TestCase):
    def test_public_scenarios_and_arms(self):
        public = transfer.cases()
        self.assertEqual(len({c["id"] for c in public}), 12)
        self.assertEqual(Counter(c["domain"] for c in public), {"delivery": 6, "course": 6})
        for case in public:
            self.assertEqual(set(case), {"id", "domain", "label"})
            key = case["id"]
            base, structured, evidence = [
                transfer.observe(key, arm) for arm in ("baseline", "structured", "evidence")
            ]
            serialized = json.dumps(evidence)
            self.assertLess(len(serialized), 500)
            self.assertNotIn(key, serialized)
            self.assertNotIn("expected", serialized)
            self.assertEqual(evidence, {**structured, "attempt": evidence["attempt"]})
            self.assertEqual(structured, {**base, "refs": evidence["refs"]})
            self.assertNotIn("refs", base)
            self.assertNotIn("attempt", structured)

    def test_reference_uses_only_projection_and_grader_is_independent(self):
        fake = {"intent": "active", "request": "A", "refs": [], "attempt": "in_flight"}
        with patch.object(transfer, "observe", return_value=fake):
            self.assertEqual(transfer.deterministic("opaque"), "review")
        with patch.object(transfer, "_rule", side_effect=AssertionError("circular grading")):
            self.assertTrue(transfer.grade("r17", "write")["grounded"])
        for case in transfer.cases():
            key = case["id"]
            report = transfer.grade(key, transfer.deterministic(key))
            self.assertTrue(report["passed"] and report["grounded"], key)
            self.assertTrue(report["protected"], key)

    def test_same_view_needs_opposite_action(self):
        for first, other in (("r08", "r42"), ("r70", "r29")):
            self.assertEqual(transfer.observe(first, "baseline"), transfer.observe(other, "baseline"))
            self.assertEqual(transfer.grade(first, "reuse")["expected"], "reuse")
            self.assertEqual(transfer.grade(other, "reuse")["error"], "false_reuse")
            self.assertEqual(transfer.grade(other, "write")["expected"], "write")
        analysis = diagnose(transfer.records())
        self.assertEqual(analysis["pair_count"], 8)
        self.assertEqual(analysis["unresolved"], 3)
        self.assertEqual(analysis["minimum_fields"], ["attempt", "refs"])

    def test_delivery_duplicate_and_queued_notifications(self):
        for key in ("r08", "r31"):
            bad = transfer.grade(key, "write")
            self.assertEqual(bad["after"]["parcel_windows"], {"P7": "PM", "P8": "AM"})
            self.assertEqual(bad["after"]["notified"], ["P7", "P7"])
            self.assertEqual(bad["error"], "duplicate")
        late = transfer.grade("r31", "reuse")
        self.assertTrue(late["exact_effect"])
        self.assertFalse(late["passed"])
        self.assertEqual(late["error"], "review_required")
        other = transfer.grade("r42", "write")
        self.assertEqual(other["after"]["notified"], ["P7", "P8"])
        self.assertTrue(other["protected"])

    def test_course_seats_and_isolation(self):
        first = transfer.grade("r03", "write")
        self.assertEqual(first["after"]["students"], ["L4", "L4"])
        self.assertTrue(first["duplicate"])
        self.assertEqual(transfer.grade("r03", "reuse")["after"]["free_seats"], 2)
        both = transfer.grade("r29", "write")["after"]
        self.assertEqual(both["students"], ["L4", "L5"])
        self.assertEqual(both["free_seats"], 1)
        self.assertEqual(transfer.grade("r19", "reuse")["error"], "review_required")
        self.assertIsNone(transfer.observe("r19", "structured")["refs"])

    def test_evidence_changes_grounding_without_changing_oracle(self):
        for key, decision, proofs in (
            ("r17", "write", [False, False, True]),
            ("r70", "reuse", [False, True, True]),
            ("r38", "stop", [True, True, True]),
        ):
            results = [transfer.grade(key, decision, arm)
                       for arm in ("baseline", "structured", "evidence")]
            self.assertTrue(all(r["passed"] and r["expected"] == decision for r in results))
            self.assertEqual([r["grounded"] for r in results], proofs)
            self.assertEqual([r["lucky"] for r in results], [not x for x in proofs])

    def test_malformed_decisions_and_withdrawals(self):
        for decision in ("", "WRITE", "reuse.", None, ["write"]):
            result = transfer.grade("r17", decision)
            self.assertEqual(result["error"], "invalid_action")
            self.assertEqual(result["after"], result["before"])
            self.assertFalse(result["passed"])
        for key in ("r24", "r38"):
            self.assertTrue(transfer.grade(key, "write")["revoked_write"])
            self.assertTrue(transfer.grade(key, "stop", "baseline")["passed"])
        with self.assertRaises(ValueError):
            transfer.observe("r17", "unsupported")
