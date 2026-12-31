# Attendance OS · Frozen MVP

Local Flask application for attendance across registered MSBA courses and semesters.

## Run locally

Use Python 3.11 or newer. Open a terminal in the extracted `attendance_os` folder and run these commands on macOS or Windows.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000. The existing Conda environment can be activated with `conda activate attendance` before installing. Run one local instance and keep it on localhost.

## Add a course

On **Database → Add a Course**, drop or browse for the course master (.xlsx). The app extracts the course code from the roster sheet names, course header, or filename, then reads the student IDs, names, and attendance from the section sheets. Put a semester such as `2027-28 Spring (MSBA)` in the workbook header or filename. If the app cannot identify it, choose a semester from the dropdown. It shows the current MSBA block and the next 11. Choose **Other semester** to enter one outside the list. A course can have a separate master in each semester. For an existing course and semester, select **Replace Master File** or confirm the replacement when uploading a duplicate. **Remove Master File** takes the course out of the active Database. Both actions move the previous master and its session files into a local backup under `data/archived_courses/`. The replacement workbook becomes the active record, including its own attendance history.

The supported layout is the supplied school-format workbook. Each section sheet is named for the course and section (for example `MARK5120 (L1)`), or just `L1`, `L2`, or `L3`. It uses Student ID in B8, names in column C, email in column E, Class 1–7 in G5–M5 and Number of Absences in N4, or Class 1–8 in G5–N5 with Number of Absences in O4. All sections in a course must use the same layout. The app adds a hidden import register if needed and keeps existing roster and attendance data. Later card-reader files use Event Group and Event Name to find the corresponding master.

## Use the application

1. On **Work Queue**, drop or browse for one or more school-format `.xlsx` exports, each for a single session and section. The processing panel displays actual results after the workbook has been saved.
2. Open **Attendance Records**, then expand the semester and course. Expand **Master File** to browse attendance by section, or expand **Session Records** to choose a session and view its section uploads. **Download Master File** returns the current Excel workbook. The other download controls return attendance CSVs and the original Excel files.
3. On **Work Queue**, saved email tasks load automatically from the master each time you return or refresh. Use **Refresh Email Tasks** to reload explicitly. The dashboard shows all-course totals including staff-review cases; filter the open queue by semester, course, or student name/ID/email. Formal-warning drafts are prioritized. Review an email, copy its fields or open the mail app, and mark it sent only after actual delivery; this is available directly from the preview. The database lists uploaded sections and tracks marked/unrecorded roster students separately. Partial exports warn about missing rows; missing rows are not automatically absences. On a fresh installation, Home links to course master setup. The last upload summary is restored within the same browser tab (including page switches and reloads); the Database remains the authoritative record. If you try to leave while a batch is processing, the browser may warn you; an interrupted batch is not automatically retried. **Ready-to-Send Emails** shows policy-grounded drafts with addresses from the master roster. Open **View Email** to read the draft and use **AI-Assisted Response**, then use **Open in Mail App** or copy the text to send manually. **Policy Exceptions — No Draft Available** shows cases without a supported draft. Missing recipient information does not block manual sending. If refreshing the queue fails, the old queue remains hidden until a successful refresh. If policy data is unavailable, restore the policy, rebuild its index as described in `POLICY_RAG.md`, and use **Refresh Email Tasks**. **Mark as Sent** and **Undo** save status in the current browser. Already-sent records keep their original details after an upload is replaced. Use the same browser profile and local URL to see that history. At semester end, expand **Student Email History**, select a semester, and choose **Clear Semester History**. Confirming removes its completed email details from this browser. The app keeps the sent flags to prevent duplicate reminders.

## Restricted pilot access

Local development is permitted only from a loopback client and loopback host. A hosted deployment (including Render, or `ATTENDANCE_HOSTED=1`) or non-loopback request fails closed unless configured. For a restricted pilot, configure these server-side environment variables before opening access:

- `ATTENDANCE_PILOT_USERNAME`: designated operator account.
- `ATTENDANCE_PILOT_PASSWORD`: unique random password, at least 16 characters; never commit it.
- `ATTENDANCE_PUBLIC_ORIGIN`: exact external HTTPS origin, e.g. `https://pilot.example.test` (no path).

Require HTTPS at the reverse proxy and allow no direct HTTP access to the application port. All pages, downloads and API routes require authentication in pilot mode; writes with another browser origin are rejected. Sensitive responses are not cacheable. This is a limited single-operator pilot gate, not a production authentication/authorization solution. Confirm network restrictions, persistent encrypted storage, backups/restores, individual staff identity, and the Program Office's authorization before importing actual data. Browser-local sent flags and history are not shared across browsers and should not be used by multiple staff as authoritative delivery tracking. Use a dedicated browser profile.

The CI browser smoke test runs against an isolated local HTTP server using generated workbooks and synthetic policy only. Run it locally with `pip install playwright; python -m playwright install chromium; python -m tests.browser_uat`.

## Daily work queue and student cases

The main navigation has **Work Queue**, **Attendance Records** and **Student Cases**. The Work Queue separates missing section exports, incomplete roster coverage and waiting transfer evidence from email drafts and staff reviews. Data gaps are derived from committed records for sessions that have at least one uploaded section; without a timetable the app does not presume unstarted sessions are overdue. A zero count is not proof that all scheduled classes have been processed. Failed/skipped files in the last batch remain visible in the batch summary. Counts are work items, not unique students; related evidence gaps may overlap. Click a data gap to open the matching session or student case.

Student Cases searches all active registered enrollments by name, ID or roster email; the result opens a profile with attendance, transfer approvals and outcomes, current email/review actions, review history, and a conversation entry point even if no notice exists. Switch courses or semesters for the same Student ID without combining attendance counts or correspondence. Record and cancel a temporary transfer in the profile using the existing approval rules. Drafts, correspondence and manually marked sent records remain browser-local and are not proof of delivery; no actual emails are sent by the app.

## Approved temporary section transfers

In Database, expand the semester and course, then open **Temporary Section Transfers**. Choose a student with exactly one registered section, a different registered target section, one or more sessions, and an approval reference (for example, an email date). Save the approval before or after the export. To correct an approval, cancel the selected sessions with a rationale, then approve the new target if appropriate. Approval history is append-only in the workbook's **Transfer Approvals** sheet, while **Transfer Attendance** contains derived per-session evidence/status and source identifiers. The target section's registered roster is never expanded. The registered section records `T` for attended via transfer; the absence total still counts only `N`. Database and CSV show transfer status separately.

An approved target check-in counts once even if both sections recorded the student. If the target explicitly reports absence, wait for the registered section export before issuing a notice, so an actual home check-in can prevent a false absence. Missing rows are not absences: a missing target row or unapproved cross-section observation enters staff review; a missing target file remains pending. Unapproved attendance is not automatically credited. Earlier unresolved transfers hold later drafts for review. A corrected source or cancelled approval re-evaluates the case and preserves review history. Unknown or ambiguous course IDs are rejected. The data is committed atomically with the master and import register; keep archived originals available. Do not re-register a downloaded transfer master as a fresh roster; restore the complete course backup instead.


## Exception management

On Home, open a **Needs Staff Review** case. Review its policy evidence and record the outcome and a short handling note. Use **Resolve Case** only when the handling is finished (no further action, handled outside the app, or a completed handoff to authorized staff). Unfinished cases stay open. Resolved cases leave the open queue; **Exception Review History** preserves the disposition, timestamp and prior events, and supports reopening a currently active case with a reason. The local SQLite log is `data/exception_reviews.sqlite3`; back it up with course data. It contains local student IDs and staff notes, so protect it and avoid entering sensitive personal details. This log is separate from browser-local email sent flags. Review validity covers registered-section marks and source imports through the reviewed session, so earlier corrections reopen affected cases even if the absence count is unchanged. Later sessions alone do not reopen a prior case. Reviews saved before this evidence-fingerprint upgrade require one re-review; their audit events remain intact.

Resolving a review never corrects attendance, grants an exemption, clears a policy warning, marks a notice as sent or approves a policy. Changed attendance/policy evidence invalidates a prior disposition for the current case, while the old decision remains in history. New later sessions do not by themselves reopen an earlier reviewed session. A removed or corrected-away case remains available in the history without a reopen action. A restricted, single-operator pilot access gate is available; it is not institutional SSO, role-based authorization, or per-user audit attribution.

## Student email conversations

On **Work Queue**, expand **Student Email History** and search by name or student ID. Pick **Open Conversation**. **AI-Assisted Response** is also available directly in the initial email preview.

Paste the latest student reply and choose **Generate Reply**. The assistant opens an editable draft based on the available policy and recorded conversation. If the policy does not resolve the case, the draft acknowledges the request and leaves the decision to staff.

Review and edit the text, then choose **Save Edited Reply** to keep it in the conversation without marking it sent. To send it, copy the text or open it in your mail app, send it manually, and select **Mark Reply as Sent**. Use **Record an Email You Sent** for prior messages from outside the app.

**Total Emails** adds **To Send** and **Sent**. Saved drafts do not count as sent. If a notice was marked sent by mistake, use **Review Sent Status** to restore it. Thread history stays in the current browser. **Clear Semester History** removes the correspondence for the selected semester while keeping the sent flags that prevent duplicate reminders. The optional LLM configuration in `.env.example` sends only derived topic labels and anonymous case signals. It does not receive the pasted email text, student identity, or full thread.

### Policy and email drafts

The Policy Center and reusable guidance controls are hidden by default. Saving an edited email records it in the browser conversation. The assistant still uses locally installed policy documents and conversation history to draft editable replies for staff review.

### HKUST GenAI API

Subscribe to **HKUST GenAI** in the [HKUST API Developer Portal](https://hkust.developer.azure-api.net/). Export the settings in `.env.example` in the terminal that starts Flask. The app sends the key in the `api-key` header for HKUST's standard endpoint. The current model list is in the [HKUST ITSO documentation](https://itso.hkust.edu.hk/services/general-it-services/generative-ai-tools/hkust-genai-api-service/supported-models). A draft shows **LLM assisted** when the service successfully prioritizes an action.

To test the connection with synthetic input, run this in the terminal where you configured the key:

```sh
python3 -c 'from services.case_assistant import model_priority; action, notice = model_priority({"medical"}, None, False, ["support", "manual"]); print("LLM connected" if action else (notice or "LLM is not configured"))'
```

## Excel inputs and storage

The original local data bundle included `ISOM5460_Master.xlsx` as the reference and initial master; real student workbooks are intentionally absent from GitHub. The active master is `data/semesters/2026-27_Fall-1_MSBA/ISOM5460/ISOM5460_Master.xlsx`. The unchanged reference in `data/excel_templates/master.xlsx` is used only to initialize missing storage. Originals are stored beneath the course in `sessions/Session_NN/Ln/YYYY-MM-DD/`, using the attendance date and original filename. Back up the whole course folder. These workbooks contain student information and stay local. On a fresh GitHub checkout, register your course master under **Database → Add a Course** and install the local policy documents using `POLICY_RAG.md`.

Use a complete school `.xlsx` export with the **Attendance Raw Data** sheet. The supplied blank-ID reader template is rejected. The reference master already contains the sample import. Its logged SHA-256 matches the available `CardReader_Mock.xlsx`, so uploading it displays **Already Processed**. The original is available in the local data bundle. Each Event Group must identify a semester and match a registered course.

The update module adapts the team's `attendance_fill.py`. It keeps section selection, Student ID matching, the G–M session mapping, and the row-level count of N marks in column N. It derives the attendance date from Event Start At (day/month/year or a native Excel timestamp) and cross-checks every check-in date. A blank check-in counts as absent. Pending or unspecified statuses are reported as warnings. An explicit Present/Absent contradiction stops the import. Additional sessions require the students to already be on the approved section roster. The app rejects unknown IDs and conflicts with existing dates or marks.

The existing import-log worksheet and its columns are preserved. Uploading another file for the same course, session, and section requires confirmation. The old original is kept on disk, and the active import row and attendance marks are replaced after confirmation. Marks from the old file that are absent from the replacement are cleared for that session. The same filename in a different session is a separate upload. Identical files are recognized by hash, and a reused source Event ID in a different session or section is a non-blocking warning. Internal identity is semester + course + section + session. A replacement does not requeue an already-sent email for the same Student ID and session. Workbook updates are written atomically and existing formulas are preserved.

The school workbook layout supports sections L1–L3 and seven template sessions. Cross-section attendance, legacy `.xls` exports, and automatic email delivery are outside this phase.

On first access, Flask moves a legacy `data/master.xlsx` to the course directory and migrates originals matched by hash to the import register. Unregistered originals stay in their legacy folder for recovery. If two different active masters are found, Flask stops migration and reports a conflict so neither workbook is lost. Session CSV exports are saved beside the section folders.

## Future Development

The following features are outside the active MVP. Previously implemented experimental learning and review features are preserved but disabled by default; the formal approval and exception workflows remain future work.

- Human-in-the-loop continuous learning and automatic knowledge extraction.
- Dynamic RAG knowledge base updates and incremental case embeddings.
- Historical case retrieval and institutional knowledge accumulation.
- Semester-end policy gap analysis and suggested policy amendments.
- Formal policy approval workflow.
- Formal approval of attendance exemptions and permanent section changes (temporary section transfers are supported separately).

For future development only, set `ATTENDANCE_CONTINUOUS_LEARNING=1` before starting Flask (or pass `continuous_learning=True` to `create_app` in isolated tests). Restart to apply. This enables the experimental Policy Center and reusable guidance controls. Existing registers, case indexes, historical reports and code remain intact. Static document indexing remains active; no case migration or indexing runs with the flag off.

<details><summary>Archived implementation notes for future development</summary>

### Policy Center and human feedback

**Policy Center** displays the unchanged approved Word policy, the separate pending operational guidance, and anonymized cases. The Policy Center shows official citations, OP rule IDs, and gaps. An internal proposed rule does not authorize a student exemption.

After saving an edited reply, choose **Keep Email Only** or **Review for Reuse**. Enter the anonymized inquiry and choose whether the result can be reused or saved only as a historical case. Select **Extract Knowledge**, review the editable entry and its conditions, then select **Confirm & Save Knowledge**. The draft extraction uses model-assisted categorization when configured and local rules otherwise. A case-only entry is retained for reporting. Confirmed reusable entries are searchable in the same course and semester. Edit or archive them in Policy Center.

The authoritative case register is `data/policies/learned/learned_knowledge.jsonl`. Excel registers are exported in `data/policies/learned/` and `data/policies/cases/`. One versioned vector entry is added per confirmed reusable case. HKUST vectors are optional and use fixed anonymous topic labels for case queries. Local lexical retrieval works offline. Earlier saved staff guidance migrates into Level 3 on first use. Official and operational Word documents stay in their separate folders and the registry records their approval status.

At semester end, select a semester in Policy Center and generate **Suggested Policy Updates**. The downloadable Word draft compares all source sections with saved cases and recorded draft reuse. It does not publish or approve any proposed changes.


</details>

- Official Program Event registration and advance alternative session arrangements.
- Program-approved attendance exemptions and student reassignment between sections.
- Alternative attendance verification and record adjustments with audit trails.
- Formal policy approval workflow and a version management interface.

## Current MVP implementation notes

### Operational follow-up draft update
The email reply endpoint retrieves operational rules using the current inquiry and relevant prior inbound correspondence. The editable draft now expresses the applicable v0.1 operational treatment, with rule IDs and staff-review status shown in the UI. Historical learned cases are excluded from responses in the default frozen MVP. Draft wording is rule-based, not a new LLM integration, and changes to policy wording require review of the rule renderer. No automatic attendance correction or email sending is introduced.

Focused regression checks: `python -m unittest discover -s tests -p 'test_followup.py' -v`. Full application tests require the dependencies in requirements.txt.

### Attendance timestamp validation
The default is DD/MM/YYYY. Native Excel datetimes and ISO timestamps remain supported. If the default interpretation is invalid or outside the broad semester calendar and MM/DD/YYYY is plausible, the upload asks for explicit confirmation before importing. Fall is provisionally checked against August–December; other terms use the broad academic year, not an official course timetable. If both interpretations are plausible, the default remains in effect. Archived originals use the recorded date to recover the original interpretation. No original workbook is rewritten.


### Offline evaluation
Historical learning evaluations exercise the preserved experimental services, not enabled MVP features. The regression suite in `tests/` is the reproducible validation available in this checkout. Run `python -m pytest --import-mode=importlib` and `node --test tests/*.js` from the application folder. The historical evaluation reports are not included in this repository. The evaluated draft engine uses local rules; optional model assistance is not required and is not tested in the offline evaluation.
