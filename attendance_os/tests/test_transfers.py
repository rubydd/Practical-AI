"""Synthetic operator scenarios for temporary section transfers."""
from io import BytesIO
from unittest.mock import patch

from openpyxl import load_workbook
from app import create_app
from services.parser import SEMESTER
from tests.test_daily_operator import master, reader
from tests.policy_fixtures import install_policy_fixtures
from tests.test_session_imports import export


def two_sections(course="ISOM5510", eight=False):
    book = load_workbook(BytesIO(master(course)))
    home = book.active
    home.title = f"{course} (L1)"
    target = book.copy_worksheet(home)
    target.title = f"{course} (L2)"
    target["B9"], target["C9"], target["E9"] = "200", "Mock Target Student", "target@example.test"
    if eight:
        for sheet in book:
            sheet["N4"] = None
            sheet["N5"] = "Class 8"
            sheet["O4"] = "Number of Absences"
    data = BytesIO()
    book.save(data)
    return data.getvalue()


def card(section, session, rows, day=None, course="ISOM5510"):
    book = load_workbook(BytesIO(export(session, day or f"{session+1:02d}/11/2026")))
    sheet = book.active
    row = [c.value for c in sheet[2]]
    sheet.delete_rows(2)
    for sid, present in rows:
        new = list(row)
        new[5] = course + "-" + section
        new[11] = sid
        new[12] = "Synthetic Student"
        new[17] = "Present" if present else "Pending"
        new[18] = (day or f"{session+1:02d}/11/2026") + " 14:00" if present else None
        sheet.append(new)
    data = BytesIO()
    book.save(data)
    return data.getvalue()


def test_transfer_lifecycle(tmp_path, request):
    root = tmp_path / "data"
    install_policy_fixtures(root, request.addfinalizer)
    with patch("app.ROOT", tmp_path):
        client = create_app(root).test_client()
        scope = {"semester": SEMESTER, "course": "ISOM5510"}
        assert client.post("/api/masters", data={"file":(BytesIO(two_sections()),"ISOM5510.xlsx"),"semester":SEMESTER}).status_code == 201
        def approve(sessions, action="approve", target="L2", **extra):
            return client.post("/api/transfers", json={**scope,"student_id":"100","target":target,"sessions":sessions,
                              "note":"Synthetic approved email reference.","action":action,**extra})
        def upload(section, session, rows, replace=False):
            data = card(section, session, rows)
            def post(**extra):
                return client.post("/api/upload", data={"file":(BytesIO(data),f"{section}-{session}.xlsx"),**extra})
            response = post()
            if replace:
                assert response.status_code == 409, response.json
                response = post(replace_id=response.json["existing"]["id"])
            assert response.status_code == 200, response.json
            return response.json
        def course():
            return client.get("/api/files").json["semesters"][0]["courses"][0]
        def transfer(n):
            return next(t for t in course()["transfers"] if t["session"]==n)
        def student():
            return next(s for s in course()["students"] if s["id"]=="100")
        def tasks():
            return [t for t in client.get("/api/email-tasks").json["tasks"] if t["studentId"]=="100"]
        assert approve([1,2,3]).status_code == 201
        assert approve([1]).status_code == 400
        assert approve([4],target="L1").status_code == 400
        assert approve([8]).status_code == 400
        # Home first: absence must be withheld while target file is missing.
        upload("L1",1,[("100",False)])
        assert transfer(1)["status"] == "Waiting for Target Export"
        assert not tasks()
        assert student()["absences"]==0
        upload("L2",1,[("100",True),("200",True)])
        assert transfer(1)["status"]=="Attended via Transfer"
        assert student()["marks"]["1"]=="Present"
        assert student()["sections"]==["L1"]
        assert len(course()["students"])==2
        assert course()["sessions"][0]["sections"][1]["registered_students"]==1
        # Target first: missed approved class is one absence; home cannot duplicate it.
        upload("L2",2,[("100",False),("200",True)])
        assert transfer(2)["status"]=="Waiting for Registered Section Export"
        assert not tasks()
        upload("L1",2,[("100",False)])
        assert transfer(2)["status"]=="Absent"
        assert len(tasks())==1 and tasks()[0]["section"]=="L1"
        assert tasks()[0]["attendance_section"]=="L2"
        assert student()["absences"]==1 and len(tasks())==1
        # Missing row is not a fabricated absence, and becomes an exception.
        upload("L2",3,[("200",True)])
        assert transfer(3)["status"].startswith("Needs Review")
        assert student()["absences"]==1
        assert next(t for t in tasks() if t["session"]==3)["policy"]["action"]=="manual_review"
        # Unapproved cross-section records are accepted for review, not credited.
        upload("L2",4,[("100",True),("200",True)])
        assert transfer(4)["status"].startswith("Needs Review")
        assert "4" not in student()["marks"]
        assert approve([4]).status_code==201
        assert transfer(4)["status"]=="Attended via Transfer"
        # Correction removes prior credit and creates a new actual absence.
        upload("L1",4,[("100",False)])
        upload("L2",4,[("100",False),("200",True)],replace=True)
        assert transfer(4)["status"]=="Absent"
        assert student()["absences"]==2
        # Cancel restores native facts; foreign attendance needs review.
        assert approve([4],action="cancel").status_code==201
        assert transfer(4)["status"].startswith("Needs Review")
        assert student()["absences"]==1
        client=create_app(root).test_client()
        assert transfer(1)["status"]=="Attended via Transfer"
        assert len(course()["transfer_history"])==5
        book=load_workbook(BytesIO(client.get("/api/download/master",query_string=scope).data))
        assert book["ISOM5510 (L1)"]["G9"].value=="T"
        assert book["ISOM5510 (L2)"].max_row==9
        assert book["Transfer Attendance"].max_row==5
        assert book["Transfer Approvals"].max_row==6


def test_unknown_and_unapproved_home_restore(tmp_path):
    with patch("app.ROOT",tmp_path):
        client=create_app(tmp_path/"data").test_client()
        assert client.post("/api/masters",data={"file":(BytesIO(two_sections()),"ISOM5510.xlsx"),"semester":SEMESTER}).status_code==201
        def post(section, rows, **extra):
            return client.post("/api/upload",data={"file":(BytesIO(card(section,1,rows)),section+".xlsx"),**extra})
        assert post("L2",[("999",True)]).status_code==400
        assert post("L1",[("100",False)]).status_code==200
        assert post("L2",[("100",True),("200",True)]).status_code==200
        data=client.get("/api/files").json["semesters"][0]["courses"][0]
        assert data["transfers"][0]["status"].startswith("Needs Review")
        assert data["students"][0]["absences"]==0
        conflict=post("L2",[("200",True)])
        assert conflict.status_code==409
        assert post("L2",[("200",True)],replace_id=conflict.json["existing"]["id"]).status_code==200
        data=client.get("/api/files").json["semesters"][0]["courses"][0]
        assert data["transfers"]==[]
        assert data["students"][0]["absences"]==1


def test_eight_session_master_and_double_check_in(tmp_path, request):
    root=tmp_path/"data"
    install_policy_fixtures(root, request.addfinalizer)
    with patch("app.ROOT",tmp_path):
        client=create_app(root).test_client()
        scope={"semester": SEMESTER,"course":"ISOM5510"}
        assert client.post("/api/masters",data={"file":(BytesIO(two_sections(eight=True)),"ISOM5510.xlsx"),"semester":SEMESTER}).status_code==201
        assert client.post("/api/transfers",json={**scope,"student_id":"100","target":"L2","sessions":[8],"note":"Synthetic approval"}).status_code==201
        for section, rows in (("L2",[("100",True),("200",True)]),("L1",[("100",True)])):
            response=client.post("/api/upload",data={"file":(BytesIO(card(section,8,rows)),section+".xlsx")})
            assert response.status_code==200,response.json
        course=client.get("/api/files").json["semesters"][0]["courses"][0]
        assert len(course["sessions"])==8
        assert course["students"][0]["marks"]["8"]=="Present"
        assert course["students"][0]["absences"]==0
        assert course["transfers"][0]["status"]=="Attended via Transfer"
        assert "Attended via Transfer" in client.get("/api/download/session/8",query_string=scope).data.decode("utf-8-sig")
        book=load_workbook(BytesIO(client.get("/api/download/master",query_string=scope).data))
        assert book["ISOM5510 (L1)"]["N9"].value=="T"
        assert book["ISOM5510 (L1)"]["O9"].value==0
