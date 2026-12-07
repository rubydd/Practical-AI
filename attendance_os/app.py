import csv
from io import BytesIO, StringIO
from pathlib import Path
import re

from filelock import Timeout
from flask import Flask, abort, jsonify, render_template, request, send_file

from services.database import AttendanceStore, ReplacementRequired, atomic_write, semester_folder
from services.master_registration import SemesterRequired, register_master
from services.parser import COURSE, SEMESTER, normalize_semester, read_card_reader

ROOT = Path(__file__).resolve().parent
MAX_FILE_SIZE = 10 * 1024 * 1024


def create_app(data_dir=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_SIZE + 65536
    directory = Path(data_dir) if data_dir else ROOT / "data"
    template = ROOT / "data" / "excel_templates" / "master.xlsx"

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
        if store.template is None and not store.master.is_file():
            abort(404)
        return store

    def all_stores():
        default = store_for()
        default.ensure_master()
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

    def all_tasks():
        return [task for store in all_stores() for task in store.email_tasks()]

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
        return render_template("database.html", page="database")

    @app.post("/api/masters")
    def add_master():
        try:
            name, content = uploaded_workbook()
            result = register_master(content, name, request.form.get("semester"), store_for)
        except SemesterRequired as error:
            return jsonify(error=str(error), semester_required=True), 422
        except FileExistsError as error:
            return jsonify(error=str(error)), 409
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(result=result), 201

    @app.post("/api/upload")
    def upload():
        try:
            name, content = uploaded_workbook()
            attendance = read_card_reader(content)
            store = store_for(attendance.semester, attendance.course)
            result, duplicate, replaced = store.import_file(content, name, request.form.get("replace_id"), attendance)
        except ReplacementRequired as conflict:
            return jsonify(replacement_required=True, existing=conflict.existing,
                           previous_tasks=conflict.previous_tasks), 409
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(result=result, duplicate=duplicate, replaced=replaced, tasks=all_tasks())

    @app.get("/api/email-tasks")
    def email_tasks():
        response = jsonify(tasks=all_tasks())
        response.headers["Cache-Control"] = "no-store"
        return response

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
        if session is not None and session not in range(1, 8):
            abort(404)
        snapshot = store.snapshot()
        sessions = [session] if session else list(range(1, 8))
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(["Student ID", "Student Name", *(f"Session {n}" for n in sessions), "Total Absences"])
        for student in snapshot["students"]:
            if session and session not in student["marks"]:
                continue
            name = student["name"]
            sid = student["id"]
            # Keep uploaded text from becoming executable spreadsheet formulas.
            text_fields = ["'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
                           for value in (sid, name)]
            writer.writerow([*text_fields, *(student["marks"].get(n, "Not Recorded") for n in sessions),
                             student["absences"]])
        data = output.getvalue().encode("utf-8-sig")
        if session:
            path = store.session_path(session) / f"{store.course}_Session_{session:02d}.csv"
            atomic_write(path, lambda target: target.write_bytes(data))
            return send_file(path, as_attachment=True, max_age=0)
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

    @app.errorhandler(OSError)
    def file_error(error):
        app.logger.error("Attendance file operation failed: %s", error)
        return jsonify(error="Could not access the workbook. Close it in Excel and try again."), 500

    return app


app = create_app()
if __name__ == "__main__":
    app.run()
