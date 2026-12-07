"""Scope-freeze regression checks. All mutable fixtures are isolated."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from services.policy_library import PolicyLibrary
from services.policy_ingestion import build_index
from services.reply_pipeline import generate_followup, enrich_with_knowledge
from services.case_assistant import analyze_case
from services.parser import SEMESTER

ROOT = Path(__file__).resolve().parents[1]

class ScopeFreeze(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup); self.root = Path(temp.name)
        self.source = ROOT / 'data/policies/approved/Official_Attendance_Policy.docx'
        env = patch.dict(os.environ, {'ATTENDANCE_LLM_ENDPOINT':'', 'ATTENDANCE_LLM_API_KEY':'',
            'ATTENDANCE_VECTOR_INDEX':str(self.root/'index.json'), 'ATTENDANCE_POLICY_PATH':str(self.source),
            'ATTENDANCE_CONTINUOUS_LEARNING':'0'})
        env.start(); self.addCleanup(env.stop)
        build_index(self.source, self.root/'index.json')
        self.library = PolicyLibrary(self.root, ROOT/'data/policies'); self.library.initialize()
        self.context = {'name':'Synthetic Student','student_id':'MOCK-A','semester':SEMESTER,
            'course':'ISOM5510','absences':1,'conflicting_sessions':[], 'current_notice':{'session':2,'date':'2026-11-09'}}
        # Intentionally unreadable historical data proves the paused path does not initialize, read or rewrite it.
        self.historical = self.root/'policies/learned/learned_knowledge.jsonl'
        self.historical.parent.mkdir(parents=True)
        self.historical.write_bytes(b'legacy historical fixture; must remain untouched\n')
        self.index = self.historical.parent/'vector_index/old.json'
        self.index.parent.mkdir(); self.index.write_bytes(b'preserved historical vector')

    def draft(self, text, history=()):
        return generate_followup([{'kind':'email','text':text}],self.context,
            [{'direction':'incoming','text':t} for t in history],self.library,None)

    def test_no_historical_case_retrieval_or_writes(self):
        before={str(p):p.read_bytes() for p in self.historical.parent.rglob('*') if p.is_file()}
        with patch('services.learned_knowledge.LearnedKnowledge.search',side_effect=AssertionError('paused search')):
            for text in ('I forgot to scan my card.', 'A job interview overlaps with class.'):
                answer=self.draft(text)
                self.assertEqual(answer['retrieval_trace']['learned_case_ids'],[])
                self.assertEqual(answer['draft_sources']['learned_case_ids'],[])
                self.assertNotIn('staff_guidance',answer)
                self.assertTrue(answer['editable_reply']['body'])
        after={str(p):p.read_bytes() for p in self.historical.parent.rglob('*') if p.is_file()}
        self.assertEqual(before,after)

    def test_policy_sources_and_operational_draft_survive(self):
        answer=self.draft('I forgot to scan my card.')
        self.assertIn('OP-01',answer['draft_sources']['operational_rule_ids'])
        self.assertTrue(answer['policy_analysis']['official'])
        self.assertTrue(answer['manual_review'])
        self.assertIn('proposed',answer['editable_reply']['body'])
        self.assertIn('absence',answer['editable_reply']['body'])

    def test_multiturn_document_submission(self):
        answer=self.draft('As requested, the certificate is attached.', ['I had a fever.'])
        self.assertIn('OP-03',answer['draft_sources']['operational_rule_ids'])
        self.assertTrue(answer['retrieval_trace']['history_used'])
        self.assertNotIn('please share',answer['editable_reply']['body'])

    def test_new_edge_case_requires_review(self):
        answer=self.draft('My apartment elevator broke and I could not attend class.')
        self.assertTrue(answer['manual_review'])
        self.assertTrue(answer['editable_reply']['body'])
        self.assertEqual(answer['draft_sources']['learned_case_ids'],[])

    def test_legacy_analysis_path_does_not_retrieve_cases(self):
        messages=[{'kind':'email','text':'I forgot to scan my card.'}]
        answer=enrich_with_knowledge(analyze_case(self.context,messages),messages[0]['text'],self.context,self.library,None)
        self.assertNotIn('staff_guidance',answer)
        self.assertNotIn('learned_case_matches',answer)
        self.assertTrue(answer['policy_analysis']['official'])

    def test_default_http_guard_and_ui(self):
        try:
            from app import create_app
        except ModuleNotFoundError as exc:
            if exc.name == 'flask': self.skipTest('Flask unavailable')
            raise
        with patch('app.LearnedKnowledge',side_effect=AssertionError('paused service initialized')):
            app=create_app(self.root)
            client=app.test_client()
            self.assertFalse(app.config['CONTINUOUS_LEARNING'])
            for method, route in [
                ('GET', '/policy-center'), ('GET', '/api/policy'),
                ('GET', '/api/policy/documents/official'), ('POST', '/api/policy/extract'),
                ('POST', '/api/policy/cases'), ('PATCH', '/api/policy/cases/old'),
                ('POST', '/api/policy/cases/old/reuse'), ('POST', '/api/policy/reviews'),
                ('GET', '/api/policy/reviews/download'), ('POST', '/api/assistant/guidance'),
            ]:
                self.assertEqual(client.open(route, method=method).status_code, 404, route)
            for route in ('/', '/database'):
                html = client.get(route).data
                self.assertNotIn(b'href="/policy-center"', html)
                self.assertNotIn(b'policy_center.js', html)
            answer=client.post('/api/assistant/reply',json={'messages':[{'kind':'email','text':'I forgot to scan my card.'}]}).json['answer']
            self.assertIn('OP-01',answer['draft_sources']['operational_rule_ids'])
            self.assertEqual(answer['retrieval_trace']['learned_case_ids'],[])
