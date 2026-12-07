"""Attach local policy decisions to recorded attendance tasks."""
from .email_generator import generate_email
from .rag import AttendanceInput


def with_policy_draft(task):
    attendance = AttendanceInput(
        course_code=task["course"],
        session_number=task["session"],
        section=task["section"],
        attendance_date=task["date"],
        current_attendance_status="Absent",
        cumulative_absences=task["count"],
    )
    # Workbook columns describe the record layout, not the confirmed course length.
    result = generate_email(attendance, task["name"], task["studentId"], task["email"])
    fields = ("action", "notification_type", "subject", "body", "policy_references",
              "policy_interpretation", "review_reason")
    return {**task, "policy": {field: result[field] for field in fields}}
