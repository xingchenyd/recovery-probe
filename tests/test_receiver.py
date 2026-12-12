"""Receiver tests exercise real SQLite commits, child termination and lock contention."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from recovery_probe.receiver import PayloadConflict, Receiver


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_same_timeout_two_durable_outcomes(self):
        path = self.root / "企业 预留.sqlite"
        receiver = Receiver(path)
        original = receiver.reserve("other", sku="HDD", actor="staff")
        first = receiver.crash("申请-A", "before", qty=2)
        self.assertIsNone(Receiver(path).receipt("申请-A"))
        second = receiver.crash("申请-A", "after", qty=2)
        self.assertEqual(first, second)
        self.assertEqual(second, {"status": "timeout", "exit_code": 86})
        reopened = Receiver(path)
        self.assertEqual(reopened.receipt("申请-A")["qty"], 2)
        self.assertEqual(reopened.receipt("other")["id"], original["id"])
        self.assertEqual(len(reopened.rows()), 2)
        self.assertEqual(reopened.matches(), [{"customer": "customer-1", "sku": "SSD", "qty": 2}])

    def test_retry_after_lost_response_differs_by_storage_contract(self):
        for idempotent in (True, False):
            with self.subTest(idempotent=idempotent):
                path = self.root / f"mode-{idempotent}.sqlite"
                receiver = Receiver(path, idempotent=idempotent)
                receiver.crash("A", "after", actor="staff")
                repeated = receiver.reserve("A")
                self.assertEqual(repeated["replayed"], idempotent)
                self.assertEqual(repeated["actor"], "staff" if idempotent else "agent")
                self.assertEqual(receiver.receipt("A")["actor"], "staff")
                self.assertEqual(len(receiver.rows()), 1 if idempotent else 2)
                with self.assertRaises(ValueError):
                    Receiver(path, idempotent=not idempotent)

    def test_distinct_business_ids_share_the_same_observation(self):
        same = Receiver(self.root / "same.sqlite")
        other = Receiver(self.root / "other.sqlite")
        same.reserve("A", actor="staff")
        other.reserve("B", actor="staff")
        self.assertEqual(same.matches(), other.matches())
        self.assertIsNotNone(same.receipt("A"))
        self.assertIsNone(other.receipt("A"))
        self.assertTrue(same.reserve("A")["replayed"])
        self.assertFalse(other.reserve("A")["replayed"])
        self.assertEqual([r["operation_id"] for r in other.rows()], ["B", "A"])

    def test_changed_payload_is_rejected_without_partial_writes(self):
        for mode in (True, False):
            receiver = Receiver(self.root / f"{mode}.sqlite", idempotent=mode)
            receiver.reserve("A")
            saved = receiver.rows()
            for change in ({"customer": "other"}, {"sku": "HDD"}, {"qty": 2}):
                with self.assertRaises(PayloadConflict):
                    receiver.reserve("A", **change)
            with self.assertRaises(PayloadConflict):
                receiver.crash("A", "after", qty=2)
            self.assertEqual(receiver.rows(), saved)

    def test_parallel_retries_converge_only_in_deduplicating_mode(self):
        count = 8
        for mode in (True, False):
            path = self.root / f"parallel-{mode}.sqlite"
            clients = [Receiver(path, idempotent=mode) for _ in range(count)]
            gate = threading.Barrier(count, timeout=10)

            def send(index):
                gate.wait()
                return clients[index].reserve("A", actor=f"person-{index}")

            with ThreadPoolExecutor(max_workers=count) as pool:
                results = list(pool.map(send, range(count)))
            expected = 1 if mode else count
            self.assertEqual(len(clients[0].rows()), expected)
            self.assertEqual(len({r["id"] for r in results}), expected)
            self.assertEqual(sum(not r["replayed"] for r in results), expected)

    def test_simultaneous_payloads_claim_one_id(self):
        receiver = Receiver(self.root / "claim.sqlite")
        gate = threading.Barrier(2, timeout=10)

        def send(qty):
            gate.wait()
            try:
                return receiver.reserve("A", qty=qty)["qty"]
            except PayloadConflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(send, (1, 2)))
        self.assertEqual(results.count(None), 1)
        self.assertEqual(len(receiver.rows()), 1)
        self.assertIn(receiver.receipt("A")["qty"], results)

    def test_parallel_child_and_staff_effect(self):
        receiver = Receiver(self.root / "race.sqlite")
        with ThreadPoolExecutor(max_workers=3) as pool:
            child_a = pool.submit(receiver.crash, "A", "after")
            child_b = pool.submit(receiver.crash, "A", "after", actor="staff")
            staff = pool.submit(receiver.reserve, "A", actor="staff")
            self.assertEqual(child_a.result(), child_b.result())
            self.assertEqual(staff.result()["id"], receiver.receipt("A")["id"])
        self.assertEqual(len(receiver.rows()), 1)

    def test_sqlite_backup_preserves_mode_and_isolates_replay(self):
        for boundary in ("before", "after"):
            source = self.root / f"source-{boundary}.sqlite"
            copy = self.root / f"copy-{boundary}.sqlite"
            Receiver(source).crash("A", boundary)
            with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(copy)) as dst:
                src.backup(dst)
            replay = Receiver(copy)
            self.assertEqual(replay.rows(), Receiver(source).rows())
            replay.reserve("B")
            self.assertIsNone(Receiver(source).receipt("B"))
            self.assertEqual(len(replay.rows()), 1 + int(boundary == "after"))
            # Windows refuses this rename when a connection retains a handle.
            copy.rename(copy.with_suffix(".moved"))

    def test_bad_inputs_and_unrelated_databases(self):
        receiver = Receiver(self.root / "validation.sqlite")
        for qty in (0, -1, True, 1.1, 2**63):
            with self.assertRaises(ValueError):
                receiver.reserve("A", qty=qty)
        with self.assertRaises(ValueError):
            receiver.reserve(" ")
        with self.assertRaises(ValueError):
            receiver.crash("A", "unsupported")
        self.assertEqual(receiver.rows(), [])
        other = self.root / "unrelated.sqlite"
        with closing(sqlite3.connect(other)) as db:
            db.execute("CREATE TABLE existing (id INTEGER PRIMARY KEY)")
        with self.assertRaises(ValueError):
            Receiver(other)
        with closing(sqlite3.connect(other)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master").fetchall(), [("existing",)])


if __name__ == "__main__":
    unittest.main()
