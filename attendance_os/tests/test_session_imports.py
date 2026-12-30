import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
from openpyxl import Workbook
from services.database import AttendanceStore, REGISTER, FIELDS, ReplacementRequired
from services.parser import SEMESTER, normalize_semester, read_card_reader, semester_options
from io import BytesIO


def export(session, day, present=False):
    book=Workbook(); s=book.active; s.title='Attendance Raw Data'
    h=['']*19
    for i,v in {0:'Event Start At',1:'Event End At',2:'Event Group',3:'Event ID',5:'Event Name',6:'Session Number',11:'Student ID',12:'Name',13:'Email',17:'Attendance Status',18:'Check-in at'}.items(): h[i]=v
    s.append(h); row=[None]*19
    for i,v in {0:day+' 14:15',1:day+' 17:35',2:SEMESTER,3:'shared-id',5:'ISOM5510-L2',6:session,11:'100',12:'Test Student',17:'Present' if present else 'Pending',18:day+' 14:00' if present else None}.items(): row[i]=v
    s.append(row); b=BytesIO(); book.save(b); return b.getvalue()

class SessionImports(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name); self.store=AttendanceStore(root,None,SEMESTER,'ISOM5510'); self.store.course_dir.mkdir(parents=True)
        book=Workbook(); s=book.active; s.title='L2'; s['B8']='Student ID'; s['B9']='100'; s['C9']='Test Student'
        for i in range(1,8): s.cell(5,6+i,f'Class {i}')
        r=book.create_sheet(REGISTER); r.append(FIELDS); book.save(self.store.master)
    def test_reverse_same_day_and_duplicate(self):
        a=export(5,'09/11/2026'); b=export(2,'09/11/2026')
        self.store.import_file(a,'s5.xlsx'); result,_,_=self.store.import_file(b,'s2.xlsx')
        self.assertTrue(any('Source Event ID' in w for w in result['warnings']))
        self.assertEqual(len(self.store.snapshot()['files']),2)
        self.assertEqual(self.store.snapshot()['students'][0]['absences'],2)
        tasks=self.store.email_tasks(); self.assertEqual([(t['session'],t['count']) for t in tasks],[(2,1),(5,2)])
        self.assertTrue(self.store.import_file(b,'s2.xlsx')[1]); self.assertEqual(len(self.store.snapshot()['files']),2)
        changed=export(2,'09/11/2026',True)
        with self.assertRaises(ReplacementRequired): self.store.import_file(changed,'s2-new.xlsx')
        self.store.import_file(changed,'s2-new.xlsx',replace_id=result['id'])
        self.assertEqual(self.store.snapshot()['students'][0]['absences'],1)
    def test_partial_export_discloses_missing_roster_coverage(self):
        from openpyxl import load_workbook
        book=load_workbook(self.store.master)
        book["L2"]["B10"]="200"
        book["L2"]["C10"]="Omitted Synthetic Student"
        book.save(self.store.master)
        book.close()
        result, _, _ = self.store.import_file(export(2,"09/11/2026"),"partial.xlsx")
        self.assertTrue(any("Partial roster export: 1 of 2" in w for w in result["warnings"]))
        snapshot=self.store.snapshot()
        section=snapshot["semesters"][0]["courses"][0]["sessions"][1]["sections"][0]
        self.assertEqual((section["registered_students"],section["recorded_students"],section["unrecorded_students"]),(2,1,1))
        omitted=next(student for student in snapshot["students"] if student["id"]=="200")
        self.assertEqual(omitted["absences"],0)
        self.assertNotIn(2,omitted["marks"])
        self.assertEqual([task["studentId"] for task in self.store.email_tasks()],["100"])
    def test_sequential(self):
        self.store.import_file(export(2,'09/11/2026'),'s2.xlsx'); self.store.import_file(export(5,'30/11/2026'),'s5.xlsx')
        self.assertEqual(len(self.store.snapshot()['files']),2)
        self.assertEqual(len(self.store.email_tasks()),2)


class FreshCheckout(unittest.TestCase):
    def test_semester_options_roll_over_with_the_academic_year(self):
        fall = semester_options(date(2026, 12, 16))
        self.assertEqual(fall[:4], [
            "2026-27 Fall-2 (MSBA)", "2026-27 Spring-1 (MSBA)",
            "2026-27 Spring-2 (MSBA)", "2027-28 Fall-1 (MSBA)",
        ])
        self.assertEqual(len(set(fall)), 12)
        self.assertEqual([normalize_semester(label) for label in fall], fall)
        self.assertEqual(semester_options(date(2027, 1, 1))[0], "2026-27 Spring-1 (MSBA)")
        self.assertEqual(semester_options(date(2027, 8, 1))[0], "2027-28 Fall-1 (MSBA)")

    def test_list_and_register_without_a_local_seed_workbook(self):
        from unittest.mock import patch
        from app import create_app

        with TemporaryDirectory() as temp, patch("app.ROOT", Path(temp)):
            client = create_app(Path(temp) / "data").test_client()
            self.assertEqual(client.get("/api/files").json["semesters"], [])
            self.assertEqual(client.get("/api/email-tasks").json["tasks"], [])
            self.assertEqual(client.get("/api/download/master").status_code, 404)

            book = Workbook()
            sheet = book.active
            sheet.title = "ISOM5460 (L2)"
            sheet["B8"] = "Student ID"
            sheet["B9"] = "100"
            sheet["C9"] = "Test Student"
            sheet["N4"] = "Number of Absences"
            for session in range(1, 8):
                sheet.cell(5, 6 + session, f"Class {session}")
            master = BytesIO()
            book.save(master)
            file_data = master.getvalue()
            response = client.post("/api/masters", data={
                "file": (BytesIO(file_data), "ISOM5460.xlsx"),
            })
            self.assertEqual(response.status_code, 422)
            self.assertTrue(response.json["semester_required"])

            page = client.get("/database").get_data(as_text=True)
            self.assertIn('<select id="masterSemester" required>', page)
            terms = page.split('<select id="masterSemester" required>', 1)[1].split('</select>', 1)[0]
            self.assertEqual(terms.count(' (MSBA)</option>'), 12)
            selected_term = terms.split('<option value="', 2)[2].split('"', 1)[0]
            response = client.post("/api/masters", data={
                "file": (BytesIO(file_data), "ISOM5460.xlsx"), "semester": selected_term,
            })
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json["result"]["semester"], selected_term)
            self.assertEqual(len(client.get("/api/files").json["semesters"]), 1)
            with client.get("/api/download/master", query_string={"semester": selected_term}) as download:
                self.assertEqual(download.status_code, 200)

    def test_replacing_and_removing_master_archives_the_course(self):
        from unittest.mock import patch
        from app import create_app

        def workbook(student_id):
            book = Workbook()
            sheet = book.active
            sheet.title = "ISOM5460 (L2)"
            sheet["B8"] = "Student ID"
            sheet["B9"] = student_id
            sheet["C9"] = "Synthetic Student"
            sheet["N4"] = "Number of Absences"
            for session in range(1, 8):
                sheet.cell(5, 6 + session, f"Class {session}")
            content = BytesIO()
            book.save(content)
            return content.getvalue()

        with TemporaryDirectory() as temp, patch("app.ROOT", Path(temp)):
            root = Path(temp) / "data"
            seed = root / "excel_templates" / "master.xlsx"
            seed.parent.mkdir(parents=True)
            seed.write_bytes(workbook("100"))
            store = AttendanceStore(root, seed)
            # Match the real seed workbook's import register.
            from openpyxl import load_workbook
            book = load_workbook(seed)
            book.create_sheet(REGISTER).append(FIELDS)
            book.save(seed)
            book.close()
            client = create_app(root).test_client()
            scope = {"course": "ISOM5460", "semester": SEMESTER}

            def submit(content, **fields):
                return client.post("/api/masters", data={
                    "file": (BytesIO(content), "ISOM5460.xlsx"),
                    "semester": SEMESTER,
                    **fields,
                })

            replacement = workbook("200")
            conflict = submit(replacement)
            self.assertEqual(conflict.status_code, 409)
            revision = conflict.json["replacement"]["revision"]
            original = store.course_dir / "sessions" / "original.xlsx"
            original.write_bytes(b"synthetic original")
            previous = store.master.read_bytes()
            self.assertEqual(submit(replacement, replace_revision="stale").status_code, 409)
            self.assertEqual(store.master.read_bytes(), previous)
            confirmed = submit(replacement, replace_revision=revision)
            self.assertEqual(confirmed.status_code, 201)
            self.assertTrue(confirmed.json["result"]["replaced"])
            backup = next(store.archive_dir.iterdir())
            self.assertEqual((backup / store.master.name).read_bytes(), previous)
            self.assertEqual((backup / "sessions/original.xlsx").read_bytes(), b"synthetic original")
            self.assertEqual(client.get("/api/files").json["students"][0]["id"], "200")

            self.assertEqual(client.delete("/api/masters", query_string=scope).status_code, 200)
            self.assertEqual(client.get("/api/files").json["semesters"], [])
            self.assertEqual(client.get("/api/download/master", query_string=scope).status_code, 404)
            self.assertEqual(len(list(store.archive_dir.iterdir())), 2)
            self.assertEqual(submit(replacement).status_code, 201)
