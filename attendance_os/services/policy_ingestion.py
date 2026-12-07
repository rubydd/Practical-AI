"""Parse the supplied Word policy and build a persisted, local TF-IDF vector index."""
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SOURCE_NAME = "MSBA Attendance Policy_Email Templates.docx"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
VERSION = 1

# Each lead identifies a complete clause in the supplied policy.
CLAUSES = {
    "scheduled": "attendance at all your scheduled classes",
    "start": "class will start",
    "late": "students who are late",
    "departure": "students who leave the class early",
    "unregistered": "sit-in/ walk-in",
    "notice": "students must notify",
    "sick_leave": "however, normal sick leave",
    "withdrawal": "if a student has more than",
    "course_discretion": "course instructors have the discretion",
}


def policy_path():
    configured = os.environ.get("ATTENDANCE_POLICY_PATH")
    if configured:
        return Path(configured)
    approved = ROOT / "data/policies/approved/Official_Attendance_Policy.docx"
    return approved if approved.is_file() else ROOT / "data/policies/attendance_policy.docx"


def index_path():
    return Path(os.environ.get("ATTENDANCE_VECTOR_INDEX", ROOT / "data/vector_store/policy_index.json"))


def paragraph(node):
    return "".join(
        item.text or "" if item.tag == W + "t" else
        "\n" if item.tag in (W + "br", W + "cr") else
        "\t" if item.tag == W + "tab" else ""
        for item in node.iter()
    )


def extract_chunks(content):
    with ZipFile(BytesIO(content)) as archive:
        body = ET.fromstring(archive.read("word/document.xml")).find(W + "body")
    if body is None:
        raise ValueError("The policy document has no readable body.")

    chunks = []

    def add(kind, section, locator, excerpt, **tags):
        chunks.append({"id": f"chunk-{len(chunks)+1:02d}", "kind": kind, "section": section,
                       "locator": locator, "excerpt": excerpt, **tags})

    heading = paragraph(body[0]).strip() if len(body) and body[0].tag == W + "p" else ""
    if not heading.startswith("MSBA Attendance Policy"):
        raise ValueError("The expected MSBA Attendance Policy heading is missing.")

    # Pair the notice obligation and sick-leave qualification into one chunk.
    notice = None
    for position, node in enumerate(body, 1):
        if node.tag != W + "p":
            continue
        value = paragraph(node)
        if not value.strip() or value.strip() == heading:
            continue
        if value.strip().casefold() == "email templates for class absence":
            if notice:
                add("policy", heading, notice[0], notice[1], topic="notice")
                notice = None
            heading = value.strip()
            continue
        locator = f"Body paragraph at block {position}"
        topic = next((key for key, lead in CLAUSES.items() if value.strip().casefold().startswith(lead)), "other")
        if topic == "notice":
            notice = (locator, value)
        elif topic == "sick_leave" and notice:
            add("policy", heading, f"{notice[0]} and block {position}", notice[1]+"\n"+value, topic="notice")
            notice = None
        else:
            if notice:
                add("policy", heading, notice[0], notice[1], topic="notice")
                notice = None
            add("policy", heading, locator, value, topic=topic)
    if notice:
        add("policy", heading, notice[0], notice[1], topic="notice")

    for table_number, table in enumerate(body.findall(W + "tbl"), 1):
        template = None
        for row_number, row in enumerate(table.findall(W + "tr"), 1):
            cells = ["\n".join(paragraph(p) for p in cell.findall(W + "p"))
                     for cell in row.findall(W + "tc")]
            value = "\n".join(cells)
            match = re.fullmatch(r"Template\s+\d+:\s+Absent for\s+(\d+)\s+sessions?", value.strip(), re.I)
            if match:
                if template:
                    raise ValueError("A policy template heading has no body.")
                template = (value.strip(), int(match[1]), row_number)
            elif value.strip() and template:
                title, threshold, start = template
                add("template", f"Email templates for class absence / {title}",
                    f"Table {table_number}, rows {start}–{row_number}", title+"\n"+value, threshold=threshold)
                template = None
            elif value.strip():
                add("table", "Email templates for class absence", f"Table {table_number}, row {row_number}", value)
        if template:
            raise ValueError("A policy template heading has no body.")
    return chunks


def tokens(text):
    return re.findall(r"[a-z]+|\d+", text.casefold())


def vector(text, idf):
    terms = Counter(tokens(text))
    weights = {term: (1+math.log(count))*idf[term] for term, count in terms.items() if term in idf}
    norm = math.sqrt(sum(value**2 for value in weights.values()))
    return {term: value/norm for term, value in weights.items()} if norm else {}


def build_index(source=None, target=None):
    source, target = Path(source or policy_path()), Path(target or index_path())
    content = source.read_bytes()
    chunks = [{**chunk, "document_type":"official", "authority_level":1, "version":None,
               "approval_status":"Program approved"} for chunk in extract_chunks(content)]
    if not chunks:
        raise ValueError("The policy has no indexable content.")
    document_frequency = Counter(term for chunk in chunks for term in set(tokens(chunk["excerpt"])))
    idf = {term: 1+math.log((1+len(chunks))/(1+frequency)) for term, frequency in document_frequency.items()}
    index = {"version": VERSION, "document": SOURCE_NAME if source.name in {"attendance_policy.docx", "Official_Attendance_Policy.docx"} else source.name,
             "sha256": sha256(content).hexdigest(), "idf": idf, "chunks": chunks,
             "vectors": [vector(chunk["excerpt"], idf) for chunk in chunks]}
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_text(json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return index


def load_index(source=None, target=None):
    source, target = Path(source or policy_path()), Path(target or index_path())
    fingerprint = sha256(source.read_bytes()).hexdigest()
    index = json.loads(target.read_text(encoding="utf-8"))
    if index.get("version") != VERSION or index.get("sha256") != fingerprint:
        raise ValueError("The vector index is stale. Rebuild it from the current policy.")
    if not index["chunks"] or len(index["chunks"]) != len(index["vectors"]):
        raise ValueError("The policy vector index is incomplete.")
    return index
