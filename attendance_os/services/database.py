"""Persist the master and its upload register as one atomic workbook commit."""
import hashlib
import os
import re
from datetime import date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo
from uuid import uuid4

from filelock import FileLock
from openpyxl import load_workbook

from .attendance import SECTIONS, apply_attendance, class_col_letters, course_attendance, section_sheets
from .email_tasks import absence_tasks
from . import transfers
from .parser import COURSE, SEMESTER, read_card_reader, norm_id

REGISTER = "_Attendance Imports"
FIELDS = ("id", "name", "course", "session", "section", "date", "uploaded", "total", "present", "absent")


def atomic_write(path, write):
    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as temp:
        temporary = Path(temp.name)
    try:
        write(temporary)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def records(book):
    return [dict(zip(FIELDS, row)) for row in book[REGISTER].iter_rows(min_row=2, values_only=True)
            if any(value is not None for value in row)]


def semester_folder(semester):
    return re.sub(r"[^A-Za-z0-9-]+", "_", semester).strip("_")


def safe_filename(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", name, re.I):
        name = "_" + name
    while len(name.encode("utf-8")) > 220:
        name = name[:-6] + name[-5:]
    return name or "attendance.xlsx"


class ReplacementRequired(Exception):
    def __init__(self, existing, previous_tasks):
        self.existing = existing
        self.previous_tasks = previous_tasks


class AttendanceStore:
    def __init__(self, directory, template, semester=SEMESTER, course=COURSE):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.semester = semester
        self.course = course
        self.course_dir = self.course_path(semester, course)
        self.archive_dir = directory / "archived_courses" / semester_folder(semester) / course
        self.master = self.course_dir / f"{course}_Master.xlsx"
        self.template = template if (semester, course) == (SEMESTER, COURSE) else None
        self.legacy_master = directory / "master.xlsx"
        self.legacy_originals = directory / "original_files" / COURSE
        self.lock = FileLock(directory / "master.lock", timeout=10)
        self.initialized = False

    def course_path(self, semester, course):
        return self.directory / "semesters" / semester_folder(semester) / course

    def session_path(self, session):
        return self.course_dir / "sessions" / f"Session_{session:02d}"

    def _archive_candidates(self, row):
        section, session = row["section"], row["session"]
        if section not in SECTIONS or session not in range(1, 9):
            raise ValueError("Invalid section or session in the import register.")
        day = date.fromisoformat(row["date"]).isoformat()
        folder = self.course_dir / "sessions" / f"Session_{session:02d}" / section / day
        name = safe_filename(row["name"])
        return [folder / name, folder / row["id"] / name]

    def original_path(self, row):
        for path in self._archive_candidates(row):
            if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == row["id"]:
                return path
        return None

    def _save_original(self, row, content):
        original, alternate = self._archive_candidates(row)
        for path in (original, alternate):
            if path.exists():
                if path.is_file() and path.read_bytes() == content:
                    return path
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(path, lambda target: target.write_bytes(content))
            return path
        raise ValueError("An original file already occupies the storage path.")

    def has_master_source(self):
        return self.master.is_file() or (self.template is not None and (
            self.legacy_master.is_file() or (self.template.is_file() and not self.archive_dir.exists())
        ))

    def ensure_master(self):
        with self.lock:
            self._ensure_master()

    def _ensure_master(self):
        if self.initialized and self.master.exists():
            return
        if not self.has_master_source():
            raise ValueError(f"Add a Master File for {self.course} in {self.semester} before uploading attendance.")
        if self.template is None:
            self.initialized = True
            return
        self.course_dir.mkdir(parents=True, exist_ok=True)
        if self.legacy_master.is_file() and self.master.is_file():
            if self.legacy_master.read_bytes() != self.master.read_bytes():
                raise ValueError("Two different master workbooks exist. Resolve the migration conflict before importing.")
            self.legacy_master.unlink()
        elif self.legacy_master.is_file():
            self.legacy_master.replace(self.master)
        elif not self.master.exists():
            atomic_write(self.master, lambda path: path.write_bytes(self.template.read_bytes()))

        for session in range(1, 9):
            for section in SECTIONS:
                (self.session_path(session) / section).mkdir(parents=True, exist_ok=True)
        if self.legacy_originals.is_dir():
            with self.master.open("rb") as source:
                book = load_workbook(source, read_only=True)
                try:
                    prior = {row["id"]: row for row in records(book)}
                finally:
                    book.close()
            for path in self.legacy_originals.glob("*.xlsx"):
                content = path.read_bytes()
                digest = hashlib.sha256(content).hexdigest()
                row = prior.get(digest)
                if row is None:
                    continue  # Preserve unregistered originals for manual recovery.
                self._save_original(row, content)
                path.unlink()
        self.initialized = True

    def archive_course(self):
        # Caller holds the master lock and has initialized the active master.
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        destination = self.archive_dir / uuid4().hex
        self.course_dir.rename(destination)
        return destination

    def snapshot(self):
        with self.lock:
            self._ensure_master()
            return self._snapshot()

    def _snapshot(self, *, include_originals=True):
        with self.master.open("rb") as source:
            book = load_workbook(source, read_only=True, data_only=True)
            try:
                files = records(book)
                students = course_attendance(book, self.course)
                transfer_details = transfers.details(book)
                transfer_approvals = transfers.approvals(book)
                registered_sections = section_sheets(book, self.course)
                session_count = max((len(class_col_letters(sheet)) for sheet in registered_sections.values()), default=7)
            finally:
                book.close()
        for row in files if include_originals else []:
            original = self.original_path(row)
            attendance = read_card_reader(original.read_bytes(), archived_date=row["date"]) if original else None
            row.update(semester=self.semester, event_id=attendance.event_id if attendance else None,
                       original_available=original is not None)
        sessions = []
        for session in range(1, session_count + 1):
            by_section = {row["section"]: row for row in files if row["session"] == session}
            sections = []
            for section in SECTIONS:
                if section not in registered_sections:
                    continue
                roster = [student for student in students if section in student["sections"]]
                recorded = sum(session in student["section_marks"].get(section, {}) for student in roster)
                sections.append({"name": section, "upload": by_section.get(section),
                                 "registered_students": len(roster), "recorded_students": recorded,
                                 "unrecorded_students": len(roster) - recorded})
            sessions.append({"number": session, "recorded_sections": len(by_section),
                             "sections": sections})
        course = {"code": self.course, "sessions": sessions, "students": students,
                  "transfers": transfer_details, "transfer_history": transfer_approvals}
        return {"files": files, "students": students, "semesters": [{"name": self.semester, "courses": [course]}]}

    def email_tasks(self):
        with self.lock:
            self._ensure_master()
            book = load_workbook(self.master, read_only=True, data_only=True)
            try:
                return absence_tasks(book, records(book), self.semester, self.course)
            finally:
                book.close()

    def _read_original(self, event):
        path = self.original_path(event)
        return read_card_reader(path.read_bytes(), archived_date=event["date"]) if path else None

    def record_transfer(self, student_id, target, sessions, note, action):
        with self.lock:
            self._ensure_master()
            book = load_workbook(self.master)
            try:
                transfers.record_approval(book, self.course, student_id, target, sessions, note, action)
                transfers.reconcile(book, self.course, records(book), self._read_original)
                atomic_write(self.master, book.save)
            finally:
                book.close()

    def import_file(self, content, name, replace_id=None, attendance=None):
        attendance = attendance or read_card_reader(content)
        if (attendance.semester, attendance.course) != (self.semester, self.course):
            raise ValueError("The export belongs to a different semester or course.")
        digest = hashlib.sha256(content).hexdigest()
        with self.lock:
            self._ensure_master()
            book = load_workbook(self.master)
            try:
                prior = records(book)
                import_warnings = list(attendance.warnings)
                course_roster = transfers.roster_index(book, self.course)
                native = {sid for sid, matches in course_roster.items()
                          if any(m[0] == attendance.section for m in matches)}
                foreign = {student.id for student in attendance.students if student.id not in native}
                unknown = {sid for sid in foreign if len(course_roster.get(sid, [])) != 1}
                if unknown:
                    raise ValueError(f"{len(unknown)} Student ID(s) are missing from the {attendance.section} master roster or do not have a unique registered section. Update the approved roster first.")
                if foreign:
                    import_warnings.append(f"{len(foreign)} cross-section student(s) recorded separately. Check Transfer Attendance for approval and review status.")
                roster = section_sheets(book, self.course).get(attendance.section)
                if roster is not None:
                    registered = sum(bool(norm_id(row[1])) for row in
                                     roster.iter_rows(min_row=9, max_col=2, values_only=True))
                    included = sum(student.id in native for student in attendance.students)
                    if included < registered:
                        import_warnings.append(f"Partial roster export: {included} of {registered} registered students included. Missing rows were not treated as absences. Check master coverage.")
                def result(item):
                    return {**item, "semester": attendance.semester, "event_id": attendance.event_id,
                            "warnings": import_warnings}

                slot = next((row for row in prior if
                             (row["course"], row["session"], row["section"]) ==
                             (attendance.course, attendance.session, attendance.section)), None)
                previous = None
                if slot:
                    if digest == slot["id"]:
                        if not self.original_path(slot):
                            self._save_original(slot, content)
                        return result(slot), True, False
                    if replace_id != slot["id"]:
                        raise ReplacementRequired(slot, [t for t in absence_tasks(book, prior, self.semester, self.course) if t["session"] == slot["session"]])
                    archive = self.original_path(slot)
                    if not archive:
                        raise ValueError("The previous original file is missing. Restore it before replacing this session.")
                    previous = read_card_reader(archive.read_bytes(), archived_date=slot["date"])
                elif replace_id:
                    raise ValueError("The previous upload could not be confirmed. Select the file again.")

                for row in prior:
                    if row is slot:
                        continue
                    archive = self.original_path(row)
                    if archive and read_card_reader(archive.read_bytes(), archived_date=row["date"]).event_id == attendance.event_id:
                        import_warnings.append(f"Source Event ID {attendance.event_id} is also used by {row['course']} Session {row['session']} ({row['section']}) in {row['name']}. Imported independently as Session {attendance.session} ({attendance.section}); verify the source metadata if needed.")

                # Transfer-managed home marks are derived separately from raw exports.
                managed = {r["student_id"] for r in transfers.details(book)
                           if r["session"] == attendance.session and r["home"] == attendance.section}
                previous_foreign = {s.id for s in previous.students if s.id not in native} if previous else set()
                apply_attendance(book, attendance, previous, exclude_ids=foreign | previous_foreign | managed)
                total = len(attendance.students)
                present = sum(student.present for student in attendance.students)
                item = dict(zip(FIELDS, (
                    digest, name, attendance.course, attendance.session, attendance.section,
                    attendance.date.isoformat(), datetime.now(ZoneInfo("Asia/Hong_Kong")).date().isoformat(),
                    total, present, total - present,
                )))
                register = book[REGISTER]
                if slot:
                    index = next(cell.row for cell in register["A"][1:] if cell.value == slot["id"])
                    for column, value in enumerate(item.values(), 1):
                        register.cell(index, column).value = value
                else:
                    register.append(list(item.values()))
                    index = register.max_row
                register.cell(index, 2).data_type = "s"
                # Publish the original first. It appears in the app only after the workbook commit.
                self._save_original(item, content)
                if foreign or previous_foreign or transfers.details(book) or transfers.active_approvals(book):
                    transfers.reconcile(book, self.course, records(book), self._read_original)
                atomic_write(self.master, book.save)
                return result(item), False, slot is not None
            finally:
                book.close()
