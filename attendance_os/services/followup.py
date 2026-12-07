"""Compose staff-review replies from actual policy sources and focused thread evidence.

Known v0.1 paraphrases are revision-locked. Changed rules are never silently
interpreted as the old rule: a narrowly supported procedural sentence may be
used; otherwise a staff decision is required. No attendance writes occur here.
"""
import re
from datetime import date
from hashlib import sha256
from .case_assistant import signals
from .thread_context import focused_text, evidence_state

# Fingerprints are of the exact policy excerpts shipped in the approved
# project baseline, not a claim that the operational document is approved.
KNOWN_REVISIONS = {
    'OP-01':'72cfff331c5d0a201659bdfae905d1b8c0f1cbcbb940858c70d0b9941509f3ee',
    'OP-02':'308fcdda363f8137b27c20a2bcb2e72799d1465e70d503f2c05c8a63a46fab9a',
    'OP-03':'99894abd66e97e71e5b47772c78ecd4aa0ff481b5a65ec281f9c47f9d7dc2746',
    'OP-04':'82dfdb7752d8a27a833c1fbe0cd89cc99cc8398db02377ca0650e213c6b3066f',
}
# Do not apply past outcomes, approvals, instructions to bypass policy, or
# compound procedural text that could contain an unauthorized decision.
DECISION_WORDS = re.compile(r'\b(?:waiv\w*|exempt\w*|remov\w*|adjust\w*|correct\w*|excuse\w*|approv\w*|cancel\w*|overrid\w*|ignor\w*|withdraw\w*|delet\w*|guarantee\w*|mark\w*|chang\w*|allow\w*|permit\w*|grant\w*)\b', re.I)
PROCEDURAL = re.compile(r'(?:Please\s+)?(?:Verify|Check|Confirm|Review|Refer|Request)\b[^.!?;\n]{5,350}\.?', re.I)
ONE_OFF = re.compile(r'\b(?:one[ -]time|individual exception|case[ -]specific exception|this (?:student|case) only|not (?:a )?precedent|not reusable)\b', re.I)


def retrieval_text(messages, history):
    return focused_text(messages, history, signals)


def safe_procedure(text):
    text = re.sub(r'^Please\s+', '', (text or '').strip(), flags=re.I)
    if not PROCEDURAL.fullmatch(text) or DECISION_WORDS.search(text) or ONE_OFF.search(text):
        return None
    # Avoid commands disguised as a verification step, or multiple actions.
    if re.search(r'\b(?:and then|then|instead of|without checking|regardless|automatically|skip|ignore|do not|as present|is valid|counts? as|is sufficient|not required|and (?:send|email|delete|forward|publish))\b', text, re.I):
        return None
    # Limit reusable procedural steps to evidence, source records or review.
    if not re.search(r'\b(?:evidence|record\w*|register|log\w*|document\w*|correspondence|invitation|receipt|schedule|roster|instructor|arrangement|certificate|details|information|notice|confirmation|proof|review)\b', text, re.I):
        return None
    return text[0].lower() + text[1:].rstrip('.')


def _official_evidence(rule, answer):
    evidence = rule.get('official_evidence')
    if evidence is None:
        evidence = (answer.get('policy_analysis') or {}).get('official', [])
    return {r.get('topic'):r for r in evidence if r.get('topic')}


def _known_official(topic, refs):
    raw = refs.get(topic, {}).get('excerpt', '').casefold()
    if topic == 'scheduled':
        return 'attendance at all your scheduled classes is mandatory' in raw
    if topic == 'unregistered':
        return 'unregistered class or section is not allowed' in raw
    if topic == 'notice':
        return all(s in raw for s in ('in advance', 'supporting documents are required', 'normal sick leave', 'will not be granted'))
    return False


def _new_rule_procedure(rule):
    # Only an explicit procedural sentence in the current source may be reused.
    # The heading is not treatment. Unrecognized policy changes require review.
    treatment = rule.get('excerpt', '').partition('\n')[2]
    parts = re.split(r'(?<=[.!?])\s+|\n+', treatment)
    return [p for sentence in parts if (p := safe_procedure(sentence))]


def _match_allowed(match, rules, text):
    if match.get('requires_conflict_review') or match.get('review_status') not in (None, 'confirmed') or match.get('reusable') is False:
        return False
    if ONE_OFF.search(' '.join(str(match.get(k, '')) for k in ('limitations','scenario','reply','administrative_decision'))):
        return False
    if rules and match.get('category') not in {r['category'] for r in rules}:
        return False
    # The local search additionally checks scenario-level concepts. Here we
    # reject explicitly negated conditions, and leave other uncertain matches
    # visible in the staff panel rather than copying their full previous reply.
    if match.get('condition_mismatch'):
        return False
    return True


def compose(answer, context, text, rules, matches, history):
    if not rules and not matches:
        return answer
    if answer.get('policy_analysis_notice') or answer.get('review_reason') == 'Policy retrieval failed.':
        return answer
    context = context or {}
    name = context.get('name', 'Student')
    course = context.get('course')
    notice = context.get('current_notice') or {}
    location = course or 'your course'
    sessions = set(re.findall(r'\bsession\s*#?(\d+)\b', text, re.I))
    dates = set(re.findall(r'\b\d{4}-\d{2}-\d{2}\b', text))
    alternate = bool(re.search(r'\b(?:another|different|other)\s+(?:class|session|date)\b', text, re.I) or sessions - {str(notice.get('session'))} or dates - {notice.get('date')})
    if notice.get('session') and not alternate:
        location += f", Session {notice['session']}"
        if notice.get('date'):
            location += ' on ' + date.fromisoformat(notice['date']).strftime('%d %B %Y').lstrip('0')
    paragraphs = [f'Dear {name},', f'Thank you for contacting us regarding your attendance for {location}.']
    used_rules, used_official, revisions, unhandled = [], {}, {}, []
    ids = {r['id'] for r in rules}
    base_sources = answer.get('draft_sources', {})
    # Retain any independent official-policy statement in mixed-topic replies.
    # Learned guidance must never replace an already grounded official statement.
    base_body = answer.get('body') or ''
    if base_sources.get('official_locators'):
        for paragraph in base_body.split('\n\n'):
            if paragraph.startswith(('The program policy gives a threshold', 'The MSBA policy counts arrival')) or (not ids and paragraph.startswith('The MSBA policy')):
                paragraphs.append(paragraph)
                for locator in base_sources['official_locators']:
                    used_official[locator] = {}
    for rule in sorted(rules, key=lambda r:r['id']):
        rid = rule['id']
        fingerprint = sha256(rule.get('excerpt','').encode()).hexdigest()
        revisions[rid] = fingerprint
        refs = _official_evidence(rule, answer)
        official_ok = bool(refs) and all(_known_official(topic,refs) for topic in rule.get('official', ()))
        # The shipped v0.1 paraphrases can be used only while their source and
        # the relevant official clauses still support them.
        if fingerprint != KNOWN_REVISIONS.get(rid) or not official_ok:
            unhandled.append(rid)
            # A changed source may contain a safe, current verification step.
            # Do not render a changed decision or claim any proposed exemption.
            steps = _new_rule_procedure(rule) if official_ok else []
            if steps:
                paragraphs.append('The proposed handling guidance calls for the Program Office to ' + '; and to '.join(steps) + '. We will confirm the applicable treatment under the approved attendance policy.')
                used_rules.append(rid)
                for topic in rule.get('official', ()):
                    if topic in refs:
                        used_official[refs[topic]['locator']] = refs[topic]
            else:
                paragraphs.append('The applicable handling guidance requires Program Office clarification. We will verify the record and confirm the procedure under the approved policy before advising on the outcome.')
            continue
        if rid == 'OP-01':
            paragraphs.append('Attendance at scheduled classes is mandatory under the approved policy. Under the current proposed handling procedure, a missed or unsuccessful check-in normally leaves the recorded absence in place. A statement that you attended does not by itself establish a valid check-in.')
        elif rid == 'OP-02':
            paragraphs.append('Under the current proposed handling procedure, professor permission to attend an alternative section for personal reasons does not by itself remove the original absence. Attendance in an unregistered section is not permitted under the approved policy; any alternative arrangement must be confirmed by the Program Office.')
        elif rid == 'OP-03':
            wording = 'The approved attendance policy requires advance notice and supporting documentation for an absence. The policy does not grant an exemption for normal sick leave.'
            if 'OP-02' in ids or re.search(r'\b(?:alternative|another|different|replacement)\s+(?:section|session|class)\b', text, re.I):
                wording += ' Under the proposed handling procedure, illness and attendance at an alternative session with professor permission do not by themselves remove the recorded absence.'
            else:
                wording += ' Under the proposed illness procedure, illness alone does not establish an automatic change to the recorded absence. We will verify the reported circumstances before confirming treatment.'
            paragraphs.append(wording)
        elif rid == 'OP-04':
            paragraphs.append('For an official Program event, the proposed procedure allows the Program Office to arrange an alternative session in advance. Any exception to counting the original absence depends on verification of that arrangement and actual attendance at the replacement session. The approved policy does not itself authorize a Program-event exemption. If the replacement was missed, the Program Office must confirm the appropriate treatment.')
        else:
            unhandled.append(rid)
            continue
        used_rules.append(rid)
        # Record official clauses actually reflected in the above wording.
        topics = {'OP-01':('scheduled',), 'OP-02':('unregistered',), 'OP-03':('notice',), 'OP-04':('notice',)}[rid]
        for topic in topics:
            if topic in refs:
                used_official[refs[topic]['locator']] = refs[topic]
    supplied = evidence_state(text) == 'reported_provided'
    if supplied:
        paragraphs.append('Thank you for indicating that supporting information has been provided. We will check what has been received and review it before confirming the outcome.')
    elif ids & {'OP-02','OP-03','OP-04'}:
        paragraphs.append('If not already provided, please share the relevant prior approval or supporting documentation so we can verify the circumstances.')
    elif 'OP-01' in ids:
        paragraphs.append('If you have not already done so, please share any relevant attendance evidence for our review.')
    if alternate:
        paragraphs.append('Could you confirm whether you are referring to the session in our original notice or a different class?')
    used = []
    for match in matches:
        if not _match_allowed(match, rules, text):
            continue
        guidance = safe_procedure(match.get('learned_knowledge', ''))
        if guidance and not (supplied and guidance.startswith('request ')):
            paragraphs.append('As part of our review, the Program Office will ' + guidance + '.')
            used.append(match['id'])
            break
    if not ids and not used:
        return answer
    paragraphs += ['We will follow up once the Program Office has reviewed the record and confirmed the appropriate treatment. No change to the attendance record is confirmed at this stage.', 'Best regards,\nMSBA Program Office']
    draft = {'subject': f'{course} attendance follow-up' if course else 'Attendance follow-up', 'body': '\n\n'.join(paragraphs), 'rule_ids': sorted(used_rules)}
    answer['provisional_reply'] = draft
    answer['editable_reply'] = draft
    if answer.get('body'):
        answer['body'] = draft['body']
    answer['manual_review'] = True
    answer['draft_sources'] = {'operational_rule_ids': sorted(used_rules), 'learned_case_ids': used, 'official_locators': sorted(used_official), 'rule_revisions': revisions, 'uninterpreted_rule_ids': sorted(unhandled), 'requires_staff_review': True}
    if unhandled:
        answer['review_reason'] = 'Operational source revision or official-clause coverage requires Program Office confirmation: ' + ', '.join(sorted(unhandled))
    return answer
