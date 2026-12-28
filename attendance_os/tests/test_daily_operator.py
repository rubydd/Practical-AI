"""Synthetic end-to-end API scenario for an attendance administrator."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from app import create_app
from services.parser import SEMESTER
from tests.policy_fixtures import install_policy_fixtures
from tests.test_session_imports import export


def master(course):
    book = Workbook()
    sheet = book.active
    sheet.title = f"{course} (L2)"
    sheet["B8"] = "Student ID"
    sheet["B9"] = "100"
    sheet["C9"] = "Alex Mock"
    sheet["E9"] = "alex@example.test"
    sheet["N4"] = "Number of Absences"
    for session in range(1, 8):
        sheet.cell(5, 6 + session, f"Class {session}")
    buffer = BytesIO()
    book.save(buffer)
    book.close()
    return buffer.getvalue()


def reader(course, session, present=False):
    book = load_workbook(BytesIO(export(session, f"{session+1:02d}/11/2026", present)))
    book.active["F2"] = f"{course}-L2"
    buffer = BytesIO()
    book.save(buffer)
    book.close()
    return buffer.getvalue()


class DailyOperator(unittest.TestCase):
    def test_first_day_and_following_sessions(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        install_policy_fixtures(root, self.addCleanup)
        with patch("app.ROOT", root):
            client = create_app(root).test_client()
            self.assertEqual(client.get("/api/email-tasks").json["courses"], [])

            def upload(course, session, content, **extra):
                return client.post("/api/upload", data={
                    "file": (BytesIO(content), f"{course}-S{session}.xlsx"),
                    "defer_tasks": "1", **extra,
                })

            missing = upload("ISOM5510", 1, reader("ISOM5510", 1))
            self.assertEqual(missing.status_code, 400)
            self.assertIn("Add a Master File", missing.json["error"])

            for course in ("ISOM5510", "ISOM5460"):
                result = client.post("/api/masters", data={
                    "file": (BytesIO(master(course)), course+".xlsx"),
                    "semester": SEMESTER,
                })
                self.assertEqual(result.status_code, 201)
            self.assertEqual(len(client.get("/api/email-tasks").json["courses"]), 2)

            # Four absences in one course, one in the other. Separate counts.
            original = reader("ISOM5510", 1)
            self.assertEqual(upload("ISOM5510", 1, original).status_code, 200)
            self.assertTrue(upload("ISOM5510", 1, original).json["duplicate"])
            for session in (2, 3, 4):
                self.assertEqual(upload("ISOM5510", session, reader("ISOM5510", session)).status_code, 200)
            self.assertEqual(upload("ISOM5460", 1, reader("ISOM5460", 1)).status_code, 200)

            queue = client.get("/api/email-tasks").json["tasks"]
            self.assertEqual(len(queue), 5)
            self.assertEqual(sum(t["policy"]["action"] == "generate_email" for t in queue), 4)
            self.assertEqual(sum(t["policy"]["action"] == "manual_review" for t in queue), 1)
            self.assertEqual(sum(t["policy"]["notification_type"] == "formal_warning" for t in queue), 1)
            self.assertEqual(next(t["total"] for t in queue if t["course"] == "ISOM5460"), 1)

            # A corrected reader must ask before replacing and clear that absence.
            corrected = reader("ISOM5510", 4, True)
            conflict = upload("ISOM5510", 4, corrected)
            self.assertEqual(conflict.status_code, 409)
            confirmed = upload("ISOM5510", 4, corrected, replace_id=conflict.json["existing"]["id"])
            self.assertTrue(confirmed.json["replaced"])
            self.assertEqual(confirmed.json["result"]["present"], 1)
            revised = client.get("/api/email-tasks").json["tasks"]
            self.assertEqual(len(revised), 4)
            self.assertTrue(all(task["policy"]["action"] == "generate_email" for task in revised))
            self.assertEqual(len(client.get("/api/files").json["files"]), 5)
            self.assertEqual(client.get("/database").status_code, 200)
            self.assertEqual(client.get("/").status_code, 200)
