import unittest
from recovery_probe.bench import run_benchmark


class ScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = run_benchmark()
        cls.rows = {(row["scenario"],row["strategy"]): row for row in cls.data["results"]}

    def test_coverage_and_oracle_isolation(self):
        self.assertEqual(len(self.rows), 60)
        self.assertEqual(self.data["child_exits"],4)
        for row in self.rows.values():
            self.assertTrue(row["protected"])
            self.assertEqual(row["exit_code"],86)
            self.assertFalse(set(row["view"]) & {"expected","scenario","prior","rows"})
        self.assertEqual(self.rows["staff_same","fields"]["view"], self.rows["staff_other","fields"]["view"])
        self.assertTrue(self.rows["staff_other","fields"]["merged"])
        self.assertTrue(self.rows["staff_same","fields"]["passed"])

    def test_race_versus_idempotence(self):
        self.assertEqual(self.rows["race","receipt"]["count_a"],2)
        self.assertTrue(self.rows["race","atomic"]["replayed"])
        self.assertEqual(self.rows["race","atomic"]["count_a"],1)
        self.assertTrue(self.rows["redelivery","retry"]["duplicate"])
        self.assertEqual(self.rows["redelivery","receipt"]["action"],"review")

    def test_missing_receipt_and_old_read(self):
        self.assertEqual(self.rows["unknown_after","receipt"]["action"],"review")
        self.assertTrue(self.rows["stale_read","fields"]["duplicate"])
        self.assertFalse(self.rows["stale_read","receipt"]["duplicate"])
        self.assertEqual(self.rows["staff_other","atomic"]["count_b"],1)

    def test_revoke_and_pass(self):
        for (case, policy), row in self.rows.items():
            if case == "withdrawn":
                self.assertEqual(row["count_a"],0)
                self.assertEqual(row["action"],"stop")
            if policy in {"key", "atomic"}:
                self.assertTrue(row["passed"])
        self.assertGreater(sum(r["write_attempt"] for r in self.rows.values() if r["strategy"]=="key"),
                           sum(r["write_attempt"] for r in self.rows.values() if r["strategy"]=="atomic"))
        self.assertFalse(self.data["diagnosis"]["complete"])

    def test_regression_injected(self):
        results = run_benchmark(policy=lambda name, view: "write")
        self.assertTrue(all(r["revoked_write"] for r in results["results"] if r["scenario"]=="withdrawn"))
        self.assertFalse(all(r["passed"] for r in results["results"]))
