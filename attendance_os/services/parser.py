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


def semester_label(year, term):
    return f"{year}-{(year + 1) % 100:02d} {term} (MSBA)"


def semester_options(today):
    # Month-level boundaries for the picker. The workbook can specify its exact term.
    terms = ("Fall-1", "Fall-2", "Spring-1", "Spring-2")
    academic_year = today.year - (today.month < 8)
    if today.month >= 10:
        current = 1
    elif today.month >= 8:
        current = 0
    else:
        current = 2 if today.month < 3 else 3
    return [
        semester_label(academic_year + slot // len(terms), terms[slot % len(terms)])
        for slot in range(current, current + 12)
    ]


def semester_labels(value):
    for match in SEMESTER_PATTERN.finditer(str(value)):
        year, next_year, term, part = match.groups()
        expected = str(int(year) + 1)
        if next_year == expected or next_year == expected[-2:]:
            yield semester_label(int(year), term.title() + ("-" + part if part else ""))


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


class DateFormatConfirmation(ValueError):
    def __init__(self, message, suggested_date):
        super().__init__(message)
        self.suggested_date = suggested_date.isoformat()


def semester_date_plausible(value, semester):
    # Broad calendar guard, not an official HKUST term timetable.
    year = int(semester[:4])
    if ' Fall' in semester:
        return value.year == year and 8 <= value.month <= 12
    return date(year, 8, 1) <= value <= date(year + 1, 8, 31)


def parse_event_datetime(value, date_format='DMY'):
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    prefix = "%m/%d/%Y" if date_format == "MDY" else "%d/%m/%Y"
    for fmt in (prefix + " %H:%M", prefix + " %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError("Expected a valid date and time.")


def read_card_reader(content, date_format=None, archived_date=None):
    if date_format not in (None, "DMY", "MDY"):
        raise ValueError("Invalid date format selection.")
    selected_format = date_format or "DMY"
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
            if event is None:
                candidates = {}
                for fmt in ('DMY', 'MDY'):
                    try:
                        candidates[fmt] = parse_event_datetime(row[0], fmt).date()
                    except ValueError:
                        pass
                if archived_date is not None:
                    matches = [fmt for fmt, day in candidates.items() if day.isoformat() == str(archived_date)]
                    if matches:
                        selected_format = matches[0]
                elif date_format is None:
                    default = candidates.get('DMY')
                    alternate = candidates.get('MDY')
                    if (default is None or not semester_date_plausible(default, semester)) and alternate and semester_date_plausible(alternate, semester):
                        raise DateFormatConfirmation(
                            f"Row {number}, column A: {row[0]!s}. DD/MM/YYYY gives {default or 'invalid'}; MM/DD/YYYY gives {alternate}, which is plausible for {semester}. Confirm MM/DD/YYYY before importing.", alternate)
            def timestamp(col, label):
                try:
                    return parse_event_datetime(row[col], selected_format)
                except ValueError as error:
                    raise ValueError(f"Row {number}, column {label}: invalid timestamp {row[col]!r}; expected {'DD/MM/YYYY' if selected_format == 'DMY' else 'MM/DD/YYYY'} HH:MM, ISO timestamp or Excel datetime.") from error
            start = timestamp(0, 'A (Event Start At)')
            end = timestamp(1, 'B (Event End At)') if row[1] not in (None, '') else None
            if archived_date is None and not semester_date_plausible(start.date(), semester):
                raise ValueError(f"Row {number}, column A: {row[0]!r} interpreted as {start.date()}, outside the broad calendar range for {semester}. Verify the event date and semester.")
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
                checkin_date = timestamp(18, 'S (Check-in at)').date()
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
