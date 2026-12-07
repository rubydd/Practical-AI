"""Parse one school card-reader export, using the Phase 2 column contract."""
import re
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO

from openpyxl import load_workbook

COURSE = "ISOM5460"
SEMESTER = "2026-27 Fall-1 (MSBA)"
CARD_SHEET_NAME = "Attendance Raw Data"
COURSE_PATTERN = r"[A-Z]{2,6}\s*\d{4}[A-Z]?"
SEMESTER_PATTERN = re.compile(
    r"(?<!\d)(\d{4})[\s_/-]*?(\d{4}|\d{2})[\s_-]+(Fall|Winter|Spring|Summer)"
    r"(?:[\s_-]*([12])(?!\d))?(?![A-Za-z0-9])", re.I
)


def semester_labels(value):
    for match in SEMESTER_PATTERN.finditer(str(value)):
        year, next_year, term, part = match.groups()
        expected = str(int(year) + 1)
        if next_year == expected or next_year == expected[-2:]:
            yield f"{year}-{expected[-2:]} {term.title()}{'-' + part if part else ''} (MSBA)"


def normalize_semester(value):
    labels = set(semester_labels(value))
    if len(labels) != 1:
        raise ValueError("Enter a semester such as 2026-27 Fall-1 (MSBA).")
    return labels.pop()



@dataclass(frozen=True)
class Student:
    id: str
    name: str
    email: str
    present: bool


@dataclass(frozen=True)
class Attendance:
    semester: str
    course: str
    event_id: str
    session: int
    section: str
    date: date
    students: tuple[Student, ...]
    warnings: tuple[str, ...]


def norm_id(value):
    """Normalize IDs represented as integer-valued Excel numbers or text."""
    text = str(value if value is not None else "").strip()
    return text[:-2] if text.endswith(".0") else text


def parse_event_datetime(value):
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    # The school export uses day/month/year.
    for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError("Expected a valid date and time.")


def read_card_reader(content):
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
    except Exception as error:
        raise ValueError("The upload is not a readable .xlsx workbook.") from error

    try:
        if CARD_SHEET_NAME not in workbook:
            raise ValueError("The workbook needs an Attendance Raw Data sheet.")
        rows = workbook[CARD_SHEET_NAME].iter_rows(max_col=19, values_only=True)
        header = next(rows, ())
        expected = {0: "Event Start At", 1: "Event End At", 2: "Event Group", 3: "Event ID", 5: "Event Name", 6: "Session Number", 11: "Student ID",
                    12: "Name", 13: "Email", 17: "Attendance Status", 18: "Check-in at"}
        for col, label in expected.items():
            actual = str(header[col] or "").strip().casefold() if len(header) > col else ""
            accepted = {label.casefold()}
            if col == 18:
                accepted.add("check-in")
            if col in (12, 13):
                accepted.add("student " + label.casefold())
            if actual not in accepted:
                raise ValueError(f"Check the school export headers. Expected {label}.")
        students, warnings = {}, []
        event = None
        for number, row in enumerate(rows, start=2):
            if not any(value is not None for value in row):
                continue
            if number > 10001:
                raise ValueError("This upload exceeds 10,000 attendance rows.")
            name = str(row[5] or "").strip()
            semester = normalize_semester(row[2])
            match = re.search(rf"\b({COURSE_PATTERN})\s*[-–]\s*(L[123])\b", name, re.I)
            if not match:
                raise ValueError(f"Row {number}: Event Name must identify the course and section L1, L2 or L3.")
            course, section = re.sub(r"\s+", "", match[1]).upper(), match[2].upper()
            session = norm_id(row[6])
            if not re.fullmatch(r"[1-7]", session):
                raise ValueError(f"Row {number} must contain a session number from 1 to 7.")
            event_id = norm_id(row[3])
            if not event_id:
                raise ValueError(f"Row {number} has no Event ID in column D.")
            try:
                start = parse_event_datetime(row[0])
                end = parse_event_datetime(row[1]) if row[1] not in (None, "") else None
            except ValueError as error:
                raise ValueError(f"Row {number}: invalid event date or time in column A or B.") from error
            if end and end < start:
                raise ValueError(f"Row {number}: the event ends before it starts.")
            current = (semester, course, event_id, int(session), section, start, end, name)
            if event is not None and event != current:
                raise ValueError("Upload one event, session and section per file.")
            event = current
            sid = norm_id(row[11])
            if not sid:
                raise ValueError(f"Row {number} has no Student ID in column L. Use a complete export.")
            if sid in students:
                raise ValueError(f"Row {number} repeats a Student ID. Check the export.")
            checkin = row[18]
            present = checkin is not None and str(checkin).strip() != ""
            if present:
                try:
                    checkin_date = parse_event_datetime(checkin).date()
                except ValueError as error:
                    raise ValueError(f"Row {number}: invalid check-in timestamp in column S.") from error
                if checkin_date != start.date():
                    raise ValueError(f"Row {number}: check-in date differs from Event Start At.")
            status = str(row[17] or "").strip()
            expected_status = "present" if present else "absent"
            if status.casefold() != expected_status:
                message = f"Row {number}: status {status or '(blank)'} with {'a' if present else 'no'} check-in."
                if status.casefold() in {"present", "absent"}:
                    raise ValueError(message + " Resolve the conflict before importing.")
                warnings.append(message)
            students[sid] = Student(sid, str(row[12] or "").strip(), str(row[13] or "").strip(), present)
        if not students:
            raise ValueError("The export has no student records.")
        semester, course, event_id, session, section, start, _, _ = event
        return Attendance(semester, course, event_id, session, section, start.date(),
                          tuple(students.values()), tuple(warnings))
    finally:
        workbook.close()
