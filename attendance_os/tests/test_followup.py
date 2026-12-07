import unittest
from services.followup import compose, retrieval_text
from services.policy_library import PolicyLibrary
from pathlib import Path
from tempfile import TemporaryDirectory
from tests.policy_fixtures import install_policy_fixtures

class FollowupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        directory = Path(temp.name)
        install_policy_fixtures(directory, cls.addClassCleanup)
        cls.rules = {rule['id']: rule for rule in PolicyLibrary(directory).content()['rules']}

    def draft(self, ids, text, matches=()):
        return compose({'mode':'guidance'}, {'name':'Student','course':'ISOM5460'}, text, [self.rules[i] for i in ids], matches, [])

    def test_missing_checkin(self):
        a = self.draft(['OP-01'], 'I forgot to scan my card')
        self.assertIn('leaves the recorded absence in place', a['editable_reply']['body'])
        self.assertEqual(a['draft_sources']['operational_rule_ids'], ['OP-01'])
        self.assertTrue(a['manual_review'])

    def test_alternative_section(self):
        a = self.draft(['OP-02'], 'Professor approved another section')
        self.assertIn('does not by itself remove', a['editable_reply']['body'])
        self.assertIn('unregistered section is not permitted', a['editable_reply']['body'])

    def test_document_followup(self):
        text = retrieval_text([{'kind':'email','text':'As requested, the documentation is attached.'}], [{'direction':'incoming','text':'I was sick with a fever.'}])
        self.assertIn('fever', text)
        a = self.draft(['OP-03'], text)
        self.assertIn('normal sick leave', a['editable_reply']['body'])
        self.assertNotIn('please share', a['editable_reply']['body'])

    def test_program_event(self):
        a = self.draft(['OP-04'], 'I attended a Program event')
        self.assertIn('actual attendance at the replacement session', a['editable_reply']['body'])
        self.assertIn('No change', a['editable_reply']['body'])

    def test_learned_procedure(self):
        a = self.draft([], 'My evidence is missing', [{'id':'case1','learned_knowledge':'Check the original register with the instructor.'}])
        self.assertIn('check the original register', a['editable_reply']['body'])
        self.assertEqual(a['draft_sources']['learned_case_ids'], ['case1'])

    def test_conflicting_case(self):
        a = self.draft([], 'Please waive the absence', [{'id':'case1','requires_conflict_review':True,'learned_knowledge':'Check the original register.'}])
        self.assertNotIn('editable_reply', a)

    def test_unknown_case(self):
        self.assertNotIn('editable_reply', self.draft([], 'Unknown request'))
