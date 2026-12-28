"""Regression coverage for a fresh local installation; synthetic data only."""
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

from app import create_app
from services.database import FIELDS, REGISTER
from services.parser import SEMESTER


def historical_master():
    book = Workbook()
    sheet = book.active
    sheet.title = "ISOM5510 (L2)"
    sheet["B8"] = "Student ID"
    sheet["B9"] = "MOCK-1"
    sheet["C9"] = "Synthetic Student"
    sheet["N4"] = "Number of Absences"
    for session in range(1, 8):
        sheet.cell(5, 6 + session, f"Class {session}")
    sheet["G9"] = "N"
    register = book.create_sheet(REGISTER)
    register.append(FIELDS)
    register.append(("a" * 64, "historical.xlsx", "ISOM5510", 1, "L2",
                     "2026-11-02", "2026-11-03", 1, 0, 1))
    content = BytesIO()
    book.save(content)
    book.close()
    return content.getvalue()


def test_historical_session_csv_without_original_folder(tmp_path):
    with patch("app.ROOT", tmp_path):
        root = tmp_path / "data"
        client = create_app(root).test_client()
        scope = {"course": "ISOM5510", "semester": SEMESTER}
        response = client.post("/api/masters", data={
            "file": (BytesIO(historical_master()), "ISOM5510.xlsx"),
            "semester": SEMESTER,
        })
        assert response.status_code == 201
        assert not list(root.glob("semesters/*/ISOM5510/sessions"))
        download = client.get("/api/download/session/1", query_string=scope)
        assert download.status_code == 200
        assert "MOCK-1,Synthetic Student,Absent,1" in download.data.decode("utf-8-sig")
        assert download.mimetype == "text/csv"
        assert len(list(root.glob("semesters/*/ISOM5510/sessions/Session_01/*.csv"))) == 1


def test_cross_origin_mutation_is_rejected(tmp_path):
    with patch("app.ROOT", tmp_path):
        client = create_app(tmp_path / "data").test_client()
        def submit(origin):
            return client.post("/api/masters", headers={"Origin": origin}, data={
                "file": (BytesIO(historical_master()), "ISOM5510.xlsx"),
                "semester": SEMESTER,
            })
        assert submit("https://unrelated.example").status_code == 403
        assert client.get("/api/files").json["semesters"] == []
        assert submit("http://localhost").status_code == 201
