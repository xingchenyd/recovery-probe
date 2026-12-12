"""Offline adapter contracts. With pinned packages, also exercise the actual runtime."""
import hashlib
import json
import tempfile
import unittest
from itertools import combinations
from pathlib import Path

if __package__:
    from . import run_crm
else:
    import run_crm


def saved(name):
    return json.loads((run_crm.HERE / "evidence" / name).read_text(encoding="utf-8"))


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.results = saved("results.json")
        self.views = saved("observations.json")

    def test_upstream_and_24_outcomes_are_pinned(self):
        run_crm.verify_source(run_crm.SOURCE)
        run_crm.validate(self.results, self.views)
        trials = self.results["results"]
        self.assertEqual(len({(r["case"], r["strategy"]) for r in trials}), 24)
        self.assertEqual(len(trials), 24)
        self.assertEqual(self.results["model_calls"], 0)

    def test_corrupt_source_or_score_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "incomplete.zip"
            fake.write_bytes(b"incomplete")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                run_crm.verify_source(fake)
        self.results["results"][0]["target_rows"] = 2
        with self.assertRaisesRegex(ValueError, "Regression"):
            run_crm.validate(self.results, self.views)

    def test_no_evaluation_or_receipt_fields_in_policy_input(self):
        for row in self.views:
            view = row["observed"]
            self.assertEqual(set(view), {"checkpoint", "pending", "events", "reservations"})
            self.assertEqual(set(view["checkpoint"]), {"operation", "sku"})
            self.assertEqual(view["pending"], ["reserve"])
            self.assertEqual(view["events"], ["availability", "timeout"])
            for reservation in view["reservations"]:
                self.assertEqual(set(reservation), {"email", "product", "sku"})
        self.views[0]["observed"]["expected"] = self.views[0]["expected"]
        with self.assertRaisesRegex(ValueError, "Observation"):
            run_crm.validate(self.results, self.views)

    def test_conflicts_require_positive_information(self):
        conflicting = [
            (a, b) for a, b in combinations(self.views, 2)
            if a["observed"] == b["observed"] and a["expected"] != b["expected"]
        ]
        self.assertEqual([[a["id"], b["id"]] for a, b in conflicting],
                         self.results["equal_views_opposite_actions_without_receipt"])
        self.assertEqual(len(conflicting), 3)
        unresolved = []
        for a, b in conflicting:
            ra, rb = (row["candidates"]["receipt"] for row in (a, b))
            if ra is None or rb is None or ra == rb:
                unresolved.append((a["id"], b["id"]))
        self.assertEqual(unresolved, [("staff_other", "unknown_after")])
        self.views[-1]["candidates"]["receipt"] = "not_committed"
        with self.assertRaisesRegex(ValueError, "Receipt"):
            run_crm.validate(self.results, self.views)

    def test_terminal_minimum_misses_duplicates_and_wrong_owner(self):
        table = {(r["case"], r["strategy"]): r for r in self.results["results"]}
        for key, count in [(("after", "retry"), 2), (("staff_other", "match_fields"), 0)]:
            self.assertTrue(table[key]["upstream_state_check_only"])
            self.assertEqual(table[key]["target_rows"], count)
            self.assertFalse(table[key]["exact_effect"])
        for key in ("unknown_before", "unknown_after"):
            self.assertEqual(table[key, "receipt"]["outcome"], "review")

    def test_real_graph_resume_matches_every_entry_when_installed(self):
        try:
            payload = run_crm.replay(offline=True)
        except SystemExit as exc:
            if "Missing pinned dependencies" not in str(exc):
                raise
            self.skipTest("Requires the optional pinned environment")
        self.assertEqual(payload["observations"], self.views)
        self.assertEqual(payload["results"], self.results)
        digest = hashlib.sha256(run_crm.history_bytes(payload["results"])).hexdigest()
        self.assertEqual(digest, run_crm.HISTORY_SHA256)


if __name__ == "__main__":
    unittest.main()
