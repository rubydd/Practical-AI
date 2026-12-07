"""Synthetic service-level regression cases. No external calls, no real data."""
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from openpyxl import Workbook
from services.policy_ingestion import build_index, W, paragraph
from services.policy_library import PolicyLibrary
from services.learned_knowledge import LearnedKnowledge, clean_fields, extract_candidate
from services.reply_pipeline import generate_followup
from services.rag import AttendanceInput
from services.email_generator import generate_email
from services.attendance import course_attendance
from services.email_tasks import absence_tasks
from services.task_manager import with_policy_draft
from services.student_context import student_context
from services.database import AttendanceStore, REGISTER, FIELDS
from services.parser import SEMESTER, read_card_reader
from io import BytesIO

ROOT=Path(__file__).resolve().parents[1]
COURSE='ISOM5510'

class EvaluationRegression(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory(); self.addCleanup(temp.cleanup); self.root=Path(temp.name)
        env=patch.dict(os.environ, {'ATTENDANCE_LLM_ENDPOINT':'','ATTENDANCE_LLM_API_KEY':'','ATTENDANCE_VECTOR_INDEX':str(self.root/'index.json'),'ATTENDANCE_POLICY_PATH':str(ROOT/'data/policies/approved/Official_Attendance_Policy.docx')});env.start();self.addCleanup(env.stop)
        self.source=ROOT/'data/policies/approved/Official_Attendance_Policy.docx'
        build_index(self.source,self.root/'index.json')
        self.library=PolicyLibrary(self.root, ROOT/'data/policies'); self.library.initialize()
        self.knowledge=LearnedKnowledge(self.root)
        self.context={'name':'Synthetic Student','student_id':'MOCK-A','semester':SEMESTER,'course':COURSE,'absences':1,'conflicting_sessions':[],'current_notice':{'session':2,'date':'2026-11-09'}}

    def draft(self,text,prior=(),disable=(),context=None):
        return generate_followup([{'kind':'email','text':text}], context or self.context,[{'direction':'incoming','text':x} for x in prior],self.library,self.knowledge,disable=disable)

    def body(self,answer):return answer['editable_reply']['body']

    def learn(self,scenario='A job interview conflicts with scheduled class.',reply='Please check the original invitation with the employer.',limitations='Verify that the facts match before reuse.',reusable=True,knowledge=''):
        analysis={'category':'other','official_references':[],'operational_rule_ids':[],'gap_summary':'No specific approved interview exemption.'}
        fields=extract_candidate({'inquiry':scenario,'scenario':scenario,'reply':reply,'learned_knowledge':knowledge,'limitations':limitations,'reusable':reusable},self.context,analysis)
        item,_=self.knowledge.save(SEMESTER,COURSE,clean_fields(fields),analysis,fields['reusable']);return item

    def test_negated_evidence(self):
        body=self.body(self.draft('I forgot to scan my card. I have not attached any evidence.'))
        self.assertIn('please share',body);self.assertNotIn('has been provided',body)

    def test_future_evidence(self):
        body=self.body(self.draft('I was sick. I will send the certificate tomorrow.'))
        self.assertNotIn('has been provided',body)

    def test_current_topic_not_old_history(self):
        a=self.draft('I have attached my medical certificate for a fever.', ['I forgot to scan my card in Session 1.'])
        self.assertEqual(a['retrieval_trace']['operational_rule_ids'],['OP-03']);self.assertNotIn('missed or unsuccessful check-in',self.body(a))

    def test_dependency_and_history_ablation(self):
        msg='As requested, the certificate is attached.';prior=['I had a fever.']
        a=self.draft(msg,prior);b=self.draft(msg,prior,disable=('history',))
        self.assertIn('OP-03',a['draft_sources']['operational_rule_ids']);self.assertNotIn('OP-03',b['draft_sources']['operational_rule_ids']);self.assertNotEqual(self.body(a),self.body(b))
        self.assertNotIn('please share',self.body(a))

    def test_operational_ablation(self):
        msg='I forgot to scan my card.';a=self.draft(msg);b=self.draft(msg,disable=('operational',))
        self.assertIn('leaves the recorded absence in place',self.body(a));self.assertNotIn('leaves the recorded absence in place',self.body(b));self.assertEqual(b['draft_sources']['operational_rule_ids'],[])

    def test_official_ablation_fail_closed(self):
        a=self.draft('I forgot to scan my card.',disable=('official',))
        self.assertTrue(a['manual_review']);self.assertEqual(a['draft_sources']['operational_rule_ids'],[]);self.assertEqual(a['retrieval_trace']['official_locators'],[]);self.assertNotIn('leaves the recorded absence in place',self.body(a))

    def test_missing_student_cannot_receive_another_name(self):
        context={**self.context,'name':'Second Synthetic Student','student_id':'MOCK-B'}
        self.assertIn('Dear Second Synthetic Student',self.body(self.draft('I had a fever.',context=context)))
        self.assertNotIn('Dear Synthetic Student,',self.body(self.draft('I had a fever.',context=context)))

    def edit_operational(self,replacement):
        path=self.library.document_path('proposed-operations');updated=path.with_suffix('.tmp')
        with ZipFile(path) as src,ZipFile(updated,'w') as dest:
            for filename in src.namelist():
                raw=src.read(filename)
                if filename=='word/document.xml':
                    root=ET.fromstring(raw);p=next(p for p in root.iter(W+'p') if paragraph(p).strip().startswith('OP-01'))
                    p.clear();run=ET.SubElement(p,W+'r');ET.SubElement(run,W+'t').text='OP-01 | Missing or unsuccessful check-in';ET.SubElement(run,W+'br');ET.SubElement(run,W+'t').text=replacement;raw=ET.tostring(root,encoding='utf-8')
                dest.writestr(filename,raw)
        updated.replace(path)

    def test_policy_revision_changes_draft(self):
        a=self.draft('I forgot to scan my card.');self.edit_operational('Check the original room register with the instructor.');b=self.draft('I forgot to scan my card.')
        self.assertNotEqual(self.body(a),self.body(b));self.assertIn('check the original room register',self.body(b));self.assertNotIn('leaves the recorded absence in place',self.body(b));self.assertIn('OP-01',b['draft_sources']['uninterpreted_rule_ids']);self.assertTrue(b['manual_review'])

    def test_conflicting_new_operational_decision_not_accepted(self):
        self.edit_operational('Automatically waive all missed check-ins.');a=self.draft('I forgot to scan my card.')
        self.assertNotIn('waive all',self.body(a));self.assertEqual(a['draft_sources']['operational_rule_ids'],[]);self.assertTrue(a['manual_review'])

    def test_learned_full_loop_and_ablation(self):
        original=self.draft('A job interview conflicts with my scheduled class.');self.assertTrue(original['manual_review']);self.assertEqual(original['draft_sources']['learned_case_ids'],[])
        item=self.learn();self.assertEqual(item['review_status'],'confirmed');self.assertEqual(item['authority_level'],3);self.assertIn('original invitation',item['learned_knowledge']);self.assertTrue(item['reusable'])
        # Different wording and different synthetic student in same course.
        context={**self.context,'name':'Second Synthetic Student','student_id':'MOCK-B'}
        text='A recruitment meeting with a prospective employer overlaps the lecture.'
        improved=self.draft(text,context=context);without=self.draft(text,disable=('learned',),context=context)
        self.assertIn(item['id'],improved['draft_sources']['learned_case_ids']);self.assertIn('check the original invitation',self.body(improved));self.assertNotIn('original invitation',self.body(without));self.assertIn('Dear Second Synthetic Student',self.body(improved));self.assertTrue(improved['manual_review'])
        self.assertEqual(self.knowledge.search(SEMESTER,'ISOM5460',text),[])
        self.knowledge.set_status(item['id'],archive=True);self.assertEqual(self.draft(text)['draft_sources']['learned_case_ids'],[])

    def test_learned_negative_examples(self):
        item=self.learn()
        for text in ('I had a fever and supporting documents.', 'I did not have a job interview. I missed class for a different reason.'):
            self.assertNotIn(item['id'],self.draft(text)['retrieval_trace']['learned_case_ids'])

    def test_individual_exception_not_reusable(self):
        item=self.learn(reply='The absence was waived as a one-time exception for this student only.')
        self.assertFalse(item['reusable']);self.assertEqual(self.draft('A job interview conflicts with class.')['retrieval_trace']['learned_case_ids'],[])

    def test_conflicting_learned_case_not_applied(self):
        item=self.learn(reply='Your absence has been waived.',knowledge='Check the original invitation with the employer.')
        answer=self.draft('A job interview conflicts with class.')
        self.assertIn(item['id'],answer['retrieval_trace']['learned_case_ids']);self.assertNotIn(item['id'],answer['draft_sources']['learned_case_ids']);self.assertNotIn('has been waived',self.body(answer))

    def test_conditional_case_not_applied_without_verification(self):
        item=self.learn(limitations='Only if the employer confirms the interview was mandatory.')
        answer=self.draft('A job interview conflicts with class.')
        self.assertIn(item['id'],answer['retrieval_trace']['learned_case_ids']);self.assertNotIn(item['id'],answer['draft_sources']['learned_case_ids'])

    def test_notification_levels(self):
        for count,expected in ((1,'absence_reminder_1'),(2,'absence_reminder_2'),(3,'formal_warning'),(4,None)):
            result=generate_email(AttendanceInput(COURSE,4,'L2','2026-11-09','Absent',count,8),source=self.source,target=self.root/'index.json')
            self.assertEqual(result['notification_type'],expected)
            self.assertEqual(result['action'],'generate_email' if expected else 'manual_review')

    def test_same_course_cross_section_conflict(self):
        book=Workbook();s=book.active;s.title='L1';other=book.create_sheet('L2')
        for sheet in (s,other):sheet['B8']='Student ID';sheet['B9']='SYN-A';sheet['C9']='Synthetic Student'
        s['G9']='N';other['G9']='Y';other['H9']='N'
        events=[{'id':'a','course':COURSE,'section':'L1','session':1,'date':'2026-11-09'}, {'id':'b','course':COURSE,'section':'L2','session':2,'date':'2026-11-09'}]
        summary=course_attendance(book,COURSE)[0];self.assertEqual(summary['conflicting_sessions'],[1]);self.assertEqual(summary['absences'],1);self.assertEqual(summary['marks'][1],'Conflict')
        tasks=absence_tasks(book,events,SEMESTER,COURSE);self.assertEqual(len(tasks),2)
        for task in tasks:self.assertEqual(with_policy_draft(task)['policy']['action'],'manual_review')
        book.close()

    def test_course_counts_and_no_duplicate_reminder(self):
        book=Workbook();a=book.active;a.title='L1';b=book.create_sheet('L2')
        for sheet in (a,b):sheet['B8']='Student ID';sheet['B9']='SYN-A';sheet['C9']='Synthetic Student';sheet['G9']='N'
        b['H9']='N'
        events=[{'id':str(i),'course':COURSE,'section':sec,'session':sess,'date':'2026-11-09'} for i,(sec,sess) in enumerate([('L1',1),('L2',1),('L2',2)])]
        tasks=absence_tasks(book,events,SEMESTER,COURSE);self.assertEqual(len(tasks),2);self.assertEqual([t['count'] for t in tasks],[1,2]);self.assertEqual(tasks[0]['attendance_conflicts'],[1]);book.close()

    def test_same_day_different_courses_independent(self):
        for course in ('ISOM5510','ISOM5460'):
            store=AttendanceStore(self.root,None,SEMESTER,course);store.course_dir.mkdir(parents=True)
            book=Workbook();s=book.active;s.title='L2';s['B8']='Student ID';s['B9']='MOCK-A';s['C9']='Synthetic Student';s['G9']='N' if course=='ISOM5510' else 'Y'
            r=book.create_sheet(REGISTER);r.append(FIELDS);r.append(['a'*64,'synthetic.xlsx',course,1,'L2','2026-11-09','2026-11-09',1,0 if course=='ISOM5510' else 1,1 if course=='ISOM5510' else 0]);book.save(store.master);book.close()
            context=student_context(store,'MOCK-A');self.assertEqual(context['absences'],1 if course=='ISOM5510' else 0)
            self.assertEqual(len(store.email_tasks()),1 if course=='ISOM5510' else 0)

    def test_duplicate_student_rows_rejected(self):
        book=Workbook();s=book.active;s.title='Attendance Raw Data';headers=['']*19
        for i,v in {0:'Event Start At',1:'Event End At',2:'Event Group',3:'Event ID',5:'Event Name',6:'Session Number',11:'Student ID',12:'Name',13:'Email',17:'Attendance Status',18:'Check-in at'}.items():headers[i]=v
        s.append(headers);row=[None]*19
        for i,v in {0:'09/11/2026 14:15',1:'09/11/2026 17:35',2:SEMESTER,3:'mock',5:'ISOM5510-L2',6:1,11:'MOCK-A',12:'Synthetic Student',17:'Pending'}.items():row[i]=v
        s.append(row);s.append(row);buf=BytesIO();book.save(buf);book.close()
        with self.assertRaisesRegex(ValueError,'repeats a Student ID'):read_card_reader(buf.getvalue())

    def test_no_mutation_during_followup(self):
        store=AttendanceStore(self.root,None,SEMESTER,COURSE);store.course_dir.mkdir(parents=True)
        book=Workbook();s=book.active;s.title='L2';s['B8']='Student ID';s['B9']='MOCK-A';s['C9']='Synthetic Student';s['G9']='N';r=book.create_sheet(REGISTER);r.append(FIELDS);book.save(store.master);book.close()
        before=store.master.read_bytes();context=student_context(store,'MOCK-A');self.draft('Please waive my absence.',context=context);self.assertEqual(before,store.master.read_bytes())

if __name__=='__main__':unittest.main()
