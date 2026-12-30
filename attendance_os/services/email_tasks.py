"""Build reviewable email tasks from committed attendance and roster contacts."""
from .attendance import section_sheets, course_attendance
from .parser import COURSE, SEMESTER, norm_id


def absence_tasks(workbook, imports, semester=SEMESTER, course=COURSE):
    tasks = []
    sources = {(event["section"], event["session"]): event for event in imports}
    aggregate = {student["id"]:student for student in course_attendance(workbook, course)}
    for section, sheet in section_sheets(workbook, course).items():
        events = sorted(
            (event for event in imports if event["section"] == section),
            key=lambda event: (event["date"], event["session"]),
        )
        if not events:
            continue
        for row in sheet.iter_rows(min_row=9, max_col=14, values_only=True):
            student_id = norm_id(row[1])
            if not student_id:
                continue
            absences = row[6:13]
            verified = aggregate[student_id]
            total = verified["absences"]
            for event in events:
                session = event["session"]
                if absences[session - 1] != "N":
                    continue
                # Bind review validity to all registered-section evidence through
                # this session, including missing marks and replacement imports.
                evidence = [
                    {"section": registered, "session": number,
                     "mark": verified["section_marks"].get(registered, {}).get(number),
                     "source_id": sources.get((registered, number), {}).get("id"),
                     "date": sources.get((registered, number), {}).get("date")}
                    for registered in sorted(verified["sections"])
                    for number in range(1, session + 1)
                ]
                tasks.append({
                    "id": f'{semester}:{event["course"]}:{section}:{session}:{student_id}',
                    "legacyId": f'{event["id"]}:{student_id}',
                    "studentId": student_id,
                    "name": str(row[2] or row[3] or ""),
                    "email": str(row[4] or "").strip(),
                    "course": event["course"],
                    "semester": semester,
                    "section": section,
                    "session": session,
                    "date": event["date"],
                    "count": sum(mark=="Absent" for number,mark in verified["marks"].items() if number<=session),
                    "attendance_conflicts": [number for number in verified["conflicting_sessions"] if number<=session],
                    "total": total,
                    "review_evidence": evidence,
                })
    # A student can appear in multiple section rosters. Do not generate
    # duplicate reminders for one course session or decide conflicting marks.
    unique = {}
    for task in tasks:
        key = (task['studentId'], task['session'])
        if key in unique:
            prior = unique[key]
            if task['session'] not in prior['attendance_conflicts']:
                prior['attendance_conflicts'].append(task['session'])
            prior['data_review_reason'] = 'Multiple section records exist for this course session. Confirm the correct registered section before sending.'
        else:
            unique[key] = task
    return list(unique.values())
