"""Optional HKUST vectors with a local fallback. Never send raw case messages."""
import json
import math
import os
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

# Only these fixed labels are used for external case-query embeddings.
CASE_TERMS = (
    "forgot", "scan", "check-in", "attendance", "unrecorded", "card", "qr",
    "personal", "commitment", "interview", "employment", "travel", "flight",
    "medical", "illness", "sick", "fever", "hospital", "supporting documents",
    "alternative", "section", "professor", "approval", "program event", "official event",
    "exemption", "removal", "correction", "bereavement", "dispute", "notification",
    "warning", "threshold", "late", "early departure",
)


def anonymous_signature(text):
    folded = text.casefold()
    return ", ".join(term for term in CASE_TERMS if term in folded)


def url_is_hkust(endpoint):
    try:
        parsed = urlsplit(endpoint)
        return (parsed.scheme == "https" and parsed.hostname == "hkust.azure-api.net"
                and parsed.path.startswith(("/hkust-genai/", "/hkust-genai-auth/")))
    except ValueError:
        return False


def hkust_embeddings(texts):
    endpoint = os.environ.get("ATTENDANCE_LLM_ENDPOINT", "").strip()
    key = os.environ.get("ATTENDANCE_LLM_API_KEY", "").strip()
    model = os.environ.get("ATTENDANCE_EMBEDDING_MODEL", "text-embedding-3-small").strip()
    try:
        parsed = urlsplit(endpoint)
    except ValueError:
        return None
    if not texts or not key or parsed.scheme != "https" or parsed.hostname != "hkust.azure-api.net":
        return None
    if parsed.path.startswith("/hkust-genai/"):
        product, auth = "hkust-genai", {"api-key": key}
    elif parsed.path.startswith("/hkust-genai-auth/"):
        product, auth = "hkust-genai-auth", {"Authorization": f"Bearer {key}"}
    else:
        return None
    request = Request(f"https://hkust.azure-api.net/{product}/v1/embeddings",
                      json.dumps({"input": texts, "model": model}).encode(),
                      {**auth, "Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(request, timeout=8) as response:
            items = sorted(json.load(response)["data"], key=lambda item: item["index"])
        vectors = [item["embedding"] for item in items]
        if len(vectors) == len(texts) and all(isinstance(v, list) and v and
                                             all(isinstance(n, (int, float)) and math.isfinite(n) for n in v)
                                             for v in vectors):
            return model, vectors
    except (OSError, URLError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return None


def cosine(left, right):
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a*b for a, b in zip(left, right))
    denominator = math.sqrt(sum(n*n for n in left)*sum(n*n for n in right))
    return dot/denominator if denominator else 0.0
