import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from services.email_generator import generate_email
from services.policy_ingestion import W, build_index, load_index, paragraph
from services.rag import AttendanceInput
from tests.policy_fixtures import install_policy_fixtures


class PolicyRagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.directory = Path(cls.temp.name)
        cls.source, cls.index = install_policy_fixtures(cls.directory, cls.addClassCleanup)
        cls.policy = load_index(cls.source, cls.index)
        cls.attendance = AttendanceInput("ISOM5460", 5, "L1", "2026-12-06", "Absent", 1, 8)

    def draft(self, count=1, **changes):
        attendance = replace(self.attendance, cumulative_absences=count, **changes)
        return generate_email(attendance, "Mock Student", "TEST001", "mock@example.invalid",
                              source=self.source, target=self.index)

    def test_zero_absences_present(self):
        result = self.draft(0, current_attendance_status="Present")
        self.assertEqual(result["action"], "no_email_required")
        self.assertIsNone(result["body"])

    def test_first_and_second_reminders(self):
        for count in (1, 2):
            with self.subTest(count=count):
                result = self.draft(count)
                self.assertEqual(result["action"], "generate_email")
                self.assertEqual(result["notification_type"], f"absence_reminder_{count}")
                self.assertEqual(result["recipient"], "mock@example.invalid")
                self.assertIn(f"Template {count}:", result["policy_references"][0]["section"])
                self.assertIn("out of 8 sessions", result["body"])
                self.assertNotIn("28 Nov", result["body"])
                self.assertNotIn("ISOM5610", result["body"])
                source_chunks = {chunk["excerpt"] for chunk in self.policy["chunks"]}
                self.assertTrue(all(ref["excerpt"] in source_chunks for ref in result["policy_references"]))

    def test_third_absence_warning(self):
        result = self.draft(3)
        self.assertEqual(result["notification_type"], "formal_warning")
        self.assertTrue(result["subject"].startswith("WARNING:"))
        self.assertIn("formal attendance warning", result["body"])
        self.assertNotIn("failing grade", result["body"])

    def test_fourth_and_later_absences_need_staff_review(self):
        for count in (4, 5, 6):
            with self.subTest(count=count):
                result = self.draft(count, session_number=6)
                self.assertEqual(result["action"], "manual_review")
                self.assertIsNone(result["body"])
                self.assertEqual(result["policy_interpretation"]["withdrawal_threshold"],
                                 {"more_than_absences": 3, "out_of_sessions": 8})

    def test_exception_pending_and_course_length_mismatch(self):
        for changes in ({"current_attendance_status": "Pending"}, {"exception_reported": True},
                        {"course_session_count": 7}):
            with self.subTest(changes=changes):
                self.assertEqual(self.draft(3, **changes)["action"], "manual_review")

    def test_unconfirmed_course_length_does_not_assert_withdrawal(self):
        self.assertNotIn("require withdrawal", self.draft(2, course_session_count=None)["body"])

    def test_missing_doc_and_index_fail_closed(self):
        for source, index in ((self.directory / "missing.docx", self.index),
                              (self.source, self.directory / "missing.json")):
            with self.subTest(source=source, index=index):
                result = generate_email(self.attendance, source=source, target=index)
                self.assertTrue(result["requires_manual_review"])
                self.assertIsNone(result["subject"])

    def test_conflicting_source_and_stale_index(self):
        edited = self.directory / "conflict.docx"
        with ZipFile(self.source) as original, ZipFile(edited, "w") as output:
            for path in original.namelist():
                data = original.read(path)
                if path == "word/document.xml":
                    # Change only the policy clause, leaving the templates' threshold intact.
                    document = ET.fromstring(data)
                    body = document.find(W + "body")
                    target = next(p for p in body.findall(W + "p")
                                  if paragraph(p).strip().startswith("If a student has more than"))
                    changed = paragraph(target).replace("more than 3", "more than 4", 1)
                    target.clear()
                    ET.SubElement(ET.SubElement(target, W + "r"), W + "t").text = changed
                    data = ET.tostring(document, encoding="utf-8")
                output.writestr(path, data)
        stale = generate_email(self.attendance, source=edited, target=self.index)
        self.assertIn("stale", stale["review_reason"])
        conflicting_index = self.directory / "conflict.json"
        build_index(edited, conflicting_index)
        result = generate_email(self.attendance, source=edited, target=conflicting_index)
        self.assertTrue(result["requires_manual_review"])
        self.assertIn("consistent", result["review_reason"])
        self.assertIsNone(result["body"])


if __name__ == "__main__":
    unittest.main()
