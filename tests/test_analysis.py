import itertools
import json
from pathlib import Path
import random
import unittest

from recovery_probe.diagnose import diagnose, regression_cases


ROOT = Path(__file__).resolve().parents[1]


class AnalysisTests(unittest.TestCase):
    def test_cheap_combination_vs_expensive_receipt(self):
        records = json.loads((ROOT / "examples/delivery.json").read_text())
        prices = json.loads((ROOT / "examples/costs.json").read_text())
        result = diagnose(records, prices)
        self.assertEqual(result["minimum_fields"], ["dispatch", "linked"])
        self.assertEqual(result["minimum_cost"], 3)
        self.assertTrue(result["complete"])
        self.assertEqual(diagnose(records)["minimum_fields"], ["receipt"])

    def test_recorded_crm_fixture(self):
        path = ROOT / "integrations/evidence/observations.json"
        if not path.exists():
            self.skipTest("optional CRM fixture")
        rows = json.loads(path.read_text())
        result = diagnose(rows)
        self.assertEqual(result["pair_count"], 3)
        self.assertEqual(result["unresolved"], 1)
        cases = regression_cases(rows, result)
        self.assertEqual(sum(c["fallback"] == "review" for c in cases), 1)

    def test_missing_is_not_false(self):
        rows = [{"id":str(i), "expected":str(i), "observed":{},
                 "candidates":{"field":v}} for i,v in enumerate([False, True, None])]
        result = diagnose(rows)
        self.assertEqual(result["unresolved"], 2)
        self.assertFalse(result["complete"])
        self.assertEqual(result["field_coverage"], {"field":1})

    def test_bounds_and_label_guard(self):
        row = {"id":"case", "observed":{}, "candidates":{}, "expected":"write"}
        for bad in [[], [row, row], [dict(row, observed={"expected":"write"})],
                    [dict(row, candidates={"id":"case"})],
                    [dict(row, candidates={"result":[{"groundTruth":"write"}]})],
                    [dict(row, observed={"result":{"case_id":"case"}})],
                    [dict(row, candidates={str(i):i for i in range(17)})]]:
            with self.assertRaises(ValueError):
                diagnose(bad)
        self.assertEqual(diagnose([row])["minimum_fields"], [])
        with self.assertRaises(ValueError):
            diagnose([row], {"unused":2})

    def test_nested_null_is_incomplete(self):
        rows = [{"id":str(i), "expected":str(i), "observed":{},
                 "candidates":{"receipt":{"status":v}}} for i,v in enumerate([None, "paid"])]
        self.assertEqual(diagnose(rows)["unresolved"],1)

    def test_exact_solution_matches_brute_force(self):
        rng = random.Random(37)
        fields = list("abcd")
        for _ in range(40):
            rows = [{"id":str(i), "observed":{"response":"timeout"},
                     "candidates":{k:rng.choice([None, 0, 1, 2]) for k in fields},
                     "expected":rng.choice(["write","reuse","review"])} for i in range(7)]
            costs = {k:rng.randint(1, 5) for k in fields}
            result = diagnose(rows, costs)
            def separates(keys, x, y):
                return any(x[k] is not None and y[k] is not None and x[k]!=y[k] for k in keys)
            necessary = [(a["candidates"], b["candidates"]) for a,b in itertools.combinations(rows,2)
                         if a["expected"]!=b["expected"] and separates(fields, a["candidates"], b["candidates"])]
            choices = [(sum(costs[k] for k in subset), len(subset))
                       for n in range(5) for subset in itertools.combinations(fields,n)
                       if all(separates(subset, a,b) for a,b in necessary)]
            self.assertEqual(min(choices), (result["minimum_cost"], len(result["minimum_fields"])))
