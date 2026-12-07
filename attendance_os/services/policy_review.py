"""Generate the semester-end Word proposal without changing any policy source."""
from collections import Counter
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from xml.etree import ElementTree as ET

from .database import atomic_write, semester_folder
from .learned_knowledge import CATEGORIES
from .policy_ingestion import W

TEMPLATE = Path(__file__).parent / "assets" / "policy_review_template.docx"


def report_path(root, semester):
    return Path(root) / "reviews" / "semester_end" / f"Suggested_Attendance_Policy_Updates_{semester_folder(semester)}.docx"


def _draft_paragraphs(semester, content, records):
    rules = content["rules"]
    if not content["official"] or {item["id"] for item in rules} != {"OP-01","OP-02","OP-03","OP-04"}:
        raise ValueError("The complete approved policy and all four proposed rules are required.")
    active = [item for item in records if item["semester"] == semester and item["review_status"] == "confirmed"]
    counts = Counter(item["category"] for item in active if item.get("observed"))
    reusable = [item for item in active if item["reusable"]]
    paragraphs = [
        ("Title", f"Suggested Attendance Policy Updates — {semester}"),
        ("Heading2", "Draft — For Program Office Review and Approval"),
        ("Heading1", "Executive Summary"),
        ("Normal", f"This review compares the approved attendance policy with all four operational proposals and {len(active)} active case records saved for the selected semester. {len(reusable)} records are confirmed for staff reuse. Counts describe saved records, not the number of inquiries received."),
        ("Normal", "The original approved document governs decisions. Course-level discretion, Program authorization, and verified evidence remain relevant. The proposals below require formal Program Office review."),
        ("Heading1", "Official Policy and Operational Guidelines Comparison"),
    ]
    official = content["official"]
    paragraphs.append(("Normal", "Approved source sections reviewed include all attendance clauses and the three absence notice templates. The topics below reflect the section structure of the source."))
    topic_names = {"scheduled":"scheduled and mandatory attendance","start":"scheduled start time",
                   "late":"lateness","departure":"early departure","unregistered":"unregistered sections",
                   "notice":"advance notice, supporting documents, and ordinary sick leave",
                   "withdrawal":"withdrawal threshold in eight-session courses",
                   "course_discretion":"stricter instructor policies"}
    for item in official:
        label = topic_names.get(item.get("topic"), item["section"].split(" / ")[-1])
        paragraphs.append(("Normal", f"{label.capitalize()} ({item['locator']})."))
    for rule in rules:
        paragraphs.extend([("Heading2", rule["id"]+"  "+CATEGORIES[rule["category"]]),
                           ("Normal",rule["coverage"]+". "+rule["gap"])])
    other_operational = [item for item in content["operational"] if not item["section"].startswith("OP-")]
    paragraphs.append(("Normal", f"The comparison also reviewed {len(other_operational)} operational document blocks covering purpose, authority, implementation boundaries, and semester-end review. Professor permission and Program approval serve different functions."))
    paragraphs.append(("Heading1","Identified Policy Gaps"))
    for rule in rules:
        paragraphs.append(("Normal", f"{rule['id']}. {rule['gap']} Document comparison. Recorded cases in this category: {counts[rule['category']]}."))
    unmatched = [item for item in active if item["category"] == "other"]
    if not active:
        paragraphs.append(("Normal","No case records were saved for this semester. The proposed gaps come from document comparison alone."))
    for item in unmatched:
        paragraphs.append(("Normal",f"Recorded case {item['id'][:8]}. {item['scenario']} {item['gap']}"))
    paragraphs.append(("Heading1","Proposed Policy Amendments"))
    for number, rule in enumerate(rules, 1):
        cited = [item for item in official if item.get("topic") in rule["official"]]
        paragraphs.append(("Heading2", f"REC-{number:02d}  {rule['id']}"))
        for item in cited:
            paragraphs.append(("Normal",f'Existing approved wording ({item["locator"]}): ' + "\n".join(line.strip() for line in item["excerpt"].splitlines())))
        paragraphs.extend([
            ("Normal",f"Proposed operational evidence ({rule['locator']}): {rule['excerpt']}"),
            ("Normal",f"Suggested amendment: {rule['amendment']}"),
            ("Normal",f"Rationale: {rule['gap']} Relevant saved cases: {counts[rule['category']]}. Required approval: Program Office."),
        ])
    for number, item in enumerate(unmatched, 1):
        if item["suggested_clarification"]:
            paragraphs.extend([("Heading2",f"CASE-REC-{number:02d}  {item['id'][:8]}"),
                               ("Normal",f"Observed scenario: {item['scenario']} Related approved references: {', '.join(item['official_references']) or 'None recorded'}."),
                               ("Normal",f"Suggested clarification: {item['suggested_clarification']} Supporting saved cases for this entry: 1. Required approval: Program Office.")])
    paragraphs.append(("Heading1","Cases Requiring Program Clarification"))
    if not active:
        paragraphs.append(("Normal","There are no saved individual cases to review for this semester."))
    for item in active:
        paragraphs.append(("Normal", f"Case {item['id'][:8]} ({CATEGORIES[item['category']]}). {item['scenario']} {item['gap']}"))
    for category in CATEGORIES:
        practices = [item for item in reusable if item["category"] == category]
        if practices:
            for item in sorted(practices, key=lambda record:-record["reuse_count"]):
                paragraphs.append(("Normal",f"Staff experience {item['id'][:8]}. {item['learned_knowledge'] or item['reply']} Limitations: {item['limitations']} Recorded draft reuses: {item['reuse_count']}."))
            if len({item["reply"] for item in practices}) > 1:
                paragraphs.append(("Normal", f"{CATEGORIES[category]} has different recorded responses. Compare circumstances and approvals before deciding whether the practices conflict."))
    paragraphs.extend([
        ("Heading1","Recommendations for Formal Approval"),
        ("Normal","Confirm the applicable authority, evidence, and effective date for each proposed amendment. Review any alternative-section wording against the existing prohibition on unregistered attendance."),
        ("Normal","Retain the existing approved version until a formally approved replacement is issued. Archive the previous version and keep individual case outcomes separate from policy.")
    ])
    return paragraphs


def generate_review(library, semester, records):
    target = report_path(library.root, semester)
    target.parent.mkdir(parents=True, exist_ok=True)
    contents = _draft_paragraphs(semester, library.content(), records)

    def write(path):
        with ZipFile(TEMPLATE) as original, ZipFile(path, "w", ZIP_DEFLATED) as report:
            for name in original.namelist():
                data = original.read(name)
                if name == "word/document.xml":
                    ET.register_namespace("w", W[1:-1])
                    ET.register_namespace("r","http://schemas.openxmlformats.org/officeDocument/2006/relationships")
                    document = ET.fromstring(data)
                    document.attrib.pop("{http://schemas.openxmlformats.org/markup-compatibility/2006}Ignorable",None)
                    body = document.find(W+"body")
                    section = body.find(W+"sectPr")
                    for child in list(body):
                        body.remove(child)
                    for style, text in contents:
                        p = ET.SubElement(body,W+"p")
                        properties = ET.SubElement(p,W+"pPr")
                        ET.SubElement(properties,W+"pStyle",{W+"val":style})
                        for index, line in enumerate(text.splitlines()):
                            run = ET.SubElement(p,W+"r")
                            if index:
                                ET.SubElement(run,W+"br")
                            node=ET.SubElement(run,W+"t",{"{http://www.w3.org/XML/1998/namespace}space":"preserve"})
                            node.text=line
                    body.append(section)
                    data=ET.tostring(document,encoding="utf-8",xml_declaration=True)
                report.writestr(name,data)
    atomic_write(target,write)
    return target
