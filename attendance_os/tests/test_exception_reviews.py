"""Synthetic lifecycle: resolve, survive restart, reopen, and revalidate changes."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from app import create_app
from services.parser import SEMESTER
from tests.test_daily_operator import master, reader
from tests.policy_fixtures import install_policy_fixtures


class ExceptionReviews(unittest.TestCase):
    def test_staff_review_is_separate_from_attendance(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        install_policy_fixtures(root, self.addCleanup)
        with patch("app.ROOT", root):
            client = create_app(root).test_client()
            self.assertEqual(client.post("/api/masters", data={
                "file": (BytesIO(master("ISOM5510")), "ISOM5510.xlsx"),
                "semester": SEMESTER,
            }).status_code, 201)

            def upload(session, content, **extra):
                return client.post("/api/upload", data={
                    "file": (BytesIO(content), f"session-{session}.xlsx"),
                    "defer_tasks": "1", **extra,
                })

            for session in range(1, 5):
                self.assertEqual(upload(session, reader("ISOM5510", session)).status_code, 200)

            def queue():
                return client.get("/api/email-tasks").json

            def current():
                return next(t for t in queue()["tasks"] if t["session"] == 4)

            def post(task, action="resolve", **extra):
                return client.post("/api/reviews", json={
                    "task_id": task["id"], "course": task["course"],
                    "semester": task["semester"], "fingerprint": task["review"]["fingerprint"],
                    "revision": task["review"]["revision"], "action": action,
                    "outcome": "handled_externally", "note": "Synthetic office handling complete.",
                    **extra,
                })

            original = current()
            self.assertEqual(original["review"]["status"], "open")
            self.assertEqual(post(original, note=" ").status_code, 400)
            self.assertEqual(post(original, outcome="approve_exemption").status_code, 400)
            self.assertEqual(post(original, action=[]).status_code, 400)
            self.assertEqual(post(original, fingerprint="stale").status_code, 409)
            self.assertEqual(post(original).status_code, 201)
            resolved = current()
            self.assertEqual(resolved["review"]["status"], "resolved")
            self.assertEqual(resolved["count"], 4)
            self.assertEqual(resolved["total"], 4)
            self.assertEqual(resolved["policy"]["action"], "manual_review")
            self.assertEqual(post(original).status_code, 409)
            self.assertEqual(queue()["review_history"][0]["events"][0]["note"], "Synthetic office handling complete.")
            client = create_app(root).test_client()
            self.assertEqual(current()["review"]["status"], "resolved")
            self.assertEqual(post(current(), action="reopen", note="Additional information received.").status_code, 201)
            self.assertEqual(current()["review"]["status"], "open")
            self.assertEqual(post(current()).status_code, 201)
            self.assertEqual(len(queue()["review_history"][0]["events"]), 3)

            # New later absences should create a new case, not reopen the earlier one.
            self.assertEqual(upload(5, reader("ISOM5510", 5)).status_code, 200)
            self.assertEqual(current()["review"]["status"], "resolved")
            self.assertEqual(next(t for t in queue()["tasks"] if t["session"] == 5)["review"]["status"], "open")

            # Earlier evidence can change without changing the cumulative count.
            # A new file digest for session 1 must reopen the session-4 review.
            earlier = load_workbook(BytesIO(reader("ISOM5510", 1)))
            earlier.active["D2"] = "corrected-earlier-event-id"
            earlier_data = BytesIO()
            earlier.save(earlier_data)
            earlier.close()
            conflict = upload(1, earlier_data.getvalue())
            self.assertEqual(conflict.status_code, 409)
            replaced = upload(1, earlier_data.getvalue(), replace_id=conflict.json["existing"]["id"],
                              defer_tasks="0")
            self.assertEqual(replaced.status_code, 200)
            self.assertEqual(current()["count"], 4)
            self.assertEqual(current()["review"]["status"], "open")
            self.assertTrue(current()["review"]["changed"])
            from_upload = next(t for t in replaced.json["tasks"] if t["session"] == 4)
            self.assertEqual(from_upload["review"], current()["review"])
            self.assertEqual(post(current()).status_code, 201)

            # Replace the source with changed metadata; the still-absent case reopens.
            book = load_workbook(BytesIO(reader("ISOM5510", 4)))
            book.active["D2"] = "corrected-event-id"
            data = BytesIO()
            book.save(data)
            book.close()
            conflict = upload(4, data.getvalue())
            self.assertEqual(conflict.status_code, 409)
            self.assertEqual(upload(4, data.getvalue(), replace_id=conflict.json["existing"]["id"]).status_code, 200)
            self.assertEqual(current()["review"]["status"], "open")
            self.assertTrue(current()["review"]["changed"])
            self.assertEqual(post(resolved).status_code, 409)

            # Correcting the absence removes the case, but not its audit record.
            corrected = reader("ISOM5510", 4, True)
            conflict = upload(4, corrected)
            self.assertEqual(upload(4, corrected, replace_id=conflict.json["existing"]["id"]).status_code, 200)
            self.assertFalse(any(t["session"] == 4 for t in queue()["tasks"]))
            history = queue()["review_history"][0]
            self.assertEqual(history["status"], "no_longer_active")
            self.assertEqual(len(history["events"]), 4)
            self.assertEqual(post(resolved, action="reopen").status_code, 409)
