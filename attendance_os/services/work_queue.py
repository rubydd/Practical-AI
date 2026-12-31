"""Operational evidence gaps, distinct from email and staff-review tasks."""


def data_work(snapshot):
    semester = snapshot["semesters"][0]
    items = []
    for course in semester["courses"]:
        scope = {"semester": semester["name"], "course": course["code"]}
        started = {s["number"] for s in course["sessions"] if s["recorded_sections"]}
        transfer_keys = {(r["student_id"], r["home"], r["session"]): r for r in course.get("transfers", [])}
        for session in course["sessions"]:
            number = session["number"]
            if number not in started:
                continue  # No timetable: never infer that future sessions are overdue.
            for section in session["sections"]:
                name = section["name"]
                if not section["upload"]:
                    items.append({**scope, "kind": "section_export", "session": number, "section": name,
                                  "label": "Section export not uploaded — confirm whether this section has met."})
                else:
                    # Transfer-managed gaps have their own status/review. Do not
                    # count their missing home marks again as ordinary roster gaps.
                    missing = sum(
                        number not in s["section_marks"].get(name, {}) and
                        (s["id"], name, number) not in transfer_keys
                        for s in course["students"] if name in s["sections"])
                    if missing:
                        items.append({**scope, "kind": "roster_coverage", "session": number, "section": name,
                                      "count": missing, "label": f"{missing} registered student(s) unrecorded; check the export."})
        for transfer in course.get("transfers", []):
            if transfer["status"].startswith("Waiting") and transfer["session"] in started:
                items.append({**scope, "kind": "transfer_wait", "session": transfer["session"],
                              "section": transfer["target"], "student_id": transfer["student_id"],
                              "name": transfer["name"], "label": transfer["status"]})
    return items
