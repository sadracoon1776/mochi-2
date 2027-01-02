"""Reversible offline compilation of wording variants into memory concepts.

The input records remain the source of truth. A concept is a retrieval index,
not a new memory, a truth judgment, permission, or independent corroboration.
Only narrow deterministic patterns and explicitly reviewed equivalence links
can join records. Similarity alone produces review candidates, never merges.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

from . import retrieval
from .governance import Registry

CATEGORIES = {"note", "lesson"}
REVIEW_MAX = 160  # existing owner review UI displays at most this many characters per endpoint
CANDIDATE_RECORDS = 1000
CANDIDATE_CHECKS = 10_000


def normalized(text):
    return " ".join(text.casefold().replace("’", "'").split()).rstrip(".!? ")


def statement_normalized(text):
    return " ".join(text.casefold().replace("’", "'").split()).rstrip(".! ")


def speaker_frame(text):
    """Bind the grammatical subject and speech act of a simple clause.

    The sender of this input is the owner; I/you refer to owner/assistant
    respectively. This is a local routing cue, not factual evidence or
    permission. Quotes, composite instructions and unknown syntax fall through.
    """
    if not isinstance(text,str) or not 0<len(text.strip())<=120:
        return None
    raw = text.strip()
    q = normalized(raw).replace("i'm ", "i am ")
    q = re.sub(r"^(?:mochi,? |hey mochi,? )", "", q)
    if match := re.fullmatch(r"(?:(where|what|when|how) )?(do|did) (i|you) ([a-z]{2,20})(?: (.+))?",q):
        if match[5] and not _plain_object(match[5]):
            return None
        field = ("past_" if match[2]=="did" else "") + (match[1] or "yes_no")
        if match[5]:
            field += ":" + match[5]
        return ("owner" if match[3]=="i" else "assistant","question",match[4],field)
    if match := re.fullmatch(r"are you ([a-z]{2,20}ing)(?: right now| now)?",q):
        return ("assistant","question",match[1],"activity")
    if match := re.fullmatch(r"i am ([a-z]{2,20}ing)",q):
        if not raw.endswith("?"):
            return ("owner","report",match[1],"activity")
    if match := re.fullmatch(r"(i|you) ([a-z]{2,20})(?: (.+))?",q):
        # The simple verb slot must not be an auxiliary or negator. Keep a
        # bounded argument as a cue, never an inferred entity or fact.
        if match[2] in {"am","are","is","was","were","do","does","did","can","could","would","will","should","may","might","must","not"}:
            return None
        if match[3] and not _plain_object(match[3]):
            return None
        act="question" if raw.endswith("?") else "report"
        return ("owner" if match[1]=="i" else "assistant",act,match[2],"simple"+(":"+match[3] if match[3] else ""))
    return None


_PERSONAL_PREDICATES = frozenset({"work","working","live","study","sleep","eat","drink","read","travel","exercise","drive","like","love","enjoy"})
_PERSONAL_ARGUMENT_PREDICATES = frozenset({"work","live","like","love","enjoy"})


def personal_speaker_frame(text):
    """An explicit personal-role cue, not a factual or general-knowledge query."""
    frame=speaker_frame(text)
    return frame if (frame and frame[2] in _PERSONAL_PREDICATES
                     and (":" not in frame[3] or frame[2] in _PERSONAL_ARGUMENT_PREDICATES)) else None


def assistant_personal_target(text):
    """Recognized assistant-directed personal queries, not owner recall.

    The boundary protects retrieval rather than answering an unknown fact.
    Do not use it for requests about the owner's records or general knowledge.
    """
    if not isinstance(text,str) or len(text)>160:
        return None
    q=normalized(text)
    if re.search(r"\b(?:my|me|i|our)\b",q):
        return None
    frame=personal_speaker_frame(text)
    if frame and frame[0]=="assistant" and frame[1]=="question":
        return ("assistant",frame[2])
    if re.fullmatch(r"do you have (?:a |any )?(?:cats?|dogs?|pets?|birds?|rabbits?|hamsters?)",q):
        return ("assistant","pets")
    if re.fullmatch(r"what (?:is|are) your (?:hobbies|hobby|pastime|pastimes|interests|favorite .+)",q):
        return ("assistant","preference")
    if match:=re.fullmatch(r"(?:where (?:is|are) your|where do you (?:keep|store) your) (.+)",q):
        if _plain_object(match[1]):
            return ("assistant","possession",match[1])
    return None


def _plain_object(value):
    """Allow modest simple phrases, not conjunctions, quotes, or negated clauses."""
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9 '-]{0,79}", value)
                and not re.search(r"\b(?:but|not|never|except|unless|if|or|and|without|no)\b", value))



# Explicit context tags only; an observed word or calendar clock is not
# proof that a person currently occupies that context. No schema or record
# rewrite, and no inference from adjacent unrelated notes.
_STORAGE_SCOPE = r"(?:at home|at work|at school|on weekdays?|on weekends?|in the morning|in the afternoon|in the evening|at night)"
_STORAGE_NOW = r"(?:today|yesterday|tomorrow|right now|currently|now)"
def _storage_scope(s):
    return {"on weekday":"on weekdays","on weekend":"on weekends"}.get(s,s)

def _storage_plain(value):
    return _plain_object(value) and not re.search(
        r"\b(?:today|yesterday|tomorrow|currently|now|maybe|probably|possibly|might|could|always|sometimes|usually|normally|when|while|before|after)\b",value)

def scoped_storage_note(text):
    return _scoped_storage_normalized(statement_normalized(text))


def _scoped_storage_normalized(s):
    if not s.startswith(("at ", "on ", "in ")) or s.endswith("?"):return None
    m=re.fullmatch(r"("+_STORAGE_SCOPE+r"), i (?:keep|store) ((?:my|the) .+?) (in|on|at) (.+)",s)
    if not m or not all(_storage_plain(v) for v in (m[2],m[4])):return None
    # Do not concatenate independent situational conditions into one value.
    if re.search(r"\b"+_STORAGE_SCOPE+r"\b",m[2]) or re.search(r"\b"+_STORAGE_SCOPE+r"\b",m[4]):return None
    return ("stored-at-scope",_storage_scope(m[1]),m[2],m[3]+" "+m[4])

def work_transition_note(text):
    """Exact owner-reported old-to-current job change; preserve date precision."""
    return _work_transition_normalized(statement_normalized(text))


def _work_transition_normalized(q):
    if not q.startswith(("i worked ", "i used to work ")) or q.endswith("?") or len(q)>220:
        return None
    old=r"i (?:worked|used to work) (at|in|for) (.+?)"
    when=r"(\d{4}(?:-\d{2}-\d{2})?)"
    new=r"(at|in|for) (.+?)"
    patterns=(
        old+r",? but (?:i )?changed jobs (?:in|on) "+when+r" and now (?:i )?work "+new,
        old+r",? but (?:in|on) "+when+r" i started working "+new+r" and (?:i )?still work there",
    )
    for pattern in patterns:
        if match:=re.fullmatch(pattern,q):
            op,old_name,at,np,new_name=match.groups()
            if not all(_storage_plain(v) for v in (old_name,new_name)) or (op,old_name)==(np,new_name):
                return None
            from datetime import date
            try:
                date.fromisoformat(at if len(at)==10 else at+"-01-01")
            except ValueError:
                return None
            return ("work-transition",op,old_name,at,np,new_name)
    return None


# A reported present location is a record of what the owner said. It is not
# a witnessed placement, a standing storage habit or a live location sensor.
# Only common tangible belongings are eligible for implicit capture.
_LOCATION_OBJECTS = frozenset("key keys notebook notebooks book books bike bicycle wallet wallets bag bags backpack backpacks glasses umbrella umbrellas pen pens pencil pencils phone phones coat coats jacket jackets hat hats scarf scarves gloves glove calculator calculators remote charger chargers cable cables watch watches shoes shoe boots boot laptop laptops tablet tablets mug mugs bottle bottles".split())


_LOCATION_FRAME_START = re.compile(r"^(?:(?:at home|at work|at school), )?my ([a-z][a-z -]{0,39}) (?:is|are) (?:inside|in|under|on|by|near|at) ")


def reported_location_note(text):
    if not isinstance(text, str) or text.lstrip()[:1].casefold() not in {"m", "a"}:
        return None
    return _reported_location_normalized(statement_normalized(text))


def _reported_location_normalized(q):
    frame_start = _LOCATION_FRAME_START.match(q)
    if not frame_start or frame_start[1].split()[-1] not in _LOCATION_OBJECTS:
        return None
    if q.endswith("?") or re.search(r"\b(?:will|would|should|could|might|may|perhaps|probably|said|asked|think|guess|believe|predict|assume|imagine|suppose|fiction|story|pretend|reported|reportedly|allegedly|formerly|previously|used|going|because|then)\b", q):
        return None
    phrase = r"(my [a-z][a-z -]{0,39}) (?:is|are) (inside|in|under|on|by|near|at) (.+?)"
    frame = r"(at home|at work|at school)"
    prefix = re.fullmatch(frame + r", " + phrase, q)
    suffix = re.fullmatch(phrase + r" " + frame, q)
    plain = re.fullmatch(phrase, q)
    if prefix:
        scope, subject, prep, location = prefix.groups()
    elif suffix:
        subject, prep, location, scope = suffix.groups()
    elif plain:
        subject, prep, location = plain.groups()
        scope = ""
    else:
        return None
    if (subject.split()[-1] not in _LOCATION_OBJECTS or len(subject.split()) > 4
            or not all(_storage_plain(v) and not re.search(r"\b"+_STORAGE_SCOPE+r"\b", v)
                       for v in (subject, location))
            or re.search(r"\b(?:is|are|was|were|be|been|being|seems?|appears?)\b", location)
            or re.search(r"\b(?:private|api|secret|access|recovery|encryption|ssh|login|authentication|password|credential|token|config|account)\b", subject + " " + location)):
        return None
    return ("reported-location", scope, subject, prep + " " + location)


def placement_note(text):
    """An explicit reported past placement, distinct from a standing habit."""
    return _placement_normalized(statement_normalized(text))


def _placement_normalized(q):
    if not q.startswith(("i left ", "i put ", "i placed ", "at ", "on ", "in ")):
        return None
    if q.endswith("?") or re.search(r"\b(?:then|later|because|said|asked|thought|would|should|could|might|imagine|suppose)\b", q):
        return None
    phrase = r"i (?:left|put|placed) ((?:my|the) .+?) (inside|in|under|on|by|near|at) (.+?)"
    frame = r"(" + _STORAGE_SCOPE + r")"
    prefix = re.fullmatch(frame + r", " + phrase, q)
    suffix = re.fullmatch(phrase + r" " + frame, q)
    plain = re.fullmatch(phrase, q)
    if prefix:
        scope, subject, prep, location = prefix.groups()
    elif suffix:
        subject, prep, location, scope = suffix.groups()
    elif plain:
        subject, prep, location = plain.groups()
        scope = ""
    else:
        return None
    if not all(_storage_plain(v) and not re.search(r"\b"+_STORAGE_SCOPE+r"\b", v) for v in (subject, location)):
        return None
    return ("reported-placement", _storage_scope(scope), subject, prep + " " + location)


def placement_question(text):
    """Exact object and optional scope; no assumption about the current world."""
    q = normalized(text)
    q = re.sub(r"^(?:(?:can|could|would) you (?:tell me|remind me)|do you (?:remember|recall)|please tell me|remind me) ", "", q)
    q = re.sub(r"^where did i (?:say|tell you) i (?:left|put|placed) ", "where did i leave ", q)
    phrase = r"where (?:(?:did i|i) (?:leave|left|put|place|placed)|(?:is|are)) ((?:my|the) .+?)"
    frame = r"(" + _STORAGE_SCOPE + r")"
    # A live-time suffix changes the confidence caveat, not the object.
    q = re.sub(r" (?:" + _STORAGE_NOW + r")$", "", q)
    q = re.sub(r" (?:" + _STORAGE_NOW + r") (?=" + _STORAGE_SCOPE + r"$)", " ", q)
    suffix = re.fullmatch(phrase + r" " + frame, q)
    prefix = re.fullmatch(frame + r", " + phrase, q)
    plain = re.fullmatch(phrase, q)
    if suffix:
        subject, scope = suffix.groups()
    elif prefix:
        scope, subject = prefix.groups()
    elif plain:
        subject, scope = plain[1], ""
    else:
        return None
    if not _storage_plain(subject) or re.search(r"\b"+_STORAGE_SCOPE+r"\b",subject):
        return None
    return ("reported-placement", _storage_scope(scope), subject)


def scoped_storage_question(text):
    q=normalized(text)
    q=re.sub(r"^(?:(?:could|can|would) you tell me|please tell me|do you know) ","",q)
    demand=r"where (?:do i|i) (?:(?:usually|normally) )?(?:keep|store) ((?:my|the) .+?)"
    # A time qualifier is a request about live state, not permission to turn
    # a saved habit into a verified observation. Keep an explicit situation
    # alongside it so the caller can retrieve the relevant historical note.
    if re.search(r"\b"+_STORAGE_NOW+r"\b",q):
        live_demand=r"where (?:(?:do i|i) (?:(?:usually|normally) )?(?:keep|store)|is|are) ((?:my|the) .+?)"
        scoped_live=(
            (re.fullmatch(r"("+_STORAGE_SCOPE+r"), "+live_demand+r" ("+_STORAGE_NOW+r")",q), (1,2,3)),
            (re.fullmatch(live_demand+r" ("+_STORAGE_SCOPE+r") ("+_STORAGE_NOW+r")",q), (2,1,3)),
            (re.fullmatch(live_demand+r" ("+_STORAGE_NOW+r") ("+_STORAGE_SCOPE+r")",q), (3,1,2)),
        )
        for match, (si,oi,ti) in scoped_live:
            if match and _storage_plain(match[oi]) and not re.search(r"\b"+_STORAGE_SCOPE+r"\b",match[oi]):
                return ("stored-at-live",match[ti],match[oi],_storage_scope(match[si]))
        live_only=re.fullmatch(live_demand+r" ("+_STORAGE_NOW+r")",q)
        if live_only and _storage_plain(live_only[1]) and not re.search(r"\b"+_STORAGE_SCOPE+r"\b",live_only[1]):
            return ("stored-at-live",live_only[2],live_only[1])
    frame=r"("+_STORAGE_SCOPE+"|"+_STORAGE_NOW+")"
    prefix=re.fullmatch(frame+r", "+demand,q)
    suffix=re.fullmatch(demand+r" "+frame,q)
    if prefix:
        scope,subject=prefix[1],prefix[2]
    elif suffix:
        subject,scope=suffix[1],suffix[2]
    else:return None
    if not _storage_plain(subject) or re.search(r"\b"+_STORAGE_SCOPE+r"\b",subject):return None
    return ("stored-at-live" if re.fullmatch(_STORAGE_NOW,scope) else "stored-at-scope",
            _storage_scope(scope),subject)



def explicit_interest_target(text):
    """A bounded enthusiastic preference, not a claimed habitual activity."""
    if not isinstance(text,str) or len(text)>140 or "?" in text or "\n" in text:
        return None
    return _interest_normalized(statement_normalized(text))


def _interest_normalized(s):
    if not s.startswith(("i ", "i'm ")):
        return None
    m=re.fullmatch(r"(?:i(?:'m| am) (?:really into|(?:really )?fond of|a big fan of)|i (?:really|particularly|quite) (?:like|enjoy)) ([a-z][a-z ' -]{1,39})",s)
    if not m or not _storage_plain(m[1]):
        return None
    value=m[1].strip()
    if re.match(r"^(?:my|your|our|the (?:building|office|house|account|room)|you|it|this|that|him|her|them)\b",value):
        return None
    if re.search(r"\b(?:debt|trouble|weeks?|months?|years?|hours?|minutes?|today|tomorrow|yesterday|currently|right now|pretend|suppose|maybe|probably|formerly|used to|story|fiction|said|told|wish|would|could|should|only|instead|at|from|until|since|ago|on weekends?|on weekdays?|tonight|this morning|this afternoon|this evening|recently|for now|during|because|when|while|after|before)\b",value):
        return None
    return value

def note_signature(text):
    s = statement_normalized(text)
    # All three frames use the same normalized statement. Cheap exact
    # prefix checks skip only grammars whose anchored patterns cannot match.
    if scoped:=_scoped_storage_normalized(s):return scoped
    if placed:=_placement_normalized(s):return placed
    if changed:=_work_transition_normalized(s):return changed
    if s.endswith("?"):
        return ("literal", s)  # an open question is not an asserted fact
    if isinstance(text,str) and len(text)<=140 and "?" not in text and "\n" not in text:
        if target:=_interest_normalized(s):
            return ("liking",target)
    for pattern in (r"i (?:like|enjoy) (.+)", r"(.+) is something i (?:like|enjoy)"):
        found = re.fullmatch(pattern, s)
        if found and _plain_object(found[1]):
            return ("liking", found[1])
    # Apply these aliases only in this exact grammatical frame, never by
    # globally substituting synonyms or deleting negation.
    for pattern in (r"i (?:don't|do not) like (.+)", r"(.+) is something i (?:don't|do not) like"):
        if (found := re.fullmatch(pattern, s)) and _plain_object(found[1]):
            return ("not-liking", found[1])
    original = s  # retain the already-normalized text before frame-specific aliases
    s = s.replace("favourite", "favorite").replace("colour", "color")
    if (found := re.fullmatch(r"my favorite ([a-z][a-z -]{0,29}) is (.+)", s)) and _plain_object(found[2]):
        return ("favorite", found[1], found[2])
    if (found := re.fullmatch(r"(.+) is my favorite ([a-z][a-z -]{0,29})", s)) and _plain_object(found[1]):
        return ("favorite", found[2], found[1])
    for pattern in (r"my ([a-z][a-z -]{0,39})'s name is (.+)", r"my ([a-z][a-z -]{0,39}) is (?:named|called) (.+)"):
        if (found := re.fullmatch(pattern, s)) and _plain_object(found[2]):
            return ("named", found[1], found[2])
    # Household locations: store/keep are interchangeable only in this
    # bounded frame. Preserve preposition, determiner and location exactly.
    found = re.fullmatch(r"i (?:keep|store) ((?:my|the) .+?) (in|on|at) (.+)", s)
    if found and _plain_object(found[1]) and _plain_object(found[3]):
        return ("stored-at", found[1], found[2] + " " + found[3])
    # Simple, precisely reversed geography statement: both subject and
    # object must be uncomplicated phrases; no qualifiers are stripped.
    if (found := re.fullmatch(r"the capital of (.+) is (.+)", s)) and all(_plain_object(t) for t in found.groups()):
        return ("capital-of", found[1], found[2])
    if (found := re.fullmatch(r"(.+) is the capital of (.+)", s)) and all(_plain_object(t) for t in found.groups()):
        return ("capital-of", found[2], found[1])
    if original.startswith(("my ", "at home, my ", "at work, my ", "at school, my ")):
        if position:=_reported_location_normalized(original):return position
    return ("literal", original)


# The nominal phrase "my workplace" names the same owner-reported
# employment locus as "where do I work", not live physical presence, a
# job title, or the employer's address. Recognize complete clauses only.
_CURRENT_WORKPLACE_QUESTION = re.compile(
    r"(?:what is my (?:current |present )?workplace(?: now)?|"
    r"what's my (?:current |present )?workplace(?: now)?|"
    r"what my (?:current |present )?workplace is(?: now)?)"
)


def work_question(question):
    q=normalized(question)
    q=re.sub(r"^(?:do you remember |can you tell me |could you remind me |remind me )","",q)
    if re.fullmatch(r"where do i work(?: now)?[?,]? and (?:for how long|how long have i been there)",q):
        return ("location_duration",None)
    if (len(question) <= 160 and "\n" not in question and "\r" not in question
            and "workplace" in q and _CURRENT_WORKPLACE_QUESTION.fullmatch(q)):
        return ("location",None)
    if q in {"where do i work","where i work","where did i say i work","where did i tell you i work","where do i work now","where do i currently work","where do i work currently"}:
        return ("location",None)
    if q in {"do i work","did i tell you i work","did i say i work","whether i work"}:
        return ("status",None)
    if q in {"when did i change jobs","when did i last change jobs","when did i start my current job","since when have i worked at my current job"}:
        return ("change",None)
    if q in {"where did i work before changing jobs","where did i work previously","where did i work before my current job","did i tell you my old workplace","what was my previous workplace"}:
        return ("old",None)
    if q in {"what was my first recorded workplace","where was my first recorded workplace"}:
        return ("first",None)
    if q in {"how long have i worked at my current job","how long have i been at my current job","how long have i been in my current job","how long have i worked at my job"}:
        return ("duration",None)
    if match:=re.fullmatch(r"how long did i work (at|in|for) (.+)",q):
        if _storage_plain(match[2]):
            return ("old_duration",tuple(match.groups()))
    if match:=re.fullmatch(r"do i work (at|in|for) (.+?)(?: now| currently)?",q):
        if _storage_plain(match[2]):
            return ("candidate",tuple(match.groups()))
    return None


_CAPITAL_QUESTIONS = tuple(re.compile(p) for p in (r"what is the capital of (.+)", r"which city is the capital of (.+)",
                    r"what is (.+)'s capital", r"what's the capital of (.+)",
                    r"what's (.+)'s capital", r"which city serves as the capital of (.+)",
                    r"what city is the capital of (.+)", r"what the capital of (.+) is",
                    r"which city (?:is|serves as) (?:the )?(?:national )?capital of (.+)",
                    r"what is (?:the )?national capital of (.+)",
                    r"what is (.+)'s (?:national capital|capital city)",
                    r"which city (?:is|serves as) (.+)'s (?:national )?capital(?: city)?",
                    r"name (?:the )?(?:national )?capital(?: city)? of (.+)",
                    r"name (.+)'s (?:national )?capital(?: city)?",
                    r"what(?: is|'s) the captial of (.+)"))

def question_signature(text):
    if scoped:=scoped_storage_question(text):return scoped
    original = normalized(text)
    # Strip only an explicit polite question wrapper, not arbitrary words
    # or subject spelling. Unknown forms still retain the exact original.
    s = re.sub(r"^(?:(?:could|can|would) you tell me|please tell me|do you know) ", "", original)
    for pattern in (r"define:? (.+)", r"what does the word (.+) mean", r"what does (.+) mean",
                    r"what is the definition of (.+)",
                    r"what(?: is|'s) the defintion of (.+)"):
        if (found := re.fullmatch(pattern, s)) and _plain_object(found[1]):
            return ("definition", found[1])
    s = s.replace("colour", "color")
    for pattern in (r"what color is (.+)", r"what is the color of (.+)",
                    r"what's the color of (.+)", r"what color (.+) is"):
        if (found := re.fullmatch(pattern, s)) and _plain_object(found[1]):
            return ("color-of", found[1])
    if "capital" in s or "captial" in s:
        for pattern in _CAPITAL_QUESTIONS:
            if (found := pattern.fullmatch(s)) and _plain_object(found[1]):
                return ("capital-of", found[1])
    # These are durable storage questions, not requests for a live location.
    # "Usually"/"normally" qualify the question; the saved answer is always
    # returned with its original assertion and any qualifiers intact.
    for pattern in (r"where do i (?:(?:usually|normally) )?(?:keep|store) ((?:my|the) .+)",
                    r"where (?:is|are) ((?:my|the) .+?) (?:(?:usually|normally) )?(?:kept|stored)",
                    r"where i (?:(?:usually|normally) )?(?:keep|store) ((?:my|the) .+)"):
        if (found := re.fullmatch(pattern, s)) and _plain_object(found[1]) and not re.search(
            r"\b(?:currently|now|today|yesterday|tomorrow|always|sometimes|usually|normally|recently)\b",
            found[1],
        ):
            return ("stored-at", found[1])
    return ("literal", normalized(text))


def demand_signature(text):
    """A reversible question-intent key, never an answer or permission.

    Only recognized grammatical equivalents converge. Legacy question_signature
    keys (including existing deferred IDs) deliberately remain unchanged.
    Context-bound fragments have no global referent.
    """
    if not isinstance(text,str):
        return ("unrecognized",)
    q=normalized(text)
    if work:=work_question(text):
        kind,target=work
        # Preserve requests for reported wording or a specific last event,
        # even though both can read the same current owner ledger.
        scope="reported" if re.search(r"\b(?:did i (?:say|tell you)|did i tell you)\b",q) else "latest" if kind=="change" and "last" in q.split() else "ordinary"
        return ("owner-work-demand",kind,scope,*(target or ()))
    original=question_signature(text)
    if original[0]!="literal":
        return original
    frame=speaker_frame(text)
    if frame and frame[1]=="question":
        # Do not assume that the missing referent or unsupported argument
        # of a fragment is equivalent to an explicit question.
        return ("speaker-demand",*frame)
    return original


def meaning_match(question, record, *, query_signature=None):
    """Exact recognized question/frame alignment, independent of word overlap.

    This is a narrow deterministic relationship check, not general NLU or
    evidence verification. Related wording alone never changes stored facts.
    """
    target = str(record.get("content", ""))
    if record.get("category") == "lesson":
        taught, sep, _ = target.partition(" = ")
        return bool(sep and (query_signature if query_signature is not None else question_signature(question)) == question_signature(taught))
    if record.get("category") == "note":
        query = query_signature if query_signature is not None else question_signature(question)
        # Only these three question frames can ever semantically match a note.
        # Other questions still get the complete lexical/associative ranking.
        # Do not parse a note a second time for a relation it cannot satisfy.
        if query[0] not in {"capital-of", "stored-at", "stored-at-scope"}:
            return False
        statement = note_signature(target)
        return ((query[0] in {"capital-of", "stored-at"} and statement[:2] == query)
                or (query[0]=="stored-at-scope" and statement[:3]==query))
    return False


def asks_for_progress(text):
    return normalized(text) in {
        "tell me more", "tell me more about that", "tell me more about that without repeating yourself",
        "tell me more without repeating yourself", "what else", "anything else",
        "go on", "continue", "explain further", "can you elaborate",
        "what else do you know", "more evidence", "show more evidence",
    }


def progress_judgment(previous, candidate):
    """Recognize demonstrable repetition without claiming semantic certainty.

    A literal or recognized equivalent single proposition is repetition.
    Other changes remain unknown/new wording, never automatically new facts.
    """
    left, right = statement_normalized(previous), statement_normalized(candidate)
    if not left or not right:
        return "uncertain"
    if left == right:
        return "repeat"
    a, b = note_signature(left), note_signature(right)
    if a[0] != "literal" and a == b:
        return "repeat"
    # Reordering previously stated complete sentences is not progression.
    # Keep qualifiers and polarity within each sentence; no bag-of-words
    # similarity is treated as equivalent meaning.
    def propositions(text):
        return {note_signature(part) for part in re.split(r"(?<=[.!?])\s+|\n+", text)
                if statement_normalized(part)}
    prior, proposed = propositions(previous), propositions(candidate)
    if prior and proposed and proposed <= prior:
        return "repeat"
    return "uncertain"


def eligible(record, owner):
    return (record.get("agent_id") == owner and record.get("category") in CATEGORIES
            and record.get("trust") == "local" and isinstance(record.get("content"), str)
            and isinstance(record.get("memory_id"), str))


def signature(record):
    text = record["content"]
    if record["category"] == "lesson":
        q, sep, a = text.partition(" = ")
        if sep and normalized(q) and normalized(a):
            # Conflicting answers to equivalent questions don't become one.
            return ("lesson", question_signature(q), statement_normalized(a))
        return ("lesson-literal", normalized(text))
    return ("note", note_signature(text))


def _polarity(text):
    s = normalized(text)
    negative = bool(re.search(r"\b(?:not|never|no longer|dislike|hate|cannot)\b|\b\w+n't\b", s))
    return negative


def _qualified(text):
    # Differences in uncertainty, timing, quantities, or conditions are never
    # silently flattened by approval candidates.
    return tuple(re.findall(r"\b(?:maybe|probably|possibly|might|could|sometimes|always|never|yesterday|today|tomorrow|before|after|unless|if|except|only|not)\b|\b\d+(?:\.\d+)?\b", normalized(text)))


def compatible(a, b):
    if a.get("category") != b.get("category") or a.get("agent_id") != b.get("agent_id"):
        return False
    left, right = a["content"], b["content"]
    if (statement_normalized(left).endswith("?") != statement_normalized(right).endswith("?")
            or _polarity(left) != _polarity(right) or _qualified(left) != _qualified(right)):
        return False
    if a["category"] == "lesson":
        aq, sep, aa = left.partition(" = ")
        bq, bsep, ba = right.partition(" = ")
        sa,sb=speaker_frame(aq),speaker_frame(bq)
        if sa and sb and (sa[0]!=sb[0] or sa[1]!=sb[1]):
            return False
        return bool(sep and bsep and statement_normalized(aa) == statement_normalized(ba))
    sa,sb=speaker_frame(left),speaker_frame(right)
    if sa and sb and (sa[0]!=sb[0] or sa[1]!=sb[1]):
        return False
    x, y = note_signature(left), note_signature(right)
    # Don't join known contradictory relation values even via a reviewed bridge.
    if {"stored-at-scope", "reported-placement", "reported-location", "work-transition"} & {x[0],y[0]} and x!=y:
        return False
    if x[0] == y[0] and x[0] in {"favorite", "named", "capital-of", "stored-at"} and x[1] == y[1] and x[2] != y[2]:
        return False
    if {x[0], y[0]} == {"liking", "not-liking"}:
        return False
    return True


def content_digest(record):
    return hashlib.sha256(record["content"].encode("utf-8")).hexdigest()


def link_matches(data, a, b):
    return (data.get("a") == a.get("memory_id") and data.get("b") == b.get("memory_id")
            and data.get("a_sha256") == content_digest(a) and data.get("b_sha256") == content_digest(b))


def validate_pair(a, b, owner):
    if not eligible(a, owner) or not eligible(b, owner) or a["memory_id"] == b["memory_id"]:
        raise ValueError("Equivalence requires two distinct current local notes or lessons owned by you.")
    if any(len(" ".join(r["content"].split())) > REVIEW_MAX for r in (a, b)):
        raise ValueError("Equivalence review requires both full wordings to fit in the review panel.")
    if not compatible(a, b):
        raise ValueError("These records differ in category, answer, polarity, quantity or qualifier; keep them separate.")


@dataclass
class Concept:
    concept_id: str
    records: list[dict]
    method: str

    @property
    def representative(self):
        # Newest wording wins only as presentation, never as a claim of truth.
        return max(self.records, key=lambda r: (str(r.get("created_at", "")), r.get("memory_id", "")))

    @property
    def variant_count(self):
        return len(self.records)

    @property
    def source_labels(self):
        return sorted({str(r.get("source", "unknown")) for r in self.records})


def compile_records(records, owner, reviewed=()):
    """Linear exact/rule grouping; only reviewed edges can further join groups."""
    live = [r for r in records if r.get("agent_id") == owner and r.get("category") not in retrieval.HIDDEN]
    by_id = {r.get("memory_id"): r for r in live if isinstance(r.get("memory_id"), str)}
    groups = {}
    for id_, record in by_id.items():
        key = signature(record) if eligible(record, owner) else ("single", id_)
        groups.setdefault(key, []).append(record)
    parent = {key: key for key in groups}
    members = {key: list(rows) for key, rows in groups.items()}
    key_for = {r["memory_id"]: key for key, rows in groups.items() for r in rows}

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for item in reviewed:
        data = item.get("data", {})
        if not isinstance(data, dict):
            continue
        if (item.get("owner") != owner or item.get("kind") != "link"
                or item.get("status") != "approved" or data.get("type") != "equivalent_to"):
            continue
        a, b = data.get("a"), data.get("b")
        if not isinstance(a, str) or not isinstance(b, str) or a not in by_id or b not in by_id:
            continue
        try:
            validate_pair(by_id[a], by_id[b], owner)
            if not link_matches(data, by_id[a], by_id[b]):
                continue  # approval was for different exact wording
        except ValueError:
            continue
        left, right = root(key_for[a]), root(key_for[b])
        if left == right:
            continue
        # Bound manual pairwise checks; large auto groups keep their own
        # compiled indexes if a further bridge would be expensive or ambiguous.
        if len(members[left]) * len(members[right]) > CANDIDATE_CHECKS:
            continue
        if not all(compatible(x, y) for x in members[left] for y in members[right]):
            continue
        parent[right] = left
        members[left].extend(members.pop(right))

    result = []
    for key, rows in members.items():
        signatures = sorted({repr(key_for[r["memory_id"]]) for r in rows})
        digest = hashlib.sha256(repr((owner, signatures)).encode("utf-8")).hexdigest()[:16]
        method = "reviewed equivalence" if len(signatures) > 1 else ("deterministic wording rule" if len(rows) > 1 else "single record")
        result.append(Concept(digest, rows, method))
    return result


def compile_owned(store, owner, records=None):
    return compile_records(retrieval.owned(store, owner) if records is None else records,
                           owner, Registry(store).items(owner, "link", "approved"))


def ranked(store, owner, message, *, records=None):
    """Score one concept per slot, matching its original variants.

    Document frequency counts concepts, not repeated wordings. The best
    original variant supplies the record and source; no synthesized facts.
    """
    query = retrieval.words(message)
    if not query:
        return []  # unchanged no-anchor result; do not compile the owner archive
    concepts = compile_owned(store, owner, records)
    # A question interpretation is pure and identical across records.
    # Reuse it only inside this call; no cross-turn memory cache.
    query_signature = question_signature(message)
    # One ephemeral candidate slice: no copy of every record's complete
    # vocabulary is retained. Document frequency still counts every concept,
    # and semantic/associative-only matches remain eligible.
    tokenized = []
    seen = Counter()
    for concept in concepts:
        variants = []
        concept_matches = set()
        for record in concept.records:
            tokens = retrieval.words(f"{record.get('content', '')} {' '.join(record.get('tags', []))}")
            found = tokens & query
            concept_matches.update(found)
            semantic = eligible(record, owner) and meaning_match(message, record, query_signature=query_signature)
            associated = bool(retrieval.associative_matches(query, tokens))
            if found or semantic or associated:
                variants.append((record, found, semantic, associated))
        seen.update(concept_matches)
        if variants:
            tokenized.append((concept, variants))
    scored = []
    for concept, variants in tokenized:
        best = None
        for record, found, semantic, associated in variants:
            score = sum(math.log(1 + len(concepts) / seen[word]) for word in found)
            order = (bool(semantic), bool(found), round(score, 6), associated, record.get("trust") == "local", str(record.get("created_at", "")))
            if best is None or order > best[0]:
                best = (order, record)
        if best:
            scored.append((best[0], concept, best[1]))
    return [(concept, record) for _, concept, record in sorted(scored, key=lambda row: row[0], reverse=True)]


def candidates(store, owner, *, limit=10, records=None):
    """Bounded suggestions, never automatically compiled as equivalents."""
    concepts = compile_owned(store, owner, records=records)
    records = [r for c in concepts for r in c.records if eligible(r, owner)
               and len(" ".join(r["content"].split())) <= REVIEW_MAX]
    records.sort(key=lambda r: (str(r.get("created_at", "")), r["memory_id"]), reverse=True)
    records = records[:CANDIDATE_RECORDS]
    concept_ids = {r["memory_id"]: c.concept_id for c in concepts for r in c.records}
    by_id = {r["memory_id"]: r for r in records}
    existing = set()
    for item in Registry(store).items(owner, "link"):
        data = item.get("data", {})
        a, b = data.get("a"), data.get("b")
        if data.get("type") == "equivalent_to" and a in by_id and b in by_id and link_matches(data, by_id[a], by_id[b]):
            existing.add(frozenset((a, b)))
    index = defaultdict(list)
    token_sets = []
    output, inspected = [], 0
    for record in records:
        tokens = retrieval.words(record["content"])
        if len(tokens) < 2:
            continue
        overlap = Counter(i for word in tokens for i in index[word])
        for i, n in overlap.most_common():
            if inspected >= CANDIDATE_CHECKS or len(output) >= limit:
                return output
            inspected += 1
            before, old_tokens = token_sets[i]
            if concept_ids[record["memory_id"]] == concept_ids[before["memory_id"]]:
                continue
            pair = frozenset((record["memory_id"], before["memory_id"]))
            if pair in existing or n < 2 or n / len(tokens | old_tokens) < .70:
                continue
            try:
                validate_pair(record, before, owner)
            except ValueError:
                continue
            output.append((record, before))
        i = len(token_sets)
        token_sets.append((record, tokens))
        for word in tokens:
            index[word].append(i)
    return output
