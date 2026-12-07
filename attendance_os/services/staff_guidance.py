"""A local case library kept separate from the official policy index."""
from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
from uuid import uuid4

from filelock import FileLock

from .database import atomic_write
from .policy_ingestion import tokens, vector

GENERIC = set("""
a an and are as at be been but can class course could dear did for from had have i in is it my
not of on or our please session should student that the their them this to us was we were will
with would you your absence absent attendance email enquiry office program reply request
""".split())
PERSONAL_PATTERN = re.compile(
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|"
    r"\b(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})\b|"
    r"\b\d{7,}\b|"
    r"\b\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{4}\b",
    re.I,
)


def searchable(text):
    return " ".join(token for token in tokens(text) if token not in GENERIC)


class StaffGuidanceStore:
    def __init__(self, directory):
        self.path = Path(directory) / "policies" / "staff_guidance.json"
        self.lock = FileLock(self.path.with_suffix(".lock"), timeout=5)

    def _read(self):
        if not self.path.exists():
            return {"entries": [], "indexes": {}}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, semester, course, scenario, reply, student):
        if (not isinstance(scenario, str) or not 20 <= len(scenario.strip()) <= 1200 or
                not isinstance(reply, str) or not 20 <= len(reply.strip()) <= 4000):
            raise ValueError("Enter a reusable scenario (20–1,200 characters) and reply (20–4,000 characters).")
        scenario, reply = scenario.strip(), reply.strip()
        content = scenario + "\n" + reply
        if PERSONAL_PATTERN.search(content) or any(
            item and item.casefold() != "student" and re.search(r"(?<!\w)" + re.escape(item) + r"(?!\w)", content, re.I)
            for item in (student["student_id"], student["name"])
        ):
            raise ValueError("Remove names, student IDs, email addresses, and exact dates before saving reusable guidance.")
        if len(set(searchable(scenario).split())) < 2:
            raise ValueError("Describe the specific circumstances so similar cases can retrieve this guidance.")

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            entries = self._read()["entries"]
            scope = f"{semester}:{course}"
            normalized = " ".join(scenario.casefold().split())
            match = next((entry for entry in entries if entry["scope"] == scope
                          and " ".join(entry["scenario"].casefold().split()) == normalized), None)
            entry = match if match is not None else {"id": uuid4().hex, "scope": scope}
            entry.update(scenario=scenario, reply=reply, updated=datetime.now(timezone.utc).isoformat())
            if match is None:
                entries.append(entry)
            indexes = {}
            for item in entries:
                indexes.setdefault(item["scope"], []).append(item)
            for key, scoped in indexes.items():
                texts = [searchable(item["scenario"]) for item in scoped]
                frequency = Counter(term for text in texts for term in set(tokens(text)))
                idf = {term: 1 + math.log((1 + len(texts)) / (1 + count)) for term, count in frequency.items()}
                indexes[key] = {"idf": idf, "vectors": {item["id"]: vector(text, idf)
                                                       for item, text in zip(scoped, texts)}}
            payload = {"entries": entries, "indexes": indexes}
            atomic_write(self.path, lambda path: path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8"))
        return {"id": entry["id"], "updated_existing": match is not None}

    def search(self, semester, course, text):
        payload = self._read()
        scope = f"{semester}:{course}"
        index = payload["indexes"].get(scope)
        if not index:
            return []
        query = vector(searchable(text), index["idf"])
        hits = []
        for entry in payload["entries"]:
            if entry["scope"] != scope:
                continue
            embedding = index["vectors"][entry["id"]]
            shared = query.keys() & embedding.keys()
            score = sum(query[term] * embedding[term] for term in shared)
            if len(shared) >= 2 and score >= 0.30:
                hits.append((score, {field: entry[field] for field in ("id", "scenario", "reply", "updated")}))
        return [entry for _, entry in sorted(hits, key=lambda item: item[0], reverse=True)[:2]]
