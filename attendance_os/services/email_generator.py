"""Render a local draft from retrieved policy evidence and supplied attendance facts."""
from dataclasses import asdict
from datetime import date

from .rag import AttendanceInput, retrieve


def generate_email(attendance: AttendanceInput, student_name="Student", student_id=None,
                   recipient=None, *, source=None, target=None):
    decision = retrieve(attendance, source, target)
    subject = body = None
    if decision.action == "generate_email":
        course = attendance.course_code.upper()
        section = attendance.section.upper()
        attendance_date = date.fromisoformat(attendance.attendance_date)
        day = f"{attendance_date:%d %B %Y}".lstrip("0")
        count = attendance.cumulative_absences
        prefix = "WARNING: " if decision.notification_type == "formal_warning" else ""
        subject = f"{prefix}{course} ({section}) attendance: {count} recorded absence{'s' if count != 1 else ''}"
        paragraphs = [
            f"Dear {student_name or 'Student'},",
            f"Our records show that you were absent from {course} ({section}), Session "
            f"{attendance.session_number}, on {day}. You have {count} recorded "
            f"absence{'s' if count != 1 else ''} in this course through that session.",
        ]
        if decision.notification_type == "formal_warning":
            paragraphs.append("This email is a formal attendance warning. Please review your attendance record.")
        if decision.interpretation["course_length_confirmed"]:
            threshold = decision.interpretation["withdrawal_threshold"]
            paragraphs.append(
                f"Under the MSBA attendance policy, more than {threshold['more_than_absences']} absences "
                f"out of {threshold['out_of_sessions']} sessions require withdrawal, with a W grade shown "
                "on the transcript."
            )
        if decision.interpretation["course_policy_may_be_stricter"]:
            paragraphs.append("Course instructors may apply a stricter attendance policy.")
        paragraphs.append("If you have questions about this record, please contact the MSBA Program Office.")
        paragraphs.append("Best regards,\nMSBA Program Office")
        body = "\n\n".join(paragraphs)
    return {
        "input": asdict(attendance), "student_id": student_id, "recipient": recipient,
        "course_code": attendance.course_code, "cumulative_absences": attendance.cumulative_absences,
        "action": decision.action, "notification_type": decision.notification_type,
        "subject": subject, "body": body, "policy_references": decision.policy_references,
        "policy_interpretation": decision.interpretation,
        "requires_manual_review": decision.action == "manual_review", "review_reason": decision.review_reason,
    }
