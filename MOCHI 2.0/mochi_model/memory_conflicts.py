"""Ask an owner to resolve concrete contradictions before changing memory.

No model decides which assertion wins. Proposals live only in the current
chat session, bind exact active records and the incoming note, and expire.
Only a narrow, deterministic comparison proposes a binary decision.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from uuid import uuid4

from mochi import consolidation, retrieval
from . import memory

LIFETIME_SECONDS = 180
MAX_WORDING = 280
DECISION = re.compile(r"memory conflict ([a-f0-9]{16}) (yes|no|cancel)", re.I)
AMBIGUOUS = ("I found more than two different saved values for that memory. "
             "I haven't changed anything. Say 'what do you remember', then use 'correct note N: ...'.")


def _enabled(application, owner):
    # The ordinary owner chat has no explicit strict memory-consent ID.
    return owner == "mochi-local" and application.runtime.consent_ledger is None


def _normalize_prompt(prompt):
    return re.sub(r"^\s*(?:(?:can|could|will) you |please |help me )+(?=remember\b)", "", prompt.strip(), flags=re.I)


def incoming(prompt):
    """Return a candidate note from recognized ordinary chat or Remember."""
    if memory.recollection_question(prompt):
        return None
    text = _normalize_prompt(prompt)
    if found := re.fullmatch(r"remember(?: that)?[:,]?\s+(.+)", text, re.I | re.S):
        return found[1].strip()
    # Explicit user corrections are already unambiguous instructions, not
    # a newly discovered contradiction. Preserve existing correction paths.
    if re.match(r"^(?:actually,? |call me\b|no,? )", text, re.I) or re.search(r"\b(?:no longer|anymore|any more)\b", text, re.I):
        return None
    candidate = memory.natural_note(text)
    if candidate:
        return candidate
    return None


def preference(content):
    """Same target and opposite sentiment; do not conflate degrees or caveats."""
    s = consolidation.statement_normalized(content)
    signature = consolidation.note_signature(s)
    if signature[0] in {"liking", "not-liking"}:
        return signature[1], signature[0] == "liking"
    # "Dislike" is a distinct wording, not automatically equivalent to
    # neutral 'don't like', but it conflicts with a positive preference.
    found = re.fullmatch(r"i (love|hate|dislike) (.+)", s)
    if found and consolidation._plain_object(found[2]):
        return found[2], found[1] == "love"
    return None


def proposition(content):
    s = consolidation.statement_normalized(content)
    if s.endswith("?") or re.search(r"\b(?:not only|maybe|probably|possibly|might|if|unless|but|and)\b", s):
        return None
    s = re.sub(r"\b(isn't|aren't|wasn't|weren't)\b", lambda m: {"isn't":"is not","aren't":"are not","wasn't":"was not","weren't":"were not"}[m[1]], s)
    m = re.fullmatch(r"(.{1,100}?) (is|are|was|were) (not )?(.{1,100})", s)
    if not m or not consolidation._plain_object(m[1]) or not consolidation._plain_object(m[4]):
        return None
    return (m[1], m[2], m[4]), not bool(m[3])


def relations(content):
    if pref := preference(content):
        return [(("preference", pref[0]), pref[1])]
    if slot := memory.slot_value(content):
        return [(("slot", slot[0]), slot[1]), (("slot-value", *slot), True)]
    if fact := proposition(content):
        if not fact[1]:
            subject, verb, obj = fact[0]
            if verb == "is" and (slot := memory.slot_value(f"{subject} is {obj}")):
                return [(("slot-value", *slot), False)]
        return [(("proposition", *fact[0]), fact[1])]
    return []


def relation(content, key):
    return dict(relations(content)).get(key)


def _snapshot(records):
    values = sorted((r["memory_id"], r["content"], r.get("category"), r.get("trust"), r.get("updated_at"))
                    for r in records)
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _newest(records):
    return records[-1]


def _display(content):
    return " ".join(content.split())


def _question(key, previous, alternate):
    if key[0] == "preference":
        relation_value = relation(previous, key)
        claim = "liked" if relation_value else "didn't like"
        lead = f"Oh? I thought you {claim} {key[1]}. Is that still true?"
    else:
        lead = f'Oh? I remembered: "{_display(previous)}". Is that still true?'
    return (lead + f'\nThe conflicting wording is: "{_display(alternate)}".'
            "\nYes — keep the previous memory. No — keep the other wording as current. "
            "I won't change either until you answer.")


def control_code(value=None):
    """Keep the existing 16-hex protocol without numeric-only IDs."""
    return "a" + (uuid4() if value is None else value).hex[-15:]


def issued_control_matches(application, owner, session_id, proposal, prompt):
    """Diagnostic only: prove this exact control was issued in the active session."""
    if not isinstance(proposal, dict) or not _enabled(application, owner):
        return False
    token = DECISION.fullmatch(prompt.strip())
    return bool(token and token[1].lower() == proposal.get("code")
                and proposal.get("owner") == owner and proposal.get("session") == session_id
                and proposal.get("application") == id(application)
                and time.monotonic() <= proposal.get("expires", 0))


def _build(application, owner, session_id, records, key, previous, alternate, proposed=None):
    if not previous or (not alternate and proposed is None):
        return None
    old = _newest(previous)["content"]
    newer = proposed if proposed is not None else _newest(alternate)["content"]
    if max(len(_display(old)), len(_display(newer))) > MAX_WORDING:
        return {"text": "I found a long conflicting memory. I haven't changed it. Use What do you remember and Correct note to review the exact wording."}
    proposal = {
        # A numeric-only control ID can resemble a financial credential.
        # Keep the 16-hex-character protocol and 60 random bits, while
        # ensuring our own control never enters the credential path.
        "code": control_code(), "owner": owner, "session": session_id,
        "application": id(application), "expires": time.monotonic() + LIFETIME_SECONDS,
        "snapshot": _snapshot(records), "previous": [r["memory_id"] for r in previous],
        "alternate": [r["memory_id"] for r in alternate], "proposed": proposed,
        "text": _question(key, old, newer),
    }
    return proposal


def propose_new(application, owner, session_id, prompt):
    if not _enabled(application, owner):
        return None
    proposed = incoming(prompt)
    incoming_relations = relations(proposed) if proposed else []
    if not incoming_relations:
        return None
    records = memory.notes(application, owner)
    # Already saved equal wording isn't itself a new contradiction. A repeated
    # explicit assertion can confirm a prior single-value correction.
    if (memory.slot_value(proposed) and
            any(memory._same(r["content"], proposed) for r in records)):
        return None
    conflicts = []
    for key, value in incoming_relations:
        matching = [r for r in records if relation(r["content"], key) is not None]
        previous = [r for r in matching if relation(r["content"], key) != value]
        alternate = [r for r in matching if relation(r["content"], key) == value]
        if previous:
            if len({relation(r["content"], key) for r in previous}) != 1:
                return {"text": AMBIGUOUS}
            conflicts.append((key, previous, alternate))
    if not conflicts:
        return None
    if len(conflicts) > 1:
        return {"text": AMBIGUOUS}
    key, previous, alternate = conflicts[0]
    return _build(application, owner, session_id, records, key, previous, alternate, proposed)


def existing(application, owner, session_id, prompt):
    """Ask about a contradictory pair already present in an owner recall."""
    if not _enabled(application, owner):
        return None
    q = consolidation.normalized(prompt).replace("favourite", "favorite").replace("colour", "color")
    recall = re.fullmatch(r"recall:\s*(.+)", q)
    likes = memory.likes_query(prompt)
    topic = memory.preference_topic(prompt)
    # Canonical current-favorite wording follows the same conflict gate.
    q = re.sub(r"^(what is my) current favorite ", r"\1 favorite ", q)
    q = re.sub(r"^(what is my favorite [a-z -]+?) (?:now|currently|at the moment)$", r"\1", q)
    slot_query = re.fullmatch(r"(?:what|who) is my (.+)", q)
    if not (recall or likes or topic or slot_query):
        return None
    if recall:
        terms = retrieval.words(recall[1])
        if not terms:
            return None
    records = memory.notes(application, owner)
    grouped = {}
    for record in records:
        for key, value in relations(record["content"]):
            grouped.setdefault(key, {}).setdefault(value, []).append(record)
    ordered = sorted(grouped.items(), key=lambda kv: max(r.get("created_at", "") for rows in kv[1].values() for r in rows), reverse=True)
    lexical_checked = 0
    for key, values in ordered:
        if len(values) < 2:
            continue
        if (likes or topic) and key[0] != "preference":
            continue
        if topic and not memory.preference_match(topic, key[1], lexical=False):
            if lexical_checked >= 40:
                continue  # notes._from_notes also withholds any contested match
            lexical_checked += 1
            if not memory.preference_match(topic, key[1]):
                continue
        if slot_query and not (key[0] in {"slot","slot-value"} and key[1] == "my " + slot_query[1]):
            continue
        if recall:
            if not all(terms <= retrieval.words(" ".join(r["content"] for r in rows)) for rows in values.values()):
                continue
        if len(values) != 2:
            return {"text": AMBIGUOUS}
        # For preference questions, ask whether positive remains true.
        # For a two-value slot or proposition, ask about oldest vs newest.
        if key[0] == "preference":
            previous, alternate = values[True], values[False]
        else:
            previous, alternate = list(values.values())
        return _build(application, owner, session_id, records, key, previous, alternate)
    return None


def response(proposal, session_id, *, context=None):
    text = proposal["text"]
    if context:
        text = context + "\n\n" + text
    result = {"text": text, "session_id": session_id}
    if "code" in proposal:
        result["memory_conflict"] = {"code": proposal["code"]}
    return result


def resolve(application, owner, session_id, proposal, choice):
    if (not _enabled(application, owner) or proposal["owner"] != owner or proposal["session"] != session_id
            or proposal["application"] != id(application) or time.monotonic() > proposal["expires"]):
        return "That memory question expired or belongs to another session. Nothing changed."
    if choice == "cancel":
        return "Okay, I left the conflicting memory unresolved. Nothing changed."
    from mochi.core import atomic_write_lease
    # Reuse the same owner-only revision transaction as explicit pet-color
    # correction. The snapshot check and the single save/supersede operation
    # share a write lease, so there is no partially accepted conflicting value.
    store = application.runtime.memory
    with atomic_write_lease(store.path.parent):
        if not _enabled(application, owner):
            return "That memory question is no longer authorized. Nothing changed."
        application.runtime.get_agent_record(owner, include_memories=False)
        records = memory.notes(application, owner)
        if _snapshot(records) != proposal["snapshot"]:
            return "My memory changed since I asked. Nothing was changed by this answer. Ask again to review the current records."
        by_id = {r["memory_id"]: r for r in records}
        if choice == "yes":
            keep = [by_id[id_] for id_ in proposal["previous"]]
            retire = [by_id[id_] for id_ in proposal["alternate"]]
        else:
            keep = [by_id[id_] for id_ in proposal["alternate"]]
            retire = [by_id[id_] for id_ in proposal["previous"]]
        proposed = proposal["proposed"] if choice == "no" else None
        if proposed is not None and not any(memory._same(r["content"], proposed) for r in keep):
            store.remember(proposed, category="note", agent_id=owner,
                           source="chat_conflict_resolution", trust="local",
                           supersede_ids=[row["memory_id"] for row in retire])
        elif keep:
            retrieval.supersede_many(store, retire, _newest(keep))
        else:
            return "That choice no longer has a current memory. Nothing changed."
    # Historical versions are not active, and no raw wording is silently erased.
    return ("Okay, I'll keep the previous memory." if choice == "yes" else
            "Got it. I've updated the active memory to the other wording.") + (
                " The superseded wording stays in memory history." if retire else "")
