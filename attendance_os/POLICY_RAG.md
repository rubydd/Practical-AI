# Phase 3 Policy RAG

The standalone module reads the supplied MSBA Word policy and templates. The same module powers the Flask email queue. Upload attendance or select **Load Saved Email Tasks**, then open **View Email → Policy Evidence**. Staff-review cases appear under **Policy Exceptions — No Draft Available**. If the policy is missing or stale, attendance remains saved and drafts can be retried with **Refresh Email Tasks**.

## Run locally

From the `attendance_os` folder, use Python 3.11 or newer.

```sh
python test_rag.py --rebuild
python test_rag.py --student-name "Mock Student" --course-code ISOM5460 --section L1 --attendance-date 2026-12-06 --session-number 4 --absences 2 --course-sessions 8
python -m unittest discover -s tests -v
```

The rebuild command reads `data/policies/approved/Official_Attendance_Policy.docx` and writes `data/vector_store/policy_index.json`. The CLI accepts optional `--source` and `--index` paths. The shell environment equivalents are `ATTENDANCE_POLICY_PATH` and `ATTENDANCE_VECTOR_INDEX`, documented in `.env.example`. There is no API key or network dependency. Rebuild after a policy revision. The CLI returns manual review if the source or index is missing or the index fingerprint no longer matches the source.

## Automated tests and local policy validation

Run `python -m pytest --import-mode=importlib -v` from `attendance_os`.
The tests generate a synthetic Official Policy and a separate proposed
Operational Guidelines fixture in temporary directories. They exercise
document parsing, source authority, draft behavior, and revision handling
without access to private files or an API key.

To validate behavior against your authorized documents, keep the official
source in `data/policies/approved/` and the proposed guidelines in
`data/policies/operational/`. Rebuild the local index and review the
resulting drafts with the local app. Passing CI does not validate the
wording or interpretation of those documents.

## Retrieval and drafting

- `policy_ingestion.py` reads Word XML in document order within each section, keeps the text of each policy clause and whole email template, and links supporting-document and sick-leave language. The JSON index includes the document fingerprint, exact excerpts, table row or body block locators, and sparse TF-IDF vectors.
- `rag.py` ranks chunks using cosine similarity. It checks the structured absence count against the template's exact threshold and verifies the withdrawal wording against the source. Similarity alone cannot authorize a draft.
- `email_generator.py` renders the subject and body locally from retrieved evidence and supplied attendance facts. Names and recipients are inserted locally. Policy excerpts are returned separately for staff review.

The document supports reminders for one and two absences and a formal warning for three. More than three absences go to staff review because there is no matching template. The withdrawal rule is stated for eight-session courses. Drafts include that consequence only when the input confirms the course has eight sessions. A known mismatch at the warning threshold, an exception, an unresolved status, or conflicting clauses returns manual review. The warning excerpt retains the source's conditional consequences. The draft limits itself to the supported warning and, when confirmed applicable, the eight-session withdrawal provision.

The absence count comes from the caller. The module never reads attendance spreadsheets or sends email.

The assistant can also use a separate proposed operational source. The Policy Center, case retrieval, knowledge extraction and updates, and semester-end review are disabled by default. Static document retrieval and indexing remain enabled. See the application README for the preserved future-development workflow.
