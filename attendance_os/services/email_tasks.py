"""Build reviewable email tasks from committed attendance and roster contacts."""
from .attendance import section_sheets
from .parser import COURSE, SEMESTER, norm_id


def absence_tasks(workbook, imports, semester=SEMESTER, course=COURSE):
    tasks = []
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
            total = absences.count("N")
            for event in events:
                session = event["session"]
                if absences[session - 1] != "N":
                    continue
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
                    "count": absences[:session].count("N"),
                    "total": total,
                })
    return tasks
