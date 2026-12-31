"""Session-scoped approvals and derived cross-section attendance in the master.

The visible approval register is append-only. Derived records are rebuilt from
committed original exports; only the registered roster receives effective marks.
"""
from datetime import datetime, timezone
from .attendance import class_col_letters, absence_col, section_sheets
from .parser import norm_id

APPROVALS = "Transfer Approvals"
DETAILS = "Transfer Attendance"
APPROVAL_FIELDS = ("student_id", "home", "session", "target", "action", "note", "recorded_at")
DETAIL_FIELDS = ("student_id", "name", "home", "session", "target", "status", "effective",
                 "home_mark", "target_mark", "home_source", "target_source", "date",
                 "approval_at", "foreign_evidence")


def sheet_records(book, name, fields):
    if name not in book:
        return []
    sheet = book[name]
    if tuple(next(sheet.iter_rows(max_row=1, values_only=True))) != fields:
        raise ValueError(f"Invalid {name} schema.")
    return [dict(zip(fields, row)) for row in sheet.iter_rows(min_row=2, values_only=True) if row[0] is not None]


def details(book):
    return sheet_records(book, DETAILS, DETAIL_FIELDS)


def approvals(book):
    return sheet_records(book, APPROVALS, APPROVAL_FIELDS)


def active_approvals(book):
    active = {}
    for event in approvals(book):
        key = (event["student_id"], event["session"])
        if event["action"] == "approve":
            active[key] = event
        else:
            active.pop(key, None)
    return active


def roster_index(book, course):
    result = {}
    for section, sheet in section_sheets(book, course).items():
        for row in sheet.iter_rows(min_row=9, max_col=5):
            sid = norm_id(row[1].value)
            if sid:
                result.setdefault(sid, []).append((section, sheet, row[1].row, str(row[2].value or row[3].value or "")))
    return result


def write_row(sheet, values):
    sheet.append(list(values))
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"


def ensure_sheet(book, name, fields):
    if name not in book:
        sheet = book.create_sheet(name)
        sheet.append(fields)
        sheet.freeze_panes = "A2"
        for cell in sheet[1]:
            from openpyxl.styles import Font
            cell.font = Font(bold=True)
        return sheet
    sheet_records(book, name, fields)
    return book[name]


def record_approval(book, course, student_id, target, sessions, note, action="approve"):
    if not isinstance(student_id, str) or not isinstance(target, str) or not isinstance(note, str):
        raise ValueError("Choose a student, target section and approval reference.")
    if not 1 <= len(note.strip()) <= 1000:
        raise ValueError("Enter an approval or cancellation reference (1–1,000 characters).")
    if (not isinstance(sessions, list) or not sessions or
        any(type(n) is not int or n not in range(1, 9) for n in sessions)
        or len(set(sessions)) != len(sessions)):
        raise ValueError("Choose unique supported sessions.")
    if action not in ("approve", "cancel"):
        raise ValueError("Invalid transfer action.")
    matches = roster_index(book, course).get(student_id, [])
    if len(matches) != 1:
        raise ValueError("The student needs exactly one registered section.")
    home, home_sheet, _, _ = matches[0]
    if any(n > len(class_col_letters(home_sheet)) for n in sessions):
        raise ValueError("The Master does not contain the selected session.")
    if target == home or target not in section_sheets(book, course):
        raise ValueError("Choose another registered section in the same course.")
    active = active_approvals(book)
    for session in sessions:
        old = active.get((student_id, session))
        if action == "approve" and old:
            raise ValueError(f"Session {session} already has an active approval. Cancel it before changing sections.")
        if action == "cancel" and (not old or old["target"] != target):
            raise ValueError(f"Session {session} does not have that active approval.")
    ledger = ensure_sheet(book, APPROVALS, APPROVAL_FIELDS)
    timestamp = datetime.now(timezone.utc).isoformat()
    for session in sorted(sessions):
        write_row(ledger, (student_id, home, session, target, action, note.strip(), timestamp))


def reconcile(book, course, imports, load_export):
    """Rebuild effective attendance only for transfer-managed student/session keys."""
    import json
    old = {(r["student_id"], r["session"]): r for r in details(book)}
    active = active_approvals(book)
    roster = roster_index(book, course)
    slots = {(r["section"], r["session"]): r for r in imports}
    raw = {}
    foreign = {}
    # For an ordinary course with no transfer evidence, the caller can skip
    # reconciliation entirely. For managed courses, missing originals fail closed.
    for slot, event in slots.items():
        export = load_export(event)
        if export is None:
            raise ValueError("A source export is missing. Restore the original before changing transfer attendance.")
        raw[slot] = {s.id: "Y" if s.present else "N" for s in export.students}
        for sid, mark in raw[slot].items():
            matches = roster.get(sid, [])
            if len(matches) == 1 and matches[0][0] != slot[0]:
                foreign.setdefault((sid, slot[1]), {})[slot[0]] = mark
    output = []
    for key in sorted(set(old) | set(active) | set(foreign)):
        sid, session = key
        matches = roster.get(sid, [])
        if len(matches) != 1:
            raise ValueError("A transfer student no longer has exactly one registered section.")
        home, sheet, row, name = matches[0]
        home_event = slots.get((home, session), {})
        home_mark = raw.get((home, session), {}).get(sid)
        prior = old.get(key)
        cell = sheet[f"{class_col_letters(sheet)[session-1]}{row}"]
        expected = prior["effective"] if prior else home_mark
        if cell.value not in (expected, None, "") or (expected and cell.value != expected):
            raise ValueError("An existing Master mark conflicts with transfer evidence. Review the source workbook first.")
        if key not in active and key not in foreign:
            cell.value = home_mark
        else:
            approval = active.get(key)
            observations = foreign.get(key, {})
            target = approval["target"] if approval else ", ".join(sorted(observations))
            target_event = slots.get((target, session), {})
            target_mark = observations.get(target)
            unexpected = {s:m for s,m in observations.items() if not approval or s != target}
            if unexpected:
                status, effective = "Needs Review — unapproved cross-section record", "Y" if home_mark == "Y" else None
            elif target_mark == "Y":
                status, effective = "Attended via Transfer", "T"
            elif home_mark == "Y":
                status, effective = "Attended in Registered Section", "Y"
            elif not target_event:
                status, effective = "Waiting for Target Export", None
            elif target_mark == "N" and not home_event:
                status, effective = "Waiting for Registered Section Export", None
            elif target_mark == "N":
                status, effective = "Absent", "N"
            else:
                status, effective = "Needs Review — student missing from target export", None
            cell.value = effective
            evidence = json.dumps([{"section": s, "mark": m, "source_id": slots[(s,session)]["id"],
                                    "date": slots[(s,session)]["date"]}
                                   for s,m in sorted(observations.items())], sort_keys=True)
            day = target_event.get("date") or home_event.get("date") or next(
                (slots[(s,session)]["date"] for s in sorted(observations)), None)
            output.append(dict(zip(DETAIL_FIELDS, (sid, name, home, session, target, status, effective,
                home_mark, target_mark, home_event.get("id"), target_event.get("id"), day,
                approval["recorded_at"] if approval else None, evidence))))
        total = sheet[f"{absence_col(sheet)}{row}"]
        if total.data_type != "f":
            total.value = sum(sheet[f"{letter}{row}"].value == "N" for letter in class_col_letters(sheet))
    if output or DETAILS in book:
        sheet = ensure_sheet(book, DETAILS, DETAIL_FIELDS)
        if sheet.max_row > 1:
            sheet.delete_rows(2, sheet.max_row-1)
        for item in output:
            write_row(sheet, (item[k] for k in DETAIL_FIELDS))
