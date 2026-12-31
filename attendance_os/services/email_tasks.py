"""Build reviewable email tasks from committed attendance and roster contacts."""
from .attendance import section_sheets, course_attendance, class_col_letters
from .parser import COURSE, SEMESTER, norm_id
from .transfers import details


def absence_tasks(workbook, imports, semester=SEMESTER, course=COURSE):
    tasks = []
    sources = {(event["section"], event["session"]): event for event in imports}
    transfer_rows = details(workbook)
    transfers = {(item["student_id"], item["session"]): item for item in transfer_rows}
    aggregate = {student["id"]: student for student in course_attendance(workbook, course)}
    for section, sheet in section_sheets(workbook, course).items():
        for row in sheet.iter_rows(min_row=9, max_col=15, values_only=True):
            student_id = norm_id(row[1])
            if not student_id:
                continue
            verified = aggregate[student_id]
            total = verified["absences"]
            related = {n: item for (sid, n), item in transfers.items() if sid == student_id and item["home"] == section}
            for session, mark in enumerate(row[6:6+len(class_col_letters(sheet))], 1):
                transfer = related.get(session)
                needs_review = transfer and transfer["status"].startswith("Needs Review")
                if mark != "N" and not needs_review:
                    continue
                event = sources.get((section, session))
                if transfer:
                    # Transfer evidence may be the only source of this session.
                    event = sources.get((transfer["target"], session)) or event
                    if not event and transfer["date"]:
                        event = {"id": transfer["target_source"] or transfer["home_source"] or "transfer",
                                 "date": transfer["date"], "course": course}
                if not event:
                    continue
                evidence = [
                    {"section": registered, "session": number,
                     "mark": verified["section_marks"].get(registered, {}).get(number),
                     "source_id": sources.get((registered, number), {}).get("id"),
                     "date": sources.get((registered, number), {}).get("date")}
                    for registered in sorted(verified["sections"])
                    for number in range(1, session + 1)
                ]
                # Transfer approvals, observed marks and both source files are
                # part of the audit fingerprint, including earlier pending cases.
                evidence.extend({"transfer": {k:v for k,v in item.items() if k not in ("name","student_id")}} for n, item in sorted(related.items()) if n <= session)
                unresolved = [n for n, item in related.items() if n <= session and
                              (item["status"].startswith("Needs Review") or item["status"].startswith("Waiting"))]
                task = {
                    "id": f'{semester}:{event["course"]}:{section}:{session}:{student_id}',
                    "legacyId": f'{event["id"]}:{student_id}',
                    "studentId": student_id, "name": str(row[2] or row[3] or ""),
                    "email": str(row[4] or "").strip(), "course": event["course"], "semester": semester,
                    "section": section, "session": session, "date": transfer["date"] if transfer and transfer["date"] else event["date"],
                    "count": sum(mark == "Absent" for number, mark in verified["marks"].items() if number <= session),
                    "attendance_conflicts": sorted(set(n for n in verified["conflicting_sessions"] if n <= session) | set(unresolved)),
                    "total": total, "review_evidence": evidence,
                }
                if transfer and transfer["status"]=="Absent":
                    task["attendance_section"] = transfer["target"]
                if unresolved:
                    task["data_review_reason"] = transfer["status"] if needs_review else "An earlier transfer session is awaiting evidence. Verify before sending."
                tasks.append(task)
    # A student can appear in multiple section rosters. Do not generate duplicates.
    unique = {}
    for task in tasks:
        key = (task["studentId"], task["session"])
        if key in unique:
            prior = unique[key]
            if task["session"] not in prior["attendance_conflicts"]:
                prior["attendance_conflicts"].append(task["session"])
            prior["data_review_reason"] = "Multiple section records exist for this course session. Confirm the correct registered section before sending."
        else:
            unique[key] = task
    # Preserve original date/session ordering for the email queue.
    return sorted(unique.values(), key=lambda t: (t["date"], t["session"]))
