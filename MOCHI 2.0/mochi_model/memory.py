"""Keeping the user's notes straight: replacing, correcting and recalling them."""
import re
from collections import Counter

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


_FAMILY_ROLE = r"sister|brother|mother|father|aunt|uncle|cousin"
_PET_KIND = r"cat|dog|rabbit|hamster|bird"
_COUNT = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
          "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_PROPER = r"[A-Z][A-Za-z'-]{0,29}"


def family_residence(text):
    """Explicit named-relative residence; not a claim about current whereabouts."""
    clean = text.strip().rstrip(".! ")
    match = re.fullmatch(rf"my ({_FAMILY_ROLE}) ([A-Za-z'-]{{1,30}}) lives in (.+)", clean, re.I)
    if not match:
        return None
    role, name, city = match.groups()
    if not re.fullmatch(_PROPER, name) or not re.fullmatch(rf"{_PROPER}(?: {_PROPER}){{0,3}}", city):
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


def family_name(text):
    clean = text.strip().replace("’", "'").rstrip(".! ")
    match = re.fullmatch(rf"my ({_FAMILY_ROLE})(?:'s name is| is (?:called|named)) ([A-Za-z'-]{{1,30}})", clean, re.I)
    if not match or not re.fullmatch(_PROPER, match[2]):
        return None
    return match[1].casefold(), match[2]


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
    if (work := work_note(content)) and work[0]=="status":
        return ("my work status", "i work" if work[1] else "i do not work")
    if resident := family_residence(content):
        role, name, city = resident
        return (f"my {role} {name.casefold()} residence", city.casefold())
    if pets := pet_group(content):
        return (f"my {pets[0]} count", str(pets[1]))
    signature = consolidation.note_signature(content)
    if signature[0] == "favorite":
        if re.search(r"\b(?:not|never|no longer|maybe|probably|possibly|might)\b", signature[2]):
            return None
        return ("my favorite " + signature[1], signature[2])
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
    return (key, value)


def natural_name(text):
    match = NAMED.fullmatch(text.strip())
    if not match:
        return None
    name = match[1].strip()
    return name.title() if name.islower() else name


def likes_query(text):
    """Exact generic preference-recall forms; do not infer a subject category."""
    if not isinstance(text, str):
        return False
    q = " ".join(text.casefold().strip().rstrip(".?! ").split())
    q = re.sub(r"^(?:anyway|so|well),? ", "", q)
    return bool(re.fullmatch(
        r"(?:do you (?:know|remember) )?what (?:do i (?:like|enjoy)|i (?:like|enjoy)|did i say i liked|did i tell you i liked|did i say i like)", q))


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


def natural_note(text):
    """Recognize a narrow set of durable chat facts without writing anything.

    Use this same recognizer before consent and before automatic capture.
    Other ordinary sentences remain conversation history, not implicit notes.
    """
    if not isinstance(text, str) or len(text) > 140 or "?" in text or "\n" in text:
        return None
    if name := natural_name(text):
        return f"my name is {name}"
    clean = re.sub(r"^actually,? ", "", text.strip(), flags=re.I).rstrip(".! ")
    if not clean or re.search(r"\b(is not|is no longer|isn't|are not|are no longer|aren't)\b", clean, re.I):
        return None
    if work_note(clean) or family_residence(clean) or family_name(clean) or family_occupation(clean) or pet_group(clean) or pet_color(clean):
        return clean
    signature = consolidation.note_signature(clean)
    if signature[0] in {"stored-at-scope", "reported-placement"}:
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
    content = content.strip()
    saved = notes(application, agent_id)
    duplicate = next((item for item in reversed(saved) if _same(item["content"], content)), None)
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
    # If a repeated exact statement confirms a corrected slot, reuse its
    # existing active record rather than append another copy.
    if duplicate and old and application.runtime.consent_ledger is not None:
        raise PermissionError("Explicit memory.write consent is required.")
    new = duplicate or application.remember(agent_id, content, category="note", source="chat_command")
    # Retire all older versions together after the new one is safely written.
    retrieval.supersede_many(application.runtime.memory, old, new)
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
    # Reusing an existing record still modifies the owner's store; keep the
    # same consent guard as natural-note corrections.
    if duplicate is not None and application.runtime.consent_ledger is not None:
        raise PermissionError("Explicit memory.write consent is required.")
    new = duplicate or application.remember(
        agent_id, f"{question} = {answer}", category="lesson",
        source="chat_correction" if old else "chat_command",
    )
    retrieval.supersede_many(application.runtime.memory, old, new)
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
    other_scope = False
    for record in notes(application, agent_id):
        wording = record["content"]
        if consent.protected_memory_text(wording):
            continue
        claim = consolidation.placement_note(wording)
        if claim is not None and claim[2] == subject:
            if not scope or scope == claim[1]:
                matching[(claim[1], claim[3])] = wording
            else:
                other_scope = True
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
                        r"|what (?:is|are) my (?:hobby|hobbies|pastime|pastimes)", q):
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
