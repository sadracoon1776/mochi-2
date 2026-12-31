"""Small owner-session claim journal, never an evidence or authority source.

Only exact typed relations enter this journal. A withdrawal disables a report,
not a source record; corrections are new, unverified reports. No vote or
repetition can restore a withdrawn assertion or promote it into knowledge.
"""
from __future__ import annotations

import re
from copy import deepcopy
from .consolidation import statement_normalized, normalized, _qualified

COLORS = "red|orange|yellow|green|blue|purple|violet|pink|brown|black|white|gray|grey"
SUBJECT = r"[a-z][a-z-]*(?: [a-z][a-z-]*){0,3}"
_BLOCK = set("i you he she we they it this that these those my your his her our their its somebody someone everybody nobody something everything nothing people person am is are was were be been not and or but if when while because always sometimes usually now previously actually really answer answers response responses reply replies result results solution solutions question questions word words meaning meanings example examples lesson lessons prompt prompts story stories code claim claims report reports remember teach explain describe compare write read say show check tell list note notes save forget suppose imagine".split())
MAX_TOPICS = 12
MAX_EVENTS = 24


def color_subject(subject):
    return bool(re.fullmatch(SUBJECT, subject) and not set(subject.split()) & _BLOCK
                and not _qualified(subject))


def color_relation(text):
    if not isinstance(text, str) or len(text) > 160 or "\n" in text or "\r" in text:
        return None
    s = statement_normalized(text)
    m = re.fullmatch(rf"(?:the )?({SUBJECT}) (?:is|are) (?:actually )?({COLORS})", s)
    if m and color_subject(m[1]):
        return "reported-color", m[1], "gray" if m[2] == "grey" else m[2]
    return None


HOUSEHOLD = r"dog|cat|rabbit|hamster|bird"

def household_color(text):
    """A scoped conversational report, not an assertion about external evidence."""
    if not isinstance(text,str) or len(text)>120 or "\n" in text or "?" in text:
        return None
    clean=re.sub(r"^actually,? ","",text.strip(),flags=re.I).rstrip(".! ")
    m=re.fullmatch(rf"the ({HOUSEHOLD}) is (?:now |actually )?({COLORS})",clean,re.I)
    if m and m[2]==m[2].casefold():
        return "household-reported-color",m[1].casefold(),"gray" if m[2]=="grey" else m[2]
    return None

def household_demand(text):
    q=normalized(text)
    m=re.fullmatch(rf"what colo[u]?r is the ({HOUSEHOLD})",q)
    if not m:
        m=re.fullmatch(rf"is the ({HOUSEHOLD}) (?:{COLORS})(?: or (?:{COLORS}))?",q)
    return ("household-reported-color",m[1]) if m else None


def color_demand(text):
    q = normalized(text)
    m = re.fullmatch(rf"(?:what colo[u]?r (?:is|are)|what is the colo[u]?r of) (?:the )?({SUBJECT})", q)
    if m and color_subject(m[1]):
        return ("reported-color",m[1]),None
    m = re.fullmatch(rf"(?:is|are) (?:the )?({SUBJECT}) ({COLORS})", q)
    if m and color_subject(m[1]):
        return ("reported-color",m[1]), "gray" if m[2]=="grey" else m[2]
    return None


def frame(text):
    from .knowledge_reconciliation import reviewed_relation
    r = reviewed_relation(text)
    return r if r and r[0] in {"reported-color","open-closed","capital-of"} else None


def query(relation, subject):
    if relation == "reported-color":
        return f"According to my reviewed sources, what color is {subject}?"
    if relation == "open-closed":
        return f"According to my reviewed sources, what state is {subject} in?"
    if relation == "capital-of":
        return f"According to my reviewed sources, what is the capital of {subject}?"
    raise ValueError("unsupported claim frame")


def empty():
    return {"schema":1,"current":None,"topics":[]}


def checked(data):
    """Validate restored optional state. Malformed journals are never activated."""
    if not isinstance(data,dict) or set(data)!={"schema","current","topics"} or data["schema"]!=1 or not isinstance(data["topics"],list) or len(data["topics"])>MAX_TOPICS:
        raise ValueError("invalid claim exchange")
    seen=set()
    for row in data["topics"]:
        if not isinstance(row,dict) or set(row)!={"key","events"} or not isinstance(row["key"],list) or len(row["key"])!=2 or not all(isinstance(v,str) for v in row["key"]) or not isinstance(row["events"],list) or not 1<=len(row["events"])<=MAX_EVENTS:
            raise ValueError("invalid claim topic")
        relation,subject=row["key"]
        key=tuple(row["key"])
        if key in seen:
            raise ValueError("duplicate claim topic")
        seen.add(key)
        active=set()
        for event in row["events"]:
            if not isinstance(event,list) or len(event)!=2 or not all(isinstance(v,str) for v in event):
                raise ValueError("invalid claim event")
            kind,value=event
            # Reparse the canonical value through the same exact grammar.
            if relation=="household-reported-color":
                sig=household_color(f"the {subject} is {value}")
            elif relation=="reported-color":
                sig=color_relation(f"{subject} is {value}")
            elif relation=="open-closed":
                sig=frame(f"{subject} is {value}")
            elif relation=="capital-of":
                sig=frame(f"the capital of {subject} is {value}")
            else:
                sig=None
            if sig != (relation,subject,value) or kind not in {"asserted","retracted"}:
                raise ValueError("invalid claim value")
            if kind=="asserted":
                if value in active: raise ValueError("duplicate active assertion")
                active.add(value)
            else:
                if value not in active: raise ValueError("withdrawal without assertion")
                active.remove(value)
    current=data["current"]
    if current is not None and (not isinstance(current,list) or len(current)!=3 or not all(isinstance(v,str) for v in current) or
        not any(row["key"]==current[:2] and current[2] in active_values(row) for row in data["topics"])):
        raise ValueError("invalid current assertion")
    return data


def active_values(row):
    a=set()
    for kind,value in row["events"]:
        if kind=="asserted": a.add(value)
        else: a.discard(value)
    return a


def row_for(data,key):
    return next((r for r in data["topics"] if r["key"]==list(key)),None)


def assert_value(data,sig):
    r=row_for(data,sig[:2])
    if r is None:
        if len(data["topics"])>=MAX_TOPICS:
            raise ValueError("claim journal topic capacity reached")
        r={"key":list(sig[:2]),"events":[]}
        data["topics"].append(r)
    if sig[2] not in active_values(r):
        if len(r["events"])>=MAX_EVENTS: raise ValueError("claim journal event capacity reached")
        r["events"].append(["asserted",sig[2]])
    data["current"]=list(sig)


def retract_value(data,sig):
    r=row_for(data,sig[:2])
    if r is None or sig[2] not in active_values(r):
        return False
    if len(r["events"])>=MAX_EVENTS: raise ValueError("claim journal event capacity reached")
    r["events"].append(["retracted",sig[2]])
    data["current"]=None
    return True


def transition(data, previous, command, sig=None):
    """All-or-nothing bounded transition on a copy."""
    draft=deepcopy(checked(data))
    draft["current"]=None
    if command=="assert":
        assert_value(draft,sig)
    elif command=="latest-household-report":
        if sig is None or sig[0]!="household-reported-color":
            raise ValueError("wrong household report scope")
        row=row_for(draft,sig[:2])
        for value in sorted(active_values(row) if row else set()):
            if value!=sig[2]:
                retract_value(draft,(*sig[:2],value))
        assert_value(draft,sig)
        draft["current"]=None
    elif command=="retract":
        if not retract_value(draft,sig):
            return None
    elif command=="correct":
        if previous is None or not retract_value(draft,previous):
            return None
        if sig is not None:
            if sig[:2]!=tuple(previous[:2]) or sig[2]==previous[2]:
                return None
            assert_value(draft,sig)
    else:
        raise ValueError("invalid claim command")
    return checked(draft)
