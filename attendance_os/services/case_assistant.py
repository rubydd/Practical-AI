"""Policy-grounded local case analysis with optional anonymized model prioritization."""
from datetime import date
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
from zipfile import BadZipFile
from xml.etree.ElementTree import ParseError

from .policy_ingestion import load_index
from .thread_context import focused_text, evidence_state
from .rag import THRESHOLD, WITHDRAWAL, references, search

SIGNALS = {
    "check_in": r"forgot|check[ -]?in|swip|tap[p ]|card reader|scan",
    "medical": r"sick|illness|medical|flu\b|fever|doctor|hospital|covid",
    "section": r"another section|different section|other section|wrong section|switch|\bl[123]\b",
    "dispute": r"disput|i (?:did attend|attended|was present)|marked absent|attendance record.*(?:wrong|incorrect)",
    "remove_absence": r"(?:remove|correct|change|erase|excuse|waive).{0,30}absen|exemption",
    "approval": r"approv|permission|notified|informed",
    "evidence": r"attach|doctor.s note|certificate|screenshot|document|proof|evidence",
    "threshold": r"withdraw|limit|threshold|how many|more absences|transcript",
    "warning": r"warning|reminder|notice i received",
    "departure": r"left early|leave early|early departure",
    "late": r"late|lateness",
}
TOPICS = {
    "check_in": ("scheduled",), "medical": ("notice",), "section": ("unregistered",),
    "dispute": ("scheduled",), "remove_absence": ("scheduled", "notice"),
    "approval": ("notice",), "evidence": ("notice",), "threshold": ("withdrawal", "course_discretion"),
    "warning": ("withdrawal", "course_discretion"), "departure": ("departure",), "late": ("late",),
}
DESCRIPTIONS = {
    "check_in": "reports a missed or failed check-in",
    "medical": "reports a medical reason for an absence",
    "section": "raises attendance in another section",
    "dispute": "disputes the attendance record",
    "remove_absence": "asks for an absence to be removed or changed",
    "approval": "mentions prior approval or notification",
    "evidence": "mentions possible supporting information",
    "threshold": "asks about the cumulative absence limit",
    "warning": "asks about an attendance warning",
    "departure": "raises an early departure",
    "late": "raises lateness",
}
ACTIONS = {
    "session": "Confirm the session number and attendance date for the record under review.",
    "alternate_session": "Clarify whether the student means the session in the original notice or a different class.",
    "attendance": "Check the original attendance evidence with the instructor or Program Office before deciding whether a correction is warranted.",
    "approval": "Verify any claimed approval or advance notice with the instructor and Program Office.",
    "support": "Review any supporting documents and confirm what was received before making a decision.",
    "course_policy": "Confirm the total sessions and any course-specific attendance rules before applying an absence threshold.",
    "notification": "Check the actual notification and the attendance record it referred to before explaining it to the student.",
    "manual": "Refer the case to the Program Office for review of the missing facts or policy guidance.",
}
QUESTION = {
    "session": "Could you confirm the session number and date you are referring to?",
    "alternate_session": "Are you referring to the session in our original notice or a different class?",
    "attendance": "Please share any information that would help us verify your attendance for that session.",
    "approval": "If you received approval or gave advance notice, please share the original correspondence.",
    "support": "If supporting documents were not already provided, please share them with the Program Office.",
    "course_policy": "We will check the course schedule and policy before confirming how the absence threshold applies.",
    "notification": "Could you share the notification you received so we can confirm which attendance record it refers to?",
    "manual": "Please share any additional context that would help the Program Office review your request.",
}


def signals(text):
    return {name for name, pattern in SIGNALS.items() if re.search(pattern, text, re.I)}


def evidence_for(index, text, tags, count):
    wanted = {topic for tag in tags for topic in TOPICS[tag]}
    ranked = search(index, text + " " + " ".join(DESCRIPTIONS[tag] for tag in sorted(tags)))
    required = [chunk for chunk in index["chunks"] if chunk.get("topic") in wanted]
    if "warning" in tags:
        required.extend(chunk for chunk in index["chunks"] if chunk.get("threshold") == count)
    return references(index, [chunk for chunk in ranked if chunk in required] + required)


def model_priority(tags, count, conflict, options, thread_signals=None):
    """Use a model only to prioritize vetted actions from anonymous, bounded signals."""
    endpoint = os.environ.get("ATTENDANCE_LLM_ENDPOINT", "").strip()
    key = os.environ.get("ATTENDANCE_LLM_API_KEY", "").strip()
    model = os.environ.get("ATTENDANCE_LLM_MODEL", "").strip()

    def unavailable(reason):
        return None, reason + " Local policy analysis is shown."

    if not any((endpoint, key, model)):
        return None, None
    if not all((endpoint, key, model)):
        return unavailable("Model configuration is incomplete. Set the endpoint, model, and API key before starting Flask.")
    try:
        url = urlsplit(endpoint)
        host = url.hostname
    except ValueError:
        return unavailable("The model endpoint is not a valid HTTPS URL.")
    if url.scheme != "https" or not host or url.username or url.password:
        return unavailable("The model endpoint must be an HTTPS URL without embedded credentials.")

    facts = {"topics": sorted(tags), "recorded_absence_count": count, "conflicting_marks": conflict,
             "allowed_actions": {name: ACTIONS[name] for name in options}}
    if thread_signals:
        facts["prior_correspondence_topics"] = thread_signals
    data = {"model": model, "messages": [
        {"role": "system", "content": "Prioritize the single best immediate review step. Return only one allowed action key. Do not decide outcomes, approve requests, or infer new policy."},
        {"role": "user", "content": json.dumps(facts)},
    ]}
    headers = {"Content-Type": "application/json"}
    if host == "hkust.azure-api.net" and url.path.startswith("/hkust-genai/"):
        headers["api-key"] = key
    else:
        headers["Authorization"] = f"Bearer {key}"
    request = Request(endpoint, json.dumps(data).encode("utf-8"), headers=headers, method="POST")
    try:
        with urlopen(request, timeout=15) as response:
            choice = json.load(response)["choices"][0]["message"]["content"].strip()
        choice = re.sub(r"^```(?:text|json)?\s*|\s*```$", "", choice, flags=re.I).strip("\"' ")
        if choice in options:
            return choice, None
        return unavailable("The model replied, but did not return a valid review action.")
    except HTTPError as error:
        reasons = {
            400: "Check that the model name and request format are supported.",
            401: "Check that the API key belongs to this service and is still valid.",
            402: "Check your API credit or billing balance.",
            403: "Check that your subscription has access to this API and model.",
            404: "Check the full chat-completions endpoint and model name.",
            429: "The service is limiting requests. Check your usage and try again.",
        }
        explanation = reasons.get(error.code, "The model service rejected the request. Try again or check the provider.")
        return unavailable(f"Model API returned HTTP {error.code}. {explanation}")
    except TimeoutError:
        return unavailable("The model request timed out.")
    except URLError as error:
        if isinstance(error.reason, TimeoutError):
            return unavailable("The model request timed out.")
        return unavailable("Flask could not connect to the model endpoint. Check the network and endpoint.")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return unavailable("The model service returned an unrecognized response format.")
    except OSError:
        return unavailable("The connection to the model service was interrupted.")


def analyze_case(context, messages, *, direct_reply=False, history=()):
    turn = messages[-1]
    current = turn["text"]
    previous = messages[:-1]
    latest_email = next((i for i in range(len(previous)-1, -1, -1) if previous[i]["kind"] == "email"), 0)
    earlier = "\n".join(item["text"] for item in previous[latest_email:])
    current_tags = signals(current)
    inbound = [entry["text"] for entry in history if entry["direction"] == "incoming"]
    outbound = [entry["text"] for entry in history if entry["direction"] == "outgoing"]
    is_email = turn["kind"] == "email"
    prior_inbound = signals(inbound[-1]) if inbound else set()
    query = focused_text(messages, history, signals)
    tags = signals(query)
    focus = tags
    follow_up = not is_email
    draft_requested = direct_reply or is_email or bool(re.search(r"draft|reply|respond|response|shorter|rewrite|polite", current, re.I))
    try:
        index = load_index()
        refs = evidence_for(index, query, focus, context["absences"])
        thresholds = {pair for chunk in index["chunks"] for pair in THRESHOLD.findall(chunk["excerpt"])}
        withdrawal = [chunk for chunk in index["chunks"] if chunk.get("topic") == "withdrawal"]
    except (OSError, ValueError, KeyError, TypeError, ParseError, BadZipFile):
        return {
            "mode": "conversation" if follow_up else "case",
            "summary": "Policy evidence is unavailable. Check the local policy file and rebuild its index, then retry.",
            "claims": [], "policy_references": [], "recommended_actions": [ACTIONS["manual"]],
            "subject": None, "body": None, "manual_review": True,
            "review_reason": "Policy retrieval failed.", "model_used": False, "model_notice": None,
        }

    threshold_ok = len(thresholds) == 1 and len(withdrawal) == 1 and WITHDRAWAL.search(withdrawal[0]["excerpt"])
    facts = []
    clauses = {chunk.get("topic"): chunk["excerpt"] for chunk in index["chunks"] if chunk["kind"] == "policy"}
    notice = clauses.get("notice", "").casefold()
    if "medical" in focus and "supporting documents are required" in notice:
        wording = "The policy requires advance notice and supporting documentation for an absence."
        if "normal sick leave" in notice and "will not be granted" in notice:
            wording += " It states that normal sick leave does not grant an exemption."
        facts.append(wording + " Staff should review the circumstances before deciding this case.")
    if "section" in focus and "is not allowed" in clauses.get("unregistered", "").casefold():
        facts.append("The policy prohibits attendance in an unregistered section. The source gives no rule that automatically credits a different section.")
    if {"check_in", "dispute", "remove_absence"} & focus:
        facts.append("The policy provides no automatic correction for this request. Verify the attendance evidence before deciding whether a change is warranted.")
    if {"warning", "threshold"} & focus and threshold_ok:
        limit, sessions = next(iter(thresholds))
        facts.append(f"The policy states that more than {limit} absences out of {sessions} sessions requires withdrawal with a W on the transcript. Confirm the course length and any stricter course rule before applying it here.")
    if "late" in focus and "late" in clauses:
        facts.append("The source provides a lateness rule. Compare the recorded timing with the cited clause before making a decision.")
    if "departure" in focus and "departure" in clauses:
        facts.append("The early-departure rule depends on notice and justification. Staff should verify both.")
    if not facts and refs:
        facts.append("Review the cited policy and verify the student's account before deciding this case.")
    if not refs:
        facts = ["The available policy does not clearly address this question. Staff review is required."]

    # General rules can support a reply about the policy. They cannot establish an
    # exception, verify an attendance dispute, or decide whether a mark should change.
    pending_decision = {"check_in", "dispute", "approval", "departure"} & tags
    ordinary_sick = bool(re.search(r"\b(?:flu|cold|fever|covid)\b", query, re.I)) and not re.search(
        r"\b(?:hospital|surgery|emergency|chronic|severe)\b", query, re.I)
    known_scope = (
        {"warning", "threshold"} & focus
        or ("late" in focus and re.search(r"more than \d+ minutes", clauses.get("late", ""), re.I))
        or ("medical" in focus and "supporting documents are required" in notice)
        or ("section" in focus and "is not allowed" in clauses.get("unregistered", "").casefold())
    )
    unsupported = bool(direct_reply and (
        not refs or not known_scope or pending_decision
        or ("remove_absence" in tags and not ordinary_sick)
        or re.search(r"\b(?:retract|rescind|remove|cancel) (?:the |my |this )?warning\b", query, re.I)
        or ("section" in tags and re.search(r"\b(?:count|credit|waive|exception)\b", query, re.I))
        or ({"threshold", "warning"} & focus and not threshold_ok)
    ))

    options = []
    if {"check_in", "dispute", "remove_absence", "section", "departure", "late"} & focus or context["conflicting_sessions"]:
        options.append("attendance")
    if "approval" in tags or "section" in focus:
        options.append("approval")
    if {"medical", "evidence"} & focus:
        options.append("support")
    if "warning" in focus:
        options.append("notification")
    if {"warning", "threshold"} & focus:
        options.append("course_policy")
    selected_notice = context.get("current_notice") or {}
    prior_session = next((match[0] for text in reversed(outbound)
                          if (match := re.findall(r"\bsession\s*#?(\d+)\b", text, re.I))), None)
    known_session = str(selected_notice["session"]) if selected_notice.get("session") else prior_session
    mentioned = set(re.findall(r"\bsession\s*#?(\d+)\b", current, re.I))
    dates = set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", current))
    alternate = (
        re.search(r"\b(?:another|different|other)\s+(?:class|session|date)\b", current, re.I)
        or (known_session and mentioned - {known_session})
        or (selected_notice.get("date") and dates - {selected_notice["date"]})
    )
    if alternate:
        options.insert(0, "alternate_session")
    elif is_email and not known_session and not mentioned and not re.search(
        r"\b\d{1,4}[-/]\d{1,2}[-/]\d{1,4}\b", current
    ):
        options.append("session")
    if not options:
        options.append("manual")
    thread_signals = {
        "student": sorted(prior_inbound),
        "office": sorted(signals(outbound[-1])) if outbound else [],
    } if history else None
    priority, model_notice = model_priority(
        focus, context["absences"], bool(context["conflicting_sessions"]), options, thread_signals
    ) if refs and not unsupported else (None, None)
    if priority and not alternate:
        options = [priority] + [option for option in options if option != priority]

    review_reasons = []
    if {"check_in", "dispute", "remove_absence", "section", "medical", "approval", "departure", "late"} & tags:
        review_reasons.append("Claims, exceptions, or proposed attendance changes require staff verification.")
    if context["conflicting_sessions"]:
        review_reasons.append("The master has conflicting section entries for at least one session.")
    if {"threshold", "warning"} & focus:
        review_reasons.append("Confirm the course length and any course-specific policy before applying a consequence.")
    if not refs or ({"threshold", "warning"} & focus and not threshold_ok):
        review_reasons.append("The source does not establish a clear policy decision for this case.")

    claims = []
    if is_email:
        for line in re.split(r"\n+|(?<=[.!?])\s+", current):
            line = line.strip()
            if line and signals(line):
                claims.append(line[:300])
            if len(claims) >= 5:
                break
    primary = [DESCRIPTIONS[tag] for tag in DESCRIPTIONS if tag in current_tags][:4]
    summary = ("The student " + " and ".join(primary) + ".") if primary else "Verify what the student is asking the Program Office to review."
    if follow_up:
        summary = " ".join(facts)
    subject = body = None
    used_topics = set()
    if unsupported:
        return {
            "mode": "guidance", "summary": "The policy does not clearly resolve this request. Review the case before writing a reply.",
            "policy_references": refs, "recommended_actions": [ACTIONS[key] for key in options],
            "writing_guide": [
                "Acknowledge what the student reported without confirming it as fact.",
                "Ask only for the information you still need to check the case.",
                "Explain that the Program Office will review the request before confirming an outcome.",
            ],
            "subject": None, "body": None, "manual_review": True,
            "review_reason": "The cited policy does not authorize a decision for this case.",
            "model_used": False, "model_notice": None,
        }
    if draft_requested:
        requests = [QUESTION[option] for option in options[:2]]
        if evidence_state(query) == "reported_provided":
            requests = [text for text in requests if text != QUESTION["support"]]
        if re.search(r"shorter|brief|concise", current, re.I):
            requests = requests[:1]
        course = context["course"]
        subject = f"{course} attendance follow-up" if course else "Attendance follow-up"
        enquiry = f"your attendance enquiry for {course}" if course else "your attendance enquiry"
        if selected_notice.get("session") and not alternate:
            enquiry += f", Session {selected_notice['session']}"
            if selected_notice.get("date"):
                enquiry += " on " + date.fromisoformat(selected_notice["date"]).strftime("%d %B %Y").lstrip("0")
        paragraphs = [f"Dear {context['name']},", "Thank you for contacting the MSBA Program Office. "
                      f"We will review {enquiry}."]
        if "medical" in focus and "supporting documents are required" in notice:
            wording = "The MSBA policy requires advance notice and supporting documentation for an absence."
            if direct_reply and ordinary_sick and "remove_absence" in tags and "normal sick leave" in notice and "will not be granted" in notice:
                wording += " If your absence falls under normal sick leave, the policy does not grant an exemption from the absence record."
            paragraphs.append(wording + " We will review the information you provide.")
            used_topics.add("notice")
        elif "section" in focus and "is not allowed" in clauses.get("unregistered", "").casefold():
            paragraphs.append("The MSBA policy prohibits attending an unregistered section. We will verify your section and any prior approval before responding to your request.")
            used_topics.add("unregistered")
        elif {"warning", "threshold"} & focus and threshold_ok:
            limit, sessions = next(iter(thresholds))
            paragraphs.append(f"The program policy gives a threshold of more than {limit} absences out of {sessions} sessions. We will check how that rule applies to your course.")
            used_topics.add("withdrawal")
        elif "late" in focus:
            late = re.search(r"more than (\d+) minutes", clauses.get("late", ""), re.I)
            if late:
                paragraphs.append(f"The MSBA policy counts arrival more than {late[1]} minutes late as an absence. We will check the timing for the session in question.")
                used_topics.add("late")
        if evidence_state(query) == "reported_provided":
            paragraphs.append("Thank you for indicating that supporting information has been provided. We will check what has been received.")
        paragraphs.extend(requests)
        paragraphs.append("Best regards,\nMSBA Program Office")
        body = "\n\n".join(paragraphs)
    return {
        "mode": "conversation" if follow_up else "case", "summary": summary, "claims": claims,
        "policy_notes": facts, "policy_references": refs, "recommended_actions": [ACTIONS[key] for key in options],
        "subject": subject, "body": body, "manual_review": bool(review_reasons),
        "draft_sources": {"official_locators":[ref["locator"] for ref in refs if ref.get("topic") in used_topics],
                          "operational_rule_ids":[], "learned_case_ids":[], "requires_staff_review":bool(review_reasons)},
        "review_reason": " ".join(review_reasons) or None, "model_used": priority is not None,
        "model_notice": model_notice,
    }


def draft_student_reply(messages, *, context=None, history=()):
    """Draft from a pasted email and, where available, this student's thread."""
    anonymous = {"name": "Student", "course": None, "absences": None, "conflicting_sessions": []}
    return analyze_case(context or anonymous, messages, direct_reply=True, history=history)
