"""Attach local policy decisions to recorded attendance tasks."""
from .email_generator import generate_email
from .rag import AttendanceInput


def with_policy_draft(task):
    attendance = AttendanceInput(
        course_code=task["course"],
        session_number=task["session"],
        section=task.get("attendance_section", task["section"]),
        attendance_date=task["date"],
        current_attendance_status="Absent",
        cumulative_absences=task["count"],
    )
    # Workbook columns describe the record layout, not the confirmed course length.
    result = generate_email(attendance, task["name"], task["studentId"], task["email"])
    if task.get("attendance_conflicts"):
        result.update(action="manual_review", subject=None, body=None, notification_type=None,
                      review_reason=task.get("data_review_reason") or "Conflicting course-section attendance records require verification before sending.")
    fields = ("action", "notification_type", "subject", "body", "policy_references",
              "policy_interpretation", "review_reason")
    return {**task, "policy": {field: result[field] for field in fields}}
