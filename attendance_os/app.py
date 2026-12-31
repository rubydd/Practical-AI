import csv
from datetime import datetime
from io import BytesIO, StringIO
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile
from zoneinfo import ZoneInfo
import re
import os
import sqlite3

from filelock import Timeout
from flask import Flask, abort, jsonify, render_template, request, send_file, url_for

from services.case_assistant import analyze_case
from services.followup import retrieval_text
from services.reply_pipeline import generate_followup, enrich_with_knowledge
from services.student_context import search_students, student_context
from services.learned_knowledge import CATEGORIES, LearnedKnowledge, clean_fields, extract_candidate
from services.policy_library import PolicyLibrary
from services.policy_review import generate_review, report_path
from services.database import AttendanceStore, ReplacementRequired, atomic_write, semester_folder
from services.master_registration import MasterExists, SemesterRequired, register_master
from services.parser import COURSE, SEMESTER, normalize_semester, read_card_reader, DateFormatConfirmation, semester_options
from services.task_manager import with_policy_draft
from services.exception_reviews import ReviewStore, ReviewConflict, OUTCOMES
from services.access_control import install_access_gate
from services.work_queue import data_work

ROOT = Path(__file__).resolve().parent
MAX_FILE_SIZE = 10 * 1024 * 1024


def create_app(data_dir=None, *, continuous_learning=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_SIZE + 65536
    directory = Path(data_dir) if data_dir else ROOT / "data"
    template = ROOT / "data" / "excel_templates" / "master.xlsx"
    library = PolicyLibrary(directory, ROOT / "data/policies")
    reviews = ReviewStore(directory)
    if continuous_learning is None:
        continuous_learning = os.environ.get("ATTENDANCE_CONTINUOUS_LEARNING", "0") == "1"
    app.config["CONTINUOUS_LEARNING"] = bool(continuous_learning)
    knowledge = LearnedKnowledge(directory) if continuous_learning else None
    public_origin = install_access_gate(app)

    @app.context_processor
    def feature_flags():
        return {"continuous_learning": bool(continuous_learning)}

    @app.before_request
    def guard_paused_features():
        # A third-party website must not submit a local attendance workbook.
        # Same-origin browser requests and local CLI/test clients remain supported.
        if request.method in ("POST", "PATCH", "DELETE"):
            origin = request.headers.get("Origin")
            if origin and origin != (public_origin or request.host_url.rstrip("/")):
                return jsonify(error="Cross-origin requests are not allowed."), 403
        if not continuous_learning and (
            request.path.startswith("/api/policy/")
            or request.path in ("/policy-center", "/api/policy", "/api/assistant/guidance")
        ):
            abort(404)

    def store_for(semester=SEMESTER, course=COURSE):
        return AttendanceStore(directory, template, semester, course)

    def requested_store():
        semester = request.args.get("semester", SEMESTER)
        course = request.args.get("course", COURSE)
        if not re.fullmatch(r"[A-Z]{2,6}\d{4}[A-Z]?", course):
            abort(404)
        try:
            semester = normalize_semester(semester)
        except ValueError:
            abort(404)
        store = store_for(semester, course)
        if not store.has_master_source():
            abort(404)
        return store

    def all_stores(initialize=True):
        if initialize:
            default_store = store_for()
            if default_store.has_master_source():
                default_store.ensure_master()
        for path in sorted((directory / "semesters").glob("*/*/*_Master.xlsx")):
            semester_dir, course = path.parent.parent.name, path.parent.name
            if not re.fullmatch(r"[A-Z]{2,6}\d{4}[A-Z]?", course):
                continue
            try:
                semester = normalize_semester(semester_dir)
            except ValueError:
                continue
            if semester_folder(semester) == semester_dir and path.name == f"{course}_Master.xlsx":
                yield store_for(semester, course)

    def all_tasks(stores=None):
        return [with_policy_draft(task) for store in (all_stores() if stores is None else stores)
                for task in store.email_tasks()]

    def uploaded_workbook():
        file = request.files.get("file")
        if file is None or not file.filename:
            raise ValueError("Choose an Excel workbook in .xlsx format.")
        name = re.split(r"[/\\]", file.filename)[-1].strip()[:240]
        if not re.fullmatch(r"[^\x00-\x1f]+\.xlsx", name, flags=re.IGNORECASE):
            raise ValueError("Use a valid .xlsx file name.")
        content = file.read(MAX_FILE_SIZE + 1)
        if len(content) > MAX_FILE_SIZE:
            abort(413)
        return name, content

    @app.get("/")
    def home():
        return render_template("index.html", page="home"), {"Cache-Control": "no-store"}

    @app.get("/database")
    def database():
        today = datetime.now(ZoneInfo("Asia/Hong_Kong")).date()
        return render_template("database.html", page="database", semesters=semester_options(today))

    @app.get("/students")
    def students_page():
        return render_template("index.html", page="students"), {"Cache-Control": "no-store"}

    @app.get("/assistant")
    def assistant():
        return render_template("index.html", page="assistant"), {"Cache-Control": "no-store"}

    def assistant_context(payload):
        course, semester, student_id = (payload.get(field) for field in ("course", "semester", "student_id"))
        if (not isinstance(course, str) or not re.fullmatch(r"[A-Z]{2,6}\d{4}[A-Z]?", course)
                or not isinstance(semester, str) or not isinstance(student_id, str)
                or not student_id.strip() or len(student_id) > 80):
            raise ValueError("Select a student and course first.")
        return student_context(store_for(normalize_semester(semester), course), student_id)

    def assistant_response(data, status=200):
        return jsonify(data), status, {"Cache-Control": "no-store"}

    @app.post("/api/assistant/students")
    def assistant_students():
        payload = request.get_json(silent=True)
        query = payload.get("query") if isinstance(payload, dict) else None
        if not isinstance(query, str) or not 2 <= len(query.strip()) <= 80:
            return assistant_response({"error": "Enter at least two characters of a student name or ID."}, 400)
        return assistant_response({"students": search_students(all_stores(initialize=False), query.strip())})

    @app.post("/api/assistant/context")
    def assistant_student_context():
        payload = request.get_json(silent=True)
        try:
            context = assistant_context(payload if isinstance(payload, dict) else {})
        except ValueError as error:
            return assistant_response({"error": str(error)}, 400)
        if context is None:
            return assistant_response({"error": "The selected student is no longer in this master."}, 404)
        return assistant_response({"context": context})

    @app.post("/api/students/search")
    def global_student_search():
        payload = request.get_json(silent=True)
        query = payload.get("query") if isinstance(payload, dict) else None
        if not isinstance(query, str) or not 2 <= len(query.strip()) <= 80:
            return assistant_response({"error": "Enter at least two characters of a name, ID or email."}, 400)
        matches = search_students(all_stores(), query.strip(), limit=51)
        return assistant_response({"students": matches[:50], "more": len(matches)>50})

    @app.post("/api/students/profile")
    def student_profile():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return assistant_response({"error": "Choose a student and course."}, 400)
        try:
            semester, course, sid = payload.get("semester"), payload.get("course"), payload.get("student_id")
            if not isinstance(semester, str) or not isinstance(course, str) or not isinstance(sid, str) or not re.fullmatch(r"[A-Z]{2,6}\d{4}[A-Z]?", course) or not 1 <= len(sid.strip()) <= 80:
                raise ValueError("Choose a student and course.")
            store = store_for(normalize_semester(semester), course)
            with store.lock:
                context = student_context(store, sid, include_profile=True)
                if context is None:
                    return assistant_response({"error": "Student is not in this course master."}, 404)
                tasks, history = reviews.decorate([with_policy_draft(t) for t in store.email_tasks() if t["studentId"] == sid])
            scoped_history = [h for h in history if h["case"].get("studentId")==sid and
                              h["case"].get("course")==course and h["case"].get("semester")==store.semester]
            enrollments = search_students(all_stores(), sid, limit=None, exact=True)
            return assistant_response({"context":context, "tasks":tasks, "review_history":scoped_history,
                                       "review_outcomes":OUTCOMES,"enrollments":enrollments})
        except ValueError as error:
            return assistant_response({"error": str(error)}, 400)

    def assistant_messages(payload):
        messages = payload.get("messages") if isinstance(payload, dict) else None
        if not isinstance(messages, list) or not 1 <= len(messages) <= 10 or any(
            not isinstance(item, dict) or item.get("kind") not in ("email", "question") or
            not isinstance(item.get("text"), str) or not 1 <= len(item["text"].strip()) <= 5000
            for item in messages
        ):
            raise ValueError("Enter a message of 1–5,000 characters.")
        return messages


    def source_analysis(text, category=None):
        contents = library.content()
        rules = library.relevant(text, contents)
        if category and category in CATEGORIES and not rules:
            rules = [rule for rule in contents["rules"] if rule["category"] == category]
        topics = {topic for rule in rules for topic in rule["official"]}
        if re.search(r"\b(?:withdrawal|warning|threshold|absence limit)\b", text, re.I):
            topics.update(("withdrawal", "course_discretion"))
        return {
            "category": rules[0]["category"] if rules else "other",
            "official_references": [item["locator"] for item in contents["official"]
                                    if item.get("topic") in topics],
            "operational_rule_ids": [rule["id"] for rule in rules],
            "gap_summary": " ".join(rule["gap"] for rule in rules),
        }

    def selected_case_context(payload):
        student = payload.get("student")
        context = assistant_context(student if isinstance(student, dict) else {})
        if context is None:
            raise ValueError("The selected student is not in the course master.")
        return context

    @app.get("/policy-center")
    def policy_center():
        return render_template("index.html", page="policy"), {"Cache-Control": "no-store"}

    @app.get("/api/policy")
    def policy_inventory():
        content = library.content()
        entries = knowledge.list_cases() if knowledge is not None else []
        semesters = set(item["semester"] for item in entries)
        semesters.update(store.semester for store in all_stores(initialize=False))
        content.update(cases=entries, semesters=sorted(semesters or {SEMESTER}, reverse=True),
                       categories=CATEGORIES)
        return assistant_response(content)

    @app.get("/api/policy/documents/<document_id>")
    def policy_document(document_id):
        path = library.document_path(document_id)
        if path is None:
            abort(404)
        return send_file(path, as_attachment=True, max_age=0)

    @app.post("/api/policy/extract")
    def policy_extract():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or payload.get("anonymized") is not True:
            return assistant_response({"error":"Confirm you removed personal information before extraction."}, 400)
        try:
            context = selected_case_context(payload)
            fields = clean_fields(payload, context)
            analysis = source_analysis(" ".join((fields["inquiry"], fields["scenario"])), payload.get("category"))
            if not fields["inquiry"]:
                raise ValueError("Enter an anonymized inquiry before extraction.")
            if not fields["reply"] and payload.get("reusable") is not True:
                return assistant_response({"entry":{**fields, **analysis, "authority_level":3,
                                                     "scenario":fields["scenario"] or CATEGORIES[analysis["category"]],
                                                     "gap":fields["gap"] or analysis["gap_summary"],
                                                     "reusable":False}})
            entry = extract_candidate(payload, context, analysis)
        except ValueError as error:
            return assistant_response({"error":str(error)}, 400)
        return assistant_response({"entry":entry})

    @app.post("/api/policy/cases")
    def save_policy_case():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or payload.get("approved") is not True:
            return assistant_response({"error":"Review and confirm the entry before saving."}, 400)
        try:
            context = selected_case_context(payload)
            fields = clean_fields(payload, context)
            analysis = source_analysis(" ".join((fields["inquiry"], fields["scenario"])), payload.get("category"))
            item, updated = knowledge.save(context["semester"], context["course"], fields,
                                           analysis, payload.get("reusable") is True)
        except ValueError as error:
            return assistant_response({"error":str(error)}, 400)
        return assistant_response({"entry":item, "updated_existing":updated}, 201)

    @app.patch("/api/policy/cases/<case_id>")
    def edit_policy_case(case_id):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or payload.get("approved") is not True:
            return assistant_response({"error":"Confirm the change before saving."}, 400)
        existing = next((entry for entry in knowledge.list_cases() if entry["id"] == case_id), None)
        if existing is None:
            abort(404)
        if payload.get("archive") is True:
            return assistant_response({"entry":knowledge.set_status(case_id, archive=True)})
        try:
            fields = clean_fields(payload)
            analysis = source_analysis(" ".join((fields["inquiry"],fields["scenario"])), existing["category"])
            item, _ = knowledge.save(existing["semester"],existing["course"],fields,analysis,
                                     payload.get("reusable") is True,case_id=case_id)
        except ValueError as error:
            return assistant_response({"error":str(error)}, 400)
        return assistant_response({"entry":item})

    @app.post("/api/policy/cases/<case_id>/reuse")
    def case_reused(case_id):
        if knowledge.set_status(case_id) is None:
            return assistant_response({"error":"This case is no longer available for reuse."}, 404)
        return assistant_response({"recorded":True})

    @app.post("/api/policy/reviews")
    def semester_policy_review():
        payload = request.get_json(silent=True)
        try:
            semester = normalize_semester(payload.get("semester") if isinstance(payload, dict) else None)
            generate_review(library, semester, knowledge.list_cases())
        except ValueError as error:
            return assistant_response({"error":str(error)}, 400)
        return assistant_response({"download_url":url_for("download_policy_review", semester=semester)}, 201)

    @app.get("/api/policy/reviews/download")
    def download_policy_review():
        try:
            semester = normalize_semester(request.args.get("semester"))
        except ValueError:
            abort(404)
        path = report_path(library.root, semester)
        if not path.is_file():
            abort(404)
        return send_file(path, as_attachment=True, max_age=0)

    @app.post("/api/assistant/guidance")
    def save_staff_guidance():
        # Compatibility for browsers still running the earlier approved-guidance form.
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or payload.get("approved") is not True:
            return assistant_response({"error": "Confirm that the text is approved for staff reuse."}, 400)
        try:
            context = selected_case_context(payload)
            fields = clean_fields({**payload, "inquiry":payload.get("scenario"),
                                   "limitations":"Verify circumstances and Program authority before reuse."}, context)
            analysis = source_analysis(fields["scenario"])
            item, updated = knowledge.save(context["semester"],context["course"],fields,analysis,True)
        except ValueError as error:
            return assistant_response({"error":str(error)}, 400)
        return assistant_response({"guidance":{"id":item["id"],"updated_existing":updated}}, 201)

    @app.post("/api/assistant/reply")
    def assistant_reply():
        payload = request.get_json(silent=True)
        try:
            messages = assistant_messages(payload)
            history = payload.get("history", [])
            if not isinstance(history, list) or len(history) > 12 or any(
                not isinstance(entry, dict) or entry.get("direction") not in ("incoming", "outgoing")
                or not isinstance(entry.get("text"), str) or not 0 < len(entry["text"]) <= 5000
                for entry in history
            ):
                raise ValueError("The email history is invalid.")
            student = payload.get("student")
            if student is not None and not isinstance(student, dict):
                raise ValueError("The student context is invalid.")
            context = assistant_context(student) if student else None
            notice_id = payload.get("notice_id")
            if context and isinstance(notice_id, str):
                context["current_notice"] = next(
                    (notice for notice in context["notifications"] if notice["id"] == notice_id), None
                )
        except ValueError as error:
            return assistant_response({"error": str(error)}, 400)
        if student and context is None:
            return assistant_response({"error":"The selected student is not in the course master."}, 404)
        answer = generate_followup(messages, context, history, library, knowledge)
        return assistant_response({"answer":answer})

    @app.post("/api/assistant/chat")
    def assistant_chat():
        payload = request.get_json(silent=True)
        try:
            messages = assistant_messages(payload)
            context = assistant_context(payload)
        except ValueError as error:
            return assistant_response({"error": str(error)}, 400)
        if context is None:
            return assistant_response({"error": "The selected student is no longer in this master."}, 404)
        return assistant_response({"context":context,
                                   "answer":enrich_with_knowledge(analyze_case(context,messages),retrieval_text(messages, []),context,library,knowledge)})

    @app.post("/api/masters")
    def add_master():
        try:
            name, content = uploaded_workbook()
            result = register_master(content, name, request.form.get("semester"), store_for,
                                     request.form.get("replace_revision"), request.form.get("target_course"))
        except SemesterRequired as error:
            return jsonify(error=str(error), semester_required=True), 422
        except MasterExists as conflict:
            return jsonify(replacement={
                "course": conflict.course, "semester": conflict.semester, "revision": conflict.revision,
            }), 409
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(result=result), 201

    @app.delete("/api/masters")
    def remove_master():
        if not request.args.get("semester") or not request.args.get("course"):
            abort(400)
        store = requested_store()
        with store.lock:
            if not store.has_master_source():
                abort(404)
            store._ensure_master()
            store.archive_course()
        return jsonify(course=store.course, semester=store.semester)

    @app.post("/api/transfers")
    def record_transfer():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error="Choose a transfer case."), 400
        semester, course = payload.get("semester"), payload.get("course")
        if not isinstance(semester, str) or not isinstance(course, str) or not re.fullmatch(r"[A-Z]{2,6}\d{4}[A-Z]?", course):
            return jsonify(error="Choose a registered semester and course."), 400
        try:
            store = store_for(normalize_semester(semester), course)
            store.record_transfer(payload.get("student_id"), payload.get("target"), payload.get("sessions"),
                                  payload.get("note"), payload.get("action", "approve"))
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(saved=True), 201

    @app.post("/api/upload")
    def upload():
        try:
            name, content = uploaded_workbook()
            attendance = read_card_reader(content, date_format=request.form.get("date_format"))
            store = store_for(attendance.semester, attendance.course)
            result, duplicate, replaced = store.import_file(content, name, request.form.get("replace_id"), attendance)
        except DateFormatConfirmation as error:
            return jsonify(error=str(error), date_format_required=True, suggested_date=error.suggested_date), 422
        except ReplacementRequired as conflict:
            return jsonify(replacement_required=True, existing=conflict.existing,
                           previous_tasks=conflict.previous_tasks), 409
        except ValueError as error:
            return jsonify(error=str(error)), 400
        # The batch UI refreshes the complete queue once after the last file.
        # Keep the original response contract for other API clients.
        if request.form.get("defer_tasks") == "1":
            return jsonify(result=result, duplicate=duplicate, replaced=replaced)
        try:
            tasks, history = reviews.decorate(all_tasks())
        except (OSError, Timeout, ValueError, sqlite3.Error):
            app.logger.exception("Attendance saved but email tasks could not be loaded")
            return jsonify(result=result, duplicate=duplicate, replaced=replaced,
                           tasks_error="Attendance is saved. Refresh email tasks to try again.")
        return jsonify(result=result, duplicate=duplicate, replaced=replaced, tasks=tasks,
                       review_history=history, review_outcomes=OUTCOMES)

    @app.get("/api/email-tasks")
    def email_tasks():
        stores = list(all_stores())
        work, raw_tasks = [], []
        for store in stores:
            with store.lock:
                raw_tasks.extend(store.email_tasks())
                work.extend(data_work(store._snapshot(include_originals=False)))
        tasks, history = reviews.decorate([with_policy_draft(t) for t in raw_tasks])
        response = jsonify(tasks=tasks, data_work=work, review_history=history, review_outcomes=OUTCOMES, courses=[
            {"semester": store.semester, "course": store.course} for store in stores
        ])
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/api/reviews")
    def record_review():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error="Choose a current review case."), 400
        semester, course, task_id = (payload.get(key) for key in ("semester", "course", "task_id"))
        if (not isinstance(semester, str) or not isinstance(course, str)
                or not re.fullmatch(r"[A-Z]{2,6}\d{4}[A-Z]?", course)
                or not isinstance(task_id, str) or len(task_id) > 300):
            return jsonify(error="Choose a current review case."), 400
        try:
            store = store_for(normalize_semester(semester), course)
            # Lock the authoritative workbook while validating and recording the case.
            with store.lock:
                if not store.has_master_source():
                    raise ReviewConflict("The course is no longer active.")
                task = next((with_policy_draft(item) for item in store.email_tasks()
                             if item["id"] == task_id), None)
                if task is None:
                    raise ReviewConflict("The attendance case is no longer active.")
                reviews.record(task, expected_fingerprint=payload.get("fingerprint"),
                               expected_revision=payload.get("revision"), action=payload.get("action"),
                               outcome=payload.get("outcome"), note=payload.get("note"))
        except ReviewConflict as error:
            return jsonify(error=str(error)), 409
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(saved=True), 201, {"Cache-Control": "no-store"}

    @app.get("/api/files")
    def files():
        semesters, files, default_students = {}, [], []
        for store in all_stores():
            snapshot = store.snapshot()
            entry = snapshot["semesters"][0]
            semesters.setdefault(entry["name"], []).extend(entry["courses"])
            files.extend(snapshot["files"])
            if (store.semester, store.course) == (SEMESTER, COURSE):
                default_students = snapshot["students"]
        hierarchy = [{"name": semester, "courses": courses} for semester, courses in semesters.items()]
        return jsonify(semesters=hierarchy, files=files, students=default_students), {"Cache-Control": "no-store"}

    @app.get("/api/download/master")
    def master():
        store = requested_store()
        store.ensure_master()
        return send_file(store.master, as_attachment=True, download_name=store.master.name, max_age=0)

    @app.get("/api/download/course")
    @app.get("/api/download/session/<int:session>")
    def attendance_csv(session=None):
        store = requested_store()
        if session is not None and session not in range(1, 9):
            abort(404)
        with store.lock:
            return export_attendance_csv(store, session)

    def export_attendance_csv(store, session):
        snapshot = store.snapshot()
        course = snapshot["semesters"][0]["courses"][0]
        available = [s["number"] for s in course["sessions"]]
        if session is not None and session not in available:
            abort(404)
        sessions = [session] if session else available
        transfer_map = {(r["student_id"], r["session"]): r["status"] for r in course.get("transfers", [])}
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(["Student ID", "Student Name", *(f"Session {n}" for n in sessions), "Total Absences"])
        for student in snapshot["students"]:
            if session and session not in student["marks"] and (student["id"], session) not in transfer_map:
                continue
            name = str(student["name"])
            sid = str(student["id"])
            # Keep uploaded text from becoming executable spreadsheet formulas.
            text_fields = ["'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
                           for value in (sid, name)]
            writer.writerow([*text_fields, *(transfer_map.get((sid, n), student["marks"].get(n, "Not Recorded")) for n in sessions),
                             student["absences"]])
        data = output.getvalue().encode("utf-8-sig")
        if session:
            filename = f"{store.course}_Session_{session:02d}.csv"
            # A freshly registered master may have historical records but no
            # session directory. Hold the lock so removal cannot recreate it.
            path = store.session_path(session) / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(path, lambda target: target.write_bytes(data))
            return send_file(BytesIO(data), mimetype="text/csv", as_attachment=True,
                             download_name=filename, max_age=0)
        return send_file(BytesIO(data), mimetype="text/csv",
                         as_attachment=True, download_name=f"{store.course}_Course.csv")

    @app.get("/api/download/original/<file_id>")
    def original(file_id):
        store = requested_store()
        if not re.fullmatch(r"[a-f0-9]{64}", file_id):
            abort(404)
        row = next((row for row in store.snapshot()["files"] if row["id"] == file_id), None)
        path = store.original_path(row) if row else None
        if path is None:
            abort(404)
        return send_file(path, as_attachment=True, download_name=row["name"], max_age=0)

    @app.errorhandler(ValueError)
    def invalid_data(error):
        return jsonify(error=str(error)), 409

    @app.errorhandler(413)
    def too_large(_error):
        return jsonify(error="The export exceeds 10 MB."), 413

    @app.errorhandler(Timeout)
    def busy(_error):
        return jsonify(error="The master is busy. Try again shortly."), 503

    @app.errorhandler(sqlite3.Error)
    def review_storage_error(error):
        app.logger.error("Review database operation failed: %s", type(error).__name__)
        return jsonify(error="Could not access the local review log. No new review status was confirmed."), 503

    @app.errorhandler(OSError)
    def file_error(error):
        app.logger.error("Attendance file operation failed: %s", error)
        return jsonify(error="Could not access the workbook. Close it in Excel and try again."), 500

    return app


app = create_app()
if __name__ == "__main__":
    app.run()
