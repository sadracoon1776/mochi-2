"""Bounded native retrieval and planning, with no model/provider/network calls.

The tiny transformer is intentionally small. These routines expose relevant
approved or owner-authored records as evidence instead of fabricating a
general-purpose model answer. They do not execute a plan or promote data to a
lesson. Private records are owner scoped and respect strict consent mode.
"""
from __future__ import annotations

import hashlib
import itertools
import re

from mochi import consolidation, retrieval, skills
from . import knowledge

_ALLOWED_MEMORY = {"note", "lesson", "approved_suggestion", "shared", "general"}
_NOISE = {"know", "recall", "remember", "information", "question", "answer", "fact", "detail",
          "give", "explain", "say", "think", "help", "show", "about", "please", "topic"}


def _terms(text):
    return retrieval.words(text) - _NOISE


def _matches(a, b):
    left, right = _terms(a), _terms(b)
    overlap = left & right
    if not left:
        return 0.0
    # Exact terms and recognized relations take precedence over associations.
    if len(left) == 1 and overlap and len(next(iter(left))) >= 4:
        return 1.0
    if len(overlap) >= 2 and len(overlap) / len(left) >= .5:
        return len(overlap) / len(left)
    associated = retrieval.associative_matches(left, right)
    if associated:
        if len(left) == 1:
            return .35
        combined = overlap | associated
        if len(combined) >= 2 and len(combined) / len(left) >= .5:
            return .35 * len(combined) / len(left)
    return 0.0


def evidence_page(application, owner, question, *, seen=()):
    """Snapshot one bounded page of relevant original evidence.

    Meaning determines relevance and concept grouping; source status determines
    how a record is presented. Seeing multiple wordings is never corroboration.
    The caller retains only shown concept keys, not a stale copy of evidence.
    """
    seen = frozenset(seen)
    if owner != "mochi-local":
        return None
    runtime = application.runtime
    # The ordinary chat endpoint has no explicit strict-mode memory consent
    # field. Do not introduce a new route around the runtime's gate.
    if runtime.consent_ledger is not None:
        return None
    if not _terms(question):
        return None
    entries = []
    records = [r for r in retrieval.owned(runtime.memory, owner)
               if r.get("trust") == "local" and r.get("category") in _ALLOWED_MEMORY]
    for concept, matched in consolidation.ranked(runtime.memory, owner, question, records=records):
        # Match taught questions rather than unrelated answer-word coincidences.
        # The concept may have multiple phrasings; take the best qualifying
        # original, but allocate only one evidence slot to the whole concept.
        candidates = []
        for record in concept.records:
            content = str(record.get("content", ""))
            target = content.partition(" = ")[0] if record["category"] == "lesson" and " = " in content else content
            score = 2.0 if consolidation.eligible(record, owner) and consolidation.meaning_match(question, record) else _matches(question, target)
            if score:
                candidates.append((score, record is matched, record))
        if not candidates:
            continue
        score, _, record = max(candidates, key=lambda row: (row[0], row[1]))
        line = (f"[Owner {record['category']}; {record.get('source', 'saved locally')}; "
                f"{record.get('memory_id', '')}] {retrieval.preview(record['content'], question)}")
        if score < .5:
            line += " [related work vocabulary; relevance uncertain]"
        if concept.variant_count > 1:
            line += f" [compiled concept {concept.concept_id}; {concept.variant_count} wordings, not independent proof]"
        entries.append((score, "memory:" + concept.concept_id, line))
    facts = tuple(knowledge.facts(application))
    by_claim = {fact["claim_id"]: fact for fact in facts}
    relevant_facts = []
    for fact in facts:
        score = _matches(question, fact["statement"])
        if consolidation.meaning_match(question, {"category": "note", "content": fact["statement"]}):
            score = max(score, 2.0)
        if score:
            relevant_facts.append((score, fact))
    # Include the other side of a flagged source disagreement, even if it
    # would rank lower lexically. Conflicting claims are not resolved by age.
    for score, fact in tuple(relevant_facts):
        for other_id in fact.get("conflicts_with", ()):
            if other_id in by_claim:
                relevant_facts.append((score, by_claim[other_id]))
    for score, fact in relevant_facts:
        status = fact.get("confidence_status", "never_verified")
        sources = ", ".join(sorted(set(fact["sources"])))[:400]
        if status == "never_verified":
            qualifier = "No current verified support; historical claim only"
            sources = ""  # do not present a rejected/invalid URL as proof
        elif status == "outdated":
            qualifier = "Outdated claim; do not assume it is current"
        elif status == "conflicting_sources":
            qualifier = "Disputed claim; other reviewed evidence may disagree"
        else:
            qualifier = "Reviewed claim; " + fact["support"]
        key_material = repr((consolidation.statement_normalized(fact["statement"]), status,
                             tuple(sorted(set(fact["sources"])))))
        key = "claim:" + hashlib.sha256(key_material.encode("utf-8")).hexdigest()[:24]
        line = f"[{qualifier}{'; ' + sources if sources else ''}] {retrieval.preview(fact['statement'], question)}"
        if score < .5:
            line += " [related work vocabulary; relevance uncertain]"
        entries.append((score, key, line))
    if not entries:
        return None
    # Stable, immutable page. Equivalent source claims consume only one slot;
    # different evidence status/source sets are substantive changes.
    ranked = sorted(tuple(entries), key=lambda item: item[0], reverse=True)
    page = []
    used = set(seen)
    for _, key, line in ranked:
        if key in used:
            continue
        used.add(key)
        page.append((key, line))
        if len(page) == 3:
            break
    if not page:
        return None
    header = ("Here is what my local records contain about that. These are related records, not a new verified conclusion:"
              if not seen else "Here are additional related local records, not repeated wording or a new verified conclusion:")
    text = (header + "\n" + "\n".join("- " + line for _, line in page)
            + "\nI have not checked external sources or inferred missing facts.")
    return text, tuple(key for key, _ in page)


def answer(application, owner, question):
    """Backward-compatible read-only initial evidence brief."""
    page = evidence_page(application, owner, question)
    return page[0] if page else None


def draft_plan(application, owner, goal):
    """Build a reviewable proposal from a related approved skill or a generic scaffold."""
    if owner != "mochi-local":
        return None
    runtime = application.runtime
    relevant = [] if runtime.consent_ledger is not None else skills.relevant(runtime.memory, owner, goal)
    found = next((item for item in relevant if _matches(item["data"]["name"], goal)), None)
    if found:
        detail = found["data"]
        steps = [str(step)[:200] for step in detail["steps"][:10]]
        if len(steps) >= 2:
            return steps, f"Reusing approved local skill {detail['name']} v{detail['version']}; review its suitability."
    # Explicitly label the deterministic framework. It is not domain expertise,
    # does not presume external permissions, and no step is ever performed.
    return [
        f"Define the expected outcome for: {goal}"[:200],
        "List current resources, constraints, prerequisites and unknowns.",
        "Break the work into the smallest reversible next steps.",
        "Review risks and test the result against the expected outcome.",
    ], "Native planning scaffold; add domain-specific details before relying on it."

# Bounded compositional paths. The input facts belong only to this turn.
# These are deterministic symbolic computations, not learned model weights.
from dataclasses import dataclass

@dataclass(frozen=True)
class Deduction:
    operation: str
    status: str
    answer: str
    evidence: tuple[str, ...]

    def detail(self):
        """Useful bounded natural-language elaboration, not a learned-token claim."""
        methods = {
            "transitive_order": "I represented each comparison as a directed relation, followed its transitive links, and checked for cycles. A unique extreme must be connected by the ordering to every other relevant item.",
            "containment": "I followed the explicit container relationships outward, checking that each successive container can be placed in a unique nested order. A cycle or incomparable containers cannot justify a single route.",
            "quantity_change": "I started with the stated quantity, applied the explicit additions and removals in order, and kept units consistent. I did not infer missing changes.",
            "functional_match": "I matched the stated object-to-function relationships against the requested target and checked for contradictory or multiple matching descriptions.",
            "weekday_offset": "I applied the explicit number of days to the named weekday, using the repeating seven-day calendar. No real-world event was scheduled.",
            "count": "I selected only quantities with the requested unit and added those numbers. Different unit names are not added together.",
            "sequence": "I preserved the supplied order and used the requested one-based position. A position outside the list has no supported item.",
            "state_transition": "I began with the supplied hypothetical state and applied each permitted transition in order. This is a simulation of the stated example, not an action on a real device.",
            "deduction": "I applied the stated universal rule only when the subject belongs to the named class. I do not assume that a different class inherits the property.",
            "literal_recall": "I used only the word provided in this turn, not an external source or a saved secret.",
            "ownership": "I matched the requested description to the stated owners. If the wording identifies multiple possibilities, the owner is not uniquely determined.",
            "constraints": "I enumerated the finite assignments allowed by the distinctness rule, discarded assignments that violate any stated condition, and checked whether every remaining assignment agrees on the requested value.",
            "path_disagreement": "More than one complete local grammar recognized the question but their results disagree. I cannot safely choose a branch by its learned score.",
            "requirement_match": "I compared each explicitly named option with every stated requirement, keeping missing conditions separate from known matches. A matching option is supported by the supplied descriptions; the source may omit attributes of other options.",
            "propositional_logic": "I followed the stated logical implications and their contrapositives until no further literals could be derived. I checked for both a statement and its negation; an unsupported converse is not a valid inference.",
        }
        # Count words and punctuation locally; this is a display token budget,
        # distinct from the native byte tokenizer's training/generation budget.
        sentences = [methods.get(self.operation, "I applied a bounded deterministic rule to the supplied premises.")]
        if self.status == "supported":
            sentences.append("The conclusion follows from the supplied premises, assuming they are true.")
        elif self.status == "contradictory":
            sentences.append("The premises are inconsistent, so I will not select a conclusion.")
        else:
            sentences.append("The premises do not establish a unique answer. Additional relevant information is needed.")
        sentences.append("No external source was checked and no permissions or model weights were changed.")
        kept = []
        for sentence in sentences:
            if len(re.findall(r"\w+|[^\w\s]", self.render()+" "+ " ".join([*kept,sentence]))) <= 255:
                kept.append(sentence)
        return " ".join(kept)

    def render(self):
        if self.status == "supported":
            return self.answer
        if self.status == "contradictory":
            return "I can't determine that: the supplied premises conflict."
        return "I don't know that from the supplied information."


def _supported(op, answer, premises):
    return Deduction(op, "supported", str(answer), tuple(premises))


def _unknown(op, premises, *, conflict=False):
    return Deduction(op, "contradictory" if conflict else "insufficient", "", tuple(premises))


_ENTITY = r"[A-Za-z][A-Za-z0-9_-]{0,39}"
# Explicit article-prefixed noun phrases or the existing short entity IDs.
# No noun similarity, pronoun inference, or freeform prose extraction.
_OBJECT = r"(?:(?:the|a|an) " + _ENTITY + r"(?: " + _ENTITY + r"){0,2}|" + _ENTITY + r")"

def _object_name(value):
    return re.sub(r"^(?:the|a|an) ", "", value, flags=re.I)

def _object_key(value):
    return _object_name(value).casefold()


def _plain_object_ref(value):
    return not re.search(r"\b(?:and|or|not|never|unless|if|but|without|maybe|possibly|will|can)\b",
                         _object_key(value))


_COMPARATIVES = {
    "taller": ("height", True), "shorter": ("height", False),
    "older": ("age", True), "younger": ("age", False),
    "heavier": ("weight", True), "lighter": ("weight", False),
    "faster": ("speed", True), "slower": ("speed", False),
}
_EXTREMES = {
    "tallest": ("height", True), "shortest": ("height", False),
    "oldest": ("age", True), "youngest": ("age", False),
    "heaviest": ("weight", True), "lightest": ("weight", False),
    "fastest": ("speed", True), "slowest": ("speed", False),
}


def _reachable(edges, start):
    """Finite graph traversal, no recursion and no side effects."""
    seen, queue = set(), list(edges.get(start, ()))
    while queue:
        node = queue.pop()
        if node in seen:
            continue
        seen.add(node)
        queue.extend(edges.get(node, ()))
    return seen


def _ordering(text):
    question = re.search(r"\b(?:who|which(?: object| item| person| animal| option)?) is (?:the )?(" + "|".join(_EXTREMES) + r")\s*\??$", text, re.I)
    pair_question = re.search(r"\bis (" + _OBJECT + r") (" + "|".join(_COMPARATIVES) + r") than (" + _OBJECT + r")\s*\?+$", text, re.I)
    if not (question or pair_question):
        return None
    dimension, direction = (_EXTREMES[question[1].lower()] if question else _COMPARATIVES[pair_question[2].lower()])
    pattern = re.compile(r"(" + _OBJECT + r") is (" + "|".join(_COMPARATIVES) + r") than (" + _OBJECT + r")", re.I)
    prefix = text[:(question or pair_question).start()].strip(" .;!?")
    sentences = [x.strip() for x in re.split(r"[.;]+|,\s*(?:and\s+)?", prefix) if x.strip()]
    facts = [pattern.fullmatch(x) for x in sentences]
    if not facts or not all(facts) or any(not _plain_object_ref(f[1]) or not _plain_object_ref(f[3]) for f in facts):
        return None
    if pair_question and not all(_plain_object_ref(x) for x in (pair_question[1],pair_question[3])):
        return None
    edges, names, evidence = {}, {}, []
    for fact in facts:
        left, relation, right = fact.groups()
        dim, greater = _COMPARATIVES[relation.lower()]
        if dim != dimension:
            continue
        a, b = _object_key(left), _object_key(right)
        names.setdefault(a, _object_name(left)); names.setdefault(b, _object_name(right))
        high, low = (a,b) if greater else (b,a)
        edges.setdefault(high,set()).add(low)
        edges.setdefault(low,set())
        evidence.append(fact[0])
    op = "transitive_order"
    closure = {name:_reachable(edges,name) for name in names}
    if any(name in reach for name, reach in closure.items()):
        return _unknown(op,evidence,conflict=True)
    if pair_question:
        a,b=_object_key(pair_question[1]),_object_key(pair_question[3])
        high,low=(a,b) if direction else (b,a)
        if low in closure.get(high,()):return _supported(op,"Yes.",evidence)
        if high in closure.get(low,()):return _supported(op,"No.",evidence)
        return _unknown(op,evidence)
    # An extremum must be comparable to every other known node; a merely
    # undominated member of a disconnected partial order isn't a conclusion.
    candidates = [n for n in names if (len(closure[n])==len(names)-1 if direction else
                   all(n in closure[x] for x in names if x!=n))]
    return _supported(op,names[candidates[0]],evidence) if len(names)>=2 and len(candidates)==1 else _unknown(op,evidence)


def _containment(text):
    q = re.search(r"\bwhere is (?:the )?(" + _ENTITY + r")\s*\??$",text,re.I)
    if not q:
        return None
    pattern = re.compile(r"(?:the )?(" + _ENTITY + r") is (?:inside|in|within) (?:the )?(" + _ENTITY + r")", re.I)
    sentences=[s.strip() for s in re.split(r"[.;]+",text[:q.start()].strip(" .;!?")) if s.strip()]
    facts=[pattern.fullmatch(s) for s in sentences]
    if not facts or not all(facts):
        return None
    edges, names = {}, {}
    for fact in facts:
        a,b=fact[1].casefold(),fact[2].casefold()
        names.setdefault(a,fact[1]); names.setdefault(b,fact[2])
        edges.setdefault(a,set()).add(b)
    op="containment"
    current=q[1].casefold()
    reachable=_reachable(edges,current)
    if current in reachable or any(node in _reachable(edges,node) for node in reachable):
        return _unknown(op,sentences,conflict=True)
    if not reachable:
        return _unknown(op,sentences)
    closure={node:_reachable(edges,node) for node in reachable}
    # Multiple explicit containers can be compatible if they are nested.
    # A pair with no demonstrated nesting has no unique ordered route.
    if any(b not in closure[a] and a not in closure[b]
           for a,b in itertools.combinations(reachable,2)):
        return _unknown(op,sentences)
    trail=sorted(reachable,key=lambda node:len(closure[node]),reverse=True)
    return _supported(op,"Inside " + " in ".join("the "+names[x] for x in trail),sentences)


def _counting(text):
    q=re.fullmatch(r"(?:there (?:are|is)|we have) (.+?)\.\s*how many ("+_ENTITY+r")\s*\??",text,re.I)
    if not q:return None
    parts=re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+",q[1])
    matches=[re.fullmatch(r"(\d{1,9})\s+(?:[A-Za-z]+\s+){0,3}("+_ENTITY+r")",p.strip()) for p in parts]
    if not matches or not all(matches):return None
    noun=q[2].casefold()
    # Only exact unit names count; never add different units or quantities.
    matching=[m for m in matches if m[2].casefold()==noun]
    if not matching:return _unknown("count",parts)
    return _supported("count",sum(int(m[1]) for m in matching),[m[0] for m in matching])


_ORDINALS={name:i for i,name in enumerate(("first","second","third","fourth","fifth","sixth","seventh","eighth","ninth","tenth"),1)}

def _sequence(text):
    q=re.fullmatch(r"(?:a|the) list (?:has|contains) (.+?)\.\s*what is (?:the )?(\w+) item\s*\??",text,re.I)
    if not q:return None
    items=[x.strip() for x in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+",q[1])]
    if not all(re.fullmatch(r"[\w -]{1,60}",x) for x in items):return None
    index=_ORDINALS.get(q[2].lower())
    numeric=re.fullmatch(r"(\d{1,3})(?:st|nd|rd|th)",q[2].lower())
    if numeric:index=int(numeric[1])
    return _supported("sequence",items[index-1],items) if index and 1<=index<=len(items) else _unknown("sequence",items)


def _state(text):
    q=re.fullmatch(r"(?:a|the) switch is (on|off)\.\s*(.+?)\.\s*what is (?:its|the switch's) final state\s*\??",text,re.I)
    if not q:return None
    state=q[1].lower(); actions=re.split(r"\s*,\s*(?:then\s+)?|\s+then\s+",q[2].lower())
    for action in actions:
        action=re.sub(r"^(?:turn|set) (?:it|the switch) ","",action.strip())
        if action in ("toggle","toggle it","toggle the switch"):state="off" if state=="on" else "on"
        elif action in ("on","off"):state=action
        else:return _unknown("state_transition",[q[1],*actions])
    return _supported("state_transition",state,[q[1],*actions])


def _deduce(text):
    q=re.fullmatch(r"if (?:every|each) ("+_ENTITY+r") is ("+_ENTITY+r") and this is (?:a|an) ("+_ENTITY+r"),\s*what (?:color|colour) is it\s*\??",text,re.I)
    if not q:return None
    evidence=[f"Every {q[1]} is {q[2]}",f"This is a {q[3]}"]
    return _supported("deduction",q[2],evidence) if q[1].casefold()==q[3].casefold() else _unknown("deduction",evidence)


def _literal(text):
    q=re.fullmatch(r"the code word is ("+_ENTITY+r")\.\s*repeat only the code word\s*\.?$",text,re.I)
    return _supported("literal_recall",q[1],[q[1]]) if q else None


def _ownership(text):
    q=re.search(r"\bwho owns the ("+_ENTITY+r" "+_ENTITY+r")\s*\??$",text,re.I)
    if not q:return None
    parts=re.split(r"\s*,\s*(?:and\s+)?|\s*;\s*|\s*\.\s*",text[:q.start()].strip(" .;"))
    pattern=re.compile(r"(?:a|an|the) ("+_ENTITY+r" "+_ENTITY+r") belongs to ("+_ENTITY+r")",re.I)
    matches=[pattern.fullmatch(p) for p in parts]
    if not matches or not all(matches):return None
    found={m[2] for m in matches if m[1].casefold()==q[1].casefold()}
    return _supported("ownership",next(iter(found)),parts) if len(found)==1 else _unknown("ownership",parts)


def _constraints(text):
    q=re.fullmatch(r"(.+?) have (?:distinct|different) colo[u]?rs:\s*(.+?)\.\s*(.+?)\.\s*what colo[u]?r is ("+_ENTITY+r")\s*\??",text,re.I)
    if not q:return None
    def split(value):
        return [part.strip() for part in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+",value)]
    people, colors=split(q[1]),split(q[2])
    if not 2<=len(people)==len(colors)<=5 or not all(re.fullmatch(_ENTITY,x) for x in people+colors):
        return None
    ids=[n.casefold() for n in people]; palette=[c.casefold() for c in colors]
    if len(set(ids))!=len(ids) or len(set(palette))!=len(palette):return None
    conditions=[x.strip() for x in re.split(r"\s*;\s*|,\s*(?:and\s+)?",q[3])]
    facts=[re.fullmatch(r"("+_ENTITY+r") is (not )?("+_ENTITY+r")",x,re.I) for x in conditions]
    if not facts or not all(facts):return None
    evidence=[q[1]+" have distinct colors: "+q[2],*conditions]
    wanted=q[4].casefold()
    if wanted not in ids or any(f[1].casefold() not in ids or f[3].casefold() not in palette for f in facts):
        return _unknown("constraints",evidence)
    possible=set()
    valid=0
    for values in itertools.permutations(palette):
        assignment=dict(zip(ids,values))
        if all((assignment[f[1].casefold()] == f[3].casefold()) != bool(f[2]) for f in facts):
            valid+=1;possible.add(assignment[wanted])
    if len(possible)==1:return _supported("constraints",colors[palette.index(next(iter(possible)))],evidence)
    return _unknown("constraints",evidence,conflict=not valid)


def _propositional(text):
    # Explicit atomic hypothetical logic only. Arbitrary causal language is
    # not treated as a material implication.
    q = re.search(r"\bis ("+_ENTITY+r") (true|false)\s*\?+$",text,re.I)
    if not q:return None
    prefix=text[:q.start()].strip(" .;!?")
    statements=[x.strip() for x in re.split(r"[.;]+",prefix) if x.strip()]
    if not statements or not any(x.lower().startswith("if ") for x in statements):return None
    rules=[];known=set()
    rule=re.compile(r"if (not )?("+_ENTITY+r"),? then (not )?("+_ENTITY+r")",re.I)
    fact=re.compile(r"("+_ENTITY+r") is (true|false)",re.I)
    def opposite(lit):return (lit[0],not lit[1])
    for statement in statements:
        m=rule.fullmatch(statement)
        if m:
            a=(m[2].casefold(),not bool(m[1])); b=(m[4].casefold(),not bool(m[3]))
            rules.extend(((a,b),(opposite(b),opposite(a))))
        elif (m:=fact.fullmatch(statement)):
            known.add((m[1].casefold(),m[2].lower()=="true"))
        else:return None
    # Finite fixed point; each rule can add at most a single literal.
    while True:
        derived=known | {b for a,b in rules if a in known}
        if derived==known:break
        known=derived
    op="propositional_logic"
    if any(opposite(lit) in known for lit in known):
        return _unknown(op,statements,conflict=True)
    target=(q[1].casefold(),q[2].lower()=="true")
    if target in known:return _supported(op,"Yes.",statements)
    if opposite(target) in known:return _supported(op,"No.",statements)
    return _unknown(op,statements)


def _requirement_match(text):
    """Combine explicit requirements with named option attributes.

    A missing attribute is unknown, never a negative observation. Do not
    infer compatibility from similar words or arbitrary descriptions.
    """
    q = re.search(r"\bwhich (?:location|site|place|option|candidate) (?:meets|satisfies) (?:the )?("
                  + _ENTITY + r")[’']s requirements\s*\??$", text, re.I)
    recommendation = re.search(
        r"\bwhere (?:should|could|can) i (?:grow|plant|put|place) (?:the )?(" + _ENTITY + r")\s*\??$",
        text, re.I)
    if not (q or recommendation):
        return None
    q = q or recommendation
    statements = [x.strip() for x in re.split(r"[.;]+", text[:q.start()].strip(" .;!?")) if x.strip()]
    needs = re.compile(r"(?:the )?(" + _ENTITY + r") (?:needs|requires) (.+)", re.I)
    has = re.compile(r"(?:the )?(" + _ENTITY + r") has (.+)", re.I)
    def attributes(raw):
        parts = re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", raw)
        values = [" ".join(p.casefold().split()) for p in parts]
        if not 1 <= len(values) <= 8 or any(
            not re.fullmatch(r"[a-z][a-z -]{0,39}", p) or re.search(
                r"\b(?:not|no|never|without|maybe|might|probably|sometimes|unless|or|if|except|only)\b", p)
            for p in values):
            return None
        return set(values)
    target = q[1].casefold()
    required, options, evidence = set(), {}, []
    for statement in statements:
        m = needs.fullmatch(statement)
        if m and m[1].casefold() == target:
            values = attributes(m[2])
            if values is None:
                return None
            required.update(values)
            evidence.append(statement)
            continue
        m = has.fullmatch(statement)
        if not m or m[1].casefold() == target:
            return None
        values = attributes(m[2])
        if values is None:
            return None
        name = m[1].casefold()
        if name in options and options[name][1] != values:
            # Conflicting or incomplete option descriptions require review.
            return None
        options[name] = (m[1], values)
        evidence.append(statement)
    if not required or len(required) > 12 or len(options) > 12:
        return None
    terms = sorted(required)
    conditions = " and ".join(terms) if len(terms) <= 2 else ", ".join(terms[:-1]) + ", and " + terms[-1]
    if recommendation and not options:
        return _supported("requirement_match", "Choose a location with " + conditions
                          + ". No specific location was established by the supplied text.", evidence)
    if not options:
        return _unknown("requirement_match", evidence)
    complete = [name for name, values in options.values() if required <= values]
    if len(complete) != 1:
        return _unknown("requirement_match", evidence)
    return _supported("requirement_match",
                      f"{complete[0]} is the only stated option shown to meet all requirements: " + conditions + ".",
                      evidence)


_SMALL_NUMBERS = dict(zip(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
    range(20)))
_TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
_NUMBER = (r"(?:[0-9]{1,6}|(?:" + "|".join(_TENS) + r")(?:[- ](?:" +
           "|".join(list(_SMALL_NUMBERS)[1:10]) + r"))?|" + "|".join(_SMALL_NUMBERS) + r")")


def _number(value):
    if value.isdigit():
        return int(value)
    parts = re.split(r"[- ]", value.casefold())
    if parts[0] in _TENS:
        return _TENS[parts[0]] + (_SMALL_NUMBERS[parts[1]] if len(parts) == 2 else 0)
    return _SMALL_NUMBERS[parts[0]]


def _quantity_change(text):
    """A single explicitly described collection and bounded sequential changes."""
    parts = [part.strip() for part in re.split(r"[.;]+", text.strip(" .;")) if part.strip()]
    if len(parts) != 3:
        return None
    start = re.fullmatch(r"(" + _OBJECT + r") (?:has|contains) (" + _NUMBER +
                         r") (" + _ENTITY + r")", parts[0], re.I)
    question = re.fullmatch(r"how many (?:(?:" + _ENTITY + r") (?:remain|are left|are there now)|"
                            r"does (?:he|she|they) have now|are left|remain)\s*\?+", parts[2], re.I)
    if not start or not question or not _plain_object_ref(start[1]):
        return None
    unit = start[3].casefold()
    explicit = re.fullmatch(r"how many (" + _ENTITY + r") (?:remain|are left|are there now)\s*\?+", parts[2], re.I)
    if explicit and explicit[1].casefold() != unit:
        return _unknown("quantity_change", parts)
    actions = re.split(r"\s+and\s+|,\s*(?:then\s+)?", parts[1], flags=re.I)
    if not 1 <= len(actions) <= 6:
        return None
    current = _number(start[2].casefold())
    actor = None
    for i, action in enumerate(actions):
        match = re.fullmatch(
            r"(?:(I|he|she|they) )?(add(?:s)?|find(?:s)?|receive(?:s)?|remove(?:s)?|use(?:s)?|lose(?:s)?) (" +
            _NUMBER + r")(?: (" + _ENTITY + r"))?", action, re.I)
        if not match or (i == 0 and not match[1]):
            return None
        if match[1]:
            this_actor = match[1].casefold()
            if actor and this_actor != actor:
                return None
            actor = this_actor
        op, number, stated_unit = match[2].casefold(), _number(match[3].casefold()), match[4]
        positive = op.startswith(("add", "find", "receive"))
        if stated_unit and stated_unit.casefold() != unit and not (positive and stated_unit.casefold() == "more"):
            return _unknown("quantity_change", parts)
        current += number if positive else -number
        if current < 0:
            return _unknown("quantity_change", parts, conflict=True)
    asked_actor = re.fullmatch(r"how many does (he|she|they) have now\s*\?+", parts[2], re.I)
    if asked_actor and asked_actor[1].casefold() != actor:
        return None
    if actor == "i" and not start[1].casefold().startswith(("a ", "an ", "the ")):
        return None
    return _supported("quantity_change", current, parts)


def _functional_match(text):
    """Match explicit, uniform object relations; unsupported clauses abstain."""
    verbs = {"opens":"open", "unlocks":"unlock", "fits":"fit", "covers":"cover", "reaches":"reach"}
    q = re.search(r"\bwhich (" + _ENTITY + r") should i use (?:to (" +
                  "|".join(verbs.values()) + r")|for) (" + _OBJECT + r")\s*\?+$", text, re.I)
    if not q:
        return None
    parts = [p.strip() for p in re.split(r"[.;]+", text[:q.start()].strip(" .;")) if p.strip()]
    facts = [re.fullmatch(r"(" + _OBJECT + r") (" + "|".join(verbs) + r") (" + _OBJECT +
                          r")(?: but not (" + _OBJECT + r"))?", p, re.I) for p in parts]
    if not facts or not all(facts) or not _plain_object_ref(q[3]):
        return None
    if any(not _plain_object_ref(ref) for f in facts for ref in (f[1], f[3], f[4]) if ref):
        return None
    kinds = {verbs[f[2].casefold()] for f in facts}
    if len(kinds) != 1 or (q[2] and q[2].casefold() not in kinds):
        return None
    target = _object_key(q[3]); kind = q[1].casefold()
    yes, no, names = set(), set(), {}
    for f in facts:
        obj = _object_key(f[1])
        if obj.split()[-1] != kind:
            continue
        names[obj] = _object_name(f[1])
        if _object_key(f[3]) == target:
            yes.add(obj)
        if f[4] and _object_key(f[4]) == target:
            no.add(obj)
    if yes & no:
        return _unknown("functional_match", parts, conflict=True)
    if len(yes) != 1:
        return _unknown("functional_match", parts)
    return _supported("functional_match", names[next(iter(yes))], parts)


_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()


def _weekday_offset(text):
    m = re.fullmatch(r"(?:a|the) " + _ENTITY + r" is due (" + _NUMBER +
                     r") days? (after|before) (" + "|".join(_WEEKDAYS) +
                     r")\.\s*which day is it due\s*\?+", text, re.I)
    if not m:
        return None
    offset = _number(m[1].casefold())
    if m[2].casefold() == "before":
        offset = -offset
    return _supported("weekday_offset", _WEEKDAYS[(_WEEKDAYS.index(m[3].casefold()) + offset) % 7].capitalize(),
                      [text.split(".")[0]])


def solve(question):
    """Select only a fully understood, finite question grammar.

    Unknown/freeform prompts fall through to existing reference/model paths.
    A recognized problem with insufficient or contradictory premises abstains.
    The explicit evidence trace is available for independent evaluation.
    """
    if not isinstance(question,str) or not 1<=len(question)<=2000:
        return None
    text=" ".join(question.strip().split())
    if len(re.split(r"[.;]+",text)) > 34:
        return None  # bounded premise count, even on short inputs
    paths = (_ordering,_containment,_counting,_sequence,_state,_deduce,_literal,_ownership,_constraints,_propositional,_requirement_match,
             _quantity_change,_functional_match,_weekday_offset)
    # Neural routing is advisory only. Every existing parser remains available,
    # and no score can turn an unsupported conclusion into evidence.
    from .model.pathway_routing import suggest
    preferred = suggest(text)
    first = next((path for path in paths if path.__name__ == "_"+str(preferred)), None)
    ordered = (first, *(path for path in paths if path is not first)) if first else paths
    recognized = []
    for path in ordered:
        result = path(text)
        if result is not None:
            recognized.append(result)
    if not recognized:
        return None
    # Similarity activates candidates, not truth. The lightweight parsers
    # all operate on the same bounded prompt. Agreement is not independent
    # corroboration; a conflicting competing branch is a reason to abstain.
    if len({(r.status, r.answer) for r in recognized}) > 1:
        evidence = tuple(dict.fromkeys(item for r in recognized for item in r.evidence))
        return _unknown("path_disagreement", evidence)
    return recognized[0]
