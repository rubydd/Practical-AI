"""Workbook update adapted from the team's attendance_fill.py."""
import re
from datetime import datetime

from openpyxl.utils import column_index_from_string, get_column_letter

from .parser import COURSE, norm_id

MASTER_DATE_ROW = 4
MASTER_CLASS_ROW = 5
MASTER_HEADER_ROW = 8
MASTER_FIRST_CLASS_COL = "G"
MASTER_LAST_CLASS_COL = "M"
MASTER_ABSENCE_COL = "N"
SECTIONS = ("L1", "L2", "L3")


def class_col_letters(sheet=None):
    start = column_index_from_string(MASTER_FIRST_CLASS_COL)
    end = column_index_from_string("N" if sheet is not None and sheet["N5"].value == "Class 8" else MASTER_LAST_CLASS_COL)
    return [get_column_letter(i) for i in range(start, end + 1)]


def absence_col(sheet):
    return "O" if len(class_col_letters(sheet)) == 8 else MASTER_ABSENCE_COL


def section_sheets(workbook, course):
    sheets = {}
    for sheet in workbook:
        title = re.sub("[^A-Z0-9]", "", sheet.title.upper())
        for section in SECTIONS:
            if title in (course + section, section) and sheet["B8"].value == "Student ID":
                if section in sheets:
                    raise ValueError(f"The master contains multiple roster sheets for {course} {section}.")
                sheets[section] = sheet
    return sheets


def find_session_sheet(workbook, section, course=COURSE):
    sheet = section_sheets(workbook, course).get(section)
    if sheet is None:
        raise ValueError(f"The master does not have a roster sheet for {course} {section}.")
    return sheet


def apply_attendance(workbook, attendance, previous=None, exclude_ids=()):
    sheet = find_session_sheet(workbook, attendance.section, attendance.course)
    letters = class_col_letters(sheet)
    if attendance.session not in range(1, len(letters)+1):
        raise ValueError("This Master does not contain the selected session.")
    col = letters[attendance.session - 1]
    if sheet[f"{col}{MASTER_CLASS_ROW}"].value != f"Class {attendance.session}":
        raise ValueError("The master does not have the expected class column.")
    roster = {}
    for row in range(MASTER_HEADER_ROW + 1, sheet.max_row + 1):
        sid = norm_id(sheet.cell(row, 2).value)
        if sid:
            if sid in roster:
                raise ValueError(f"The master contains a duplicate Student ID in {attendance.section}.")
            roster[sid] = row
    missing = sum(student.id not in roster and student.id not in exclude_ids for student in attendance.students)
    if missing:
        raise ValueError(f"{missing} Student ID(s) are missing from the {attendance.section} master roster. Update the approved roster first.")

    date_cell = sheet[f"{col}{MASTER_DATE_ROW}"]
    saved_date = date_cell.value.date() if isinstance(date_cell.value, datetime) else date_cell.value
    expected_date = previous.date if previous else attendance.date
    if saved_date is not None and saved_date != expected_date:
        raise ValueError("The event date conflicts with the existing master session date.")

    old_marks = {student.id: "Y" if student.present else "N" for student in previous.students if student.id not in exclude_ids} if previous else {}
    new_marks = {student.id: "Y" if student.present else "N" for student in attendance.students if student.id not in exclude_ids}
    if saved_date != attendance.date:
        date_cell.value = datetime.combine(attendance.date, datetime.min.time())
    for sid in old_marks.keys() | new_marks.keys():
        if sid not in roster:
            raise ValueError("A student from the previous upload is missing from the master roster.")
        row = roster[sid]
        cell = sheet[f"{col}{row}"]
        mark = new_marks.get(sid)
        allowed = (old_marks[sid],) if sid in old_marks else (None, "", mark)
        if cell.value not in allowed or cell.data_type == "f":
            raise ValueError(f"An existing attendance mark conflicts at {cell.coordinate}. Review the master first.")
        cell.value = mark
        total = sheet[f"{absence_col(sheet)}{row}"]
        if total.data_type != "f":
            total.value = sum(sheet[f"{letter}{row}"].value == "N" for letter in letters)


def course_attendance(workbook, course=COURSE):
    students = {}
    for section, sheet in section_sheets(workbook, course).items():
        for row in sheet.iter_rows(min_row=9, max_col=15, values_only=True):
            sid = norm_id(row[1])
            if not sid:
                continue
            student = students.setdefault(sid, {"id": sid, "name": row[2] or "",
                                               "sections": [], "marks": {}, "section_marks": {}})
            if section not in student["sections"]:
                student["sections"].append(section)
            marks = {i: {"Y": "Present", "N": "Absent", "T": "Present"}[mark]
                     for i, mark in enumerate(row[6:6+len(class_col_letters(sheet))], 1) if mark in ("Y", "N", "T")}
            student["section_marks"][section] = marks
            # Merge only after all sections have been examined.
    for student in students.values():
        by_session = {}
        for marks in student["section_marks"].values():
            for session, mark in marks.items():
                by_session.setdefault(session, set()).add(mark)
        student["conflicting_sessions"] = sorted(session for session, values in by_session.items() if len(values)>1)
        student["marks"] = {session:next(iter(values)) if len(values)==1 else "Conflict" for session,values in by_session.items()}
        student["absences"] = list(student["marks"].values()).count("Absent")
    return list(students.values())
