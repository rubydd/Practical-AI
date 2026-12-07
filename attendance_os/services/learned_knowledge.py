"""Human-confirmed, anonymized case records and incrementally stored retrieval vectors."""
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from datetime import datetime, timezone
from uuid import uuid4

from filelock import FileLock
from openpyxl import Workbook

from .case_assistant import model_priority, signals
from .database import atomic_write
from .knowledge_vectors import anonymous_signature, cosine, hkust_embeddings
from .staff_guidance import PERSONAL_PATTERN, searchable
from .followup import safe_procedure, ONE_OFF

CATEGORIES = {
    "check_in":"Missing or unsuccessful check-in",
    "alternative_session":"Alternative section or personal commitment",
    "illness":"Illness",
    "program_event":"Official Program event",
    "other":"Other attendance case",
}
FIELDS = {"inquiry":5000, "scenario":1200, "student_request":1000, "circumstances":1500,
          "reply":4000, "administrative_decision":1200, "learned_knowledge":1500,
          "limitations":1500, "gap":1500, "suggested_clarification":1500, "reasoning":1500}


# Domain concepts supplement lexical overlap with transparent paraphrase
# groups. They are NOT general-purpose embeddings or learned semantics.
CONCEPTS = {
    'recruitment':r'\b(?:job interview|interview|hiring (?:meeting|interview)|recruitment (?:meeting|interview)|prospective employer|recruiter)\b',
    'bereavement':r'\b(?:bereavement|funeral|death in (?:the |my )?family|family member (?:died|passed away))\b',
    'transport':r'\b(?:train (?:delay|cancellation)|rail (?:delay|disruption)|flight (?:delay|cancellation)|transport (?:delay|disruption)|public transit disruption)\b',
    'technical_failure':r'\b(?:check[ -]?in|qr code|card reader|scan|student card|swipe)\b',
    'program_event':r'\b(?:program(?:me)? event|official event|program office arranged)\b',
    'medical':r'\b(?:illness|sick|medical|fever|flu|doctor|hospital)\b',
    'alternative_section':r'\b(?:another section|different section|alternative section|other section|switch(?:ed|ing)? sections?)\b',
}

def concepts(text):
    return {key for key, pattern in CONCEPTS.items() if re.search(pattern,text,re.I)}

def negated_concepts(text):
    return {key for key,pattern in CONCEPTS.items() if re.search(r"\b(?:not|no|never|without|didn['’]t|wasn['’]t)\b[^.!?\n]{0,30}"+pattern,text,re.I)}

def extract_procedure(reply):
    for sentence in re.split(r'(?<=[.!?])\s+|\n+', reply):
        sentence = re.sub(r'^Dear\s+[^,]+,\s*','',sentence.strip(),flags=re.I)
        sentence = re.sub(r'^(?:We|The Program Office) will\s+','',sentence,flags=re.I)
        sentence = re.sub(r'^Please (?:share|send|forward|provide)\s+','Request ',sentence,flags=re.I)
        if step := safe_procedure(sentence):
            return step[0].upper()+step[1:]+'.'
    return ''


def clean_fields(payload, context=None):
    cleaned = {}
    for field, limit in FIELDS.items():
        text = payload.get(field, "")
        if not isinstance(text, str) or len(text.strip()) > limit:
            raise ValueError(f"Invalid text length for {field.replace('_', ' ')}.")
        cleaned[field] = text.strip()
    full = "\n".join(cleaned.values())
    identifiers = [context.get("name"), context.get("student_id")] if context else []
    if PERSONAL_PATTERN.search(full) or any(item and item.casefold() != "student" and
            re.search(r"(?<!\w)"+re.escape(item)+r"(?!\w)", full, re.I) for item in identifiers):
        raise ValueError("Remove personal names, student IDs, addresses, and exact dates before saving case knowledge.")
    return cleaned


def extract_candidate(payload, context, analysis):
    fields = clean_fields(payload, context)
    if not fields["inquiry"] or not fields["reply"]:
        raise ValueError("Provide an anonymized inquiry and the human-written reply before extraction.")
    category = analysis["category"]
    tags = signals(fields["inquiry"])
    reply_sentences = re.split(r"(?<=[.!?])\s+|\n+", fields["reply"])
    human_treatment = next((line.strip() for line in reply_sentences if re.search(
        r"\b(?:absence|attendance record)\b.{0,45}\b(?:remains|retained|was corrected|was approved|will be reviewed)\b",
        line, re.I)), "")
    reply_intent = signals(fields["reply"])
    priority, model_notice = model_priority(
        tags, None, False, ["manual", "attendance", "approval", "support"],
        {"human_reply_topics":sorted(reply_intent), "has_explicit_treatment":bool(human_treatment)},
    )
    conditions = fields["limitations"] or "Verify that the facts and approval status match. This example does not authorize a change to attendance."
    action_keys = {"manual":"Refer a similar unresolved request for Program Office review.",
                   "attendance":"Verify the original attendance evidence before deciding how to respond.",
                   "approval":"Verify any existing approval and who issued it before applying this example.",
                   "support":"Verify the supporting information before relying on this example."}
    return {**fields, "category":category,
            "scenario":fields["scenario"] or fields["inquiry"][:250],
            "student_request":fields["student_request"] or fields["inquiry"],
            "administrative_decision":fields["administrative_decision"] or human_treatment[:1200],
            "circumstances":fields["circumstances"] or ", ".join(sorted(tags)).replace("_"," "),
            "learned_knowledge":fields["learned_knowledge"] or extract_procedure(fields["reply"]) or action_keys.get(priority, action_keys["manual"]),
            "limitations":conditions, "gap":fields["gap"] or analysis["gap_summary"] or "",
            "suggested_clarification":fields["suggested_clarification"] or "Clarify what evidence is required and who may approve the requested treatment.",
            "reusable":payload.get("reusable") is True and not ONE_OFF.search(" ".join(fields.values())), "authority_level":3,
            "official_references":analysis["official_references"], "operational_rule_ids":analysis["operational_rule_ids"],
            "model_notice":model_notice, "model_used":bool(priority),
            "reuse_assessment":("Case-specific treatment is mentioned. Verify the conditions and obtain a new decision when required."
                                if human_treatment else "Potentially reusable if the evidence and circumstances match.")}


class LearnedKnowledge:
    def __init__(self, directory):
        self.root = Path(directory) / "policies"
        self.folder = self.root / "learned"
        self.path = self.folder / "learned_knowledge.jsonl"
        self.index = self.folder / "vector_index"
        self.lock = FileLock(self.folder / "case_register.lock", timeout=8)

    def _read(self):
        if self.path.is_file():
            return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return []

    @staticmethod
    def _digest(entry):
        keys = ("scenario", "inquiry", "category", "learned_knowledge", "limitations")
        return sha256("\n".join(entry.get(key,"") for key in keys).encode()).hexdigest()[:20]

    def _vector_path(self, entry):
        return self.index / f"{entry['id']}-{self._digest(entry)}.json"

    def _write_vector(self, entry):
        if not entry["reusable"] or entry["review_status"] != "confirmed":
            return
        path = self._vector_path(entry)
        if path.is_file():
            return
        text = " ".join(entry[key] for key in ("scenario","inquiry","learned_knowledge"))
        lexical = dict(Counter(searchable(text).split()))
        signature = anonymous_signature(text)
        learned = hkust_embeddings([signature]) if signature else None
        payload = {"case_id":entry["id"], "revision":self._digest(entry), "authority_level":3,
                   "lexical":lexical, "hkust_model":learned[0] if learned else None,
                   "hkust_vector":learned[1][0] if learned else []}
        self.index.mkdir(parents=True, exist_ok=True)
        atomic_write(path, lambda file:file.write_text(json.dumps(payload), encoding="utf-8"))

    def _publish(self, entries):
        atomic_write(self.path, lambda path:path.write_text(
            "".join(json.dumps(entry, ensure_ascii=False)+"\n" for entry in entries), encoding="utf-8"))
        self._write_registers(entries)

    def _write_registers(self, entries):
        book = Workbook()
        sheet = book.active
        sheet.title = "Case Register"
        columns = ("id","semester","course","created_at","category","inquiry","scenario","student_request",
                   "circumstances","reply","administrative_decision","learned_knowledge","limitations",
                   "official_references","operational_rule_ids","gap","suggested_clarification",
                   "authority_level","review_status","reusable","reuse_count")
        sheet.append(columns)
        for entry in entries:
            row = [json.dumps(entry.get(key), ensure_ascii=False) if isinstance(entry.get(key),(list,dict))
                   else entry.get(key) for key in columns]
            sheet.append(row)
            # Ensure user-supplied strings never become spreadsheet formulas.
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value,str):
                    cell.data_type = "s"
        sheet.freeze_panes = "D2"
        for path in (self.folder / "case_register.xlsx", self.root / "cases" / "case_register.xlsx"):
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(path, book.save)
        book.close()

    def _initialize(self):
        if self.path.exists():
            return
        entries = []
        legacy = self.root / "staff_guidance.json"
        if legacy.is_file():
            for item in json.loads(legacy.read_text(encoding="utf-8")).get("entries", []):
                semester, course = item["scope"].rsplit(":",1)
                fields = {field:"" for field in FIELDS}
                fields.update(scenario=item["scenario"], reply=item["reply"],
                              limitations="Legacy staff example. Verify its applicability before reuse.")
                entry = {**fields,"id":item["id"],"semester":semester,"course":course,"category":"other",
                         "created_at":item["updated"],"updated_at":item["updated"],"official_references":[],
                         "operational_rule_ids":[],"authority_level":3,"review_status":"confirmed",
                         "reusable":True,"reuse_count":0,"observed":True}
                self._write_vector(entry)
                entries.append(entry)
        self._publish(entries)

    def list_cases(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.lock:
            self._initialize()
            return self._read()

    def save(self, semester, course, fields, analysis, reusable, case_id=None):
        if not fields["scenario"] or not fields["inquiry"]:
            raise ValueError("Enter an anonymized inquiry and a generalized scenario.")
        if reusable and (not fields["reply"] or not fields["limitations"] or
                         len(set(searchable(fields["scenario"]).split())) < 2):
            raise ValueError("Reusable entries need a specific scenario, human reply, and conditions or limitations.")
        if ONE_OFF.search(" ".join(fields.values())):
            reusable = False
        category = analysis["category"]
        if category not in CATEGORIES:
            raise ValueError("Unknown case category.")
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.lock:
            self._initialize()
            entries = self._read()
            previous = next((item for item in entries if item["id"] == case_id), None) if case_id else None
            if case_id and (not previous or (previous["semester"], previous["course"]) != (semester, course)):
                raise ValueError("The selected case was not found in this course and semester.")
            if not previous:
                def norm(text):
                    return " ".join(text.casefold().split())
                previous = next((entry for entry in entries if entry["semester"]==semester and entry["course"]==course
                                 and entry["review_status"]!="archived" and norm(entry["scenario"])==norm(fields["scenario"])
                                 and norm(entry["inquiry"])==norm(fields["inquiry"])), None)
            now = datetime.now(timezone.utc).isoformat()
            item = {**fields, "id":previous["id"] if previous else uuid4().hex, "semester":semester, "course":course,
                    "category":category, "created_at":previous["created_at"] if previous else now, "updated_at":now,
                    "official_references":analysis["official_references"], "operational_rule_ids":analysis["operational_rule_ids"],
                    "authority_level":3, "review_status":"confirmed", "reusable":bool(reusable),
                    "provenance":"staff-confirmed anonymized response",
                    "reuse_count":previous.get("reuse_count",0) if previous else 0, "observed":True}
            self._write_vector(item)
            if previous:
                entries[entries.index(previous)] = item
            else:
                entries.append(item)
            self._publish(entries)
            return item, previous is not None

    def set_status(self, case_id, *, archive=False):
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.lock:
            self._initialize()
            entries=self._read()
            item=next((entry for entry in entries if entry["id"]==case_id),None)
            if item is None:
                return None
            if archive:
                item["review_status"]="archived"
            elif item["review_status"]=="confirmed" and item["reusable"]:
                item["reuse_count"]+=1
            else:
                return None
            self._publish(entries)
            return item

    def search(self, semester, course, text):
        entries = [item for item in self.list_cases() if (item["semester"],item["course"])==(semester,course)
                   and item["review_status"]=="confirmed" and item["reusable"]]
        query = Counter(searchable(text).split())
        query_concepts = concepts(text)
        negated = negated_concepts(text)
        if not query or not entries:
            return []
        candidates = []
        for entry in entries:
            scenario = ' '.join((entry['scenario'],entry['inquiry']))
            entry_concepts = concepts(scenario)
            # A concept match cannot be rescued by generic evidence terms.
            if entry_concepts and (not entry_concepts & query_concepts or entry_concepts & negated):
                continue
            if ONE_OFF.search(' '.join(str(entry.get(k,'')) for k in ('reply','limitations','administrative_decision'))):
                continue
            path = self._vector_path(entry)
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if data.get("revision") != self._digest(entry) or data.get("authority_level") != 3:
                continue
            # Compute lexical overlap from the scenario, NOT the human answer.
            lexical = Counter(searchable(scenario).split())
            shared = query.keys() & lexical.keys()
            norm = math.sqrt(sum(n*n for n in query.values())*sum(n*n for n in lexical.values()))
            score = sum(query[word]*lexical[word] for word in shared)/norm if norm else 0
            common_concepts = entry_concepts & query_concepts
            lexical_match = len(shared)>=2 and score>=0.18
            # A known domain concept can retrieve paraphrases without exact
            # words; unknown limitations still need staff verification.
            if lexical_match or common_concepts or data.get("hkust_vector"):
                candidates.append((score,entry,data,shared,common_concepts))
        signature = anonymous_signature(text)
        remote = hkust_embeddings([signature]) if signature and any(v.get("hkust_vector") for _,_,v,_,_ in candidates) else None
        matches = []
        for score, entry, stored, shared, common in candidates:
            semantic = (cosine(remote[1][0],stored["hkust_vector"])
                        if remote and remote[0]==stored["hkust_model"] else 0)
            if not (len(shared)>=2 and score>=0.18) and not common and not (len(shared)>=1 and semantic>=0.82):
                continue
            item = {key:entry.get(key) for key in ("id","scenario","reply","learned_knowledge","limitations","authority_level","category","updated_at","administrative_decision","review_status","reusable","provenance")}
            item["matching_terms"] = sorted(shared)[:6]
            item["matching_concepts"] = sorted(common)
            # Explicitly conditional cases without a matched concept remain
            # available as references, not automatic draft procedures.
            item["condition_mismatch"] = bool(re.search(r'\b(?:only if|only when|provided that|subject to)\b',entry.get('limitations',''),re.I))
            matches.append((score+0.35*bool(common)+0.2*semantic,item))
        return [item for _,item in sorted(matches,key=lambda result:result[0],reverse=True)[:2]]
