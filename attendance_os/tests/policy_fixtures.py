"""Synthetic policy inputs for automated tests only.

These documents exercise the parser and the two authority levels. Their
invented wording is not an approved policy or a copy of a private source.
"""
from hashlib import sha256
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from services import followup
from services.policy_ingestion import W, build_index
from services.policy_library import APPROVED_NAME, OPERATIONAL_NAME

OFFICIAL_PARAGRAPHS = (
    "MSBA Attendance Policy — SYNTHETIC TEST FIXTURE",
    "Attendance at all your scheduled classes is MANDATORY in this fictional course.",
    "Students who are late should consult the fictional course office.",
    "Students who leave the class early should contact the fictional office.",
    "Sit-in/ walk-in attendance in an unregistered class or section is not allowed in this example.",
    "Students must notify the fictional office in advance. Supporting documents are required for this test case.",
    "However, normal sick leave is recorded and an exemption will not be granted in this example.",
    'If a student has more than 3 absence records out of 8 sessions in this example, '
    'they are required to withdraw from the course with a "W" grade.',
    "Course instructors have the discretion to set stricter rules in this example.",
    "Email templates for class absence",
)
OPERATIONAL_EXCERPTS = {
    "OP-01": "OP-01 | Synthetic missed check-in\nTest procedure for reviewing the recorded check-in.",
    "OP-02": "OP-02 | Synthetic alternate section\nTest procedure for reviewing evidence of a section change.",
    "OP-03": "OP-03 | Synthetic illness scenario\nTest procedure for reviewing a mock medical document.",
    "OP-04": "OP-04 | Synthetic program event\nTest procedure for reviewing a planned replacement session.",
}


def _add_paragraph(parent, text):
    run = ET.SubElement(ET.SubElement(parent, W + "p"), W + "r")
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if index:
            ET.SubElement(run, W + "br")
        ET.SubElement(run, W + "t").text = line


def _write_fixture(path, paragraphs, template_rows=()):
    document = ET.Element(W + "document")
    body = ET.SubElement(document, W + "body")
    for text in paragraphs:
        _add_paragraph(body, text)
    if template_rows:
        table = ET.SubElement(body, W + "tbl")
        for text in template_rows:
            cell = ET.SubElement(ET.SubElement(table, W + "tr"), W + "tc")
            _add_paragraph(cell, text)
    # Only the document part is needed by the ingestion code under test.
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "w") as package:
        package.writestr("word/document.xml", ET.tostring(document, encoding="utf-8"))


def install_policy_fixtures(directory, add_cleanup):
    """Install and index both synthetic sources in a per-test temporary directory."""
    official = directory / "policies" / "approved" / APPROVED_NAME
    operational = directory / "policies" / "operational" / OPERATIONAL_NAME
    rows = []
    for count in (1, 2, 3):
        title = f"Absent for {count} session" + ("s" if count > 1 else "")
        warning = "WARNING: " if count == 3 else ""
        rows.extend((
            f"Template {count}: {title}",
            f"Subject: {warning}{title}\nSynthetic reminder.\nReference limit: more than 3 absence records out of 8 sessions.",
        ))
    _write_fixture(official, OFFICIAL_PARAGRAPHS, rows)
    _write_fixture(
        operational,
        ("Operational Attendance Guidelines — SYNTHETIC PROPOSED FIXTURE", *OPERATIONAL_EXCERPTS.values()),
    )
    index = directory / "index.json"
    build_index(official, index)

    # Recognize only the initial synthetic revisions. An edited document still
    # exercises the production fingerprint mismatch and staff-review path.
    revisions = {rule: sha256(text.encode()).hexdigest() for rule, text in OPERATIONAL_EXCERPTS.items()}
    fingerprints = patch.dict(followup.KNOWN_REVISIONS, revisions, clear=True)
    fingerprints.start()
    add_cleanup(fingerprints.stop)
    environment = patch.dict("os.environ", {
        "ATTENDANCE_POLICY_PATH": str(official),
        "ATTENDANCE_VECTOR_INDEX": str(index),
        "ATTENDANCE_LLM_ENDPOINT": "",
        "ATTENDANCE_LLM_API_KEY": "",
        "ATTENDANCE_LLM_MODEL": "",
    })
    environment.start()
    add_cleanup(environment.stop)
    return official, index
