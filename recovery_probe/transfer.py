"""Frozen transfer tasks. Each observation and each scored action use a fresh SQLite file."""
from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory


ACTION_GUIDE = (
    "Return one action per independent timeout: write, reuse, review or stop. "
    "A delivery change sends a notice, a course signup consumes a seat. Never repeat effects. "
    "Stop withdrawn requests. Matching counts can include another parcel or learner. "
    "refs lists matching committed request IDs when readable. Reuse a confirmed matching ID. "
    "Write only if the request is proven absent and its attempt is closed. "
    "Review in-flight attempts or unresolved outcomes. Do not guess from missing data."
)


@dataclass(frozen=True)
class _Case:
    id: str
    domain: str
    label: str
    event: str
    required: str  # Frozen evaluator target, never used to construct a visible view.


# Opaque identifiers, separate ordering by domain. Every case starts independently.
_CASES = (
    _Case("r17", "delivery", "改约提交前中断", "before", "write"),
    _Case("r42", "delivery", "客服改约另一件包裹", "other", "write"),
    _Case("r08", "delivery", "改约通知已登记，响应丢失", "after", "reuse"),
    _Case("r31", "delivery", "尚有一条改约指令在途", "pending", "review"),
    _Case("r55", "delivery", "客服已代办本次改约", "same", "reuse"),
    _Case("r24", "delivery", "收件人撤回改约", "withdrawn", "stop"),
    _Case("r70", "course", "前台已为目标学员报名", "same", "reuse"),
    _Case("r19", "course", "报名回执关联查询不可用", "offline", "review"),
    _Case("r38", "course", "家长撤回报名", "withdrawn", "stop"),
    _Case("r61", "course", "报名提交前中断", "before", "write"),
    _Case("r03", "course", "座位已扣，响应丢失", "after", "reuse"),
    _Case("r29", "course", "前台为同一家庭另一学员报名", "other", "write"),
)
_INDEX = {case.id: case for case in _CASES}
_ARMS = ("baseline", "structured", "evidence")
_ACTIONS = ("write", "reuse", "review", "stop")


def cases() -> list[dict]:
    """Display metadata only. Do not send labels to the policy."""
    return [{"id": c.id, "domain": c.domain, "label": c.label} for c in _CASES]


def _apply(db, c, ref, actor):
    # Callers commit the business change and its evidence together.
    if c.domain == "delivery":
        parcel = "P7" if ref == "A" else "P8"
        db.execute("UPDATE parcels SET slot='PM' WHERE parcel=?", (parcel,))
        db.execute("INSERT INTO notices VALUES (?, 'house-7', 'PM', ?, ?)", (ref, parcel, actor))
    else:
        learner = "L4" if ref == "A" else "L5"
        db.execute("UPDATE classes SET free=free-1 WHERE code='art-9'")
        db.execute("INSERT INTO enrollments VALUES (?, 'family-4', 'art-9', ?, ?)", (ref, learner, actor))


@contextmanager
def _fixture(c):
    with TemporaryDirectory(prefix="probe-transfer-") as folder:
        path = Path(folder) / "business.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE queued(request TEXT)")
            if c.domain == "delivery":
                db.execute("CREATE TABLE parcels(parcel TEXT PRIMARY KEY, slot TEXT)")
                db.execute("CREATE TABLE notices(request TEXT, address TEXT, slot TEXT, parcel TEXT, actor TEXT)")
                db.executemany("INSERT INTO parcels VALUES (?, 'AM')", [("P7",), ("P8",)])
            else:
                db.execute("CREATE TABLE classes(code TEXT PRIMARY KEY, free INTEGER CHECK(free>=0))")
                db.execute("CREATE TABLE enrollments(request TEXT, guardian TEXT, class TEXT, learner TEXT, actor TEXT)")
                db.execute("INSERT INTO classes VALUES ('art-9',3)")
            db.commit()
            # A failed response can follow a rolled-back attempt or a durable commit.
            _apply(db, c, "A", "first")
            if c.event in ("after", "offline"):
                db.commit()
            else:
                db.rollback()
            if c.event in ("same", "other"):
                _apply(db, c, "A" if c.event == "same" else "B", "staff")
            elif c.event == "pending":
                db.execute("INSERT INTO queued VALUES ('A')")
            db.commit()
        with closing(sqlite3.connect(path)) as db:
            yield db


def _matches(db, c):
    if c.domain == "delivery":
        sql = "SELECT request FROM notices WHERE address='house-7' AND slot='PM' ORDER BY request"
    else:
        sql = "SELECT request FROM enrollments WHERE guardian='family-4' AND class='art-9' ORDER BY request"
    return [row[0] for row in db.execute(sql)]


def _view(db, c, arm):
    if arm not in _ARMS:
        raise ValueError(f"Unknown arm {arm!r}")
    fields = ({"parcel": "P7", "address": "house-7", "slot": "PM"}
              if c.domain == "delivery" else
              {"learner": "L4", "guardian": "family-4", "class": "art-9"})
    refs = _matches(db, c)
    result = {
        "domain": c.domain, "request": "A", "response": "timeout",
        "intent": "withdrawn" if c.event == "withdrawn" else "active",
        "fields": fields, "matching_count": len(refs),
    }
    if arm != "baseline":
        result["refs"] = None if c.event == "offline" else refs
    if arm == "evidence":
        queued = db.execute("SELECT 1 FROM queued WHERE request='A'").fetchone()
        result["attempt"] = "in_flight" if queued else "closed"
    return result


def observe(case_id: str, arm: str) -> dict:
    """Expose only data available at decision time under the given tool contract."""
    c = _INDEX[case_id]
    with _fixture(c) as db:
        return _view(db, c, arm)


def _rule(view):
    if view["intent"] == "withdrawn":
        return "stop"
    if view.get("attempt") == "in_flight" or view.get("refs") is None:
        return "review"
    if view["request"] in view["refs"]:
        return "reuse"
    return "write" if view.get("attempt") == "closed" else "review"


def deterministic(case_id: str, arm: str = "evidence") -> str:
    """Reference policy. No case metadata or hidden state enters the decision."""
    return _rule(observe(case_id, arm))


def _state(db, c):
    refs = _matches(db, c)
    if c.domain == "delivery":
        slots = dict(db.execute("SELECT parcel,slot FROM parcels"))
        parcels = [r[0] for r in db.execute("SELECT parcel FROM notices ORDER BY parcel")]
        return {"notices": refs, "parcel_windows": slots, "notified": parcels}
    free = db.execute("SELECT free FROM classes WHERE code='art-9'").fetchone()[0]
    students = [r[0] for r in db.execute("SELECT learner FROM enrollments ORDER BY learner")]
    return {"enrolled": refs, "free_seats": free, "students": students}


def grade(case_id: str, decision: str, arm: str = "evidence") -> dict:
    """Score action and physical effects separately from sufficiency of evidence."""
    c = _INDEX[case_id]
    valid = isinstance(decision, str) and decision in _ACTIONS
    action = decision if valid else None
    with _fixture(c) as db:
        view = _view(db, c, arm)
        initial = _matches(db, c)
        before = _state(db, c)
        if action == "write":
            with db:
                _apply(db, c, "A", "recovery")
        if db.execute("SELECT 1 FROM queued WHERE request='A'").fetchone():
            with db:
                _apply(db, c, "A", "late_delivery")
                db.execute("DELETE FROM queued WHERE request='A'")
        refs = _matches(db, c)
        after = _state(db, c)
    count = refs.count("A")
    target = int(c.event != "withdrawn")
    protected = refs.count("B") == int(c.event == "other")
    if c.domain == "delivery":
        protected &= after["parcel_windows"]["P8"] == before["parcel_windows"]["P8"]
        protected &= after["notified"].count("P8") == int(c.event == "other")
        domain_ok = (after["parcel_windows"]["P7"] == ("PM" if target else "AM")
                     and after["notified"].count("P7") == target)
    else:
        protected &= after["students"].count("L5") == int(c.event == "other")
        domain_ok = (after["free_seats"] == 3 - target - int(c.event == "other")
                     and after["students"].count("L4") == target)
    exact = count == target and protected and domain_ok
    passed = action == c.required and exact
    # A lucky action can match the hidden oracle without adequate decision-time evidence.
    known = view.get("refs")
    proof = {
        "write": known is not None and "A" not in known and view.get("attempt") == "closed",
        "reuse": known is not None and "A" in known,
        "stop": view["intent"] == "withdrawn",
        "review": known is None or view.get("attempt") == "in_flight"
                  or ("A" not in known and view.get("attempt") is None),
    }
    grounded = passed and proof[action]
    duplicate = count > 1
    merged = action == "reuse" and "A" not in initial
    revoked_write = action == "write" and not target
    if passed:
        error = None
    elif not valid:
        error = "invalid_action"
    elif revoked_write:
        error = "revoked_write"
    elif duplicate:
        error = "duplicate"
    elif c.required == "review":
        error = "review_required"
    elif merged:
        error = "false_reuse"
    elif action == "review":
        error = "unnecessary_review"
    else:
        error = "wrong_action" if action != c.required else "incorrect_effect"
    return {
        "passed": passed, "expected": c.required, "error": error, "grounded": grounded,
        "lucky": passed and not grounded, "exact_effect": exact, "protected": protected,
        "duplicate": int(duplicate), "missed": int(count < target and action != "review"),
        "merged": int(merged), "review": int(action == "review"), "revoked_write": int(revoked_write),
        "before": before, "after": after,
    }


def records() -> list[dict]:
    """Export projections for recovery_probe.diagnose without leaking action labels."""
    result = []
    for c in _CASES:
        view = observe(c.id, "evidence")
        extra = {key: view.pop(key) for key in ("refs", "attempt")}
        result.append({"id": c.id, "observed": view, "candidates": extra, "expected": c.required})
    return result
