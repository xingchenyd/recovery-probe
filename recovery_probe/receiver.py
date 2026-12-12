"""Local SQLite reservation receiver with two real process-exit boundaries."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Iterator, Literal


_FAULT_EXIT = 86
_CONFLICT_EXIT = 87
_PAYLOAD = ("customer", "sku", "qty")
_FIRST = "SELECT * FROM reservations WHERE operation_id = ? ORDER BY id LIMIT 1"


class PayloadConflict(ValueError):
    """A business operation ID was reused with different reservation details."""


def _text(key: str, value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a nonempty string")
    return value


def _request(operation_id: str, customer: str, sku: str, qty: int, actor: str) -> dict:
    if type(qty) is not int or not 0 < qty < 2**63:
        raise ValueError("qty must be a positive signed 64-bit integer")
    return {
        "operation_id": _text("operation_id", operation_id),
        "customer": _text("customer", customer),
        "sku": _text("sku", sku),
        "qty": qty,
        "actor": _text("actor", actor),
    }


class Receiver:
    """Open one dedicated local database per independent scenario.

    Each call opens its own SQLite connection, including calls from other threads.
    The caller owns the database file and chooses its lifetime.
    """

    def __init__(self, db_path: str | Path, *, idempotent: bool = True):
        if type(idempotent) is not bool:
            raise TypeError("idempotent must be a bool")
        if str(db_path) in ("", ":memory:") or str(db_path).startswith(("//", "\\\\")):
            raise ValueError("provide a local SQLite file for the child process")
        self.path = Path(db_path).resolve()
        self._idempotent = idempotent
        with self._connection(write=True) as db:
            tables = {r[0] for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            if tables:
                if "probe_receiver_v1" not in tables or "reservations" not in tables:
                    raise ValueError("expected a dedicated Recovery Probe database")
                mode = db.execute("SELECT idempotent FROM probe_receiver_v1").fetchone()
                if mode is None or mode[0] != int(idempotent):
                    raise ValueError("receiver mode differs from the stored database mode")
                return
            db.execute("CREATE TABLE probe_receiver_v1(idempotent INTEGER NOT NULL)")
            db.execute("INSERT INTO probe_receiver_v1 VALUES (?)", (int(idempotent),))
            db.execute(
                """CREATE TABLE reservations (
                    id INTEGER PRIMARY KEY,
                    operation_id TEXT NOT NULL,
                    customer TEXT NOT NULL,
                    sku TEXT NOT NULL,
                    qty INTEGER NOT NULL CHECK(qty > 0),
                    actor TEXT NOT NULL
                )"""
            )
            unique = "UNIQUE" if idempotent else ""
            db.execute(f"CREATE {unique} INDEX by_operation ON reservations(operation_id)")

    @contextmanager
    def _connection(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=10, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            if write:
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    def _stage(self, db: sqlite3.Connection, request: dict) -> dict:
        # BEGIN IMMEDIATE serializes the check and insert across processes.
        previous = db.execute(_FIRST, (request["operation_id"],)).fetchone()
        if previous:
            if any(previous[k] != request[k] for k in _PAYLOAD):
                raise PayloadConflict("operation_id is already bound to a different payload")
            if self._idempotent:
                return {**dict(previous), "replayed": True}
        cursor = db.execute(
            """INSERT INTO reservations (operation_id, customer, sku, qty, actor)
               VALUES (:operation_id, :customer, :sku, :qty, :actor)""",
            request,
        )
        return {"id": cursor.lastrowid, **request, "replayed": False}

    def reserve(
        self, operation_id: str, *, customer: str = "customer-1", sku: str = "SSD",
        qty: int = 1, actor: str = "agent",
    ) -> dict:
        """Commit a reservation or return the original receipt on a safe replay."""
        request = _request(operation_id, customer, sku, qty, actor)
        with self._connection(write=True) as db:
            return self._stage(db, request)

    def receipt(self, operation_id: str) -> dict | None:
        """Read the earliest commit. Absence by itself does not prove a final failure."""
        with self._connection() as db:
            row = db.execute(_FIRST, (_text("operation_id", operation_id),)).fetchone()
            return dict(row) if row else None

    def rows(self) -> list[dict]:
        """Full committed truth for the evaluator, including duplicate writes."""
        with self._connection() as db:
            return [dict(r) for r in db.execute("SELECT * FROM reservations ORDER BY id")]

    def matches(self, *, customer: str = "customer-1", sku: str = "SSD") -> list[dict]:
        """Observation available to a field-level lookup with no operation IDs."""
        with self._connection() as db:
            return [dict(r) for r in db.execute(
                """SELECT customer, sku, qty FROM reservations
                   WHERE customer = ? AND sku = ? ORDER BY qty""",
                (_text("customer", customer), _text("sku", sku)),
            )]

    def crash(
        self, operation_id: str, boundary: Literal["before", "after"], *,
        customer: str = "customer-1", sku: str = "SSD", qty: int = 1, actor: str = "agent",
    ) -> dict:
        """Stage a real write in a child and lose the reply at a commit boundary."""
        if boundary not in ("before", "after"):
            raise ValueError("boundary must be 'before' or 'after'")
        payload = {
            "path": str(self.path), "idempotent": self._idempotent, "boundary": boundary,
            "request": _request(operation_id, customer, sku, qty, actor),
        }
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-X", "utf8", str(Path(__file__).resolve()), "--inject"],
            input=json.dumps(payload).encode(), capture_output=True, timeout=30, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == _CONFLICT_EXIT:
            raise PayloadConflict("operation_id is already bound to a different payload")
        if proc.returncode != _FAULT_EXIT:
            detail = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"worker failed outside the injection point ({proc.returncode}): {detail}")
        # This private signal is never included in the observation returned to the policy.
        proof = json.loads(proc.stdout)
        if proof["pid"] == os.getpid() or proof["in_transaction"] != (boundary == "before"):
            raise RuntimeError("worker did not reach the requested transaction boundary")
        return {"status": "timeout", "exit_code": proc.returncode}


if __name__ == "__main__" and sys.argv[1:] == ["--inject"]:
    job = json.load(sys.stdin)
    receiver = Receiver(job["path"], idempotent=job["idempotent"])
    try:
        with receiver._connection(write=True) as connection:
            receiver._stage(connection, job["request"])
            if job["boundary"] == "after":
                connection.commit()
            # Keep a private diagnostic marker. Never send a business receipt.
            print(json.dumps({"pid": os.getpid(), "in_transaction": connection.in_transaction}),
                  flush=True)
            os._exit(_FAULT_EXIT)  # No Python cleanup or normal connection close.
    except PayloadConflict:
        sys.exit(_CONFLICT_EXIT)
