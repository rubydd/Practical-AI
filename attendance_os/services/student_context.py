"""Read-only student lookup in course Master Excel workbooks."""
from datetime import date

from openpyxl import load_workbook

from .attendance import class_col_letters, section_sheets
from .database import records
from .parser import norm_id
from .transfers import details

MARKS = {"Y": "Present", "N": "Absent", "T": "Present"}


def roster_rows(book, course):
    for section, sheet in section_sheets(book, course).items():
        for row in sheet.iter_rows(min_row=9, max_col=15, values_only=True):
            sid = norm_id(row[1])
            if sid:
                yield section, sheet, sid, str(row[2] or row[3] or "Student"), row


def search_students(stores, query, limit=20):
    terms = query.casefold().split()
    results = {}
    for store in stores:
        book = load_workbook(store.master, read_only=True, data_only=True)
        try:
            for section, _, sid, name, _ in roster_rows(book, store.course):
                if not all(term in f"{sid} {name}".casefold() for term in terms):
                    continue
                key = (store.semester, store.course, sid)
                if key not in results and len(results) >= limit:
                    continue
                item = results.setdefault(key, {"student_id": sid, "name": name, "course": store.course,
                                                "semester": store.semester, "sections": []})
                if section not in item["sections"]:
                    item["sections"].append(section)
        finally:
            book.close()
    return list(results.values())


def student_context(store, student_id):
    if not store.master.is_file():
        return None
    book = load_workbook(store.master, read_only=True, data_only=True)
    try:
        matches = [(section, sheet, name, row) for section, sheet, sid, name, row
                   in roster_rows(book, store.course) if sid == student_id]
        if not matches:
            return None
        imports = {(item["section"], item["session"]): item for item in records(book)}
        history, notices, by_session = [], [], {}
        transfer_by_session = {r["session"]: r for r in details(book) if r["student_id"] == student_id}
        for section, sheet, _, row in matches:
            schedule = next(sheet.iter_rows(min_row=4, max_row=4, min_col=7, max_col=6+len(class_col_letters(sheet)), values_only=True))
            for session in range(1, len(class_col_letters(sheet)) + 1):
                mark = MARKS.get(row[5+session], "Not Recorded")
                event = imports.get((section, session))
                transfer = transfer_by_session.get(session)
                if transfer and transfer["home"] == section:
                    event = imports.get((transfer["target"], session)) or event
                scheduled = schedule[session-1]
                day = event["date"] if event else scheduled.isoformat()[:10] if isinstance(scheduled, date) else None
                day = transfer["date"] if transfer and transfer["date"] else day
                history.append({"section": section, "session": session, "date": day, "status": mark,
                                **({"transfer_status": transfer["status"], "target_section": transfer["target"]} if transfer else {})})
                if mark != "Not Recorded":
                    by_session.setdefault(session, set()).add(mark)
                if mark == "Absent" and event:
                    notices.append({
                        "id": f'{store.semester}:{store.course}:{section}:{session}:{student_id}',
                        "legacy_id": f'{event["id"]}:{student_id}', "section": section,
                        "session": session, "date": day,
                    })
        conflicts = [session for session, statuses in by_session.items() if len(statuses) > 1]
        return {
            "student_id": student_id, "name": matches[0][2], "course": store.course,
            "semester": store.semester, "sections": [section for section, *_ in matches],
            "attendance": history, "absences": sum(statuses == {"Absent"} for statuses in by_session.values()),
            "conflicting_sessions": sorted(conflicts), "notifications": notices,
        }
    finally:
        book.close()
