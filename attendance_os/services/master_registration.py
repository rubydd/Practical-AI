"""Validate and register an uploaded school-format master workbook."""
import re
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO

from openpyxl import load_workbook

from .attendance import SECTIONS, class_col_letters, absence_col, course_attendance, section_sheets
from .database import FIELDS, REGISTER, atomic_write, records
from .transfers import APPROVALS, DETAILS
from .parser import COURSE_PATTERN, norm_id, normalize_semester, semester_labels


class SemesterRequired(ValueError):
    pass


class MasterExists(Exception):
    def __init__(self, store, revision):
        self.course = store.course
        self.semester = store.semester
        self.revision = revision


def register_master(content, filename, supplied_semester, store_for, replace_revision=None, target_course=None):
    try:
        book = load_workbook(BytesIO(content))
    except Exception as error:
        raise ValueError("Choose a readable Master Excel workbook (.xlsx).") from error

    try:
        if APPROVALS in book or DETAILS in book:
            raise ValueError("This workbook contains system-managed transfer records. Restore its complete course backup instead of registering it as a new roster.")
        headers = [filename, book.properties.title or "", book.properties.subject or ""]
        section_headers = []
        for sheet in book:
            if sheet.title == REGISTER or sheet["B8"].value != "Student ID":
                continue
            section_headers.extend([sheet.title, str(sheet["A3"].value or "")])
            headers.extend(str(value or "") for row in sheet.iter_rows(
                max_row=7, max_col=15, values_only=True
            ) for value in row)
        course_pattern = rf"(?<![A-Z0-9])({COURSE_PATTERN})(?![A-Z0-9])"
        courses = {re.sub(r"\s+", "", match).upper()
                   for header in section_headers for match in re.findall(course_pattern, header, re.I)}
        if not courses:
            courses = {re.sub(r"\s+", "", match).upper()
                       for match in re.findall(course_pattern, filename, re.I)}
        if len(courses) != 1:
            raise ValueError("The master must identify one course code in its worksheet names, course header, or filename.")
        course = courses.pop()
        if target_course and course != target_course:
            raise ValueError(f"Choose a master for {target_course}. This workbook identifies {course}.")
        semesters = {label for header in headers for label in semester_labels(header)}
        if len(semesters) > 1:
            raise ValueError("The master identifies multiple semesters. Check its filename and headers.")
        semester = next(iter(semesters), None)
        if supplied_semester:
            entered = normalize_semester(supplied_semester)
            if semester and entered != semester:
                raise ValueError(f"The workbook identifies {semester}. The entered semester does not match.")
            semester = entered
        if not semester:
            raise SemesterRequired(f"Enter the semester for {course}. It could not be read from the workbook.")

        sheets = section_sheets(book, course)
        if not sheets:
            raise ValueError("The master needs at least one L1, L2, or L3 roster sheet with Student ID in B8.")
        session_counts = {len(class_col_letters(sheet)) for sheet in sheets.values()}
        if len(session_counts) != 1:
            raise ValueError("All sections in a course must use the same seven- or eight-session layout.")
        count = session_counts.pop()
        for section, sheet in sheets.items():
            letters = class_col_letters(sheet)
            if [sheet[f"{letter}5"].value for letter in letters] != [f"Class {n}" for n in range(1, count+1)]:
                raise ValueError(f"{section} must have Class 1–{count} headers starting at G5.")
            if str(sheet[f"{absence_col(sheet)}4"].value or "").strip().casefold() != "number of absences":
                raise ValueError(f"{section} must have Number of Absences after the last session.")
            ids = set()
            for row in sheet.iter_rows(min_row=9, max_col=5, values_only=True):
                sid = norm_id(row[1])
                if not sid and row[2]:
                    raise ValueError(f"{section} has a student row without a Student ID.")
                if sid:
                    if sid in ids:
                        raise ValueError(f"{section} contains a duplicate Student ID.")
                    ids.add(sid)
        students = course_attendance(book, course)
        if not students:
            raise ValueError("The master has no student roster. Add the student IDs before registering it.")

        has_register = REGISTER in book
        if has_register:
            register = book[REGISTER]
            header = tuple(cell.value for cell in register[1])
            if header != FIELDS:
                raise ValueError("The existing import log does not match the supported schema.")
            slots = set()
            for item in records(book):
                slot = (item["session"], item["section"])
                if (item["course"] != course or slot in slots or item["section"] not in sheets
                    or item["session"] not in range(1, count+1)
                    or not re.fullmatch(r"[a-f0-9]{64}", str(item["id"]))):
                    raise ValueError("The existing import log contains an invalid or duplicate import.")
                if not isinstance(item["date"], str):
                    raise ValueError("The import log needs attendance dates in YYYY-MM-DD format.")
                date.fromisoformat(item["date"])
                slots.add(slot)
        else:
            register = book.create_sheet(REGISTER)
            register.sheet_state = "hidden"
            register.append(FIELDS)

        store = store_for(semester, course)
        with store.lock:
            replacing = store.has_master_source()
            if replacing:
                store._ensure_master()
                revision = sha256(store.master.read_bytes()).hexdigest()
                if replace_revision != revision:
                    raise MasterExists(store, revision)
            elif replace_revision:
                raise ValueError("The previous master was removed. Choose the workbook again to add it.")
            writer = (lambda path: path.write_bytes(content)) if has_register else book.save
            if replacing:
                # Validate and save the new workbook before moving any active files.
                with TemporaryDirectory(dir=store.directory) as stage:
                    prepared = Path(stage) / store.course
                    prepared.mkdir()
                    writer(prepared / store.master.name)
                    backup = store.archive_course()
                    try:
                        prepared.rename(store.course_dir)
                    except OSError:
                        backup.rename(store.course_dir)
                        raise
            else:
                store.course_dir.mkdir(parents=True, exist_ok=True)
                atomic_write(store.master, writer)
        return {"semester": semester, "course": course, "students": len(students),
                "sections": [section for section in SECTIONS if section in sheets], "replaced": replacing}
    finally:
        book.close()
