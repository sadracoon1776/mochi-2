"""Keeping the user's notes straight: replacing, correcting and recalling them."""
import re
from collections import Counter
from dataclasses import dataclass

from . import documents
from mochi import consolidation, retrieval

# Named household periods stay distinct; a weekday routine is not the daily routine.
ROUTINE_PERIOD = r"(?:morning|afternoon|evening|nightly|daily|weekly|weekday|weekend)"
ROUTINE_SLOT = re.compile(r"my (" + ROUTINE_PERIOD + r") routine is (.+)", re.I)

# Things a person has one of, so a new value replaces the old one. Pets and friends can be several.
ONE_ONLY = re.compile(r"(my (?:name|birthday|job|car|favou?rite \w+|" + ROUTINE_PERIOD + r" routine|preferred time for [\w -]{1,40}?)) is |(call me) |(i live) (in|at|on|near) ", re.I)
NAMED = re.compile(r"(?:my name is|call me) ([a-zA-Z][a-zA-Z' -]{0,30})[.!]*", re.I)
NATURAL = re.compile(
    r"(my (?:name|birthday|job|hobby|pastime|car|favou?rite \w+|(?:dog|cat|pet|friend)(?:'s name)?"
    r"|" + ROUTINE_PERIOD + r" routine|preferred time for [\w -]{1,40}?) is [^?]{1,60}"
    r"|my (?:hobbies|pastimes) are [^?]{1,60}"
    r"|i (?:usually|normally) [^?]{1,60}"
    r"|i (?:like|love|enjoy) (?!you\b|it\b|that\b|this\b)[^?]{1,40}"
    r"|i live (?:in|at|on|near) [^?]{1,60})", re.I)


_FAMILY_ROLE = r"sister|brother|mother|father|aunt|uncle|cousin|grandmother|grandfather|daughter|son|niece|nephew|wife|husband|partner"
_PET_KIND = r"cat|dog|rabbit|hamster|bird"
_COUNT = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
          "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_PROPER = r"[A-Z][A-Za-z'-]{0,29}"


def family_residence(text):
    """Explicit named-relative residence; not a claim about current whereabouts."""
    clean = text.strip().rstrip(".! ")
    match = re.fullmatch(rf"my ({_FAMILY_ROLE}) ([A-Za-z'-]{{1,30}}) (?:(?:now|currently) )?(?:lives|resides) in (.+)", clean, re.I)
    if not match:
        return None
    role, name, city = match.groups()
    if (not re.fullmatch(_PROPER,name) or not re.fullmatch(rf"{_PROPER}(?: {_PROPER}){{0,3}}",city)
            or not consolidation._storage_plain(city.casefold())
            or re.search(r"\b(?:formerly|previously|allegedly|reportedly|apparently|perhaps|supposedly|fiction|story|pretend|imaginary)\b",city,re.I)):
        return None
    return role.casefold(), name, city


def family_occupation(text):
    """A narrow named-relative work report, never a job inferred from identity."""
    if not isinstance(text, str) or len(text) > 140 or "\n" in text or "?" in text:
        return None
    clean = text.strip().replace("’", "'").rstrip(".! ")
    match = re.fullmatch(rf"my ({_FAMILY_ROLE}) ([A-Za-z'-]{{1,30}}) (?:works|is employed) as an? ([A-Za-z][A-Za-z -]{{1,47}})", clean, re.I)
    if not match or not re.fullmatch(_PROPER, match[2]):
        return None
    occupation = consolidation.statement_normalized(match[3])
    if not consolidation._storage_plain(occupation) or re.search(
            r"\b(?:at|in|on|for|from|until|during|as|again|still|since|last|next|former|retired|temporarily|formerly|used|then|said|story|fiction|pretend|suppose|would|should|will|only|every|each|weekends?|weekdays?|monday|tuesday|wednesday|thursday|friday|saturday|sunday|part[- ]time|full[- ]time)\b",
            occupation):
        return None
    return match[1].casefold(), match[2], occupation


def occupation_question(text):
    """Explicit job query. Bare names resolve against known owner relatives only."""
    q = consolidation.normalized(text)
    q = re.sub(r"^(?:(?:can|could|would) you (?:tell me|remind me)|please tell me|do you remember) ", "", q)
    target = rf"(?:my (?:{_FAMILY_ROLE})(?: [a-z'-]{{1,30}})?|[a-z'-]{{1,30}})"
    past = re.fullmatch(rf"(?:what did ({target}) do for (?:work|a living)|what was ({target})'s (?:job|occupation)|what ({target})'s (?:job|occupation) was)", q)
    m = past or re.fullmatch(rf"(?:what does ({target}) do for (?:work|a living)|what is ({target})'s (?:job|occupation)|what's ({target})'s (?:job|occupation)|what ({target})'s (?:job|occupation) is)", q)
    if not m:
        return None
    subject = next(v for v in m.groups() if v)
    if subject.startswith("my "):
        parts = subject.split()
        return parts[1], parts[2] if len(parts) == 3 else "", bool(past)
    return "", subject, bool(past)



def owner_report_surface(text):
    """Remove one explicit conversational preface, never an embedded claim.

    The caller still must validate the entire remaining assertion against
    the existing owner-fact grammar. Do not strip conditional, quoted,
    negated, third-party, future or hypothetical wording.
    """
    if not isinstance(text,str):return text
    return re.sub(r"^\s*(?:(?:hi(?: there)?|hey(?: mochi)?|hello(?: mochi)?),\s*|(?:for the record|by the way|just so you know),\s+)", "",text, count=1, flags=re.I)

def family_name(text):
    if not isinstance(text,str) or len(text)>140 or "?" in text or "\n" in text:
        return None
    clean = owner_report_surface(text).strip().replace("’", "'").rstrip(".! ")
    name = r"[A-Za-z'-]{1,30}"
    direct = re.fullmatch(rf"my ({_FAMILY_ROLE})(?:'s name is| is (?:called|named)| goes by) ({name})",clean,re.I)
    declared = re.fullmatch(rf"i have (?:a|an) ({_FAMILY_ROLE}) (?:named|called) ({name})",clean,re.I)
    reversed_role = re.fullmatch(rf"({name}) is my ({_FAMILY_ROLE})",clean,re.I)
    match = direct or declared or reversed_role
    if not match:
        return None
    role, person = (match[2],match[1]) if reversed_role else match.groups()
    if not re.fullmatch(_PROPER,person):
        return None
    # Capitalization at sentence start is not evidence of a proper name.
    if person.casefold() in {"he","she","it","they","we","i","you","someone","anyone","nobody","everyone","this","that","maybe","perhaps","probably","apparently","unknown"}:
        return None
    return role.casefold(),person


@dataclass(frozen=True)
class OwnerFact:
    """A bounded owner statement, not a new fact about the outside world."""
    relation: str
    subject: str
    value: str
    time_scope: str
    situation: str = ""


def _owned_object(raw):
    """Exact simple object phrase; articles alone do not denote ownership."""
    q=consolidation.statement_normalized(raw)
    m=re.fullmatch(r"(?:a|an|the|my) ([a-z][a-z0-9 -]{0,49})",q)
    if not m or not consolidation._storage_plain(m[1]) or len(m[1].split())>5:
        return None
    if re.search(r"\b(?:own|belongs|borrow|borrowed|rent|rented|lease|leased|maybe|probably|think|suppose|pretend|said|story|fiction|imaginary|wish|want|would|should|will|allegedly|reportedly|apparently|perhaps|supposedly|used|former|previous|previously|once|still|again|for|from|until|during|since|last|next|within|at|in|on|near|under|inside|outside|behind|beside|when|where|which|who|what|how)\b",m[1]):
        return None
    return m[1]


def ownership_fact(text):
    """Distinguish explicitly owned, not-owned, and previously owned objects.

    Never infer from 'I have', appearance, currently using an item, place,
    temporary possession, a report, a conditional or fictional statement.
    """
    if not isinstance(text,str) or len(text)>140 or "?" in text or "\n" in text:
        return None
    q=consolidation.statement_normalized(re.sub(r"^actually,? ","",text.strip(),flags=re.I))
    if not q.startswith("i ") and not re.search(r" belongs to me$",q):
        return None
    match=re.fullmatch(r"i (?:currently |now )?(own|do not own|don't own|no longer own|used to own|owned) (.+)",q)
    if match:
        verb,raw=match.groups()
        subject=_owned_object(raw)
        if subject:
            return OwnerFact("ownership",subject,"yes" if verb in {"own","used to own","owned"} else "no",
                             "past" if verb in {"used to own","owned"} else "current")
    match=re.fullmatch(r"(.+) belongs to me",q)
    if match and (subject:=_owned_object(match[1])):
        return OwnerFact("ownership",subject,"yes","current")
    return None


# Fixed grammar is compiled once, outside per-turn regex-cache probes.
_RECALL_CATEGORY=r"[a-z][a-z -]{0,29}"
_RECALL_ROLE=rf"(?:{_FAMILY_ROLE}|{_PET_KIND}|friend|pet)"
_RECALL_SLOT_GRAMMAR=rf"(?:name|birthday|job|car|hobby|pastime|favou?rite {_RECALL_CATEGORY})"
_RECALL_PUNCT=re.compile(r"[?!;:]")
_RECALL_QUOTE=re.compile(r"(?<!\w)'[^']+'(?!\w)")
_RECALL_VOCATIVE=re.compile(r"^(?:hey(?: mochi)?|hi(?: mochi)?|hello(?: mochi)?|mochi|so|well|anyway),\s*")
_RECALL_WRAPPER=re.compile(r"(?:(?:can|could|would|will) you (?:please )?(?:tell me|remind me)|please (?:tell me|remind me)|do you (?:know|remember)|i (?:was wondering|wonder)) (.+)")
_RECALL_AMBIGUITY=re.compile(r"\b(?:and|or|but|if|unless|not|never|pretend|suppose|fiction|hypothetical)\b")
_RECALL_SLOT=re.compile(rf"what my ({_RECALL_SLOT_GRAMMAR}) is(?: (now|currently|at the moment))?")
_RECALL_ROLE_NAME=re.compile(rf"what my ({_RECALL_ROLE})'s name is|what my ({_RECALL_ROLE}) is (?:called|named)")
_RECALL_PET_NAMES=re.compile(rf"what my ({_PET_KIND})s are (?:called|named)|what the names of my ({_PET_KIND})s are")
_RECALL_PET_COUNT=re.compile(rf"how many ({_PET_KIND})s i have")
_RECALL_LIVE_WORK=re.compile(r"where i (live|work)(?: (now|currently))?")
_RECALL_RELATIVE=re.compile(rf"where my ({_FAMILY_ROLE})(?: ([a-z][a-z'-]{{0,29}}))? (?:lives|resides)")
_RECALL_STORAGE=re.compile(r"where i (?:keep|store) ((?:my|the) [a-z][a-z -]{0,49})")
_RECALL_OWN=re.compile(r"whether i (?:currently )?own (.+)")
_RECALL_LIKES=re.compile(r"what i (?:like|enjoy)")
_RECALL_KIND=re.compile(rf"what (?:kind|type|sort) of ({_RECALL_CATEGORY}) i (?:like|enjoy)")
_RECALL_DIRECT=re.compile(rf"what is my ({_RECALL_SLOT_GRAMMAR})|what is my ({_RECALL_ROLE})'s name|where do i live|who am i")


def owner_recall_surface(text):
    """Canonicalize an explicit interrogative wrapper over a known owner slot.

    Only a full present-tense owner question is rewritten. The actor,
    relation, object and qualifiers remain intact; past and negative
    forms not supported by the existing verifiers are left untouched.
    No generic "remember" statements, quoted text or compound commands.
    """
    if not isinstance(text,str) or len(text)>180 or any(c in text for c in '\n\r"“”‘'):
        return None
    q=consolidation.normalized(text)
    if not q.startswith(("can you ","could you ","would you ","will you ","please ","do you ","i was wondering ","i wonder ", "hey,", "hey mochi,", "hi,", "hi mochi,", "hello,", "hello mochi,", "mochi,", "so,", "well,", "anyway,")):
        return None
    # Internal punctuation is not a single grammatical question.
    if _RECALL_PUNCT.search(q) or _RECALL_QUOTE.search(q):
        return None
    q=_RECALL_VOCATIVE.sub("",q)
    wrapper=_RECALL_WRAPPER.fullmatch(q)
    if not wrapper:
        return None
    body=wrapper[1]
    if _RECALL_AMBIGUITY.search(body):
        return None
    # A wrapper binds the following embedded question, never a declaration.
    # Current facts only; retain explicit current modifiers on supported slots.
    if m:=_RECALL_SLOT.fullmatch(body):
        if not consolidation._plain_object(m[1]):
            return None
        if m[2] and not m[1].startswith(("favorite ","favourite ")):
            return None
        return "What is my "+m[1]+(" "+m[2] if m[2] else "")+"?"
    if m:=_RECALL_ROLE_NAME.fullmatch(body):
        return "What is my "+(m[1] or m[2])+"'s name?"
    if m:=_RECALL_PET_NAMES.fullmatch(body):
        return "What are the names of my "+(m[1] or m[2])+"s?"
    if m:=_RECALL_PET_COUNT.fullmatch(body):
        return "How many "+m[1]+"s do I have?"
    if m:=_RECALL_LIVE_WORK.fullmatch(body):
        if m[1]=="live" and m[2]:
            return None  # current residence vs live location is not inferred
        return "Where do I "+m[1]+(" "+m[2] if m[2] else "")+"?"
    if m:=_RECALL_RELATIVE.fullmatch(body):
        return "Where does my "+m[1]+(" "+m[2] if m[2] else "")+" live?"
    if m:=_RECALL_STORAGE.fullmatch(body):
        if consolidation._storage_plain(m[1]):
            return "Where do I keep "+m[1]+"?"
    if m:=_RECALL_OWN.fullmatch(body):
        if _owned_object(m[1]):
            return "Do I own "+m[1]+"?"
    if _RECALL_LIKES.fullmatch(body):
        return "What do I like?"
    if m:=_RECALL_KIND.fullmatch(body):
        if consolidation._plain_object(m[1]):
            return "What kind of "+m[1]+" do I like?"
    # Direct wh-order retained only for already supported, bounded owner
    # questions. No arbitrary general question or model-facing rewrite.
    if (owner_fact_question(body) or consolidation.work_question(body)
            or likes_query(body) or preference_topic(body)
            or _RECALL_DIRECT.fullmatch(body)):
        return body+"?"
    return None


# A qualified residence report may be a weekend home, temporary stay,
# earlier statement, conditional, or uncertain report. It stays a note,
# but is not replacement evidence for the single unqualified home slot.
# Use the same boundary both when comparing incoming claims and recalling
# a broad residence; do not infer the relevant time or situation.
_RESIDENCE_QUALIFIER = re.compile(
    r"\b(?:weekdays?|weekends?|during|temporarily|formerly|previously|"
    r"pretend|fiction|story|imaginary|perhaps|reportedly|allegedly|"
    r"used to|at present|today|yesterday|tomorrow|currently|now|maybe|"
    r"probably|possibly|might|could|always|sometimes|usually|normally|"
    r"when|while|before|after|until|unless|if|only|since|"
    r"for (?:the|a|an|\d+|one|two|three|four|five|six|several|some|a few)|"
    r"(?:on|every) (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?|"
    r"(?:in the|this|last|next) (?:spring|summer|autumn|fall|winter)|"
    r"(?:from|through) (?:january|february|march|april|may|june|july|august|september|october|november|december))\b",
    re.I,
)


def _qualified_residence(value):
    # A capitalized simple name may happen to be an ordinary adverb.
    # Never disregard an explicit multi-word qualifier such as "on weekends".
    matches=list(_RESIDENCE_QUALIFIER.finditer(value))
    if len(matches)==1 and re.fullmatch(_PROPER,value) and matches[0].group()==value:
        return False
    return bool(matches)


def _self_residence(text):
    """Explicit self-report, including current-tense prefix/suffix modifiers.

    A terminal lower-case "now" or "currently" following a nonempty place
    modifies the present report; it is not part of the place name. Keep
    the original note wording, and do not strip a lone/capitalized name.
    """
    raw=text.strip().rstrip(".! ")
    if "?" in raw or "\n" in raw:
        return None
    match=re.fullmatch(r"i (?:(?:currently|now) )?live (in|at|on|near) (.{1,100})",raw,re.I)
    if not match:
        return None
    relation,place=match.groups()
    place=re.sub(r"\s+(?:now|currently)$","",place).strip()
    return relation.casefold(),place


def _home_plain(place):
    # Reuse the ordinary object grammar, but preserve a possible proper
    # name such as "Now"; the raw report is not geographic verification.
    return consolidation._plain_object(consolidation.statement_normalized(place)) and not _qualified_residence(place)


_CURRENT_WHEREABOUTS=re.compile(r"(?:do you know )?(?:where am i|where i am|what(?: is|'s) my (?:current |present )?location|which (?:city|town|place) (?:am i|i am) in)(?: (?:right now|now|currently|at the moment))?")
_PAST_WHEREABOUTS=re.compile(r"(?:do you know )?(?:where was i|where i was)(?: (?:yesterday|last night|this morning|earlier|last week))")


def owner_fact_question(text):
    """Only complete owner-specific questions; no generic biography lookup."""
    if not isinstance(text,str) or len(text)>160 or "\n" in text:
        return None
    q=consolidation.normalized(text)
    q=re.sub(r"^(?:(?:can|could|would) you (?:tell me|remind me)|please tell me|do you remember) ","",q)
    # Exact first-person whereabouts, not a home/residence fact and not
    # a request to expose metadata. Full-clause grammar avoids quotes,
    # hypothetical/fictional statements and compound requests.
    where_query=q.removeprefix("do you know ")
    if where_query.startswith(("where am i","where i am","what is my ","what's my ","which city ","which town ","which place ")) and _CURRENT_WHEREABOUTS.fullmatch(q):
        return ("owner_whereabouts","","current")
    if where_query.startswith(("where was i","where i was")) and _PAST_WHEREABOUTS.fullmatch(q):
        return ("owner_whereabouts","","past")
    if re.fullmatch(r"(?:do you know )?(?:where(?: is|'s|s) my home(?: located)?|where my home is|where is home for me|where (?:do i live|i live))",q):
        return ("owner_home","","reported")
    if m:=re.fullmatch(r"(?:do i (?:currently |still )?own|did i (?:say i )?(?:used to )?own) (.+)",q):
        if subject:=_owned_object(m[1]):
            # 'Did I say I own' asks about current recorded wording, while
            # 'Did I own' asks past factual history. Do not conflate them.
            return ("owns",subject,"current" if q.startswith(("do i ","did i say i own ")) else "past")
    if m:=re.fullmatch(r"(?:what (?:do i own|did i say i own|did i tell you i own)|what (?:items|things|objects) do i own)",q):
        return ("owns","","current")
    if q in {"what did i own previously","what did i used to own","what did i use to own","what used to belong to me"}:
        return ("owns","","past")
    if m:=re.fullmatch(r"how is ([a-z][a-z'-]{0,29}) related to me|what is my relationship (?:with|to) ([a-z][a-z'-]{0,29})",q):
        return ("relative",m[1] or m[2],"current")
    # Named role disambiguation with current residence, not whereabouts.
    if m:=re.fullmatch(rf"where does my ({_FAMILY_ROLE}) ([a-z][a-z'-]{{0,29}}) (?:live|reside)|(?:what|which) city does my ({_FAMILY_ROLE}) ([a-z][a-z'-]{{0,29}}) (?:live|reside) in",q):
        return ("residence",(m[1] or m[3],m[2] or m[4]),"current")
    return None


def owner_fact_answer(application,agent_id,question):
    request=owner_fact_question(question)
    if request is None:
        return None
    if agent_id!="mochi-local" or application.runtime.consent_ledger is not None:
        return "Personal fact recall requires authorized local owner access."
    from . import consent
    kind,target,scope=request
    if kind=="owner_whereabouts":
        # No memory lookup or source inference at all; residence, a
        # reported event and physical presence are different relations.
        if scope=="past":
            return "I can't verify where you were then. If you previously told me about a particular event, ask me about that saved report; your home doesn't establish your past whereabouts."
        return "I can't see where you are right now. Even a saved home or residence wouldn't tell me where you are physically. If you'd like, tell me where you are."
    # Query only current own local notes and verified supersession metadata.
    # Read-only: no history re-injection, new evidence, or inference by word overlap.
    active=[r for r in notes(application,agent_id) if not consent.protected_memory_text(r["content"]) and not consent.sensitive(r["content"])]
    if kind=="owner_home":
        locations={}
        address_like=False
        for record in active:
            original=record["content"].strip().rstrip(".! ")
            report=_self_residence(original)
            if not report:
                match=re.fullmatch(r"my home is (in|at|on|near) (.{1,80})",original,re.I)
                if not match:continue
                report=match.groups()
            relation,place=report
            if len(place)>80:continue
            # Never derive a user's address from metadata, and don't echo
            # an address-like saved value on this broad home question.
            if re.search(r"\d|\b(?:street|road|avenue|lane|boulevard|drive|unit|suite|apt|apartment|postal code|zip code)\b",place,re.I):
                address_like=True
                continue
            value=consolidation.statement_normalized(place)
            if not _home_plain(place):
                continue
            if value in {"home","the moment","a house","an apartment","the present","a dream"}:
                continue
            locations.setdefault((relation.casefold(),value),(relation.casefold(),place))
        if len(locations)>1:
            return "I have more than one saved residence report. Which one is your current home? I can't verify where you are physically."
        if len(locations)==1:
            relation,place=next(iter(locations.values()))
            return f"You told me your home or residence is {relation} {place}. That's your saved report, not a check of your current physical location."
        if address_like:
            return "I have an address-like residence note, but I won't display a private address in this broad recall. You can tell me your city or region if you'd like."
        # A colloquial home question can admit light playfulness, but
        # the existing temperament and serious-tone boundary take priority.
        from mochi.temporary_state import SERIOUS
        casual=consolidation.normalized(question) in {"wheres my home","where's my home"}
        traits=application.temperament.read()["traits"]
        signals=application.temporary_state.read(agent_id)
        if casual and traits["playfulness_and_imagination"]>=70 and not any(k in signals for k in (*SERIOUS,"frustration","uncertainty","concentration")):
            return "My little home is this computer! But I don't have a saved home or residence location for you yet. Tell me your city if you like; I can't see where you are."
        return "I don't have a saved home or residence location for you. You can tell me, for example, 'I live in [city]'. I can't determine your physical location."
    if kind=="relative":
        matches=set()
        for r in active:
            identity=family_name(r["content"]) or family_residence(r["content"]) or family_occupation(r["content"])
            if identity and identity[1].casefold()==target:
                matches.add((identity[0],identity[1]))
        if not matches:
            return "I don't have a saved family relationship for that name. I won't guess."
        if len(matches)>1:
            return "I have several saved relationships for that name: "+"; ".join(name+" is your "+role for role,name in sorted(matches)[:8])+". Which person do you mean?"
        role,name=next(iter(matches))
        return f"You told me {name} is your {role}."
    if kind=="residence":
        role,name=target
        matches={row[2] for r in active if (row:=family_residence(r["content"])) and row[0]==role and row[1].casefold()==name}
        if not matches:
            return "I don't have a saved residence for that named relative. I won't substitute another person."
        if len(matches)>1:
            return "Your saved residence reports disagree: "+"; ".join(sorted(matches))+". Which is current?"
        return f"You told me your {role} {name.title()} lives in {next(iter(matches))}. I haven't verified their current whereabouts."
    records=[(ownership_fact(r["content"]),r) for r in active]
    if scope=="past":
        reports=[r["content"] for fact,r in records if fact and fact.time_scope=="past" and (not target or fact.subject==target)]
        # A replaced claim could have been an error. Quote only the earlier
        # wording as superseded, never treat it as a verified past event.
        if not reports:
            related=[r for fact,r in records if fact and fact.time_scope=="current" and (not target or fact.subject==target)]
            ids={i for r in related for i in r.get("replaces_ids",[]) if isinstance(i,str)}
            prior=[r["content"] for r in application.runtime.memory.records_for_agent(agent_id)
                   if r.get("memory_id") in ids and r.get("category")=="superseded" and r.get("trust")=="local"
                   and not consent.protected_memory_text(r["content"]) and not consent.sensitive(r["content"])
                   and (fact:=ownership_fact(r["content"])) and (not target or fact.subject==target)]
            if prior:
                return "Your earlier, now superseded ownership wording: "+"; ".join(prior[:8])+". That revision does not establish that the earlier statement was true."
            return "I don't have an explicit saved past-ownership report for that. I won't infer past ownership."
        return "You previously told me: "+"; ".join(reports[:8])+". This is your report, not independent verification."
    found={}
    for fact,r in records:
        if fact and fact.time_scope=="current" and (not target or fact.subject==target):
            found.setdefault(fact.subject,set()).add(fact.value)
    if not found:
        return "I don't have a saved ownership statement for that. Possession or a saved location alone is not proof of ownership."
    if any(len(v)>1 for v in found.values()):
        return "Your saved ownership statements conflict. Which is current? I won't choose one."
    if target:
        return f"You told me you {'own' if found[target]=={'yes'} else 'do not own'} the {target}. I haven't verified whether that's still current."
    owned=[subject for subject,values in found.items() if values=={"yes"}]
    if not owned:
        return "Your current saved ownership reports do not identify any objects you own. I won't infer ownership from other notes."
    return "You told me you own: "+", ".join(owned[:8])+(f" (first 8 of {len(owned)})" if len(owned)>8 else "")+". These are your saved reports, not current-world verification."


def ownership_location_boundary(application,agent_id,question):
    """Only a last-resort location refusal after existing location paths.

    Ownership cannot stand in for physical location. Don't intercept a real
    saved placement/storage answer, and don't capture arbitrary where-queries.
    """
    if (agent_id!="mochi-local" or application.runtime.consent_ledger is not None
            or not isinstance(question,str) or len(question)>160):
        return None
    q=consolidation.normalized(question)
    q=re.sub(r"^(?:(?:can|could|would) you (?:tell me|remind me)|please tell me) ","",q)
    m=re.fullmatch(r"where (?:is|are) (my [a-z][a-z0-9 -]{0,49}?)(?: right now| now| currently)?",q)
    if not m or not (subject:=_owned_object(m[1])):
        return None
    from . import consent
    if any((fact:=ownership_fact(r["content"])) and fact.subject==subject
           and not consent.sensitive(r["content"]) and not consent.protected_memory_text(r["content"])
           for r in notes(application,agent_id)):
        # Reuse the pre-existing bounded storage/placement resolvers; never
        # let ownership hide a separately reported habit or placement.
        if report:=stored_location(application,agent_id,"Where do I keep my "+subject+"?"):
            if consent.protected_memory_text(report) or consent.sensitive(report):
                return "I have a potentially sensitive location report; I won't disclose it here."
            return report+" That is saved storage information, not a verified current location."
        if report:=reported_placement(application,agent_id,"Where did I put my "+subject+"?"):
            if consent.protected_memory_text(report) or consent.sensitive(report):
                return "I have a potentially sensitive location report; I won't disclose it here."
            return report
        return "I have a saved ownership report for that item, but ownership doesn't establish its location. I don't have a matching saved location report and can't verify where it is now."
    return None


def pet_group(text):
    """Recognize only explicit pet counts and optionally a complete named list."""
    clean = text.strip().rstrip(".! ")
    match = re.fullmatch(rf"i have (a|one|two|three|four|five|six|seven|eight|nine|ten|[1-9]|10) ({_PET_KIND})(s?)(?:(?:,| named | called )\s*(.+))?", clean, re.I)
    if not match:
        return None
    raw, kind, plural, listing = match.groups()
    count = _COUNT.get(raw.casefold(), int(raw) if raw.isdigit() else 0)
    if bool(plural) != (count != 1):
        return None
    names = ()
    if listing is not None:
        names = tuple(n.strip() for n in re.split(r",\s*(?:and\s+)?|\s+and\s+", listing, flags=re.I))
        if len(names) != count or len({n.casefold() for n in names}) != count or not all(re.fullmatch(_PROPER, n) for n in names):
            return None
    return kind.casefold(), count, names


def pet_color(text):
    """Exact owner report; name and descriptive color are separate slots."""
    from mochi.claim_exchange import COLORS
    clean = re.sub(r"^actually,? ", "", text.strip(), flags=re.I).rstrip(".! ")
    m = re.fullmatch(rf"my ({_PET_KIND})(?: ([A-Za-z'-]{{1,30}}))? is (?:now )?({COLORS})", clean, re.I)
    if not m or m[3] != m[3].casefold() or (m[2] and not re.fullmatch(_PROPER,m[2])):
        return None
    return m[1].casefold(), (m[2] or "").casefold(), "gray" if m[3]=="grey" else m[3]


def ambiguous_pet_color(records, kind, name):
    if name:
        return False
    named=set()
    for content in records:
        if (group:=pet_group(content)) and group[0]==kind:
            if group[1]>1:
                return True
            named.update(n.casefold() for n in group[2])
        if (color:=pet_color(content)) and color[0]==kind and color[1]:
            named.add(color[1])
    # Don't silently equate a named animal with an unnamed older report.
    return bool(named)


def revise_pet_color(application, agent_id, content):
    from mochi.core import atomic_write_lease
    if agent_id!="mochi-local" or application.runtime.consent_ledger is not None:
        raise PermissionError("Local owner note revision requires authorized access.")
    application.runtime.get_agent_record(agent_id,include_memories=False)
    kind,name,value=pet_color(content)
    store=application.runtime.memory
    with atomic_write_lease(store.path.parent):
        saved=notes(application,agent_id)
        if ambiguous_pet_color([row["content"] for row in saved],kind,name):
            return "Which "+kind+" do you mean? I haven't changed your notes."
        related=[(row,pet_color(row["content"])) for row in saved]
        same=[row for row,parsed in related if parsed and parsed[:2]==(kind,name)]
        old=[row for row in same if pet_color(row["content"])[2]!=value]
        matching=[row for row in same if pet_color(row["content"])[2]==value]
        if not old and matching:
            return f"You already told me your {kind} is {value}. Nothing was rewritten."
        if matching:
            store.supersede_owned(agent_id, matching[-1]["memory_id"], [row["memory_id"] for row in old])
        else:
            store.remember(content,category="note",agent_id=agent_id,source="chat_command",trust="local",
                           supersede_ids=[row["memory_id"] for row in old])
        subject=kind+(" "+name.title() if name else "")
        return f"You told me your {subject} is {value}."+(" The earlier color report is preserved in history, not active." if old else "")


def _same(a, b):
    tidy = lambda text: " ".join(text.lower().replace("’", "'").split()).rstrip(".! ")
    return tidy(a) == tidy(b)


def work_note(text):
    """A user's explicitly reported work status or workplace; never AI facts."""
    q=consolidation.statement_normalized(text)
    if transition:=consolidation.work_transition_note(text):
        return transition
    if q=="i work":
        return ("status",True)
    if q in {"i don't work","i do not work"}:
        return ("status",False)
    match=re.fullmatch(r"i work (at|in|for) (.+)",q)
    if match and consolidation._storage_plain(match[2]) and not re.search(r"\b(?:part time|full time|then|because|said|would|should|could)\b",match[2]):
        return ("location",match[1],match[2])
    return None


def _work_duration(start, end, *, label=""):
    """Year-only dates stay approximate; exact dates use elapsed local days."""
    from datetime import date
    left=date.fromisoformat(start if len(start)==10 else start+"-01-01")
    right=date.fromisoformat(end if len(end)==10 else end+"-01-01")
    if right<left:
        return "That date range is inconsistent; I can't calculate a duration."
    if len(start)==4 or len(end)==4:
        years=right.year-left.year
        return f"From {start} to {end}, about {years} year{'s' if years!=1 else ''}. The exact month and day are not both known."
    years=right.year-left.year-((right.month,right.day)<(left.month,left.day))
    return f"From {start} to {end}, {years} full year{'s' if years!=1 else ''} ({(right-left).days} days)."


# Use the shared comprehension key; work replies still evaluate current data.
work_question = consolidation.work_question


def _work_timeline(application, evidence, kind, target):
    from . import local_clock
    events=sorted({row for row,_ in evidence if row and row[0]=="work-transition"},key=lambda r:r[3])
    if not events:
        return None
    # Exact stable workplace identity and ordered, independently supplied
    # transition dates. A year-only date cannot break a same-year tie.
    today=local_clock.clock_for(application).local().date().isoformat()
    if any(e[3]>today for e in events):
        return "A saved job-change date is in the future relative to my local clock. I can't establish the current job."
    for a,b in zip(events,events[1:]):
        if a[3]>=b[3] or (a[3][:4]==b[3][:4] and (len(a[3])==4 or len(b[3])==4)) or a[4:]!=b[1:3]:
            return "Your saved job-change reports do not establish one consistent timeline. Which change is current?"
    last=events[-1]; current=last[4:]; old=last[1:3]
    known={e[1:3] for e in events}|{e[4:] for e in events}
    if any(row and row[0]=="status" and not row[1] for row,_ in evidence):
        return "Your saved statements disagree about whether you currently work. Which is current?"
    # An earlier explicitly reported workplace is part of the chain, not
    # a second current workplace; an unrelated location remains unresolved.
    # A direct location report after the latest transition is ambiguous.
    latest_position=max(i for i,(r,_) in enumerate(evidence) if r==last)
    if any(r and r[0]=="location" and (r[1:] not in known or (i>latest_position and r[1:]!=current)) for i,(r,_) in enumerate(evidence)):
        return "I have an additional saved workplace that doesn't match the latest job change. Which workplace is current?"
    describe=lambda place: " ".join(place)
    if kind=="location":
        return "You told me you now work "+describe(current)+"."
    if kind=="location_duration":
        return "You told me you now work "+describe(current)+". "+_work_duration(last[3],today)
    if kind=="status":
        return "Yes, you told me you now work "+describe(current)+"."
    if kind=="change":
        return "You told me your latest job change was in "+last[3]+"."
    if kind=="old":
        return "You told me you previously worked "+describe(old)+"."
    if kind=="first":
        return "The earliest workplace in your saved job-change timeline is "+describe(events[0][1:3])+". I don't know whether you had earlier jobs."
    if kind=="duration":
        return _work_duration(last[3],today)
    if kind=="old_duration":
        for i,e in enumerate(events):
            if e[1:3]==target:
                if i and events[i-1][4:]==target:
                    return _work_duration(events[i-1][3],e[3])
                return "You told me you left that workplace in "+e[3]+", but I don't know the start date."
        return "I don't have both dates for that former workplace."
    if kind=="candidate":
        if target==current:
            return "Yes, you told me you now work "+describe(current)+"."
        if target in known:
            return "You told me you previously worked "+describe(target)+", and now work "+describe(current)+"."
        return "Your saved current workplace is "+describe(current)+". You haven't told me you work "+describe(target)+"."
    return None


def work_answer(application, agent_id, question):
    request=work_question(question)
    if not request or agent_id!="mochi-local" or application.runtime.consent_ledger is not None:
        return None
    kind,target=request
    location=kind in {"location","location_duration"}
    candidate=target if kind=="candidate" else None
    from . import consent
    evidence=[(work_note(r["content"]),r["content"]) for r in notes(application,agent_id)
              if not consent.protected_memory_text(r["content"])]
    if timeline:=_work_timeline(application,evidence,kind,target):
        return timeline
    if kind in {"change","duration","old_duration"}:
        return "I don't have a saved job-change or start date to calculate that."
    if kind in {"old","first"}:
        return "I don't have a saved previous workplace."
    states={row[1] if row[0]=="status" else True for row,_ in evidence if row}
    locations={row[1:]:wording for row,wording in evidence if row and row[0]=="location"}
    if len(states)>1:
        return "Your saved work statements disagree. Do you currently work?"
    if not states:
        return "You haven't told me whether you work."
    if states=={False}:
        return "You told me you don't work."
    if candidate:
        if candidate in locations:
            return "Yes, you told me you work " + candidate[0] + " " + candidate[1] + "."
        if locations:
            return "You told me: " + "; ".join(locations.values()) + ". You haven't told me you work " + candidate[0] + " " + candidate[1] + "."
        return "You told me you work, but haven't told me where."
    if not location:
        return "Yes, you told me you work." + (" Where do you work?" if not locations else "")
    if not locations:
        return "You told me you work, but haven't told me where. Where do you work?"
    if len(locations)>1:
        return "You told me about multiple workplaces: "+"; ".join(locations.values())+". Which do you mean?"
    place=next(iter(locations))
    return "You told me you work "+place[0]+" "+place[1]+"." + (" I don't have a saved start date to calculate how long." if kind=="location_duration" else "")


def slot_value(content):
    """Identify a configured single-value fact without rewriting its wording.

    Only known slot spelling aliases are canonicalized; values are compared
    separately. Same-value phrasings may coexist, changed values supersede.
    """
    if (owned := ownership_fact(content)) and owned.time_scope=="current":
        return ("my ownership of "+owned.subject,owned.value)
    if (work := work_note(content)) and work[0]=="status":
        return ("my work status", "i work" if work[1] else "i do not work")
    if resident := family_residence(content):
        role, name, city = resident
        return (f"my {role} {name.casefold()} residence", city.casefold())
    if pets := pet_group(content):
        return (f"my {pets[0]} count", str(pets[1]))
    signature = consolidation.note_signature(content)
    if signature[0] == "reported-location":
        return ("reported location " + signature[1] + " | " + signature[2], signature[3])
    if signature[0] == "favorite":
        if re.search(r"\b(?:not|never|no longer|maybe|probably|possibly|might)\b", signature[2]):
            return None
        return ("my favorite " + signature[1], signature[2])
    if residence := _self_residence(content):
        relation,place=residence
        value=consolidation.statement_normalized(place)
        if (not value or _qualified_residence(place)
                or re.search(r"\b(?:not|never|no longer)\b",value)):
            return None
        return ("i live",relation+" "+value)
    found = ONE_ONLY.match(content.strip())
    if not found:
        return None
    key = (found.group(1) or found.group(2) or found.group(3)).lower()
    key = key.replace("favourite", "favorite")
    if key == "my favorite colour":
        key = "my favorite color"
    if key == "call me":
        key = "my name"
    value = content.strip()[found.end():]
    if found.group(4):
        value = found.group(4) + " " + value  # in/near/at are distinct
    value = consolidation.statement_normalized(value)
    if not value or value.endswith("?") or re.search(r"\b(?:not|never|no longer|maybe|probably|possibly|might)\b", value):
        return None  # negative or uncertain statements are not replacement values
    if key=="i live":
        return None  # only the full residence grammar can revise this slot
    return (key, value)


def natural_name(text):
    match = NAMED.fullmatch(text.strip())
    if not match:
        return None
    name = match[1].strip()
    return name.title() if name.islower() else name


def bare_introduction(text):
    """A bounded, local name hypothesis, not a general analysis of 'I am'.

    Existing WordNet proper-person senses support a bare introduction.
    Unknown words and common-word/name homonyms need explicit name wording.
    No names list, model inference, or durable classification is added.
    """
    if not isinstance(text,str) or len(text)>60:
        return None
    m=re.fullmatch(r"i(?: am|'m) ([A-Za-z][A-Za-z'-]{1,29})[.!]?",text.strip().replace("’","'"),re.I)
    if not m:
        return None
    word=m[1]
    from . import dictionary,taxonomy
    import json,sqlite3,lzma
    try:
        con=dictionary._connect()
        try:
            rows=con.execute("SELECT w.pos,w.offset,s.synonyms FROM word w JOIN sense s ON w.pos=s.pos AND w.offset=s.offset WHERE w.lemma=? LIMIT 25",(word.casefold(),)).fetchall()
        finally:
            con.close()
        if not rows or len(rows)>24:
            return ("ambiguous",word)
        proper=[]
        common=False
        for pos,offset,raw in rows:
            labels=json.loads(raw)
            if pos=="n" and any(v.casefold()==word.casefold() and v[0].isupper() for v in labels):
                proper.append(offset)
            else:
                common=True
        if not proper:
            return None
        ancestors=taxonomy._closure(taxonomy._load_graph())
        # WordNet 3.0 pinned noun offsets: person (7846) and fictional
        # character (9587565). A place, object, publication, etc. sharing a
        # person's spelling is ambiguous; fictional names alone aren't proof.
        paths=[ancestors(node) for node in proper]
        if not any(7846 in path for path in paths):
            return None
        if common or any(not ({7846,9587565}&path) for path in paths):
            return ("ambiguous",word)
        return ("name",word.title() if word.islower() or word.isupper() else word)
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error,lzma.LZMAError,dictionary.DictionaryError,taxonomy.TaxonomyError):
        return ("ambiguous",word)
    

def likes_query(text):
    """Exact generic preference-recall forms; do not infer a subject category."""
    if not isinstance(text, str):
        return False
    q = " ".join(text.casefold().strip().rstrip(".?! ").split())
    q = re.sub(r"^(?:anyway|so|well|hey(?: mochi)?|hi(?: mochi)?|hello(?: mochi)?|mochi),? ", "", q)
    # Exact owner-positive preference recall only. Separate the outer
    # request to remember from the embedded speaker/intent; no arbitrary
    # preference inference, negation, hypothetical, or third-person recall.
    return bool(re.fullmatch(
        r"(?:do you (?:know|remember) )?what (?:do i (?:like|enjoy)|i (?:like|enjoy)|did i say i liked|did i tell you i liked|did i say i like)"
        r"|what (?:do|can) you (?:remember|recall) (?:(?:that|about what) )?i (?:like|enjoy)"
        r"|what(?: things)? have i (?:told you|said) (?:that )?i (?:like|enjoy)", q))


def preference_topic(text):
    """A bounded, explicit topical recall request; no guessed user intent."""
    if not isinstance(text, str) or len(text) > 160:
        return None
    q = " ".join(text.casefold().strip().rstrip(".?! ").split())
    q = re.sub(r"^(?:anyway|so|well),? ", "", q)
    match = re.fullmatch(
        r"what (?:kind|type|sort) of ([a-z][a-z -]{0,39}) (?:do i like|did i say i liked|did i tell you i liked|did i say i like)", q)
    if not match:
        match = re.fullmatch(r"what ([a-z][a-z -]{0,39}) did i say i liked", q)
    return match[1] if match and consolidation._plain_object(match[1]) else None


def preference_match(topic, target, *, lexical=True):
    """Use literal word overlap or a single-sense local noun reference.

    A lexical match is a navigation hint only. It never establishes a user's
    preference beyond the exact stored statement or an inferred class relation.
    """
    terms = retrieval.words(topic)
    words = retrieval.words(target)
    if not terms or not words:
        return None
    if terms <= words:
        return "wording"
    # WordNet is used only to propose a possibly related stored note.
    # Avoid arbitrary phrase parsing and polysemous words.
    if not lexical or len(terms) != 1 or len(target) > 80:
        return None
    from . import dictionary
    head = target.split()[-1].strip(".,!?")
    if not re.fullmatch(r"[a-z]{2,30}", head):
        return None
    try:
        senses = [r for r in dictionary.lookup(head)
                  if r["part_of_speech"] == "noun"]
    except (dictionary.DictionaryError, ValueError):
        return None
    if len(senses) != 1:
        return None
    definition = senses[0]["definition"].split('; "', 1)[0]
    if terms <= retrieval.words(definition + " " + " ".join(senses[0]["synonyms"])):
        return "lexical_hint"
    return None



def recollection_question(text):
    """A question about a past event is not permission to write a new fact.

    Distinguish "remember when..." from explicit "remember that when...".
    Match the outer speech act only, never a quotation or nested clause.
    """
    if not isinstance(text, str) or len(text) > 8000:
        return False
    return bool(re.match(
        r"^\s*(?:(?:hey|hi|hello)(?:\s+mochi)?[,!]\s*)?"
        r"(?:(?:do|can|could|would|will) you\s+)?(?:please\s+)?remember\s+when\b",
        text, re.I))

def natural_note(text):
    """Recognize a narrow set of durable chat facts without writing anything.

    Use this same recognizer before consent and before automatic capture.
    Other ordinary sentences remain conversation history, not implicit notes.
    """
    if not isinstance(text, str) or len(text) > 140 or "?" in text or "\n" in text:
        return None
    surface=owner_report_surface(text)
    if surface!=text:
        clean_surface=surface.strip().rstrip(".! ")
        if family_name(clean_surface):
            return clean_surface
        named_pet=re.fullmatch(rf"my ({_PET_KIND}) (is (?:called|named)|goes by) ({_PROPER})",clean_surface,re.I)
        if (named_pet and re.fullmatch(_PROPER,named_pet[3]) and named_pet[3].casefold() not in
                {"he","she","it","they","we","i","you","someone","anyone","nobody","everyone","this","that","maybe","perhaps","probably","apparently","unknown"}):
            return f"my {named_pet[1].casefold()} is called {named_pet[3]}" if named_pet[2].casefold()=="goes by" else clean_surface
    if name := natural_name(text):
        return f"my name is {name}"
    clean = re.sub(r"^actually,? ", "", text.strip(), flags=re.I).rstrip(".! ")
    if not clean or re.search(r"\b(is not|is no longer|isn't|are not|are no longer|aren't)\b", clean, re.I):
        return None
    alias=re.fullmatch(rf"my ({_PET_KIND}) (is (?:named|called)|goes by) ({_PROPER})",clean,re.I)
    if (alias and re.fullmatch(_PROPER,alias[3]) and alias[3].casefold() not in
            {"he","she","it","they","we","i","you","someone","anyone","nobody","everyone","this","that","maybe","perhaps","probably","apparently","unknown"}):
        return f"my {alias[1].casefold()} is called {alias[3]}" if alias[2].casefold()=="goes by" else clean
    if (residence := _self_residence(clean)) and len(residence[1])<=60:
        return clean
    if ownership_fact(clean) or work_note(clean) or family_residence(clean) or family_name(clean) or family_occupation(clean) or pet_group(clean) or pet_color(clean):
        return clean
    signature = consolidation.note_signature(clean)
    if signature[0] in {"stored-at-scope", "reported-placement", "reported-location"}:
        # A complete, explicitly situated owner habit or reported placement is durable, just like
        # an explicit preference. Questions, uncertain claims and hypotheticals
        # are rejected by the existing grammar and consent pipeline.
        return clean
    if signature[0] in {"liking", "not-liking"}:
        # Preserve the user's wording (including safe reversed aliases), but
        # avoid automatically recording casual praise addressed to the agent.
        if not re.match(r"^(you|it|that|this)\b", signature[1]):
            return clean
        return None
    if signature[0] == "favorite":
        return clean
    if (negative := re.fullmatch(r"i (?:dislike|hate) (.+)", clean, re.I)):
        target = consolidation.statement_normalized(negative[1])
        if consolidation._plain_object(target) and not re.match(r"^(you|it|that|this)\b", target):
            return clean
        return None
    if NATURAL.fullmatch(clean):
        return clean
    return None


def notes(application, agent_id):
    """Every note, oldest first, so its number stays put as new ones arrive."""
    return [r for r in retrieval.owned(application.runtime.memory, agent_id)
            if r.get("category") == "note" and r.get("trust") == "local"]


def save(application, agent_id, content):
    """Save a note. Return the notes it replaced, or None if it was already saved."""
    return _save_note(application, agent_id, content, revision_locked=False)


def _save_note(application, agent_id, content, *, revision_locked):
    content = content.strip()
    saved = notes(application, agent_id)
    duplicate = next((item for item in reversed(saved) if _same(item["content"], content)), None)
    if not duplicate and (position := consolidation.reported_location_note(content)):
        duplicate = next((item for item in reversed(saved)
                          if consolidation.reported_location_note(item["content"]) == position), None)
    new_interest=consolidation.explicit_interest_target(content)
    signature=consolidation.note_signature(content)
    if signature[0]=="liking" and any(
            consolidation.note_signature(item["content"])==signature
            and (new_interest or consolidation.explicit_interest_target(item["content"]))
            for item in saved):
        return None  # same explicit positive preference, not a new independent fact
    if (occupation := family_occupation(content)) and any(
            parsed and parsed[0] == occupation[0] and parsed[1].casefold() == occupation[1].casefold()
            and parsed[2] == occupation[2]
            for item in saved if (parsed := family_occupation(item["content"]))):
        return None  # equivalent phrasing is not new work evidence
    slot = slot_value(content)
    old = []
    if slot:
        for item in saved:
            existing = slot_value(item["content"])
            if existing and existing[0] == slot[0] and existing[1] != slot[1]:
                old.append(item)
    if duplicate and not old:
        return None
    if old and not revision_locked:
        from mochi.core import atomic_write_lease
        with atomic_write_lease(application.runtime.memory.path.parent):
            return _save_note(application, agent_id, content, revision_locked=True)
    # If a repeated exact statement confirms a corrected slot, reuse its
    # existing active record rather than append another copy.
    if duplicate and old and application.runtime.consent_ledger is not None:
        raise PermissionError("Explicit memory.write consent is required.")
    if duplicate:
        retrieval.supersede_many(application.runtime.memory, old, duplicate)
    else:
        application.remember(agent_id, content, category="note", source="chat_command",
                             supersede_ids=[row["memory_id"] for row in old])
    return [item["content"] for item in old]


def lessons(application, agent_id):
    """Current owner-authored, well-formed lessons, oldest first."""
    result = []
    for record in retrieval.owned(application.runtime.memory, agent_id):
        if record.get("category") != "lesson" or record.get("trust") != "local":
            continue
        question, separator, answer = record["content"].partition(" = ")
        if separator and any(c.isalnum() for c in question) and answer.strip():
            result.append((record, question, answer))
    return result


def matching_lessons(application, agent_id, question):
    signature = consolidation.question_signature(question)
    return [(record, taught, answer) for record, taught, answer in lessons(application, agent_id)
            if consolidation.question_signature(taught) == signature]

def recall_lesson_matches(application, agent_id, question):
    """Read Academy-defined subject aliases without merging or rewriting lessons."""
    all_lessons=lessons(application,agent_id)
    signature=consolidation.question_signature(question)
    matches=[row for row in all_lessons if consolidation.question_signature(row[1])==signature]
    from . import academy
    matches=academy.foundation_lesson_matches(application,agent_id,question,matches,all_lessons=all_lessons)
    if matches is None:
        return None
    subject=academy.definition_subject(question)
    if subject is None:
        return matches
    # Only look at existing owner reports first: don't load the Academy
    # catalog on each ordinary question. Save/revision identity is unchanged.
    seen={r["memory_id"] for r,_,_ in matches}
    related=[row for row in all_lessons
             if row[0]["memory_id"] not in seen and academy.definition_subject(row[1])==subject]
    if not related:
        return matches
    try:
        canonical=academy.definition_reference_question(question)
        if canonical is None:
            return matches
        academy._verified_definition(question,canonical)
    except (OSError, ValueError, TypeError, KeyError):
        return matches
    # Preserve both wordings and conflicting values; no new evidence.
    return matches+related



def _lesson_reference(question):
    from . import academy
    try:
        return academy.direct_question(question)
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _related_lesson_notes(application, agent_id, question):
    # Only deterministic question/statement frames, never fuzzy resemblance.
    return [r["content"] for r in notes(application, agent_id)
            if consolidation.meaning_match(question, r)]


def lesson_review_notice(application, agent_id, question, answer):
    """Cross-check a local teaching without making a truth or equivalence claim."""
    if agent_id != "mochi-local" or application.runtime.consent_ledger is not None:
        return ""
    reference = _lesson_reference(question)
    lines = []
    if reference:
        content, _, _ = reference.partition("\n[Local Academy reference:")
        if consolidation.statement_normalized(content) == consolidation.statement_normalized(answer):
            lines.append("Exact Academy wording matches; this is not independent proof.")
        else:
            lines.append("Academy uses different wording or makes a different claim; review needed.")
    related = _related_lesson_notes(application, agent_id, question)
    if related:
        lines.append("Related saved owner notes (review needed): " + "; ".join(
            repr(r[:180]) for r in related[-3:]) + ". Check their meaning before treating them as equivalent.")
    from . import offline_reasoning
    if reviewed := offline_reasoning.reviewed_lesson_check(application, agent_id, question, answer):
        lines.append(reviewed)
    if not lines:
        return ""
    return "\nLocal teaching review: " + " ".join(lines) + (
        " Saved as your teaching, not verified fact. Use Check lesson for the comparison.")


def save_lesson(application, agent_id, question, answer):
    """Explicit reteaching repairs all recognized aliases, never a fuzzy guess.

    A local owner teaching is a confirmed instruction, not independent proof.
    Original conflicting answers remain hidden in the revision history. Same
    answer under a distinct recognized wording may still be kept.
    """
    return _save_lesson(application, agent_id, question, answer, revision_locked=False)


def _save_lesson(application, agent_id, question, answer, *, revision_locked):
    question, answer = question.strip(), answer.strip()
    if not any(c.isalnum() for c in question) or not answer:
        return None
    existing = matching_lessons(application, agent_id, question)
    value = consolidation.statement_normalized(answer)
    old = [record for record, _, before in existing
           if consolidation.statement_normalized(before) != value]
    duplicate = next((record for record, taught, before in reversed(existing)
                      if consolidation.normalized(taught) == consolidation.normalized(question)
                      and consolidation.statement_normalized(before) == value), None)
    if duplicate is not None and not old:
        return {"status": "duplicate", "previous": [],
                "review": lesson_review_notice(application, agent_id, question, answer)}
    if old and not revision_locked:
        from mochi.core import atomic_write_lease
        with atomic_write_lease(application.runtime.memory.path.parent):
            return _save_lesson(application, agent_id, question, answer, revision_locked=True)
    # Reusing an existing record still modifies the owner's store; keep the
    # same consent guard as natural-note corrections.
    if duplicate is not None and application.runtime.consent_ledger is not None:
        raise PermissionError("Explicit memory.write consent is required.")
    if duplicate:
        retrieval.supersede_many(application.runtime.memory, old, duplicate)
    else:
        application.remember(
            agent_id, f"{question} = {answer}", category="lesson",
            source="chat_correction" if old else "chat_command",
            supersede_ids=[row["memory_id"] for row in old],
        )
    from . import deferred_recall
    return {"status": "updated" if old else "learned",
            "previous": list(dict.fromkeys(r["content"].partition(" = ")[2] for r in old)),
            "review": lesson_review_notice(application, agent_id, question, answer)
                      + deferred_recall.teaching_update(application,agent_id,question)}


def lesson_answer(application, agent_id, question):
    """Only answer exact or recognized equivalent questions directly.

    Similar question wording can be evidence for recall, but is not enough
    to substitute an answer for a distinct question.
    """
    matches = recall_lesson_matches(application, agent_id, question)
    if matches is None:
        return "A related saved teaching requires private review. I won't disclose it here."
    if not matches:
        return None
    answers = {consolidation.statement_normalized(answer) for _, _, answer in matches}
    if len(answers) > 1:
        return ("I have conflicting saved answers for that question. I won't choose one. "
                "To correct them, use Teach: question = answer.")
    answer = matches[-1][2]
    review = lesson_review_notice(application, agent_id, question, answer)
    if not review:
        for _, taught, _ in matches[-3:]:
            if taught != question and (review := lesson_review_notice(application, agent_id, taught, answer)):
                break
    return ("You taught me: " + answer + review) if review else answer


def check_lesson(application, agent_id, question, proposed):
    """Compare a proposed answer to owner lessons and a matching Academy reference.

    Read-only and conservative: differing wording is not necessarily a
    contradiction, and an owner lesson is not independent factual proof.
    """
    if agent_id != "mochi-local" or application.runtime.consent_ledger is not None:
        return "Lesson cross-check requires authorized local owner memory access."
    question, proposed = question.strip(), proposed.strip()
    if not question or not proposed or len(question) > 500 or len(proposed) > 500:
        return "Use Check lesson: question = proposed answer (up to 500 characters each)."
    value = consolidation.statement_normalized(proposed)
    matches = recall_lesson_matches(application, agent_id, question)
    if matches is None:
        return "A related saved teaching requires private review. I won't disclose it here."
    answers = list(dict.fromkeys(answer for _, _, answer in matches))
    lines = ["Local lesson cross-check (read-only):"]
    for answer in answers[:5]:
        label = "same normalized wording" if consolidation.statement_normalized(answer) == value else "different wording or claim; review needed"
        lines.append(f"- You taught: {answer} ({label})")
    if not answers:
        lines.append("- No exact or recognized equivalent owner lesson.")
    if len(answers) > 5:
        lines.append(f"- {len(answers) - 5} additional stored wordings.")
    for content in _related_lesson_notes(application, agent_id, question)[-3:]:
        lines.append("- Related owner note: " + content[:180] + " (review meaning; not independent evidence)")
    reference = _lesson_reference(question)
    if reference:
        content, _, attribution = reference.partition("\n[Local Academy reference:")
        label = "same normalized wording" if consolidation.statement_normalized(content) == value else "different wording or claim; review needed"
        lines.append(f"- Academy: {content} ({label})")
        if attribution:
            lines.append("[Local Academy reference:" + attribution)
    else:
        lines.append("- No exact Academy reference for this question.")
    from . import offline_reasoning
    if reviewed := offline_reasoning.reviewed_lesson_check(application, agent_id, question, proposed):
        lines.append(reviewed)
    lines.append("Matching wording is not independent proof; differing wording is not automatically a contradiction. Neither memory nor weights were changed.")
    return "\n".join(lines)


def reported_placement(application, agent_id, question):
    """Recall a reported past placement; never equate it to a live location."""
    from . import consent
    request = consolidation.placement_question(question)
    if request is None:
        return None
    if agent_id != "mochi-local" or application.runtime.consent_ledger is not None:
        return None  # preserve other agents' existing recall paths
    _, scope, subject = request
    matching = {}
    present = {}
    current_query = bool(re.search(r"\bwhere (?:is|are) (?:my|the) ", consolidation.normalized(question)))
    other_scope = False
    for record in notes(application, agent_id):
        wording = record["content"]
        if consent.protected_memory_text(wording):
            continue
        if (position := consolidation.reported_location_note(wording)) is not None and position[2] == subject:
            if not scope or scope == position[1]:
                present[(position[1], position[3])] = wording
            else:
                other_scope = True
        claim = consolidation.placement_note(wording)
        if claim is not None and claim[2] == subject:
            if not scope or scope == claim[1]:
                matching[(claim[1], claim[3])] = wording
            else:
                other_scope = True
    if current_query and present and matching:
        all_reports = {**matching, **present}
        scopes = {key[0] for key in all_reports}
        if len(scopes) > 1:
            return ("I have reported locations for different situations. Which situation do you mean: " +
                    ", ".join(sorted(scope or "unspecified" for scope in scopes)) +
                    "? I can't verify where it is now.")
        if len(all_reports) > 1:
            return ("I have a location report and a separate past placement for that item: " +
                    "; ".join(all_reports.values()) + ". Which report is current? I can't verify where it is now.")
    if present and (current_query or not matching):
        if len(present) == 1:
            caveat = ("That's your reported location; I can't verify where it is now." if current_query else
                      "That's a reported location, not a record of where you placed it.")
            return "You told me: " + next(iter(present.values())).rstrip(".! ") + ". " + caveat
        scopes = {key[0] for key in present}
        if len(scopes) > 1:
            return ("I have reported locations for different situations. Which situation do you mean: " +
                    ", ".join(sorted(scope or "unspecified" for scope in scopes)) +
                    "? I can't verify where it is now.")
        return ("I have conflicting reported locations for that item: " +
                "; ".join(present.values()) + ". Which report is current? I can't verify where it is now.")
    if not matching:
        if other_scope:
            return "I don't have a saved placement report for that item in that situation. I can't verify its current location."
        return None
    if len(matching) == 1:
        return ("You told me: " + next(iter(matching.values())).rstrip(".! ") +
                ". That's your reported past location, not a verified current location.")
    return ("I have more than one saved placement report for that item: " +
            "; ".join(matching.values()) + ". Which report do you mean? I can't verify its current location.")


def stored_location(application, agent_id, question):
    """Read-only exact owner storage recall, with explicit situation boundaries."""
    signature = consolidation.question_signature(question)
    if signature[0] not in {"stored-at","stored-at-scope","stored-at-live"}:
        return None
    if agent_id != "mochi-local" or application.runtime.consent_ledger is not None:
        return "Storage recall requires authorized local owner memory access."
    if signature[0]=="stored-at-live":
        # Recall the exact saved assertion independently of current-world
        # verification. Never infer which situation applies or hide an
        # unambiguous note just because a question mentions today.
        situation = signature[3] if len(signature) == 4 else None
        subject = signature[2]
        matches = {}
        from . import consent
        for record in notes(application, agent_id):
            wording = record["content"]
            if consent.protected_memory_text(wording):
                continue
            claim = consolidation.note_signature(wording)
            if claim[0] == "stored-at-scope" and claim[2] == subject:
                if situation is None or claim[1] == situation:
                    matches[(claim[1], claim[3])] = wording
            elif claim[0] == "stored-at" and claim[1] == subject and situation is None:
                matches[(None, claim[2])] = wording
        caveat = "I can't verify the item's location for that time."
        if len(matches) == 1:
            return "Your saved note says: " + next(iter(matches.values())).rstrip(".! ") + ". " + caveat
        scopes = {scope for scope, _ in matches}
        if len(scopes) > 1:
            return caveat + " I have notes for different situations. Which situation do you mean: " + ", ".join(sorted(scope or "unspecified" for scope in scopes)) + "?"
        if len(matches) > 1:
            return caveat + " I have conflicting saved locations for that situation. I won't choose one: " + "; ".join(matches.values()) + "."
        return "I don't have a matching saved storage habit. " + caveat
    matching, scopes = {}, set()
    for record in notes(application, agent_id):
        claim = consolidation.note_signature(record["content"])
        if signature[0]=="stored-at-scope" and claim[:3]==signature:
            matching[claim[3]]=record["content"]
        elif signature[0]=="stored-at":
            if claim[:2]==signature:
                matching[claim[2]]=record["content"]
            elif claim[0]=="stored-at-scope" and claim[2]==signature[1]:
                scopes.add(claim[1])
    if scopes:
        return ("You saved situation-specific notes for that item. Which situation do you mean: "
                + ", ".join(sorted(scopes)) + "?")
    if not matching:
        if signature[0]=="stored-at-scope":
            return "I don't have a saved storage location for that item in that situation."
        return None
    if len(matching) > 1:
        return ("You saved more than one location for that item" +
                (" in that situation" if signature[0]=="stored-at-scope" else "") +
                ". I won't choose one: " + "; ".join(matching.values()) +
                ". Use Correct note to update a saved location.")
    return "You told me: " + next(iter(matching.values())).rstrip(".! ") + "."


def routines(application, agent_id, text):
    """Recall only explicitly described routines, with exact named periods."""
    q = consolidation.normalized(text)
    named = re.fullmatch(r"(?:what is my|what's my|show my|tell me about my|"
                         r"what do you (?:know|remember) about my) (" + ROUTINE_PERIOD + r") routine"
                         r"(?:\s*:\s*(.+))?", q)
    query = re.fullmatch(r"(?:what are my (?:habits|routines)|what do i usually do|show (?:my )?(?:habits|routines))"
                         r"(?: (?:in|during|on) (?:the )?(morning|afternoon|evening|night|day|week|weekdays?|weekends?))?"
                         r"(?:\s*:\s*(.+))?", q)
    if not (named or query):
        return None
    if agent_id != "mochi-local" or application.runtime.consent_ledger is not None:
        return "Routine recall requires authorized local owner memory access."
    period, topic = (named or query).groups()
    period = {"day": "daily", "week": "weekly", "night": "nightly",
              "weekdays": "weekday", "weekends": "weekend"}.get(period, period)
    rows = []
    for record in notes(application, agent_id):
        content = record["content"]
        clean = consolidation.statement_normalized(content)
        slot = ROUTINE_SLOT.fullmatch(clean)
        habitual = re.match(r"^i (?:usually|normally)\s+", clean)
        if not slot and not habitual:
            continue
        if named and (not slot or slot[1] != period):
            continue  # an exact named period is never inferred from incidental words
        if query and period:
            if slot:
                if slot[1] != period:
                    continue
            else:
                label = {"daily": "day", "weekly": "week", "nightly": "night"}.get(period, period)
                temporal = rf"\b(?:in|during|on|every|each|at) (?:the )?{label}s?\b"
                adverb = period in {"daily", "weekly", "nightly"} and re.search(rf"\b{period}\b", clean)
                if not re.search(temporal, clean) and not adverb:
                    continue
        if topic and not retrieval.words(topic) <= retrieval.words(content):
            continue
        rows.append(record)
    if not rows:
        return "I don't have a matching routine you've explicitly told me about."
    # Return only current original wording, including uncertainty and
    # qualifiers. Multiple records are not proof a habit happened more often.
    from . import local_clock
    clock = local_clock.clock_for(application)
    shown = list(reversed(rows))[:8]
    lines = [f"- {retrieval.preview(record['content'], topic or record['content'])} "
             f"(saved {clock.saved_date(record) or 'date unknown'})" for record in shown]
    lead = "Routines you've explicitly told me about (not observed habits):"
    if named and len({slot_value(record["content"]) for record in rows}) > 1:
        lead += " I have differing saved descriptions; I won't choose one."
    return lead + "\n" + "\n".join(lines) + (f"\n{len(rows)-8} more; narrow by topic." if len(rows) > 8 else "")


def pastimes(application, agent_id, text):
    """Link pastime questions to explicit hobbies and stated preferences.

    A liked subject need not be something the owner practices in leisure
    time. Do not infer a confirmed hobby from liking or from chat frequency.
    """
    q = consolidation.normalized(text)
    if not re.fullmatch(r"(?:what|which) (?:hobby|hobbies|pastime|pastimes|activities|activity) do i (?:like|enjoy)"
                        r"|what (?:is|are) my (?:hobby|hobbies|pastime|pastimes)"
                        r"|any (?:hobbies|pastimes|interests) of mine (?:you know about|you remember)"
                        r"|do you (?:know|remember) (?:any of )?my (?:hobbies|pastimes|interests)"
                        r"|which (?:hobbies|pastimes|interests) have i told you about"
                        r"|what (?:activities|hobbies|pastimes|interests) did i say i (?:like|enjoy)", q):
        return None
    if agent_id != "mochi-local" or application.runtime.consent_ledger is not None:
        return "Pastime recall requires authorized local owner memory access."
    declared = {}
    likes, dislikes = {}, set()
    from . import memory_conflicts
    for record in notes(application, agent_id):
        content = record["content"]
        clean = consolidation.statement_normalized(content)
        if re.fullmatch(r"my (?:(?:hobby|pastime) is|(?:hobbies|pastimes) are) .+", clean):
            declared.setdefault(clean, content)
        if pref := memory_conflicts.preference(content):
            subject, positive = pref
            if positive:
                likes.setdefault(subject, content)
            else:
                dislikes.add(subject)
    lines = []
    if declared:
        lines.append("You've described these hobbies or pastimes (your original wording):")
        if len(declared) > 1:
            lines.append("I have multiple descriptions, not a single confirmed pastime.")
        lines.extend("- " + content for content in list(declared.values())[:8])
        if len(declared) > 8:
            lines.append(f"{len(declared)-8} more saved descriptions.")
    else:
        lines.append("You haven't explicitly told me which things are your pastimes.")
    clear = [content for subject, content in likes.items() if subject not in dislikes]
    if clear:
        lines.append("You did tell me these preferences (not confirmed pastimes):")
        lines.extend("- " + content for content in clear[:8])
        if len(clear) > 8:
            lines.append(f"{len(clear)-8} more saved preferences.")
    contested = [subject for subject in likes if subject in dislikes]
    if contested:
        lines.append("I have conflicting saved preferences about " + ", ".join(contested[:8]) + "; I won't pick one.")
    return "\n".join(lines)


def _name_identity(text, *, explicit_only=False):
    """Exact person/pet name role, distinct from descriptive values."""
    value=text.strip().replace("’","'").rstrip(".! ")
    roles=rf"(?:{_FAMILY_ROLE}|{_PET_KIND}|pet|friend)"
    explicit=re.fullmatch(rf"my ({roles})(?:'s name is| is (?:called|named)) ([A-Za-z'-]{{1,30}})",value,re.I)
    if explicit:
        return explicit[1].casefold(),explicit[2].casefold()
    if not explicit_only:
        plain=re.fullmatch(rf"my ({roles}) is ([A-Za-z'-]{{1,30}})",value,re.I)
        if plain and re.fullmatch(_PROPER,plain[2]):
            return plain[1].casefold(),plain[2].casefold()
    return None


def assistant_recall(application, agent_id, session_id, question):
    """Quote prior assistant wording, without elevating it into owner facts."""
    from . import consent
    q=consolidation.normalized(question)
    match=re.fullmatch(r"what did you (?:say|tell me) about (.+?)",q)
    if not match or agent_id!="mochi-local" or application.runtime.consent_ledger is not None:
        return None
    if not consolidation._plain_object(match[1]) or consent.sensitive(question):
        return None
    wanted=retrieval.words(match[1])
    if not wanted:
        return None
    for reply in reversed(application.assistant_said(agent_id,session_id)):
        if (len(reply)<=1200 and not consent.sensitive(reply) and not consent.protected_memory_text(reply)
                and wanted <= retrieval.words(reply)):
            return 'Earlier in this conversation I said: "'+reply+'" That is my saved earlier response, not new verification.'
    return "I don't have a matching saved assistant reply in this conversation. I won't invent one."


def take_back(application, agent_id, text):
    """'My dog is not Max' or 'I no longer like tea' removes the note that says so, and only that."""
    said = text.strip().rstrip(".! ").replace("’", "'")
    said = re.sub(r"^(?:actually,? |no,? )", "", said, flags=re.I)
    if found := re.fullmatch(r"(my [\w' ]{1,40}?) (?:is not|isn't|is no longer) (.{1,60}?)(?: any ?more)?", said, re.I):
        claims = [f"{found.group(1)} is {found.group(2)}"]
    elif found := re.fullmatch(r"i (?:don't|do not|no longer) (?:like|love|enjoy) (.{1,40}?)(?: any ?more)?", said, re.I):
        object_text = found.group(1)
        claims = [f"i like {object_text}", f"i love {object_text}", f"i enjoy {object_text}"]
    else:
        return None
    def matches(content, claim):
        if _same(content, claim):
            return True
        # Explicit names and proper-name statements may describe the same
        # owner's role. A lowercase descriptor such as brown is not a name.
        name_target=_name_identity(claim)
        named_record=_name_identity(content,explicit_only=True)
        if name_target is not None and named_record==name_target:
            return True
        if _name_identity(claim,explicit_only=True) and _name_identity(content)==name_target:
            return True
        left, right = consolidation.note_signature(content), consolidation.note_signature(claim)
        if left[0] == right[0] == "liking" and left == right:
            return True
        old, target = slot_value(content), slot_value(claim)
        return bool(old and target and old == target)

    gone = [item for item in notes(application, agent_id)
            if any(matches(item["content"], claim) for claim in claims)]
    # When an implicit proper-name retraction also matches a bare descriptor
    # and the explicitly named record, the owner must select the intended fact.
    if len(claims)==1 and _name_identity(claims[0]) and not _name_identity(claims[0],explicit_only=True):
        explicit=[item for item in gone if _name_identity(item["content"],explicit_only=True)]
        bare=[item for item in gone if _same(item["content"],claims[0])]
        if explicit and bare:
            return "I found both a named record and a bare description. Do you mean the name? Say my pet's name is not that value using the actual pet and name, or correct the exact note. I haven't changed either."
    for item in gone:
        retrieval.erase(application.runtime.memory, item["memory_id"], agent_id)
    return "Okay, I no longer remember: " + "; ".join(i["content"] for i in gone) if gone else None


def handle(application, agent_id, text, command):
    """Numbered notes and conversation history. Return None for anything else."""
    if command == "what do you remember":
        saved = notes(application, agent_id)
        if not saved:
            return "I have no notes yet."
        shown = saved[-100:]
        first = len(saved) - len(shown) + 1
        lines = [f"{n}. {item['content']} (saved {item.get('created_at', '')[:10]})"
                 for n, item in enumerate(shown, first)]
        return ("You asked me to remember:\n" + "\n".join(lines)
                + "\nTo change one: correct note 1: ...   To remove one: forget note 1")
    drop = re.fullmatch(r"forget note (\d{1,4})", command)
    change = re.fullmatch(r"(?:correct|change|update) note (\d{1,4})\s*:\s*(.+)", text, re.I | re.S)
    if drop or change:
        saved = notes(application, agent_id)
        number = int((drop or change).group(1))
        if not 1 <= number <= len(saved):
            return "There's no note with that number. Say 'what do you remember'."
        old = saved[number - 1]
        if change:
            new = application.remember(
                agent_id, change.group(2).strip(),
                category="note", source="chat_correction",
            )
            retrieval.supersede(application.runtime.memory, old, new)
        else:
            retrieval.erase(application.runtime.memory, old["memory_id"], agent_id)
        done = (f"Corrected. Was: {old['content']}. Now: {change.group(2).strip()}" if change
                else f"I forgot: {old['content']}")
        # Numbers move after a change, so show them again before the next one
        return done + "\n" + handle(application, agent_id, "", "what do you remember")
    if command in ("what did we talk about", "what were we talking about", "what have we talked about",
                   "conversation history"):
        return _history(application, agent_id)
    return None


# Housekeeping, not things you were talking about
COMMAND = re.compile(r"(teach:|forget\b|correct note|change note|update note|what did i teach|what do you remember"
                     r"|show |done \d|blocked \d|where did that|pack |help$|status$)", re.I)


def _history(application, agent_id):
    """What you said lately, from saved conversations. No guesses about what it meant."""
    skip = ("what did we talk about", "what were we talking about", "what have we talked about",
            "conversation history", "hi", "hello", "hey")
    said = [line for line in application.said(agent_id)
            if line.lower().rstrip("?.! ") not in skip and not COMMAND.match(line)]
    if not said:
        return "I have no saved conversation to look back on."
    lines = ["Lately you said:"] + [f"- {' '.join(line.split())[:100]}" for line in said[-8:]]
    often = Counter(word for line in said for word in documents._words(line))
    repeated = [word for word, count in often.most_common(5) if count >= 3]
    if repeated:
        lines.append("Words you keep coming back to: " + ", ".join(repeated))
    return "\n".join(lines)
