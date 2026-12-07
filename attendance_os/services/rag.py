"""Retrieve exact policy evidence and evaluate the supplied attendance facts."""
from dataclasses import dataclass
from datetime import date
import re
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from .policy_ingestion import load_index, vector


@dataclass(frozen=True)
class AttendanceInput:
    course_code: str
    session_number: int
    section: str
    attendance_date: str
    current_attendance_status: str
    cumulative_absences: int
    course_session_count: int | None = None
    exception_reported: bool = False


@dataclass
class PolicyResult:
    action: str
    notification_type: str | None
    policy_references: list
    interpretation: dict
    review_reason: str | None = None


def search(index, query):
    query_vector = vector(query, index["idf"])
    scored = [(sum(weight * embedding.get(term, 0) for term, weight in query_vector.items()), chunk)
              for embedding, chunk in zip(index["vectors"], index["chunks"])]
    return [chunk for score, chunk in sorted(scored, key=lambda item: -item[0]) if score > 0]


# Interpret only the form of the threshold actually stated in the source.
THRESHOLD = re.compile(r"more than\s+(\d+)\s+absence records\s+out of\s+(\d+)\s+sessions", re.I)
WITHDRAWAL = re.compile(r"required to withdraw from the course.*?[“\"]W[”\"] grade", re.I | re.S)


def references(index, chunks):
    selected = {chunk["id"]: chunk for chunk in chunks}
    return [{"document": index["document"], "section": chunk["section"], "locator": chunk["locator"],
             "excerpt": chunk["excerpt"], "document_type":"official", "authority_level":1,
             "version":chunk.get("version"), "topic":chunk.get("topic"), "chunk_id":chunk.get("id"), "approval_status":"Program approved"} for chunk in selected.values()]


def retrieve(attendance, source=None, target=None):
    def manual(reason, evidence=None, interpretation=None):
        return PolicyResult("manual_review", None, evidence or [], interpretation or {}, reason)

    try:
        date.fromisoformat(attendance.attendance_date)
        valid = (bool(re.fullmatch(r"[A-Z]{2,6}\d{4}[A-Z]?", attendance.course_code.upper()))
                 and type(attendance.session_number) is int and attendance.session_number > 0
                 and type(attendance.cumulative_absences) is int
                 and 0 <= attendance.cumulative_absences <= attendance.session_number
                 and bool(re.fullmatch(r"L\d+", attendance.section.upper()))
                 and (attendance.course_session_count is None or
                      type(attendance.course_session_count) is int
                      and attendance.course_session_count >= attendance.session_number))
    except (TypeError, ValueError, AttributeError):
        valid = False
    if not valid:
        return manual("Attendance input is incomplete or internally inconsistent.")

    try:
        index = load_index(source, target)
        policy = [chunk for chunk in index["chunks"] if chunk["kind"] == "policy"]
    except (OSError, ValueError, TypeError, KeyError, ParseError, BadZipFile) as error:
        return manual(f"Policy evidence unavailable. {error}")

    count, status = attendance.cumulative_absences, str(attendance.current_attendance_status or "").strip().casefold()
    query = f"Absent for {count} sessions attendance policy withdrawal threshold " \
            "course instructor stricter notification supporting documents"
    ranked = search(index, query)
    matches = [chunk for chunk in ranked if chunk["kind"] == "template" and chunk["threshold"] == count]
    threshold_clauses = [chunk for chunk in policy if THRESHOLD.search(chunk["excerpt"])
                         or re.search(r"withdraw\w*|transcript", chunk["excerpt"], re.I)]
    conditions = [chunk for chunk in policy if chunk.get("topic") in {"scheduled", "notice", "course_discretion"}]
    evidence = references(index, matches+threshold_clauses+conditions)
    thresholds = set(THRESHOLD.findall("\n".join(c["excerpt"] for c in index["chunks"])))
    if (len(thresholds) != 1 or len(matches) > 1 or len(threshold_clauses) != 1
            or not threshold_clauses or not WITHDRAWAL.search(threshold_clauses[0]["excerpt"])):
        return manual("The source does not establish a single consistent threshold and template.", evidence)
    limit, sessions = map(int, next(iter(thresholds)))
    interpretation = {
        "withdrawal_threshold": {"more_than_absences": limit, "out_of_sessions": sessions},
        "course_length_confirmed": attendance.course_session_count == sessions,
        "course_policy_may_be_stricter": any(c.get("topic") == "course_discretion" for c in conditions),
        "student_response_required_by_template": False,
    }

    if attendance.exception_reported or status not in {"present", "absent"}:
        extra = [c for c in policy if c.get("topic") in {"notice", "late", "departure", "unregistered"}]
        return manual("The reported status or exception needs a staff decision.", references(index, matches+threshold_clauses+conditions+extra), interpretation)
    if status == "present":
        return PolicyResult("no_email_required", None, evidence, interpretation)
    if count == 0:
        return manual("An absent session is inconsistent with zero cumulative absences.", evidence, interpretation)
    if count > limit:
        return manual("No email template covers this count. Staff must verify course length and applicable withdrawal rules.", evidence, interpretation)
    if len(matches) != 1:
        return manual("The source does not provide an applicable email template.", evidence, interpretation)

    template = matches[0]
    subject = next((line for line in template["excerpt"].splitlines() if line.startswith("Subject:")), "")
    if not re.search(rf"Absent for {count}\s+Session", subject, re.I):
        return manual("The template heading and subject are inconsistent.", evidence, interpretation)
    is_warning = bool(re.match(r"Subject:\s*WARNING:", subject, re.I))
    if is_warning != (count == limit):
        return manual("The template severity does not agree with the source threshold.", evidence, interpretation)
    if is_warning and attendance.course_session_count not in (None, sessions):
        return manual("The warning template refers to a different course length. Check the course-specific policy.", evidence, interpretation)
    return PolicyResult("generate_email", "formal_warning" if is_warning else f"absence_reminder_{count}",
                        evidence, interpretation)
