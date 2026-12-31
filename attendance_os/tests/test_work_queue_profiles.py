"""Synthetic P0 operator journey: evidence gaps and student-centered case access."""
from io import BytesIO
from unittest.mock import patch
from openpyxl import load_workbook

from app import create_app
from services.parser import SEMESTER
from tests.test_transfers import two_sections, card
from tests.policy_fixtures import install_policy_fixtures


def test_waiting_for_data_is_not_an_all_clear(tmp_path, request):
    root=tmp_path/"data"
    install_policy_fixtures(root, request.addfinalizer)
    with patch("app.ROOT",tmp_path):
        c=create_app(root).test_client()
        scope={"semester":SEMESTER,"course":"ISOM5510"}
        assert c.post("/api/masters",data={"file":(BytesIO(two_sections()),"ISOM5510.xlsx"),"semester":SEMESTER}).status_code==201
        assert c.post("/api/transfers",json={**scope,"student_id":"100","target":"L2","sessions":[1,2],"note":"Synthetic email"}).status_code==201
        assert c.get("/api/email-tasks").json["data_work"]==[] # Future/no upload, no presumed overdue session.
        def upload(section, rows):
            return c.post("/api/upload",data={"file":(BytesIO(card(section,1,rows)),section+".xlsx")})
        assert upload("L1",[("100",False)]).status_code==200
        queue=c.get("/api/email-tasks").json
        assert queue["tasks"]==[]
        assert {item["kind"] for item in queue["data_work"]}=={"section_export","transfer_wait"}
        assert {item["session"] for item in queue["data_work"]}=={1}
        assert upload("L2",[("100",True),("200",True)]).status_code==200
        assert c.get("/api/email-tasks").json["data_work"]==[]
        # On restart the evidence is still derived from committed workbook records.
        assert create_app(root).test_client().get("/api/email-tasks").json["data_work"]==[]


def test_partial_export_reports_ordinary_roster_gap(tmp_path):
    with patch("app.ROOT",tmp_path):
        c=create_app(tmp_path/"data").test_client()
        book=load_workbook(BytesIO(two_sections()))
        book["ISOM5510 (L1)"]["B10"]="300"
        book["ISOM5510 (L1)"]["C10"]="Omitted Synthetic Student"
        data=BytesIO();book.save(data)
        assert c.post("/api/masters",data={"file":(BytesIO(data.getvalue()),"ISOM5510.xlsx"),"semester":SEMESTER}).status_code==201
        assert c.post("/api/upload",data={"file":(BytesIO(card("L1",1,[("100",True)])),"L1.xlsx")}).status_code==200
        items=c.get("/api/email-tasks").json["data_work"]
        assert any(item["kind"]=="roster_coverage" and item["count"]==1 and item["section"]=="L1" for item in items)


def test_global_student_profile_without_notice_and_course_isolation(tmp_path, request):
    root=tmp_path/"data"
    install_policy_fixtures(root,request.addfinalizer)
    with patch("app.ROOT",tmp_path):
        c=create_app(root).test_client()
        for course in ("ISOM5510","ISOM5460"):
            assert c.post("/api/masters",data={"file":(BytesIO(two_sections(course)),course+".xlsx"),"semester":SEMESTER}).status_code==201
        scope={"semester":SEMESTER,"course":"ISOM5510","student_id":"100"}
        page=c.get("/students")
        assert page.status_code==200 and b"studentSearchForm" in page.data
        found=c.post("/api/students/search",json={"query":"alex@example.test"})
        assert found.status_code==200
        assert len(found.json["students"])==2
        assert c.post("/api/students/search",json={"query":"x"}).status_code==400
        result=c.post("/api/students/profile",json=scope).json
        assert result["context"]["email"]=="alex@example.test"
        assert result["tasks"]==[] and len(result["enrollments"])==2
        assert result["context"]["absences"]==0
        assert c.post("/api/students/profile",json={**scope,"student_id":"999"}).status_code==404
        assert c.post("/api/transfers",json={**scope,"target":"L2","sessions":[1],"note":"Synthetic approval"}).status_code==201
        result=c.post("/api/students/profile",json=scope).json
        assert len(result["context"]["transfer_history"])==1
        assert result["context"]["transfers"][0]["status"]=="Waiting for Target Export"
        other=c.post("/api/students/profile",json={**scope,"course":"ISOM5460"}).json
        assert other["context"]["transfer_history"]==[]
        assert other["review_history"]==[]
        # No prior notice is necessary to use the existing policy-grounded reply flow.
        reply=c.post("/api/assistant/reply",json={"student":scope,"messages":[{"kind":"email","text":"May I transfer to the other section?"}]})
        assert reply.status_code==200,reply.json
        assert reply.json["answer"]
