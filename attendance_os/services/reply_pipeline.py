"""Shared follow-up workflow used by the HTTP endpoint and offline evaluation.

No sending or attendance mutation. Retrieval and used-source traces are separate.
"""
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile
from filelock import Timeout
from .case_assistant import draft_student_reply
from .followup import compose, retrieval_text, ONE_OFF
import re

SOURCE_ERRORS = (OSError, Timeout, ValueError, KeyError, TypeError, BadZipFile, ParseError)
# This conservative flag controls reuse, not interpretation of the student's case.
DECISION_CLAIM = re.compile(r'\b(?:waiv\w*|exempt\w*|excuse\w*|remov\w*|cancel\w*|adjust\w*|correct\w*|grant\w*)\b.{0,35}\b(?:absence|attendance record|warning)\b|\b(?:absence|attendance record|warning)\b.{0,35}\b(?:waiv\w*|exempt\w*|excuse\w*|remov\w*|cancel\w*|adjust\w*|correct\w*)\b', re.I)


def classify_matches(matches):
    for match in matches:
        decision = ' '.join(str(match.get(k,'')) for k in ('reply','administrative_decision','learned_knowledge'))
        match['requires_conflict_review'] = bool(DECISION_CLAIM.search(decision) or ONE_OFF.search(decision+' '+match.get('limitations','')) or match.get('condition_mismatch'))
    return matches


def enrich_with_knowledge(answer, text, context, library, knowledge, operational=None, matches=None):
    try:
        library.enrich(answer, text, context, operational=operational)
        if not (answer.get('policy_analysis') or {}).get('official') and operational:
            answer['policy_analysis_notice'] = 'No applicable approved policy evidence was retrieved. Staff must verify coverage before sending.'
    except SOURCE_ERRORS:
        answer['policy_analysis_notice'] = 'The supplementary policy sources could not be read. Verify policy coverage before sending.'
    if context and knowledge is not None:
        try:
            if matches is None:
                matches = knowledge.search(context['semester'], context['course'], text)
            matches = classify_matches(matches)
            answer['learned_case_matches'] = matches
            if answer['mode'] == 'guidance':
                answer['staff_guidance'] = matches
        except SOURCE_ERRORS:
            answer['staff_guidance_notice'] = 'Saved staff guidance could not be loaded.'
    return answer


def generate_followup(messages, context, history, library, knowledge, *, disable=()):
    """disable is for isolated evaluation/ablation only, never an HTTP input."""
    if 'history' in disable:
        history = []
        messages = messages[-1:]
    text = retrieval_text(messages, history)
    notices = []
    operational = []
    matches = []
    try:
        contents = library.content()
        if not any(d['type']=='official' for d in contents['documents']):
            raise ValueError('No approved document')
        if 'operational' not in disable:
            operational = library.relevant(text, contents)
    except SOURCE_ERRORS:
        notices.append('The current policy sources could not be read. Verify policy coverage before sending.')
    if context and knowledge is not None and 'learned' not in disable:
        try:
            matches = classify_matches(knowledge.search(context['semester'],context['course'],text))
        except SOURCE_ERRORS:
            notices.append('Saved staff guidance could not be loaded.')
    # Official-policy analysis remains the authority; the optional ablation
    # is fail-closed rather than allowing lower-level knowledge to replace it.
    if 'official' in disable:
        answer = {'mode':'guidance','summary':'Official policy retrieval disabled for evaluation.',
                  'policy_references':[],'recommended_actions':[], 'subject':None,'body':None,
                  'manual_review':True,'review_reason':'Policy retrieval failed.', 'model_used':False}
        notices.append('Official policy evidence unavailable.')
    else:
        answer = draft_student_reply(messages, context=context, history=history)
    answer = enrich_with_knowledge(answer, text, context, library, knowledge, operational, matches)
    if 'official' in disable:
        answer['policy_references'] = []
        if answer.get('policy_analysis'):
            answer['policy_analysis']['official'] = []
    if notices:
        # Missing learned cases are non-fatal; missing authority is not.
        for notice in notices:
            if notice.startswith('Saved staff'):
                answer['staff_guidance_notice'] = notice
            else:
                answer['policy_analysis_notice'] = notice
    source_failure = answer.get('policy_analysis_notice') or answer.get('review_reason') == 'Policy retrieval failed.'
    if not source_failure:
        answer = compose(answer, context, text, operational, matches, history)
    else:
        # Never leave a lower-authority provisional email available when the
        # official policy cannot be checked.
        answer.update(subject=None, body=None, manual_review=True)
        answer.pop('draft_sources',None)
        for key in ('editable_reply','provisional_reply','acknowledgment'):
            answer.pop(key,None)
    if not answer.get('editable_reply'):
        if answer.get('subject') and answer.get('body'):
            answer['editable_reply'] = {'subject':answer['subject'], 'body':answer['body']}
        else:
            course = (context or {}).get('course')
            name = (context or {}).get('name','Student')
            provisional = answer.get('provisional_reply') or {}
            body = provisional.get('body') or answer.get('acknowledgment') or (
                f'Dear {name},\n\nThank you for writing to the MSBA Program Office about your attendance. '
                'We will review the circumstances you described and follow up after checking the information. '
                'No change to the attendance record is confirmed at this stage.\n\nBest regards,\nMSBA Program Office')
            answer['editable_reply'] = {'subject':provisional.get('subject') or (f'{course} attendance follow-up' if course else 'Attendance follow-up'),'body':body}
    answer.setdefault('draft_sources',{'operational_rule_ids':[],'learned_case_ids':[], 'official_locators':[], 'requires_staff_review':bool(answer.get('manual_review'))})
    answer['retrieval_trace'] = {'operational_rule_ids':[r['id'] for r in operational],
                                  'learned_case_ids':[m['id'] for m in matches],
                                  'official_locators':[r['locator'] for r in (answer.get('policy_analysis') or {}).get('official',[])],
                                  'history_used':text != messages[-1]['text'],
                                  'engine':'local rule-based' if not answer.get('model_used') else 'local rules with optional model action prioritization'}
    return answer
