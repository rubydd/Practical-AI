import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
from openpyxl import Workbook
from services.database import AttendanceStore, REGISTER, FIELDS, ReplacementRequired
from services.parser import Attendance, Student, SEMESTER, read_card_reader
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
    def test_sequential(self):
        self.store.import_file(export(2,'09/11/2026'),'s2.xlsx'); self.store.import_file(export(5,'30/11/2026'),'s5.xlsx')
        self.assertEqual(len(self.store.snapshot()['files']),2)
        self.assertEqual(len(self.store.email_tasks()),2)


class FreshCheckout(unittest.TestCase):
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
            master.seek(0)
            response = client.post("/api/masters", data={
                "file": (master, "ISOM5460.xlsx"), "semester": SEMESTER,
            })
            self.assertEqual(response.status_code, 201)
            self.assertEqual(len(client.get("/api/files").json["semesters"]), 1)
            with client.get("/api/download/master") as download:
                self.assertEqual(download.status_code, 200)
