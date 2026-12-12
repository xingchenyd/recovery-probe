"""Protocol invariants and tamper tests. All calls are recorded or in-process."""
import unittest
from unittest.mock import patch

from recovery_probe import study
from recovery_probe.audit import per_case
from recovery_probe.control import plan
from recovery_probe.runtimes import digest, validate_keys


class StudyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = study.read(study.FROZEN)
        cls.prose = study.read(study.FROZEN.with_name("prose.json"))

    def test_balanced_and_anonymous(self):
        self.assertEqual(24, len(set(study.design(2))))
        self.assertEqual(4, len(set(study.design(1, True))))
        domain = study.DOMAINS[0]
        mapping, views, prompt = study.batch(domain, "evidence", 1)
        self.assertEqual(6, len(mapping))
        for key, case in mapping.items():
            self.assertRegex(key, r"^K[0-9]{4}$")
            self.assertNotIn(case["label"], prompt)
            self.assertNotIn('"' + case["id"] + '"', prompt)
            self.assertNotIn("expected", views[key])
        self.assertNotEqual(mapping, study.batch(domain, "evidence", 2)[0])
        self.assertEqual(mapping, study.batch(domain, "baseline", 1)[0])
        self.assertEqual(mapping, study.batch(domain, "evidence", 1, prose=True)[0])

    def test_partial_extra_or_wrong_type(self):
        for bad in ({}, {"a": "", "b": ""}, {"a": 5}, {"a": "x"*101}, ["a"]):
            with self.assertRaises(ValueError):
                validate_keys(bad, ["a"])

    def test_offline_rejects_drift_and_incomplete_runs(self):
        with patch.object(study, "live_codex", side_effect=AssertionError("live inference")):
            for update in ({"calls": self.main["calls"][:-1]}, {"fixture_sha256": "invalid"},
                           {"protocol": "invalid"}, {"repeats": 0}):
                with self.assertRaises(ValueError):
                    study.verify({**self.main, **update})
            call = self.main["calls"][0]
            job = self.main["schedule"][0]
            for update in ({"input_sha256": "invalid"}, {"answers": {}}, {"model": "wrong"}):
                with self.assertRaises(ValueError):
                    study.cell(*job, self.main["model"], receipt={**call, **update}, via_engine=False)

    def test_matched_information(self):
        for trial in self.prose["calls"]:
            pair = next(r for r in self.main["calls"]
                        if all(trial[k] == r[k] for k in ("domain", "runtime", "arm", "repeat")))
            self.assertEqual(pair["keys"], trial["keys"])
            self.assertNotEqual(pair["input_sha256"], trial["input_sha256"])
        for domain in study.DOMAINS:
            mapping, views, prompt = study.batch(domain, "evidence", 1)
            self.assertIn(digest(prompt), {c["input_sha256"] for c in self.main["calls"]})
            targets = {r["id"]: r["expected"] for r in self.main["results"]}
            for k, case in mapping.items():
                self.assertEqual(plan(views[k]), targets[case["id"]])

    def test_pairs_require_matching_targets(self):
        row = self.main["results"][0]
        for right in ([], [row, row], [{**row, "expected": "wrong"}]):
            with self.assertRaises(ValueError):
                per_case([row], right)
        repeat = {**row, "repeat": 2}
        result = per_case([row, repeat], [row, repeat])
        self.assertEqual(result["tied"], 1)
        self.assertEqual(result["paired_decisions"], 2)


if __name__ == "__main__":
    unittest.main()
