# Attendance OS · Phase 2

Local Flask application for attendance across registered MSBA courses and semesters.

## Run locally

Use Python 3.11 or newer. Open a terminal in the extracted `attendance_os` folder and run these commands on macOS or Windows.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000. The existing Conda environment can be activated with `conda activate attendance` before installing. Run one local instance and keep it on localhost.

## Add a course

On **Database → Add a Course**, drop or browse for the course master (.xlsx). The app extracts the course code from the roster sheet names, course header, or filename, then reads the student IDs, names, and attendance from the section sheets. Put a semester such as `2027-28 Spring (MSBA)` in the workbook header or filename. If the app cannot identify it, enter it in the form that appears. A course can have a separate master in each semester. Adding a master is for new course-semester pairs and will reject a duplicate rather than replace an existing master.

The supported layout is the supplied school-format workbook. Each section sheet is named for the course and section (for example `MARK5120 (L1)`), or just `L1`, `L2`, or `L3`. It uses Student ID in B8, names in column C, email in column E, Class 1–7 in G5–M5, and Number of Absences in N4. The app adds a hidden import register if needed and keeps existing roster and attendance data. Later card-reader files use Event Group and Event Name to find the corresponding master.

## Use the application

1. On **Home**, drop or browse for one school-format `.xlsx` export for a single session and section. The processing panel displays actual results after the workbook has been saved.
2. Open **Database**, then expand the semester and course. Expand **Master File** to browse attendance by section, or expand **Session Records** to choose a session and view its section uploads. **Download Master File** returns the current Excel workbook. The other download controls return attendance CSVs and the original Excel files.
3. Ready-to-Send Emails appears after a valid upload and lists outstanding drafts from committed imports. Drafts use the contact addresses in the master roster. Preview and review the draft, then use **Open in Mail App** or copy the text to send manually. **Mark as Sent** and **Undo** save status in the current browser. Already-sent records keep their original details after an upload is replaced. Use the same browser profile and local URL to see that history. At semester end, expand **Completed Emails**, select a semester, and choose **Clear Completed History**. Confirming removes its completed email details from this browser. The app keeps the sent flags to prevent duplicate reminders.

## Excel inputs and storage

The supplied `ISOM5460_Master.xlsx` is the reference and initial master. The active master is `data/semesters/2026-27_Fall-1_MSBA/ISOM5460/ISOM5460_Master.xlsx`. The unchanged reference in `data/excel_templates/master.xlsx` is used only to initialize missing storage. Originals are stored beneath the course in `sessions/Session_NN/Ln/YYYY-MM-DD/`, using the attendance date and original filename. Back up the whole course folder. These workbooks contain student information, so keep them local.

Use a complete school `.xlsx` export with the **Attendance Raw Data** sheet. The supplied blank-ID reader template is rejected. The reference master already contains the sample import. Its logged SHA-256 matches the available `CardReader_Mock.xlsx`, so uploading it displays **Already Processed**. Its archived original is included. Each Event Group must identify a semester and match a registered course.

The update module adapts the team's `attendance_fill.py`. It keeps section selection, Student ID matching, the G–M session mapping, and the row-level count of N marks in column N. It derives the attendance date from Event Start At (day/month/year or a native Excel timestamp) and cross-checks every check-in date. A blank check-in counts as absent. Pending or unspecified statuses are reported as warnings. An explicit Present/Absent contradiction stops the import. Additional sessions require the students to already be on the approved section roster. The app rejects unknown IDs and conflicts with existing dates or marks.

The existing import-log worksheet and its columns are preserved. Uploading another file for the same course, session, and section requires confirmation. The old original is kept on disk, and the active import row and attendance marks are replaced after confirmation. Marks from the old file that are absent from the replacement are cleared for that session. The same filename in a different session is a separate upload. Identical files are recognized by hash, and an Event ID already registered for another session or section is rejected. A replacement does not requeue an already-sent email for the same Student ID and session. Workbook updates are written atomically and existing formulas are preserved.

The school workbook layout supports sections L1–L3 and seven template sessions. Cross-section attendance, legacy `.xls` exports, policy retrieval, and live email generation or delivery are outside this phase.

On first access, Flask moves a legacy `data/master.xlsx` to the course directory and migrates originals matched by hash to the import register. Unregistered originals stay in their legacy folder for recovery. If two different active masters are found, Flask stops migration and reports a conflict so neither workbook is lost. Session CSV exports are saved beside the section folders.
