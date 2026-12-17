"""Official policy and proposed operational guidance with explicit authority metadata."""
from collections import Counter
from datetime import date
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from filelock import FileLock

from .database import atomic_write
from .knowledge_vectors import anonymous_signature, cosine, hkust_embeddings, url_is_hkust
from .policy_ingestion import W, extract_chunks, paragraph, tokens, vector

APPROVED_NAME = "Official_Attendance_Policy.docx"
OPERATIONAL_NAME = "Operational_Attendance_Guidelines_v0.1.docx"
OFFICIAL_ORIGINAL = "MSBA Attendance Policy_Email Templates.docx"
OFFICIAL_META = {"id": "approved-attendance", "title": "Official Attendance Policy", "type": "official",
                 "level": 1, "version": None, "approval_status": "Program approved",
                 "approval_authority": "Program Office", "effective_date": None,
                 "effective_note": "Email templates reference AY2026–27. No exact approval or effective date supplied.",
                 "path": "approved/" + APPROVED_NAME}
OPERATIONAL_META = {"id": "proposed-operations", "title": "Operational Attendance Guidelines", "type": "operational",
                    "level": 2, "version": "0.1", "approval_status": "Proposed — pending Program approval",
                    "approval_authority": None, "effective_date": None, "path": "operational/" + OPERATIONAL_NAME}

RULES = {
    "OP-01": {"category":"check_in", "topics":r"\b(?:check[ -]?in|scann?\w*|qr code|student card|swip\w*|tap(?:ped|ping)?\s+(?:my |the )?card|card reader)\b",
              "official":("scheduled",), "coverage":"Missing operational procedure",
              "gap":"The approved policy requires attendance, but does not specify which evidence can correct a missing check-in.",
              "amendment":"A missing check-in remains under review until authorized staff verify acceptable attendance evidence. Document the evidence, reviewer, and reason for any correction."},
    "OP-02": {"category":"alternative_session", "topics":r"\b(?:personal commitments?|personal reasons?|another section|other section|different section|alternative session|alternative section|switch(?:ed|ing)?\s+(?:to\s+)?(?:a\s+)?(?:different\s+|another\s+)?section|unregistered section)\b",
              "official":("notice","unregistered"), "coverage":"Partial coverage; potential conflict",
              "gap":"The approved policy prohibits attendance in an unregistered section. The proposed arrangement mentions professor approval but does not establish that it changes registration or the absence record.",
              "amendment":"An alternative section requires documented academic permission and confirmation that the student is authorized to attend that section. Professor permission alone does not waive the original absence. The Program Office must confirm any exemption separately."},
    "OP-03": {"category":"illness", "topics":r"\b(?:illness|sick|medical|flu|fever|covid|doctor|hospital)\b",
              "official":("notice","unregistered"), "coverage":"Partial coverage; potential conflict for alternative sections",
              "gap":"The approved policy excludes ordinary sick leave from exemption and requires notice and documents. It does not establish how an illness-related alternative session becomes authorized or recorded.",
              "amendment":"Staff should verify advance notice, supporting documents, and any authorized alternative session. Ordinary sick leave does not exempt an absence under the approved policy."},
    "OP-04": {"category":"program_event", "topics":r"\b(?:(?:official |required )?program event|programme event|program office.{0,35}(?:arranged|alternative|replacement))\b",
              "official":("notice","unregistered"), "coverage":"Missing specific exception; potential conflict",
              "gap":"The approved policy does not explicitly establish a Program-event exemption or the effect of missing the replacement session.",
              "amendment":"For a qualifying official Program event, document the Program Office arrangement in advance. Review verified replacement attendance before authorizing a change to the original absence. A missed replacement requires Program Office review."},
}


class PolicyLibrary:
    def __init__(self, directory, shared=None):
        self.root = Path(directory) / "policies"
        self.shared = Path(shared or self.root)
        self.lock_path = self.root / "policy_registry.lock"

    def _locate(self, metadata):
        choices = [self.root / metadata["path"]]
        if metadata["type"] == "official":
            choices += [self.root / "attendance_policy.docx", self.shared / metadata["path"],
                        self.shared / "attendance_policy.docx"]
        else:
            choices += [self.shared / metadata["path"]]
        return next((path for path in choices if path.is_file()), None)

    def initialize(self):
        self.root.mkdir(parents=True, exist_ok=True)
        registry = self.root / "policy_registry.json"
        # Construct the lock in the calling worker, not before Gunicorn forks.
        with FileLock(self.lock_path, timeout=5):
            previous = json.loads(registry.read_text(encoding="utf-8")) if registry.is_file() else {"documents":[]}
            documents = []
            for meta in (OFFICIAL_META, OPERATIONAL_META):
                src = self._locate(meta)
                if not src:
                    continue
                target = self.root / meta["path"]
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    atomic_write(target, lambda path: path.write_bytes(src.read_bytes()))
                documents.append({**meta, "sha256":sha256(target.read_bytes()).hexdigest()})
            current = {"documents":documents + [item for item in previous.get("documents", [])
                                                    if item.get("id") not in {OFFICIAL_META["id"], OPERATIONAL_META["id"]}]}
            if not registry.exists() or previous != current:
                atomic_write(registry, lambda p:p.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8"))
        return documents

    def document_path(self, document_id):
        self.initialize()
        meta = next((m for m in (OFFICIAL_META, OPERATIONAL_META) if document_id == m["id"]), None)
        path = self.root / meta["path"] if meta else None
        return path if path and path.is_file() else None

    def content(self):
        output = {"documents":[], "official":[], "operational":[], "rules":[]}
        for document in self.initialize():
            raw = (self.root / document["path"]).read_bytes()
            output["documents"].append(document)
            shared = {"document":document["title"], "document_type":document["type"], "authority_level":document["level"],
                      "version":document["version"], "approval_status":document["approval_status"]}
            if document["type"] == "official":
                output["official"] = [{**chunk, **shared} for chunk in extract_chunks(raw)]
            else:
                with ZipFile(BytesIO(raw)) as file:
                    body = ET.fromstring(file.read("word/document.xml")).find(W+"body")
                for position, node in enumerate(body if body is not None else [], 1):
                    if node.tag != W+"p" or not (value := paragraph(node)).strip():
                        continue
                    match = re.match(r"(OP-\d+)\b", value.strip())
                    item = {**shared, "section":(match[1] if match else "Operational guidance"),
                            "locator":f"Body block {position}", "excerpt":value}
                    output["operational"].append(item)
                    if match and match[1] in RULES:
                        output["rules"].append({**item, "id":match[1], **RULES[match[1]]})
        for rule in output["rules"]:
            rule["official_evidence"] = [chunk for chunk in output["official"] if chunk.get("topic") in rule["official"]]
        return output

    def vectors(self, content):
        """Persist policy citations and vectors once per source revision."""
        cache = self.root / "policy_vectors.json"
        source = {item["id"]:item["sha256"] for item in content["documents"]}
        remote_model = (os.environ.get("ATTENDANCE_EMBEDDING_MODEL", "text-embedding-3-small")
                        if os.environ.get("ATTENDANCE_LLM_API_KEY") and
                        url_is_hkust(os.environ.get("ATTENDANCE_LLM_ENDPOINT", "")) else None)
        with FileLock(cache.with_suffix(".lock"), timeout=12):
            try:
                previous = json.loads(cache.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                previous = {}
            if previous.get("source") == source and previous.get("requested_model") == remote_model:
                return previous
            corpus = content["official"] + content["operational"]
            df = Counter(term for chunk in corpus for term in set(tokens(chunk["excerpt"])))
            idf = {token:1+math.log((len(corpus)+1)/(frequency+1)) for token,frequency in df.items()}
            remote = hkust_embeddings([item["excerpt"] for item in corpus]) if remote_model else None
            indexed = {"source":source,"requested_model":remote_model,"remote_model":remote[0] if remote else None,
                       "idf":idf,"records":[{"citation":item,"local":vector(item["excerpt"],idf),
                                            "remote":remote[1][i] if remote else []}
                                           for i,item in enumerate(corpus)]}
            atomic_write(cache,lambda path:path.write_text(json.dumps(indexed,ensure_ascii=False),encoding="utf-8"))
            return indexed

    def relevant(self, text, content=None):
        content = content or self.content()
        direct = [rule for rule in content["rules"] if re.search(rule["topics"], text, re.I)]
        if not direct:
            return []
        index = self.vectors(content)
        query = vector(text,index["idf"])
        signature = anonymous_signature(text)
        remote = hkust_embeddings([signature]) if len(direct)>1 and signature and index["remote_model"] else None
        records = {item["citation"]["locator"]:item for item in index["records"]
                   if item["citation"]["authority_level"]==2}
        def rank(rule):
            item=records[rule["locator"]]
            local=sum(value*item["local"].get(term,0) for term,value in query.items())
            return local + (0.2*cosine(remote[1][0], item["remote"])
                            if remote and remote[0]==index["remote_model"] else 0)
        return sorted(direct,key=rank,reverse=True)

    def enrich(self, answer, text, context, operational=None):
        content = self.content()
        operational = self.relevant(text, content) if operational is None else operational
        official = [{**ref, "authority_level":1, "document_type":"official",
                     "approval_status":OFFICIAL_META["approval_status"], "version":None}
                    for ref in answer.get("policy_references", [])]
        for rule in operational:
            for chunk in content["official"]:
                if chunk.get("topic") in rule["official"] and not any(ref["locator"] == chunk["locator"] for ref in official):
                    official.append(chunk)
        alternative = any(rule["id"] == "OP-02" for rule in operational) or bool(
            re.search(r"\b(?:another|alternative|different|unregistered) section\b", text, re.I))
        conflict = [rule["id"] for rule in operational if "potential conflict" in rule["coverage"]
                    and (rule["id"] != "OP-03" or alternative)]
        if any(rule["id"] == "OP-04" for rule in operational):
            answer.update(mode="guidance", subject=None, body=None, manual_review=True,
                          review_reason="Confirm the Program arrangement and attendance evidence.")
            answer["summary"] = "The official policy does not establish the requested Program-event exemption. Confirm the advance arrangement and verified alternative attendance."
        gap = answer["mode"] == "guidance" or (answer.get("manual_review") and bool(operational))
        outcome = {
            "case_summary": answer["summary"],
            "verified_attendance": {"absence_count":context["absences"], "selected_session":context.get("current_notice"),
                                    "conflicting_sessions":context["conflicting_sessions"]} if context else None,
            "official":official, "operational":operational, "policy_gap":bool(gap or conflict),
            "official_coverage": "Clarification required" if gap or conflict else "Applicable approved clauses identified" if official else "No specific approved clause identified",
            "potential_conflicts":conflict, "category":operational[0]["category"] if operational else "other",
            "gap_summary":" ".join(rule["gap"] for rule in operational) if operational and (gap or conflict) else
                "The approved policy does not resolve this case. Confirm the facts and applicable treatment with the Program Office." if gap else None,
        }
        if conflict:
            answer["manual_review"] = True
        if answer["mode"] == "guidance" and operational:
            answer["recommended_actions"].append(
                "Use the proposed operational guidance for internal review only. Verify the evidence and any Program Office authorization before deciding this case."
            )
        if answer["mode"] == "guidance":
            name = context["name"] if context else "Student"
            notice = (context or {}).get("current_notice") or {}
            mentioned_sessions = set(re.findall(r"\bsession\s*#?(\d+)\b", text, re.I))
            mentioned_dates = set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", text))
            if (mentioned_sessions - {str(notice.get("session"))}
                    or mentioned_dates - {notice.get("date")}
                    or re.search(r"\b(?:another|different|other)\s+(?:class|session|date)\b", text, re.I)):
                notice = {}
            greeting = "Thank you for explaining the circumstances."
            if any(rule["id"] == "OP-01" for rule in operational):
                greeting = "Thank you for letting us know that you could not record your check-in."
            review = "The MSBA Program Office will review the attendance evidence"
            if (context or {}).get("course"):
                review += f" for {context['course']}"
                if notice.get("session"):
                    review += f", Session {notice['session']}"
                    if notice.get("date"):
                        review += " on " + date.fromisoformat(notice["date"]).strftime("%d %B %Y").lstrip("0")
            review += " and follow up once we have checked the record."
            answer["acknowledgment"] = f"Dear {name},\n\n{greeting} {review}\n\nBest regards,\nMSBA Program Office"
            if operational:
                # Offer an editable acknowledgment, never a provisional decision.
                answer["provisional_reply"] = {
                    "subject": (f"{context['course']} attendance follow-up" if context else "Attendance follow-up"),
                    "body": answer["acknowledgment"],
                    "rule_ids": [rule["id"] for rule in operational],
                }
        answer["policy_analysis"] = outcome
        return answer
