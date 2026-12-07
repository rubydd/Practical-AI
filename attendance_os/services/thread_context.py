"""Resolve the current student topic without treating old, unrelated mail as current facts.

This is a bounded rule-based resolver, not semantic conversation understanding.
"""
import re

DEPENDENT = re.compile(r'\b(?:as requested|as mentioned|as discussed|follow[ -]?up|same (?:case|session)|here (?:it is|you go)|attach\w*|enclos\w*|already (?:sent|submitted|provided)|update on)\b', re.I)
NEW_SCOPE = re.compile(r'\b(?:unrelated|new (?:case|issue|question)|different (?:class|session|course)|another (?:class|session|course)|separate (?:case|issue))\b', re.I)
SUPPORT_ONLY = {'evidence', 'approval'}


def _session_keys(text):
    return (set(re.findall(r'\bsession\s*#?(\d+)\b', text, re.I)),
            set(re.findall(r'\b\d{4}-\d{2}-\d{2}\b', text)),
            set(re.sub(r'\s+', '', c).upper() for c in re.findall(r'\b[A-Z]{2,6}\s*\d{4}\b', text)))


def _different_scope(a, b):
    return any(x and y and x.isdisjoint(y) for x, y in zip(_session_keys(a), _session_keys(b)))


def focused_text(messages, history, signals):
    current = messages[-1]['text']
    # Stored incoming mail comes before the messages entered in the current turn.
    prior = [m['text'] for m in history if m.get('direction') == 'incoming']
    prior += [m['text'] for m in messages[:-1] if m.get('kind') == 'email']
    prior = [p for i, p in enumerate(prior) if p != current and p not in prior[i+1:]]
    if not prior or NEW_SCOPE.search(current):
        return current
    current_topic = signals(current) - SUPPORT_ONLY
    dependent = bool(DEPENDENT.search(current)) or messages[-1]['kind'] != 'email'
    if not dependent and not current_topic:
        return current
    # Find the closest prior substantive claim. Do not jump back across an
    # intervening different topic to collect more keyword matches.
    tail = []
    for old in reversed(prior[-6:]):
        if _different_scope(current, old):
            break
        old_topic = signals(old) - SUPPORT_ONLY
        if old_topic:
            if current_topic and not (current_topic & old_topic):
                break
            if dependent or current_topic:
                tail.append(old)
            break
        if dependent:
            tail.append(old)
    return '\n'.join(list(reversed(tail)) + [current])


# Order matters: a negative/future claim is not evidence already supplied.
_MISSING = re.compile(r"\b(?:not|never|haven['’]t|hasn['’]t|didn['’]t|cannot|can['’]t|unable to|yet to|will|plan to|going to|intend to|need to|forgot to|no)\b[^.!?\n]{0,45}\b(?:attach\w*|enclos\w*|submit\w*|provid\w*|send|sent|document\w*|evidence|proof|certificate|attachment)\b", re.I)
_PROVIDED = re.compile(r'\b(?:attached|enclosed|submitted|provided|sent)\b|\b(?:please (?:see|find)|see)\s+(?:the\s+)?attachment\b', re.I)


def evidence_state(text):
    state = 'unknown'
    for clause in re.split(r'[.!?\n]+|\b(?:but|however)\b', text, flags=re.I):
        if _MISSING.search(clause):
            state = 'missing'
        elif _PROVIDED.search(clause):
            state = 'reported_provided'
    return state
