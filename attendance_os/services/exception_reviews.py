"""Local, append-only staff review dispositions, independent of attendance marks."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import sqlite3
from pathlib import Path

OUTCOMES = {
    "no_further_action": "Reviewed — no further action",
    "handled_externally": "Handled outside Attendance OS",
    "handoff_complete": "Referred to authorized staff — handoff complete",
}


class ReviewConflict(Exception):
    """A stale current case or competing review action."""


def is_review_case(task):
    return task.get("policy", {}).get("action") == "manual_review"


def fingerprint(task):
    # A later session does not invalidate a disposition for an earlier session.
    # A replacement import, changed cumulative marks/conflicts or policy does.
    keys = ("id", "legacyId", "date", "count", "attendance_conflicts", "data_review_reason", "review_evidence")
    payload = {key: task.get(key) for key in keys}
    payload["policy"] = task.get("policy", {})
    return sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class ReviewStore:
    def __init__(self, directory):
        self.path = Path(directory) / "exception_reviews.sqlite3"

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS review_events (
            revision INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            action TEXT NOT NULL,
            outcome TEXT,
            note TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            case_data TEXT NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS review_events_task ON review_events(task_id, revision)")
        return db

    @staticmethod
    def _event(row):
        data = dict(row)
        data["case"] = json.loads(data.pop("case_data"))
        data["outcome_label"] = OUTCOMES.get(data["outcome"])
        return data

    def events(self):
        if not self.path.is_file():
            return []
        db = self._connect()
        try:
            return [self._event(row) for row in db.execute(
                "SELECT * FROM review_events ORDER BY revision DESC")]
        finally:
            db.close()

    @staticmethod
    def state(task, latest=None):
        current = fingerprint(task)
        resolved = bool(latest and latest["fingerprint"] == current and latest["action"] == "resolve")
        return {"fingerprint": current, "revision": latest["revision"] if latest else 0,
                "status": "resolved" if resolved else "open",
                "event": latest if resolved else None,
                "changed": bool(latest and latest["fingerprint"] != current)}

    def decorate(self, tasks):
        groups = {}
        for event in self.events():
            groups.setdefault(event["task_id"], []).append(event)
        current = {}
        for task in tasks:
            if is_review_case(task):
                history = groups.get(task["id"], [])
                task["review"] = self.state(task, history[0] if history else None)
                current[task["id"]] = task["review"]["status"]
        history = [{"task_id": task_id, "case": events[0]["case"], "events": events,
                    "status": current.get(task_id, "no_longer_active")}
                   for task_id, events in groups.items()]
        return tasks, history

    def record(self, task, *, expected_fingerprint, expected_revision, action, outcome, note):
        if not is_review_case(task) or expected_fingerprint != fingerprint(task):
            raise ReviewConflict("The attendance case changed. Refresh and review the latest record.")
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("Invalid review revision.")
        if not isinstance(action, str) or action not in {"resolve", "reopen"}:
            raise ValueError("Choose a review action.")
        if not isinstance(note, str) or not 1 <= len(note.strip()) <= 1000:
            raise ValueError("Record a brief rationale (1–1,000 characters).")
        if action == "resolve" and (not isinstance(outcome, str) or outcome not in OUTCOMES):
            raise ValueError("Choose a valid handling outcome.")
        if action == "reopen":
            outcome = None
        case = {key: task.get(key) for key in ("id", "studentId", "semester", "course",
                                              "section", "session", "date", "count")}
        # Keep local identifiers, not email addresses or correspondence.
        case["evidence"] = task.get("review_evidence", [])
        case["reason"] = task.get("policy", {}).get("review_reason")
        db = self._connect()
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT * FROM review_events WHERE task_id=? ORDER BY revision DESC LIMIT 1",
                                 (task["id"],)).fetchone()
                latest = self._event(row) if row else None
                state = self.state(task, latest)
                if state["revision"] != expected_revision:
                    raise ReviewConflict("Another review action was recorded. Refresh before continuing.")
                if (action == "resolve" and state["status"] == "resolved") or (
                    action == "reopen" and state["status"] != "resolved"
                ):
                    raise ReviewConflict("This action is no longer applicable. Refresh the case.")
                db.execute("""INSERT INTO review_events
                    (task_id, fingerprint, action, outcome, note, recorded_at, case_data)
                    VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (task["id"], expected_fingerprint, action, outcome, note.strip(),
                     datetime.now(timezone.utc).isoformat(), json.dumps(case, ensure_ascii=False)))
        finally:
            db.close()
