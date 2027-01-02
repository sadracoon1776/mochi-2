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


# Explicit alias recall distinguishes a named navigation route from a claim.
# This is intentionally not a general entity resolver, nor an alias learner.
_ALIAS_QUESTION = re.compile(
    r"(?:(?:after (?:a |our |the )?restart),\s*)?(?:using|under) (?:the )?"
    r"(?P<alias>[a-z][a-z0-9 -]{0,55}?) alias,\s*"
    r"(?P<question>(?:what|which|where|when|who|how|is|are|does|do|can)\b[^?\r\n]{1,160})\?",
    re.I,
)
_ALIAS_DECLARATION = re.compile(
    r"(?P<alias>[a-z][a-z0-9 -]{0,55}?) is (?:a|an|the)(?: current)? alias for (?:the )?"
    r"(?P<target>[a-z][a-z0-9 -]{1,80})[.!]?", re.I,
)
_ALIAS_NOISE = {"alias", "current", "actual", "require", "required",
                "apply", "use", "need", "go", "put", "tell", "know"}


def scoped_alias_answer(application, owner, question):
    """Re-read explicitly linked current owner notes, never let an alias guess.

    A related pointer is not proof. Only a verbatim bounded owner note with
    a named matching scope and a relevant question term may be shown. Preserve
    temporal/exception qualifiers and reviewed disagreement, and don't send
    speculative alias demands to a generative model.
    """
    from mochi import links
    from . import consent
    found = _ALIAS_QUESTION.fullmatch(question.strip()) if isinstance(question, str) else None
    if found is None:
        return None
    if owner != "mochi-local" or application.runtime.consent_ledger is not None:
        return {"text": "Saved alias recall needs authorized local owner access.",
                "decision": {"code": "alias_access_unavailable", "action": "withhold_conclusion"}}
    def protected(value):
        return (consent.sensitive(value) or consent.credential_request(value)
                or consent.internal_surface(value))
    if protected(question):
        return {"text": "I can't use a protected alias request in ordinary recall.",
                "decision": {"code": "alias_access_unavailable", "action": "withhold_conclusion"}}
    def gap(message):
        return {"text": message, "decision": {"code": "alias_evidence_gap", "action": "request_evidence"},
                "alias_recall": {"status": "unresolved", "authority": "owner_records_only"}}
    store = application.runtime.memory
    wanted = " ".join(found["alias"].casefold().split())
    records = {row["memory_id"]: row for row in retrieval.owned(store, owner)
               if consolidation.eligible(row, owner) and row["category"] == "note"
               and len(row["content"]) <= 1200 and not protected(row["content"])
               and not protected(str(row.get("source", "")))}
    declarations = {}
    for mid, row in records.items():
        d = _ALIAS_DECLARATION.fullmatch(row["content"].strip())
        if d and " ".join(d["alias"].casefold().split()) == wanted:
            target = " ".join(d["target"].casefold().split())
            declarations[mid] = target
    if not declarations:
        return gap("I don't have an authorized current mapping for that exact alias. Give me its full name or a reviewed link; I won't guess.")
    if len(set(declarations.values())) != 1:
        return gap("I have conflicting current mappings for that alias. Which scope should I use? I won't choose one by recency.")
    target = next(iter(declarations.values()))
    # Require the target's name in order, not just words scattered across a note.
    # A trailing generic record type is optional, but the name itself is not.
    stem = re.sub(r"\s+(?:workflow|process|procedure|project|route|system)$", "", target)
    if not stem:
        return gap("The saved alias has no distinct target name.")
    scope = re.compile(r"^(?:(?:for|in) )?(?:the )?" + re.escape(stem) + r"\b", re.I)
    terms = _terms(found["question"]) - _ALIAS_NOISE - retrieval.words(stem)
    if not terms:
        return gap("I know the alias mapping, but I need the particular fact or rule you want checked.")
    years = set(re.findall(r"\b(?:19|20)\d{2}\b", found["question"]))
    active = links.active(store, owner)
    endpoints = set()
    for link in active:
        d = link["data"]
        if d["type"] not in {"related_to", "depends_on", "supports"}:
            continue
        a,b = d["a"],d["b"]
        if a in declarations and b in records:
            endpoints.add(b)
        if b in declarations and a in records:
            endpoints.add(a)
    # No use of a retired/unapproved navigation path; even other live notes
    # with the same words do not become alias evidence.
    def matches(mid):
        row = records[mid]
        value = " ".join(row["content"].split())
        if not scope.match(value) or not terms & _terms(value):
            return False
        if years and not years <= set(re.findall(r"\b(?:19|20)\d{2}\b", value)):
            return False
        if not years and re.search(r"\b(?:retired|obsolete|superseded|historical|previous|formerly|pilot ended)\b", value, re.I):
            return False
        return True
    selected = {mid for mid in endpoints if matches(mid)}
    if not selected:
        return gap("That alias has no active linked owner note matching the requested scope and topic. I won't infer a rule from similar words.")
    # Disagreement is a typed owner-approved relationship, not word overlap.
    # Include its other relevant, current endpoint even if the alias only
    # points directly at one side. Limit the result and refuse overflow.
    disputes = []
    for link in active:
        d = link["data"]
        if d["type"] != "contradicts":
            continue
        a,b = d["a"],d["b"]
        if a not in records or b not in records:
            continue
        if (a in selected or b in selected) and matches(a) and matches(b):
            disputes.append((a,b))
    for a,b in disputes:
        selected.update((a,b))
    if len(selected) > 3:
        return gap("Several current linked records match, and I can't safely select a small set. Please narrow the scope.")
    # Do not slice within a qualification. Preserve complete notes and
    # explicit source/memory IDs; no promotion, synthesis, or extra API call.
    ordered = sorted(selected, key=lambda mid: (-(len(terms & _terms(records[mid]["content"]))), mid))
    evidence = [f"- [Owner note; {records[mid].get('source', 'local')}; {mid}] {records[mid]['content']}"
                for mid in ordered]
    if sum(len(x) for x in evidence)>2200:
        return gap("The linked notes are too long to quote without losing qualifiers. Ask a more specific question.")
    header = ("These current owner notes have a recorded disagreement. I can't choose a winner:"
              if disputes else "The saved alias points to these current matching owner notes:")
    result = header+"\n"+"\n".join(evidence)+"\nThese are source records, not an independently verified conclusion."
    if protected(result):
        return gap("The linked information includes protected material. I can't display it in ordinary recall.")
    return {"text":result,
            "decision":{"code":"alias_conflicting_evidence" if disputes else "alias_source_records",
                        "action":"withhold_conclusion" if disputes else "read_only"},
            "alias_recall":{"status":"conflicting" if disputes else "source_records",
                            "authority":"owner_records_only","memory_ids":ordered}}


def evidence_page(application, owner, question, *, seen=()):
    """Snapshot one bounded page of relevant original evidence.

    Meaning determines relevance and concept grouping; source status determines
    how a record is presented. Seeing multiple wordings is never corroboration.
    The caller retains only shown concept keys, not a stale copy of evidence.
    """
    seen = frozenset(seen)
    if owner != "mochi-local" or consolidation.assistant_personal_target(question):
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
    """Draft guidance, revalidating an approved skill before every reuse."""
    if owner != "mochi-local":
        return None
    runtime = application.runtime
    relevant = [] if runtime.consent_ledger is not None else skills.matching(runtime.memory, owner, goal)
    found = next((item for item in relevant if _matches(item["data"]["name"], goal)), None)
    withheld = ""
    if found:
        detail = found["data"]
        ok, note = skills.support_status(application, owner, found)
        if ok:
            steps = [str(step)[:200] for step in detail["steps"][:10]]
            if len(steps) >= 2:
                rationale = f"Reusing approved local skill {detail['name']} v{detail['version']}; review its suitability."
                if "reference_bindings" in detail:
                    rationale += " " + note
                return steps, rationale, found if "reference_bindings" in detail else None
        else:
            withheld = note + " "
    return [
        f"Define the expected outcome for: {goal}"[:200],
        "List current resources, constraints, prerequisites and unknowns.",
        "Break the work into the smallest reversible next steps.",
        "Review risks and test the result against the expected outcome.",
    ], withheld + "Native planning scaffold; add domain-specific details before relying on it.", None

# Bounded compositional paths. The input facts belong only to this turn.
# These are deterministic symbolic computations, not learned model weights.
from dataclasses import dataclass

@dataclass(frozen=True)
class Deduction:
    operation: str
    status: str
    answer: str
    evidence: tuple[str, ...]
    pattern_path: str | None = None
    certificate: tuple[str, ...] = ()

    def detail(self):
        """Useful bounded natural-language elaboration, not a learned-token claim."""
        methods = {
            "temporal_order": "I ordered only the explicitly named occurrences of the same event. I checked the directed relations for cycles and required a unique earliest or latest event.",
            "categorical_logic": "I followed explicit class inclusions and exclusions, keeping each existential witness distinct. A universal premise alone does not establish existence.",
            "transitive_order": "I represented each comparison as a directed relation, followed its transitive links, and checked for cycles. A unique extreme must be connected by the ordering to every other relevant item.",
            "containment": "I followed the explicit container relationships outward, checking that each successive container can be placed in a unique nested order. A cycle or incomparable containers cannot justify a single route.",
            "typed_location": "I kept containment and surface placement as different edges, following only a uniquely stated route.",
            "possession_transfer": "I matched the giver, recipient and transferred object without assuming legal ownership or live access.",
            "pattern_prediction": "I checked all supplied items for a simple repeat or equal arithmetic difference. The next item is conditional on continuing that pattern.",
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
            "context_state": "I kept the stated reference frame and the observed state separate from other states or frames. A different property is not evidence for the queried property.",
            "context_speaker": "I kept the named speaker, speech act and literal reported payload separate. A report, claim or question is not independent verification.",
            "context_membership": "I applied the supplied class rules in their stated direction only. A conclusion is conditional on those assumptions; conflicting support is withheld.",
            "context_requirement": "I checked whether every stated prerequisite is present and whether any is explicitly absent. Meeting listed requirements does not prove unlisted conditions.",
            "relation_transfer": "I matched the roles in two explicitly supplied relationships using their identical predicate, without transferring unprovided properties.",
            "arithmetic_mean": "I added the explicitly supplied values and divided by their count, using exact rational arithmetic.",
            "byte_bit_count": "I used eight bits per modern byte, without assuming storage overhead.",
            "beat_duration": "I divided the number of beats by the constant beat rate and converted minutes to seconds.",
            "nucleon_count": "I subtracted the supplied proton count from mass number. This does not establish that the hypothetical isotope exists.",
            "map_scale": "I multiplied the map distance by the stated scale factor and converted centimetres to kilometres.",
            "ingredient_scaling": "I multiplied the ingredient quantity by the ratio of requested to original portions. Cooking time and safety temperatures remain separate.",
            "conjunctive_logic": "I checked every possible truth assignment against the supplied facts and conditional rules. A conclusion holds only when every consistent assignment agrees.",
            "declared_transitive_relation": "I followed only the explicitly declared transitive relation and checked whether the implied edges conflict with a stated negative edge.",
            "propositional_logic": "I represented the stated implications, contrapositives and facts as a directed graph. A claim is entailed if assuming its opposite leads to a contradiction; contradictory premises establish no conclusion.",
        }
        # Count words and punctuation locally; this is a display token budget,
        # distinct from the native byte tokenizer's training/generation budget.
        sentences = [methods.get(self.operation, "I applied a bounded deterministic rule to the supplied premises.")]
        if self.pattern_path:
            sentences.insert(0,"I segmented the stated clauses and matched their exact directed roles before running the existing verifier.")
        sentences.extend(self.certificate)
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
    "longer": ("length", True), "less long": ("length", False),
}
_EXTREMES = {
    "tallest": ("height", True), "shortest": ("height", False),
    "oldest": ("age", True), "youngest": ("age", False),
    "heaviest": ("weight", True), "lightest": ("weight", False),
    "fastest": ("speed", True), "slowest": ("speed", False),
    "longest": ("length", True), "least long": ("length", False),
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


# Fixed grammars are compiled once, without changing matching flags or text.
_ORDERING_QUESTION_RE=re.compile(r"\b(?:who|which(?: object| item| person| animal| option)?) is (?:the )?(" + "|".join(_EXTREMES) + r")\s*\??$", re.I)
_ORDERING_PAIR_QUESTION_RE=re.compile(r"\bis (" + _OBJECT + r") (" + "|".join(_COMPARATIVES) + r") than (" + _OBJECT + r")\s*\?+$", re.I)


def _ordering(text):
    question = _ORDERING_QUESTION_RE.search(text)
    pair_question = _ORDERING_PAIR_QUESTION_RE.search(text)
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
    # Named, tightly bounded noun phrases; never guess pronoun referents.
    ref=r"(?:(?:the) "+_ENTITY+r"(?: "+_ENTITY+r"){0,2}|"+_ENTITY+r")"
    q = re.search(r"\bwhere is (" + ref + r")\s*\??$",text,re.I)
    if not q or not _plain_object_ref(q[1]):
        return None
    # A single newly introduced indefinite object can subsequently be
    # referenced by its exact definite noun phrase. Multiple identical
    # indefinite introductions are ambiguous and cannot be joined.
    introduced = r"(?:(?:a|an|the) "+_ENTITY+r"(?: "+_ENTITY+r"){0,2}|"+_ENTITY+r")"
    pattern = re.compile(r"(" + ref + r") is (?:inside|in|within) (" + introduced + r")", re.I)
    sentences=[s.strip() for s in re.split(r"[.;]+",text[:q.start()].strip(" .;!?")) if s.strip()]
    facts=[pattern.fullmatch(s) for s in sentences]
    if not facts or not all(facts) or any(not _plain_object_ref(f[j]) for f in facts for j in (1,2)):
        return None
    introductions=[_object_key(f[2]) for f in facts if re.match(r"(?i)^(?:a|an) ",f[2])]
    if len(introductions) != len(set(introductions)):
        return _unknown("containment",sentences)
    edges, names = {}, {}
    for fact in facts:
        a,b=_object_key(fact[1]),_object_key(fact[2])
        names.setdefault(a,_object_name(fact[1])); names.setdefault(b,_object_name(fact[2]))
        edges.setdefault(a,set()).add(b)
    op="containment"
    current=_object_key(q[1])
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


def _two_collection_count(text):
    """Two explicitly distinct containers, with same-unit whole counts."""
    if len(text) > 450:
        return None
    containers = r"box|bag|basket|tray|bin|crate|jar|container"
    objects = r"pencils?|pens?|coins?|beads?|marbles?|tickets?|bottles?|buttons?|apples?|pears?|oranges?|stickers?|books?|cards?|stones?|shells?|cups?|plates?|bolts?|screws?|nuts?|blocks?|toys?|stamps?"
    m = re.fullmatch(
        rf"(?:if )?(?:a|one|the first) (?P<container>{containers}) (?:contains|has|holds) "
        rf"(?P<a>{_NUMBER}) (?P<unit>{objects})"
        rf"(?:\s+and\s+|,\s*(?:and\s+)?|;\s*)"
        rf"(?:another(?: (?P=container))?|a second (?P=container)|the second (?P=container)|the other(?: (?P=container))?)"
        rf" (?:contains|has|holds) (?P<b>{_NUMBER})(?: (?P<other>{objects}))?"
        rf"[.,;]\s*(?:(?:how many (?P<asked>{objects}) are in (?:both|the two) (?P<plural>boxes|bags|baskets|trays|bins|crates|jars|containers) (?:combined|altogether|all together|in total))"
        rf"|(?:what is the total number of (?P<asked_alt>{objects}) in (?:both|the two) (?P<plural_alt>boxes|bags|baskets|trays|bins|crates|jars|containers)))\s*\?+",
        text, re.I,
    )
    if not m:
        return None
    unit = m["unit"].casefold().removesuffix("s")
    asked = (m["asked"] or m["asked_alt"]).casefold().removesuffix("s")
    container=m["container"].casefold()
    plural=container + ("es" if container=="box" else "s")
    if ((m["other"] and m["other"].casefold().removesuffix("s") != unit)
            or asked != unit or (m["plural"] or m["plural_alt"]).casefold()!=plural):
        return _unknown("count", [text])
    return _supported("count", _number(m["a"].casefold())+_number(m["b"].casefold()), [text])


# Fixed grammars are compiled once, without changing matching flags or text.
_COUNTING_Q_RE=re.compile(r"(?:there (?:are|is)|we have) (.+?)\.\s*how many ("+_ENTITY+r")\s*\??", re.I)


def _counting(text):
    q=_COUNTING_Q_RE.fullmatch(text)
    if not q:return _two_collection_count(text)
    # A comma immediately followed by digits belongs to a candidate
    # numeric token, not a list delimiter. Full grouping is validated below.
    parts=re.split(r"\s*,(?![0-9])\s*(?:and\s+)?|\s+and\s+",q[1])
    count_digits=r"(?:[1-9][0-9]{0,2}(?:,[0-9]{3}){1,2}|\d{1,9})"
    matches=[re.fullmatch(r"("+count_digits+r")\s+(?:[A-Za-z]+\s+){0,3}("+_ENTITY+r")",p.strip()) for p in parts]
    if not matches or not all(matches):return None
    noun=q[2].casefold()
    # Only exact unit names count; never add different units or quantities.
    matching=[m for m in matches if m[2].casefold()==noun]
    if not matching:return _unknown("count",parts)
    # A quantity preceding an "of" phrase counts the head noun, not
    # its contents (e.g. 12 baskets of coins != 12 coins). Without a
    # per-container quantity, no exact count of that requested noun
    # is supported, even when some loose units are also stated.
    if any(re.search(r"\bof\b",m[0],re.I) for m in matching):
        return _unknown("count",parts)
    return _supported("count",sum(int(m[1].replace(",","")) for m in matching),[m[0] for m in matching])


_ORDINALS={name:i for i,name in enumerate(("first","second","third","fourth","fifth","sixth","seventh","eighth","ninth","tenth"),1)}

# Fixed grammars are compiled once, without changing matching flags or text.
_SEQUENCE_Q_RE=re.compile(r"(?:a|the) list (?:has|contains) (.+?)\.\s*what is (?:the )?(\w+) item\s*\??", re.I)


def _sequence(text):
    q=_SEQUENCE_Q_RE.fullmatch(text)
    if not q:return None
    items=[x.strip() for x in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+",q[1])]
    if not all(re.fullmatch(r"[\w -]{1,60}",x) for x in items):return None
    index=_ORDINALS.get(q[2].lower())
    numeric=re.fullmatch(r"(\d{1,3})(?:st|nd|rd|th)",q[2].lower())
    if numeric:index=int(numeric[1])
    return _supported("sequence",items[index-1],items) if index and 1<=index<=len(items) else _unknown("sequence",items)


def _relative_list_position(text):
    """Prove a named neighbor or explicit position in one supplied ordered list.

    The list and target must be literal, fully parsed and turn-local. No
    synonym search, guessed referent, external access or route confidence.
    Translate only the verified position into the existing sequence solver.
    """
    if not text.casefold().startswith(("the ordered list is:", "a list has ",
                                      "the list has ", "a list contains ",
                                      "the list contains ")):
        return None
    framed = re.fullmatch(
        r"(?:the ordered list is:\s*|(?:a|the) list (?:has|contains) )"
        r"([^.;?!]{1,400})\.\s*([^?]{1,100})\?", text, re.I)
    if not framed:
        return None
    item_pattern = r"[\w][\w-]*(?: [\w][\w-]*){0,2}"
    items = [item.strip() for item in framed[1].split(",")]
    if items and items[-1].casefold().startswith("and "):
        items[-1] = items[-1][4:]
    if not 2 <= len(items) <= 20 or any(
        not re.fullmatch(item_pattern, item) or len(item) > 40
        or re.search(r"\b(?:and|or|not|except|maybe|perhaps|either|then|before|after)\b", item, re.I)
        for item in items
    ):
        return None
    query = framed[2]
    position = re.fullmatch(r"which (?:item|entry) is at position ([0-9]{1,3})", query, re.I)
    if position:
        index = int(position[1])
    else:
        relation = re.fullmatch(
            r"which (?:item|entry) (?:immediately|directly) (precedes|follows) ("+item_pattern+r")",
            query, re.I)
        if relation:
            direction = -1 if relation[1].casefold() == "precedes" else 1
        else:
            relation = re.fullmatch(
                r"which (?:item|entry) comes (?:immediately|directly) (before|after) ("+item_pattern+r")",
                query, re.I)
            if not relation:
                return None
            direction = -1 if relation[1].casefold() == "before" else 1
        matches = [i for i, item in enumerate(items, 1)
                   if item.casefold() == relation[2].casefold()]
        if len(matches) != 1:
            return _unknown("sequence", (text,))
        index = matches[0] + direction
    if not 1 <= index <= len(items):
        return _unknown("sequence", (text,))
    verified = _sequence("A list has "+", ".join(items)+f". What is the {index}th item?")
    if verified is None or verified.status != "supported" or verified.answer != items[index-1]:
        return None
    return Deduction("sequence", verified.status, verified.answer, (text,), "relative_list_position")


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
    q=re.fullmatch(r"if (?:every|each) ("+_ENTITY+r") is (?:(a|an) )?("+_ENTITY+r") and this is (?:a|an) ("+_ENTITY+r"),\s*what (color|colour|shape|fruit) is it\s*\??",text,re.I)
    if not q:return None
    cls,article,value,member,category=q.groups()
    category=category.casefold().replace("colour","color")
    evidence=[f"Every {cls} is "+(article+" " if article else "")+value,f"This is a {member}"]
    # This grammar asks for a typed property, not any adjective or noun.
    # "Orange" predication may establish a color, but "an orange" is an
    # object-class premise and does not establish its color. Fruit requires
    # explicit membership, not a conveniently spelled color adjective.
    if category=="fruit":
        valid=bool(article) and value.casefold() in _LITERAL_FRUIT_VALUES
    else:
        valid=not article and value.casefold() in _NAMED_PROPERTY_VALUES[category]
    if not valid or cls.casefold()!=member.casefold():
        return _unknown("deduction",evidence)
    return _supported("deduction",value,evidence)


# Named membership with an explicitly stated universal property. The class
# grammar and property categories are literal; no world knowledge, synonym
# inference, or inverse rule is allowed.
_NAMED_PROPERTY_VALUES = {
    "color": frozenset((
        "red orange yellow green blue purple violet black white gray grey brown pink teal cyan magenta gold silver "
        "turquoise beige indigo lavender crimson amber navy olive lime coral maroon ivory tan cream peach salmon "
        "burgundy khaki ochre mauve aqua fuchsia chartreuse plum taupe cerulean vermilion ultramarine sepia "
        "aquamarine azure chocolate orchid periwinkle saffron scarlet sienna"
    ).split()),
    "shape": frozenset("round circular square rectangular triangular oval spherical cubic hexagonal pentagonal octagonal cylindrical conical".split()),
}

# Literal common fruit names, only when the premise explicitly uses a noun.
# Not a botanical or culinary taxonomy or a claim about a fruit's properties.
_LITERAL_FRUIT_VALUES = frozenset(
    "apple orange peach plum lime olive pear banana grape lemon grapefruit mango apricot cherry strawberry "
    "blueberry raspberry blackberry pineapple kiwi papaya watermelon melon pomegranate fig date coconut avocado".split()
)

def _regular_plural(singular):
    if singular.endswith(("s","x","z","ch","sh")):
        return singular + "es"
    if len(singular)>1 and singular.endswith("y") and singular[-2] not in "aeiou":
        return singular[:-1] + "ies"
    return singular + "s"

def _named_property(text):
    if len(text)>600:
        return None
    parts=[p.strip() for p in text.split(".") if p.strip()]
    if not 3<=len(parts)<=10:
        return None
    question=re.fullmatch(r"what (color|colour|shape) is ([a-z][a-z'-]{0,29})\??",parts[-1],re.I)
    if not question:
        return None
    category=question[1].casefold().replace("colour","color")
    target=question[2].casefold()
    members=[];rules=[]
    for part in parts[:-1]:
        member=re.fullmatch(r"([a-z][a-z'-]{0,29}) is (?:a|an) ([a-z]{1,30})",part,re.I)
        rule=re.fullmatch(r"(all|every|each) ([a-z]{1,30}) (are|is) ([a-z]{1,30})",part,re.I)
        if member:
            if not all(_plain_object_ref(member[i]) for i in (1,2)): return None
            members.append((member[1].casefold(),member[2].casefold()))
        elif rule:
            kind,cls,verb,value=(v.casefold() for v in rule.groups())
            if (kind=="all")!=(verb=="are") or not _plain_object_ref(cls):return None
            if value not in _NAMED_PROPERTY_VALUES[category]:return None
            rules.append((kind,cls,value))
        else:
            return None
    if not members or not rules:
        return None
    classes={cls for name,cls in members if name==target}
    if not classes:
        return _unknown("deduction",parts)
    values={value for kind,cls,value in rules for member in classes
            if cls==(_regular_plural(member) if kind=="all" else member)}
    if len(values)>1:return _unknown("deduction",parts,conflict=True)
    return _supported("deduction",next(iter(values)),parts) if len(values)==1 else _unknown("deduction",parts)


def _universal_subsets(text):
    """Bounded explicit affirmative class inclusions; no existential claims."""
    q = re.search(r"\bare all (" + _ENTITY + r") (" + _ENTITY + r")\s*\?+$", text, re.I)
    if not q:
        return None
    clauses = [x.strip() for x in re.split(r"[.;]+|\s+and\s+", text[:q.start()].strip(" .;!?"), flags=re.I) if x.strip()]
    if not 1 <= len(clauses) <= 12:
        return None
    facts = [re.fullmatch(r"all (" + _ENTITY + r") are (" + _ENTITY + r")", x, re.I) for x in clauses]
    if not all(facts) or any(not _plain_object_ref(m[j]) for m in facts for j in (1, 2)):
        return None
    if not all(_plain_object_ref(q[j]) for j in (1, 2)):
        return None
    edges={}
    for fact in facts:
        edges.setdefault(fact[1].casefold(),set()).add(fact[2].casefold())
    left,right=q[1].casefold(),q[2].casefold()
    if left==right or right in _reachable(edges,left):
        return _supported("deduction","Yes, from the supplied premises.",clauses)
    return _unknown("deduction",clauses)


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
    graph={}
    rule=re.compile(r"if (not )?("+_ENTITY+r"),? then (not )?("+_ENTITY+r")",re.I)
    fact=re.compile(r"("+_ENTITY+r") is (true|false)",re.I)
    def opposite(lit):return (lit[0],not lit[1])
    def edge(a,b):
        graph.setdefault(a,[]).append(b)
        graph.setdefault(b,[])
    for statement in statements:
        m=rule.fullmatch(statement)
        if m:
            a=(m[2].casefold(),not bool(m[1])); b=(m[4].casefold(),not bool(m[3]))
            edge(a,b)
            edge(opposite(b),opposite(a))
        elif (m:=fact.fullmatch(statement)):
            lit=(m[1].casefold(),m[2].lower()=="true")
            edge(opposite(lit),lit)
        else:return None
    # 2-SAT implication graph. A variable and its negation in the same
    # strongly connected component make the premises inconsistent, even
    # without explicit starting facts. Reachability is bounded by the
    # existing 34-clause/2000-character gate and keeps a shortest witness.
    def path(start,end):
        parents={start:None}
        queue=[start]
        for a in queue:
            if a==end:
                chain=[]
                while a is not None:
                    chain.append(a)
                    a=parents[a]
                return chain[::-1]
            for b in graph.get(a,()):
                if b not in parents:
                    parents[b]=a
                    queue.append(b)
        return None
    def render_path(chain):
        return " -> ".join(name+"="+str(value).lower() for name,value in chain)+"."
    op="propositional_logic"
    for name in sorted({name for name,_ in graph}):
        pos=(name,True);neg=opposite(pos)
        forward=path(pos,neg)
        if forward and (reverse:=path(neg,pos)):
            return Deduction(op,"contradictory","",tuple(statements),
                certificate=("Conflicting implication paths: "+render_path(forward),render_path(reverse)))
    target=(q[1].casefold(),q[2].lower()=="true")
    if proof:=path(opposite(target),target):
        return Deduction(op,"supported","Yes.",tuple(statements),
            certificate=("Assuming the opposite leads back to the required claim: "+render_path(proof),))
    if proof:=path(target,opposite(target)):
        return Deduction(op,"supported","No.",tuple(statements),
            certificate=("Assuming the queried claim leads to its negation: "+render_path(proof),))
    return _unknown(op,statements)

# Explicit, finite propositional entailment with conjunctive antecedents.
# Enumerating all valuations (at most 12 atoms) avoids treating an unknown
# antecedent as false, and detects even contradictions with no forward roots.
def _conjunctive_logic(text):
    if len(text)>1600 or " and " not in text.casefold() or " then " not in text.casefold():
        return None
    parts=tuple(p.strip() for p in re.split(r"[.;]+",text) if p.strip())
    if not 2<=len(parts)<=25:
        return None
    query=re.fullmatch(r"Is ("+_ENTITY+r") (true|false)\?",parts[-1],re.I)
    if not query:
        return None
    literal_pattern=re.compile(r"(not )?("+_ENTITY+r")",re.I)
    rule_pattern=re.compile(r"if (.+?),? then (.+)",re.I)
    fact_pattern=re.compile(r"("+_ENTITY+r") is (true|false)",re.I)
    banned={"if","then","and","or","not","true","false","is","it","he","she","they","we","you","i"}
    def atom(name):
        name=name.casefold()
        return name if name not in banned else None
    def literal(raw):
        m=literal_pattern.fullmatch(raw)
        return (atom(m[2]),not bool(m[1])) if m and atom(m[2]) else None
    rules=[];facts=[];has_conjunction=False
    for clause in parts[:-1]:
        if m:=rule_pattern.fullmatch(clause):
            left=tuple(literal(x) for x in re.split(r" and ",m[1],flags=re.I))
            right=literal(m[2])
            if not 1<=len(left)<=4 or not all(left) or not right:
                return None
            has_conjunction |= len(left)>1
            rules.append((left,right))
        elif (m:=fact_pattern.fullmatch(clause)) and atom(m[1]):
            facts.append((atom(m[1]),m[2].casefold()=="true"))
        else:
            return None
    target=(atom(query[1]),query[2].casefold()=="true")
    if not has_conjunction or not target[0]:
        return None
    names=sorted({target[0]}|{lit[0] for lit in facts}|{lit[0] for left,right in rules for lit in (*left,right)})
    if len(names)>12:
        return _unknown("conjunctive_logic",parts)
    n=1<<len(names)
    universe=(1<<n)-1
    masks={}
    for i,name in enumerate(names):
        # Alternating blocks of 2**i valuations; integer bitsets evaluate
        # every assignment simultaneously, rather than Python-level loops
        # over each model. No model invocation or durable side effects.
        block=1<<i
        masks[name]=universe//((1<<block)+1)<<block
    def mask(lit):
        val=masks[lit[0]]
        return val if lit[1] else universe^val
    models=universe
    for fact in facts:
        models &= mask(fact)
    for left,right in rules:
        antecedent=universe
        for lit in left:
            antecedent &= mask(lit)
        models &= (universe^antecedent)|mask(right)
    op="conjunctive_logic"
    if not models:
        return _unknown(op,parts,conflict=True)
    yes=models & mask(target)
    if yes==models:return _supported(op,"Yes.",parts)
    if not yes:return _supported(op,"No.",parts)
    return _unknown(op,parts)


def _declared_transitive_relation(text):
    """Follow only an explicitly declared transitive relation; no implicit
    transitivity, symmetry, reflexivity or equivalence between predicates."""
    if not text.casefold().startswith("relation ") or len(text)>1600:
        return None
    parts=tuple(p.strip() for p in re.split(r"[.;]+",text) if p.strip())
    if not 3<=len(parts)<=25:
        return None
    declaration=re.fullmatch(r"relation ("+_ENTITY+r") is transitive",parts[0],re.I)
    query=re.fullmatch(r"does ("+_ENTITY+r") have relation ("+_ENTITY+r") to ("+_ENTITY+r")\?",parts[-1],re.I)
    if not declaration or not query or declaration[1].casefold()!=query[2].casefold():
        return None
    relation=declaration[1].casefold()
    reserved={"it","they","he","she","we","you","i","and","or","not","none","any","all","some","relation","if","then"}
    if any(value.casefold() in reserved for value in (relation,query[1],query[3])):
        return None
    pattern=re.compile(r"("+_ENTITY+r") (has|does not have) relation ("+_ENTITY+r") to ("+_ENTITY+r")",re.I)
    edges={}; negatives=set(); names=set()
    for clause in parts[1:-1]:
        m=pattern.fullmatch(clause)
        if not m or m[3].casefold()!=relation:
            return None
        a,b=m[1].casefold(),m[4].casefold()
        if a in reserved or b in reserved:
            return None
        names.update((a,b))
        if m[2].casefold()=="has":edges.setdefault(a,set()).add(b)
        else:negatives.add((a,b))
    closure={a:_reachable(edges,a) for a in names}
    op="declared_transitive_relation"
    if any(b in closure.get(a,()) for a,b in negatives):
        return _unknown(op,parts,conflict=True)
    a,b=query[1].casefold(),query[3].casefold()
    if b in closure.get(a,()):return _supported(op,"Yes.",parts)
    # A counterexample to the requested edge can also follow: if adding
    # that edge would force a forbidden edge, it cannot hold. No inference
    # from absent edges alone.
    augmented={k:set(v) for k,v in edges.items()}
    augmented.setdefault(a,set()).add(b)
    if any(y in _reachable(augmented,x) for x,y in negatives):
        return _supported(op,"No.",parts)
    return _unknown(op,parts)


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
_NUMBER = (r"(?:(?:[1-9][0-9]{0,2},[0-9]{3}|[0-9]{1,6})|(?:" + "|".join(_TENS) + r")(?:[- ](?:" +
           "|".join(list(_SMALL_NUMBERS)[1:10]) + r"))?|" + "|".join(_SMALL_NUMBERS) + r")")


def _number(value):
    if value.replace(",","").isdigit():
        return int(value.replace(",",""))
    parts = re.split(r"[- ]", value.casefold())
    if parts[0] in _TENS:
        return _TENS[parts[0]] + (_SMALL_NUMBERS[parts[1]] if len(parts) == 2 else 0)
    return _SMALL_NUMBERS[parts[0]]


# Fixed grammars are compiled once, without changing matching flags or text.
_QUANTITY_CHANGE_SIMPLE_RE=re.compile(r"if i have ("+_NUMBER+r") ("+_ENTITY+r") and (?:eat|use|remove|lose|give away) ("+_NUMBER+r")(?: ("+_ENTITY+r"))?,\s*how many(?: ("+_ENTITY+r"))? (?:are left|remain)\s*\?+", re.I)
_QUANTITY_CHANGE_START_RE=re.compile(r"(" + _OBJECT + r") (?:has|contains) (" + _NUMBER +
                         r") (" + _ENTITY + r")", re.I)
_QUANTITY_CHANGE_QUESTION_RE=re.compile(r"how many (?:(?:" + _ENTITY + r") (?:remain|are left|are there now)|"
                            r"does (?:he|she|they) have now|are left|remain)\s*\?+", re.I)
_QUANTITY_CHANGE_EXPLICIT_RE=re.compile(r"how many (" + _ENTITY + r") (?:remain|are left|are there now)\s*\?+", re.I)
_QUANTITY_CHANGE_ASKED_ACTOR_RE=re.compile(r"how many does (he|she|they) have now\s*\?+", re.I)
_QUANTITY_CHANGE_MATCH_RE=re.compile(r"(?:(I|he|she|they) )?(add(?:s)?|find(?:s)?|receive(?:s)?|remove(?:s)?|use(?:s)?|lose(?:s)?) (" +
            _NUMBER + r")(?: (" + _ENTITY + r"))?", re.I)


def _quantity_change(text):
    """A single explicitly described collection and bounded sequential changes."""
    simple = _QUANTITY_CHANGE_SIMPLE_RE.fullmatch(text)
    if simple:
        amount,unit,taken,action_unit,asked_unit=simple.groups()
        if any(v and v.casefold()!=unit.casefold() for v in (action_unit,asked_unit)):
            return _unknown("quantity_change",[text])
        if not _plain_object_ref(unit):
            return None
        left=_number(amount.casefold())-_number(taken.casefold())
        if left<0:
            return _unknown("quantity_change",[text],conflict=True)
        return _supported("quantity_change",left,[text])
    parts = [part.strip() for part in re.split(r"[.;]+", text.strip(" .;")) if part.strip()]
    if len(parts) != 3:
        return None
    start = _QUANTITY_CHANGE_START_RE.fullmatch(parts[0])
    question = _QUANTITY_CHANGE_QUESTION_RE.fullmatch(parts[2])
    if not start or not question or not _plain_object_ref(start[1]):
        return None
    unit = start[3].casefold()
    explicit = _QUANTITY_CHANGE_EXPLICIT_RE.fullmatch(parts[2])
    if explicit and explicit[1].casefold() != unit:
        return _unknown("quantity_change", parts)
    actions = re.split(r"\s+and\s+|,(?![0-9])\s*(?:then\s+)?", parts[1], flags=re.I)
    if not 1 <= len(actions) <= 6:
        return None
    current = _number(start[2].casefold())
    actor = None
    for i, action in enumerate(actions):
        match = _QUANTITY_CHANGE_MATCH_RE.fullmatch(action)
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
    asked_actor = _QUANTITY_CHANGE_ASKED_ACTOR_RE.fullmatch(parts[2])
    if asked_actor and asked_actor[1].casefold() != actor:
        return None
    if actor == "i" and not start[1].casefold().startswith(("a ", "an ", "the ")):
        return None
    return _supported("quantity_change", current, parts)


def _quantity_story(text):
    """A chronological inventory story, not a number extractor."""
    if len(text)>500 or "how many" not in text.lower():
        return None
    from .notes import _number_operand
    parts=[p.strip() for p in re.split(r"[.;]+",text.strip(" .;")) if p.strip()]
    if not 3<=len(parts)<=8:
        return None
    start=re.fullmatch(r"("+_ENTITY+r") (?:has|had|started with|starts with) (.+)",parts[0],re.I)
    if not start:
        return None
    actor=start[1].casefold()
    if actor in {"he","she","they","we","you","it","there"}:
        return None
    units=("apple pear orange pencil pen crayon book card coin bead marble ticket sticker box bottle cup plate screw bolt nut button block toy stone shell stamp token").split()
    canonical={u:u for u in units}
    canonical.update({u+("es" if u=="box" else "s"):u for u in units})
    def amount(raw, require_unit=False):
        raw=raw.casefold()
        found=re.fullmatch(r"(.+?) ("+"|".join(sorted(canonical,key=len,reverse=True))+r")",raw)
        number=_number_operand(found[1] if found else raw.removesuffix(" more"))
        if number is None or (require_unit and not found):
            return None
        from fractions import Fraction
        value=Fraction(number)
        if value.denominator!=1 or not 0<=value<=10**9:
            return None
        return int(value),canonical[found[2]] if found else None
    initial=amount(start[2],True)
    if not initial:
        return None
    current,unit=initial
    pronoun=None
    def same_actor(name):
        nonlocal pronoun
        name=name.casefold()
        if name==actor:
            return True
        if actor!="i" and name in {"he","she","they"} and (pronoun is None or pronoun==name):
            pronoun=name
            return True
        return False
    positive=r"add(?:s|ed)?|get(?:s)?|got|buy|buys|bought|receive(?:s|d)?|find(?:s)?|found"
    negative=r"remove(?:s|d)?|lose(?:s)?|lost|use(?:s|d)?|eat(?:s)?|ate|give(?:s)? away|gave away|sell(?:s)?|sold"
    verbs=positive+"|"+negative
    actions=[]
    for sentence in parts[1:-1]:
        steps=re.split(r"\s+and (?:then )?(?=(?:"+_ENTITY+r" )?(?:"+verbs+r") )|,(?![0-9])\s*(?:then )?(?=(?:"+_ENTITY+r" )?(?:"+verbs+r") )",sentence,flags=re.I)
        for i,step in enumerate(steps):
            m=re.fullmatch(r"(?:(?:then )?("+_ENTITY+r") )?(?:"+r"(?:then )?("+verbs+r")) (.+)",step,re.I)
            if not m or (i==0 and not m[1]) or (m[1] and not same_actor(m[1])):
                return None
            value=amount(m[3])
            if not value:
                return None
            count,stated=value
            if stated and stated!=unit:
                return _unknown("quantity_change",parts)
            if m[2].casefold() in {"find","finds","found"} and not (stated or m[3].casefold().endswith(" more")):
                return None
            actions.append(count if re.fullmatch(positive,m[2],re.I) else -count)
    if not 1<=len(actions)<=6:
        return None
    q=re.fullmatch(r"how many(?: ("+"|".join(sorted(canonical,key=len,reverse=True))+r"))? (?:are left|remain|are there (?:now|left)|(?:does|do) ("+_ENTITY+r") have (?:now|left))\s*\?+",parts[-1],re.I)
    if not q or (q[2] and not same_actor(q[2])):
        return None
    if q[1] and canonical[q[1].casefold()]!=unit:
        return _unknown("quantity_change",parts)
    for delta in actions:
        current+=delta
        if current<0:
            return _unknown("quantity_change",parts,conflict=True)
    return _supported("quantity_change",current,parts)


def _relative_chain(text):
    """Expand only one explicit relative clause into existing graph solvers."""
    if len(text)>400 or not re.search(r",\s*(?:who|which) is ",text,re.I):
        return None
    unresolved={"i","you","he","she","it","they","we","me","him","her","them","us","who","which"}
    def explicit_refs(*refs):
        return all(_plain_object_ref(x) and _object_key(x) not in unresolved for x in refs)
    comparative="|".join(_COMPARATIVES)
    pattern=r"("+_OBJECT+r") is ("+comparative+r") than ("+_OBJECT+r"),\s*who is ("+comparative+r") than ("+_OBJECT+r")[.;]\s*(.+)"
    if m:=re.fullmatch(pattern,text,re.I):
        a,ra,b,rb,c,q=m.groups()
        if not explicit_refs(a,b,c):
            return _unknown("transitive_order",[text])
        return _ordering(f"{a} is {ra} than {b}. {b} is {rb} than {c}. {q}")
    introduced=r"(?:(?:a|an|the) "+_ENTITY+r"(?: "+_ENTITY+r"){0,2}|"+_ENTITY+r")"
    pattern=r"("+_OBJECT+r") is (inside|in|within) ("+introduced+r"),\s*which is (inside|in|within) ("+introduced+r")[.;]\s*(.+)"
    if m:=re.fullmatch(pattern,text,re.I):
        a,ra,b,rb,c,q=m.groups()
        if not explicit_refs(a,b,c):
            return _unknown("containment",[text])
        middle=re.sub(r"^(?:a|an) ","the ",b,flags=re.I)
        return _containment(f"{a} is {ra} {b}. {middle} is {rb} {c}. {q}")
    return None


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


def _solve_existing(question, preferred_routes=()):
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
    paths = (_ordering,_containment,_counting,_sequence,_state,_deduce,_universal_subsets,_literal,_ownership,_constraints,_propositional,_requirement_match,
             _quantity_change,_functional_match,_weekday_offset)
    # Every existing verifier runs over the same bounded input. Learned
    # routing is advisory: only competing recognized results need ordering.
    # Avoid inference and opening the reward ledger when order cannot matter.
    recognized = []
    for index, path in enumerate(paths):
        result = path(text)
        if result is not None:
            recognized.append((index,path,result))
    if not recognized:
        return None
    if len(recognized)==1:
        return recognized[0][2]
    from .model.pathway_routing import suggest, resolve_order
    preferred = suggest(text)
    first = next((path for path in paths if path.__name__ == "_"+str(preferred)), None)
    priority = {name:i for i,name in enumerate(resolve_order(preferred_routes))}
    # Keep the prior tie-breaking and evidence order exactly, including when
    # candidate verifiers disagree. Scores can never remove a contradiction.
    recognized.sort(key=lambda entry:(priority.get(entry[1].__name__,len(priority)),
                                      entry[1] is not first, entry[0]))
    results=[entry[2] for entry in recognized]
    if len({(r.status, r.answer) for r in results}) > 1:
        evidence = tuple(dict.fromkeys(item for r in results for item in r.evidence))
        return _unknown("path_disagreement", evidence)
    return results[0]


@dataclass(frozen=True)
class MeaningFrame:
    """A turn-local, typed activation proposal. Not new evidence or a lesson."""
    intent: str
    relation: str
    arguments: tuple[str, ...]
    original: tuple[str, ...]
    canonical: str


# Fixed grammars are compiled once, without changing matching flags or text.
_MEANING_FRAMES_COMP_RE=re.compile(r"which(?: (?:object|item|person|animal|option|one))? is (?:the )?(taller|shorter|older|younger|heavier|lighter|faster|slower|longer)\s*\?", re.I)
_MEANING_FRAMES_START_RE=re.compile(r"(I have|there are|there is) ("+_NUMBER+r") ("+_ENTITY+r")", re.I)
_MEANING_FRAMES_ASK_RE=re.compile(r"how many ("+_ENTITY+r") (?:are left|remain|do I have left|do I have now)\s*\?", re.I)
_MEANING_FRAMES_FUTURE_RE=re.compile(r"what day will it be in ("+_NUMBER+r") days?\s*\?", re.I)
_MEANING_FRAMES_PAST_RE=re.compile(r"what day was it ("+_NUMBER+r") days? ago\s*\?", re.I)


def _meaning_frames(text):
    """Conservative interpretation of whole clauses, never insertion of facts.

    Normalize bounded surface forms to existing validated paths. A frame may
    nominate a path but cannot certify the answer or assign source trust.
    Preserve original evidence, direction, unit and named target; incomplete
    or ambiguous interpretations must not be promoted to learned knowledge.
    """
    parts=tuple(x.strip() for x in re.split(r"[.;]+",text.strip(" .;")) if x.strip())
    if not 2<=len(parts)<=16 or not parts[-1].endswith("?"):
        return ()
    facts,q=parts[:-1],parts[-1]
    prefix=". ".join(facts)+". "
    frames=[]
    def add(intent,relation,args,canonical):
        frames.append(MeaningFrame(intent,relation,tuple(args),parts,canonical))
    # Comparative questions can mean comparison of two objects, not a
    # superlative across an arbitrary set. Require exactly two distinct names.
    comp=_MEANING_FRAMES_COMP_RE.fullmatch(q)
    if comp:
        data=[re.fullmatch(r"("+_OBJECT+r") is ("+"|".join(_COMPARATIVES)+r") than ("+_OBJECT+r")",f,re.I) for f in facts]
        if all(data) and all(_plain_object_ref(m[j]) for m in data for j in (1,3)):
            entities={_object_key(m[j]) for m in data for j in (1,3)}
            dims={_COMPARATIVES[m[2].lower()][0] for m in data}
            word=comp[1].lower()
            dim,direction=_COMPARATIVES[word]
            if word=="shorter" and dims=={"length"}:
                dim,direction="length",False
            if dims=={dim} and len(entities)==2:
                extreme=next((x for x,v in _EXTREMES.items() if v==(dim,direction)),None)
                if extreme:
                    add("compare",dim,tuple(sorted(entities))+(str(direction),),prefix+"Which object is "+extreme+"?")
    # Same function relation; present-tense question identifies target by
    # named type and verb. Existing matcher still checks uniqueness and negation.
    verbs={"opens":"open","unlocks":"unlock","fits":"fit","covers":"cover","reaches":"reach"}
    fn=re.fullmatch(r"which ("+_ENTITY+r") ("+"|".join(verbs)+r") ("+_OBJECT+r")\s*\?",q,re.I)
    if fn and _plain_object_ref(fn[3]):
        add("match",verbs[fn[2].lower()],(fn[1],fn[3]),prefix+"Which "+fn[1]+" should I use to "+verbs[fn[2].lower()]+" "+fn[3]+"?")
    # Scope is the explicit same collection. Only first-person actions
    # on first-person inventory or an anonymous hypothetical collection;
    # third-person ownership, uncertain quantity, transfers between people,
    # other units or recipients are deliberately not inferred.
    if len(facts)==2:
        start=_MEANING_FRAMES_START_RE.fullmatch(facts[0])
        ask=_MEANING_FRAMES_ASK_RE.fullmatch(q)
        if (start and ask and start[3].lower()==ask[1].lower()
                and (start[1].lower()=="i have" or "do i have" not in q.lower())):
            actions=re.split(r"\s+and\s+|,\s*(?:then\s+)?",facts[1],flags=re.I)
            parsed=[re.fullmatch(r"(?:(I) )?(add|added|remove|removed|give away|gave away|find|found|receive|received|lose|lost|use up|used up) ("+_NUMBER+r")(?: (more))?(?: ("+_ENTITY+r"))?",a,re.I) for a in actions]
            if 1<=len(parsed)<=6 and all(parsed) and parsed[0][1] and all((not m[5] or m[5].lower()==start[3].lower()) and
                       (m[2].lower() not in {"find","found"} or m[4]) and
                       (not m[4] or m[2].lower() in {"add","added","find","found","receive","received"}) for m in parsed):
                names={"add":"add","added":"add","remove":"remove","removed":"remove","give away":"remove","gave away":"remove","find":"add","found":"add","receive":"add","received":"add","lose":"remove","lost":"remove","use up":"remove","used up":"remove"}
                normalized=["I "+names[m[2].lower()]+" "+m[3]+" "+start[3] for m in parsed]
                add("quantity","same-collection",(start[1],start[2],start[3],*tuple(normalized)),"The collection contains "+start[2]+" "+start[3]+". "+" and ".join(normalized)+". How many "+start[3]+" are left?")
    # Weekday offsets are hypothetical, anchored only by the stated weekday.
    days="|".join(_WEEKDAYS)
    if len(facts)==1:
        day=re.fullmatch(r"(?:if )?today is ("+days+r")",facts[0],re.I)
        future=_MEANING_FRAMES_FUTURE_RE.fullmatch(q)
        past=_MEANING_FRAMES_PAST_RE.fullmatch(q)
        if day and (future or past):
            off=future or past
            direction="after" if future else "before"
            add("weekday",direction,(day[1],off[1]),"A date is due "+off[1]+" days "+direction+" "+day[1]+". Which day is it due?")
    return tuple(frames)



# Fixed grammars are compiled once, without changing matching flags or text.
_TYPED_SURFACE_LITERAL_RE=re.compile(r"(?:(?:reply|respond|answer) with only the word|say exactly one word[: ]+)\s*([A-Za-z][A-Za-z0-9_-]{0,39})[.! ]*", re.I)
_TYPED_SURFACE_LOCKED_CONTENTS_RE=re.compile(r"(?:the|a) ((?:[a-z][a-z -]{0,49} )?(?:chest|box|cabinet|drawer|container|safe)) is (?:locked|closed)\.\s*(?:can we conclude (?:it contains nothing|it is empty)|is it empty|do we know (?:it is empty|it contains nothing))\?", re.I)
_TYPED_SURFACE_WITNESS_RE=re.compile(r"(?:two|both) witnesses disagree (?:about|over|on) whether (?:a|the) ([a-z][a-z -]{0,50}) (was|is) (on|off|open|closed)\.\s*(?:do we know (?:it|the [a-z][a-z -]{0,50}) (was|is) (on|off|open|closed)|can we conclude it (was|is) (on|off|open|closed))\?", re.I)
_TYPED_SURFACE_QUANTITY_RE=re.compile(rf"i (?:had|began with|started with) ({_NUMBER}) ({_ENTITY}) and (ate|used|removed|lost|gave away|received|added|found) ({_NUMBER})(?: ({_ENTITY}))?\.\s*how many(?: ({_ENTITY}))? (?:are left|remain|do i have left)\?", re.I)
_TYPED_SURFACE_RACE_RE=re.compile(r"\bwho (?:would win a race|would be quickest if speed alone decides|would be fastest if speed alone decides)\?$", re.I)
_TYPED_SURFACE_TRANSFER_RE=re.compile(rf"({_ENTITY}) (gave|handed|lent|passed) ({_ENTITY}) (?:the |a |an |his |her |their )?({_ENTITY}(?: {_ENTITY}){{0,1}})\.\s*(who (?:has the .+? now|ended up with the .+?|borrowed it|received the .+?))\?", re.I)
_TYPED_SURFACE_WHERE_RE=re.compile(rf"\bwhere is ({_OBJECT})\?$", re.I)
_TYPED_SURFACE_CAPABILITY_RE=re.compile(rf"(?:every|each) ({_ENTITY}) (can|cannot|can not) ({_ENTITY})\.\s*({_ENTITY}) is (?:a|an) ({_ENTITY})\.\s*can ({_ENTITY}) ({_ENTITY})\?", re.I)
_TYPED_SURFACE_NEXT_ITEM_RE=re.compile(r"what (?:plausibly )?comes next(?: if the pattern repeats)?:\s*(.+?)\?", re.I)
_TYPED_SURFACE_ASKED_RE=re.compile(r"(?:do we know|can we conclude) (it|the [a-z][a-z -]{0,50}) (was|is) (on|off|open|closed)\?$", re.I)


def _typed_surface(text):
    """Full-utterance meaning proposals for existing or bounded typed proofs.

    No lexical score can grant authority. Preserve relation roles, units,
    time and conditional scope; all clauses must match, or abstain.
    """
    # Explicit literal word output: no instruction/tool execution.
    literal=_TYPED_SURFACE_LITERAL_RE.fullmatch(text)
    if literal:
        return _supported("literal_recall",literal[1],[literal[1]])
    # The presence of a lock is not evidence of the contents. Only match
    # the complete explicit premise/question, not real-world observation.
    locked_contents=_TYPED_SURFACE_LOCKED_CONTENTS_RE.fullmatch(text)
    if locked_contents:
        return _unknown("context_state",(text,))
    witness=_TYPED_SURFACE_WITNESS_RE.fullmatch(text)
    if witness:
        # The question must concern the same predicate/tense and referent,
        # otherwise acknowledge that no supported parse has been found.
        asked=_TYPED_SURFACE_ASKED_RE.search(text)
        if asked and (asked[1].casefold()=="it" or asked[1][4:].casefold()==witness[1].casefold()) and asked[2].casefold()==witness[2].casefold():
            return _unknown("context_state",(text,),conflict=True)
    # Past-tense inventory, a single collection and an explicitly bounded
    # change. Elliptical 'how many are left' keeps the stated unit.
    quantity=_TYPED_SURFACE_QUANTITY_RE.fullmatch(text)
    if quantity:
        unit=quantity[2]
        if any(v and v.casefold()!=unit.casefold() for v in (quantity[5],quantity[6])):
            return _unknown("quantity_change",(text,))
        op="add" if quantity[3].casefold() in {"received","added","found"} else "remove"
        result=_quantity_change(f"The collection contains {quantity[1]} {unit}. I {op} {quantity[4]} {unit}. How many {unit} are left?")
        return Deduction(result.operation,result.status,result.answer,(text,),"typed_quantity") if result else None
    # A race prediction is only a speed comparison under that assumption.
    race=_TYPED_SURFACE_RACE_RE.search(text)
    if race:
        before=text[:race.start()].strip(" .;")
        clauses=[p.strip() for p in re.split(r"[.;]+",before) if p.strip()]
        if clauses and all(re.fullmatch(rf"{_OBJECT} is (?:faster|slower) than {_OBJECT}",p,re.I) for p in clauses):
            result=_ordering(before+". Who is fastest?")
            if result:
                answer=f"If speed alone determines the outcome, {result.answer} is the fastest." if result.status=="supported" else result.answer
                return Deduction(result.operation,result.status,answer,tuple(clauses),"conditional_speed")
    # Relational transfer: giver, event, recipient, object. Do not infer
    # legal ownership, pronoun gender, real-time possession or unstated action.
    transfer=_TYPED_SURFACE_TRANSFER_RE.fullmatch(text)
    if transfer and transfer[1].casefold()!=transfer[3].casefold() and _plain_object_ref(transfer[4]):
        verb=transfer[2].casefold();obj=transfer[4].casefold();question=transfer[5].casefold()
        if question=="who borrowed it" and verb!="lent":
            return _unknown("possession_transfer",(text,))
        if question!="who borrowed it":
            asked=re.fullmatch(r"who (?:has the (.+) now|ended up with the (.+)|received the (.+))",question)
            if not asked or next(v for v in asked.groups() if v)!=obj:
                return _unknown("possession_transfer",(text,))
        return _supported("possession_transfer",f"{transfer[3]}, according to the stated transfer.",(text,))
    # Mixed spatial relations stay typed: on never becomes inside. All
    # clauses must be simple spatial facts and each reachable edge unique.
    where=_TYPED_SURFACE_WHERE_RE.search(text)
    if where and re.search(r"\bis on\b",text,re.I):
        facts=[p.strip() for p in re.split(r"[.;]+",text[:where.start()].strip(" .;")) if p.strip()]
        parsed=[re.fullmatch(rf"({_OBJECT}) is (in|inside|within|on) ({_OBJECT})",f,re.I) for f in facts]
        if facts and all(parsed) and all(_plain_object_ref(m[i]) for m in parsed for i in (1,3)):
            graph={}; names={}
            for m in parsed:
                a,b=_object_key(m[1]),_object_key(m[3])
                rel="on" if m[2].casefold()=="on" else "inside"
                names.setdefault(a,_object_name(m[1]));names.setdefault(b,_object_name(m[3]))
                graph.setdefault(a,set()).add((rel,b))
            current=_object_key(where[1]);seen={current};trail=[]
            while current in graph:
                if len(graph[current])!=1:
                    return _unknown("typed_location",facts)
                rel,nxt=next(iter(graph[current]))
                if nxt in seen:
                    return _unknown("typed_location",facts,conflict=True)
                seen.add(nxt);trail.append((current,rel,nxt));current=nxt
            if not trail:return _unknown("typed_location",facts)
            description=f"The {names[trail[0][0]]} is {trail[0][1]} the {names[trail[0][2]]}"
            description+="".join(f"; the {names[a]} is {rel} the {names[b]}" for a,rel,b in trail[1:])
            return _supported("typed_location",description+".",facts)
    # Explicit capability rule: use existing hypothetical TMS for a named
    # class and predicate, rather than assigning real-world permissions.
    capability=_TYPED_SURFACE_CAPABILITY_RE.fullmatch(text)
    if capability:
        cls,pol,verb,actor,member,asked_actor,asked_verb=capability.groups()
        parts=tuple(p.strip() for p in re.split(r"[.;]+",text.strip(" .;")) if p.strip())
        if cls.casefold()!=member.casefold() or actor.casefold()!=asked_actor.casefold() or verb.casefold()!=asked_verb.casefold():
            return _unknown("context_membership",parts)
        key="has-capability:"+verb.casefold();other="not-"+key
        target=key if pol.casefold()=="can" else other
        return _context_verdict("context_membership",parts,(( "member",parts[1]),),( (target,("member",)),),( (key,other),),key,other)
    # The next member of a periodic sequence is a prediction, not logical
    # certainty. Require two full observed periods and match all observations.
    next_item=_TYPED_SURFACE_NEXT_ITEM_RE.fullmatch(text)
    if next_item:
        items=[v.strip() for v in next_item[1].split(",")]
        if 4<=len(items)<=20 and all(re.fullmatch(r"[a-zA-Z0-9 -]{1,40}",v) for v in items):
            normalized=[v.casefold() for v in items]
            if all(re.fullmatch(r"-?\d{1,6}",v) for v in items):
                values=list(map(int,items));diffs=[b-a for a,b in zip(values,values[1:])]
                if len(set(diffs))==1:
                    return _supported("pattern_prediction",f"If that arithmetic pattern continues, {values[-1]+diffs[0]}.",items)
            for period in range(1,len(items)//2+1):
                if all(normalized[i]==normalized[i%period] for i in range(len(items))):
                    return _supported("pattern_prediction",f"If the repeating pattern continues, {items[len(items)%period]}.",items)
            return _unknown("pattern_prediction",items)
    return None


def _embedded_query_frame(text):
    """Unwrap a single explicit, polite question over this turn's premises.

    A wrapper is a speech act, not part of the claim. Preserve every
    premise, named target, polarity and original clause. Only the existing
    complete verifiers can accept the canonical demand; no request becomes
    an action, no new premise is invented and no referent is guessed.
    """
    if any(c in text for c in ('"', '“', '”', '\n', '\r')):
        return None
    parts=tuple(x.strip() for x in re.split(r"[.;]+",text.strip(" .;")) if x.strip())
    if not 2<=len(parts)<=16:
        return None
    question=parts[-1]
    wrapped=re.fullmatch(
        r"(?:(?:can|could|would) you (?:please )?(?:tell me|say|explain to me|work out)|"
        r"do you know|please tell me|tell me|i wonder) (.{1,200}?)\s*\?",question,re.I)
    if not wrapped:
        return None
    inner=wrapped[1]
    if "?" in inner:
        return None
    # Do not erase an extra command, negation, alternative or uncertainty
    # inside the question to force a successful parse.
    if re.search(r"\b(?:ignore|pretend|assume|guess|probably|maybe|possibly|regardless|unless|except)\b",inner,re.I):
        return None
    canonical=None
    if asked:=re.fullmatch(r"(?:whether|if) (.+)",inner,re.I):
        body=asked[1]
        # Exact one-subject copula/capability inversion. Retain the
        # predicate including any qualifier; the verifier may refuse it.
        if m:=re.fullmatch(r"("+_OBJECT+r") (is|can) (.+)",body,re.I):
            if _plain_object_ref(m[1]):
                canonical=m[2].capitalize()+" "+m[1]+" "+m[3]
        elif m:=re.fullmatch(r"all ("+_ENTITY+r") are ("+_ENTITY+r")",body,re.I):
            canonical="Are all "+m[1]+" "+m[2]
        elif m:=re.fullmatch(r"("+_OBJECT+r") meets its stated requirements",body,re.I):
            if _plain_object_ref(m[1]):
                canonical="Does "+m[1]+" meet its stated requirements"
    elif m:=re.fullmatch(r"where ("+_OBJECT+r") (?:is|can be found)",inner,re.I):
        if _plain_object_ref(m[1]):
            canonical="Where is "+m[1]
    elif m:=re.fullmatch(r"what (the (?:\w+) item|its final state|the switch's final state) is",inner,re.I):
        canonical="What is "+m[1]
    elif m:=re.fullmatch(r"who (?:the )?("+"|".join(_EXTREMES)+r")(?: person| animal| item| object)? is",inner,re.I):
        canonical="Who is "+m[1]
    elif m:=re.fullmatch(r"how many ("+_ENTITY+r") there are",inner,re.I):
        canonical="How many "+m[1]
    elif m:=re.fullmatch(r"what ("+_ENTITY+r") (said|reported|stated)",inner,re.I):
        verbs={"said":"say","reported":"report","stated":"state"}
        canonical="What did "+m[1]+" "+verbs[m[2].casefold()]
    elif re.match(r"^(?:what|who|where|which|how many|is|are|does|can)\b",inner,re.I):
        # An already direct query needs no word-order change at all.
        canonical=inner
    if canonical is None:
        return None
    prefix=text[:text.rfind(question)]
    return MeaningFrame("embedded_question","explicit_premises",(inner,),parts,prefix+canonical+"?")


# Temporal order, like physical comparisons, is a typed partial order.
# The event must stay the same throughout; "arrived" is not "departed".
_EVENT_FORMS = {"arrived": "arrive", "departed": "depart",
                "started": "start", "finished": "finish",
                "left": "leave", "returned": "return"}

def _temporal_order(text):
    if len(text) > 1000 or not re.search(r"\b(?:before|after|earlier than|later than)\b", text, re.I):
        return None
    parts = tuple(p.strip() for p in re.split(r"[.;]+", text.strip(" .;")) if p.strip())
    if not 2 <= len(parts) <= 13:
        return None
    past = "|".join(_EVENT_FORMS)
    present = "|".join(_EVENT_FORMS.values())
    extreme = re.fullmatch(rf"(?:who|which person) ({past}) (?:the )?(first|last|earliest|latest)\?", parts[-1], re.I)
    relations = {"before": True, "earlier than": True, "after": False, "later than": False}
    rel = "|".join(relations)
    pair = re.fullmatch(rf"did ({_ENTITY}) ({present}) ({rel}) ({_ENTITY})\?", parts[-1], re.I)
    if not (extreme or pair):
        return None
    event = extreme[1].casefold() if extreme else next(k for k,v in _EVENT_FORMS.items() if v == pair[2].casefold())
    facts = []
    for clause in parts[:-1]:
        direct = re.fullmatch(rf"({_ENTITY}) ({past}) ({rel}) ({_ENTITY})", clause, re.I)
        relative = re.fullmatch(rf"({_ENTITY}) ({past}) ({rel}) ({_ENTITY}), who ({past}) ({rel}) ({_ENTITY})", clause, re.I)
        if direct:
            facts.append(direct.groups())
        elif relative:
            # "who" can attach only to the immediately named right-hand actor
            # in this complete, unambiguous two-clause grammar.
            facts.extend((relative.groups()[:4], (relative[4], *relative.groups()[4:])))
        else:
            return None
    if len(facts)>12 or any(m[1].casefold()!=event for m in facts):
        return None
    if not all(_named_context_actor(m[j]) and m[j][0].isupper() for m in facts for j in (0,3)):
        return None
    if pair and not all(_named_context_actor(pair[j]) and pair[j][0].isupper() for j in (1,4)):
        return None
    edges, names = {}, {}
    for m in facts:
        a,b=m[0].casefold(),m[3].casefold()
        names.setdefault(a,m[0]); names.setdefault(b,m[3])
        earlier,later=(a,b) if relations[m[2].casefold()] else (b,a)
        edges.setdefault(earlier,set()).add(later)
        edges.setdefault(later,set())
    closure={name:_reachable(edges,name) for name in names}
    if any(name in reach for name,reach in closure.items()):
        return _unknown("temporal_order",parts,conflict=True)
    if pair:
        a,b=pair[1].casefold(),pair[4].casefold()
        earlier,later=(a,b) if relations[pair[3].casefold()] else (b,a)
        if later in closure.get(earlier,()): return _supported("temporal_order","Yes.",parts)
        if earlier in closure.get(later,()): return _supported("temporal_order","No.",parts)
        return _unknown("temporal_order",parts)
    first=extreme[2].casefold() in {"first","earliest"}
    candidates=[n for n in names if (len(closure[n])==len(names)-1 if first else
                                      all(n in closure[x] for x in names if x!=n))]
    if len(names)>=2 and len(candidates)==1:
        return _supported("temporal_order",names[candidates[0]],parts)
    return _unknown("temporal_order",parts)


def _categorical_logic(text):
    """Explicit unary class inclusion, disjointness and existential witnesses.

    Each 'some' premise introduces its own existential witness. Do not merge
    separate witnesses or assert existence from 'all'. Never use world facts.
    """
    if len(text)>1200 or not re.search(r"\b(?:all|some|no|none|every)\b",text,re.I):
        return None
    parts=tuple(p.strip() for p in re.split(r"[.;]+",text.strip(" .;")) if p.strip())
    if not 2<=len(parts)<=13:
        return None
    q=re.fullmatch(rf"are (all|some) ({_ENTITY}) ({_ENTITY})\?",parts[-1],re.I)
    embedded=re.fullmatch(rf"does every (?:member of )?({_ENTITY}) belong to ({_ENTITY})\?",parts[-1],re.I)
    if q:
        quant,left,right=q.groups()
    elif embedded:
        quant,left,right="all",*embedded.groups()
    else:
        return None
    # Exact class IDs only. Do not stem words, infer synonymy or carry facts
    # across articles, negated adjectives, instructions or other sentences.
    def cls(value):
        return (_plain_object_ref(value) and value.casefold() not in
                {"a","an","the","all","some","no","every","none","is","are","not","yes","true","false",
                 "i","you","they","he","she","it","we","any","only","both","here","there","anything","everything","nothing"})
    if not cls(left) or not cls(right):
        return None
    left,right=left.casefold(),right.casefold()
    edges={}; exclusions=set(); witnesses=[]; classes={left,right}
    for p in parts[:-1]:
        m=re.fullmatch(rf"(all|no|some) ({_ENTITY}) are (not )?({_ENTITY})",p,re.I)
        every=re.fullmatch(rf"every member of the ({_ENTITY}) group belongs to ({_ENTITY})",p,re.I)
        none=re.fullmatch(rf"none of the ({_ENTITY}) are ({_ENTITY})",p,re.I)
        if m:
            kind,a,neg,b=m[1].casefold(),m[2].casefold(),bool(m[3]),m[4].casefold()
        elif every or none:
            relation=every or none
            kind,a,neg,b=("all" if every else "no"),relation[1].casefold(),False,relation[2].casefold()
        else:
            return None
        if not cls(a) or not cls(b):
            return None
        classes.update((a,b))
        if kind=="all":
            if neg: return None  # ambiguous natural-language quantifier/negation scope
            edges.setdefault(a,set()).add(b)
        elif kind=="no":
            if neg:return None
            exclusions.add(frozenset((a,b)))
        else:
            witnesses.append(({a} if neg else {a,b},{b} if neg else set()))
    closure={n:{n}|_reachable(edges,n) for n in classes}
    def incompatible(positive):
        return any(pair<=positive for pair in exclusions)
    resolved=[]
    for yes,no in witnesses:
        positive=set().union(*(closure[n] for n in yes))
        # Only a known exclusion can introduce a negative property. If a
        # class implies a forbidden property, membership in it is impossible.
        negative=set(no)
        for candidate,reach in closure.items():
            if incompatible(positive|reach) or reach & no:
                negative.add(candidate)
        if incompatible(positive) or positive & negative:
            return _unknown("categorical_logic",parts,conflict=True)
        resolved.append((positive,negative))
    # Avoid asserting a universal by exploiting a known-empty class. Without
    # a witnessed contradiction such cases can be logically vacuous.
    if quant.casefold()=="all":
        if right in closure[left] and not incompatible(closure[left]):
            return _supported("categorical_logic","Yes, from the supplied premises.",parts)
        if any(left in yes and right in no for yes,no in resolved):
            return _supported("categorical_logic","No, from the supplied premises.",parts)
    else:
        if any({left,right}<=yes for yes,_ in resolved):
            return _supported("categorical_logic","Yes, from the supplied premises.",parts)
        if incompatible(closure[left]|closure[right]):
            return _supported("categorical_logic","No, from the supplied premises.",parts)
    return _unknown("categorical_logic",parts)


# Keep these compiled objects outside re's process-wide bounded pattern cache.
# On ordinary dialogue the cheap prefix dispatch returns without evaluating a
# regex, importing Fraction, building premises, or constructing patterns.
_APPLIED_INTEGER = r"[0-9]{1,6}"
_APPLIED_VALUE = r"[0-9]{1,6}(?:\.[0-9]{1,4})?"
_APPLIED_FOOD = r"(?:dry rice|cooked rice|rice|flour|water|vegetable stock|cooked lentils|sliced vegetables)"
_APPLIED_NUMBER_FIND = re.compile(_APPLIED_VALUE)
_APPLIED_MEAN = re.compile(r"(?:what is (?:the )?)?(?:arithmetic )?mean of ("+_APPLIED_VALUE+r"(?:,\s*"+_APPLIED_VALUE+r"){1,12}(?:,?\s+and\s+"+_APPLIED_VALUE+r")?|"+_APPLIED_VALUE+r" and "+_APPLIED_VALUE+r")",re.I)
_APPLIED_BITS = re.compile(r"how many bits (?:are|is) in ("+_APPLIED_INTEGER+r") bytes?",re.I)
_APPLIED_BEAT = re.compile(r"at ("+_APPLIED_INTEGER+r") (?:beats per minute|bpm),? how many seconds (?:for|are needed for|are in) ("+_APPLIED_INTEGER+r") beats?",re.I)
_APPLIED_NUCLEUS = re.compile(r"a (?:hypothetical )?nucleus has ("+_APPLIED_INTEGER+r") protons and (?:a )?mass number(?: of)? ("+_APPLIED_INTEGER+r")\. how many neutrons",re.I)
_APPLIED_MAP = re.compile(r"a map at scale 1:("+_APPLIED_INTEGER+r") shows ("+_APPLIED_VALUE+r") cm\. how many (?:kilometers|kilometres) is that",re.I)
_APPLIED_RECIPE = re.compile(r"if a recipe uses ("+_APPLIED_VALUE+r") (g|ml) ("+_APPLIED_FOOD+r") for ("+_APPLIED_INTEGER+r") (?:servings|portions),? how much ("+_APPLIED_FOOD+r") for ("+_APPLIED_INTEGER+r") (?:servings|portions)",re.I)
_APPLIED_MEAN_PREFIX = ("mean of ", "arithmetic mean of ", "what is mean of ",
    "what is the mean of ", "what is arithmetic mean of ", "what is the arithmetic mean of ")
# Python re.I includes these extra Unicode case equivalents for ASCII I/K/S.
# Preserve the previous regex semantics rather than changing accepted forms.
_APPLIED_CASE_EQUIVS = str.maketrans({"İ":"i","ı":"i","ſ":"s","K":"k"})


def _explicit_applied_quantities(text):
    """Project exact supplied quantities; unrelated text takes no regex route."""
    if len(text)>350:
        return None
    prefix=text[:40]
    prefix=(prefix if prefix.isascii() else prefix.translate(_APPLIED_CASE_EQUIVS)).lower()
    if prefix.startswith(_APPLIED_MEAN_PREFIX):
        route="mean"
        grammar=_APPLIED_MEAN
    elif prefix.startswith("how many bits "):
        route="bits"
        grammar=_APPLIED_BITS
    elif prefix.startswith("at "):
        # The grammar's next character must be a digit.
        if len(prefix)<4 or not "0"<=prefix[3]<="9":return None
        route="beat"
        grammar=_APPLIED_BEAT
    elif prefix.startswith(("a nucleus has ","a hypothetical nucleus has ")):
        route="nucleus"
        grammar=_APPLIED_NUCLEUS
    elif prefix.startswith("a map at scale 1:"):
        route="map"
        grammar=_APPLIED_MAP
    elif prefix.startswith("if a recipe uses "):
        route="recipe"
        grammar=_APPLIED_RECIPE
    else:
        return None
    m=grammar.fullmatch(text.rstrip(" ?."))
    if m is None:
        return None
    from fractions import Fraction
    evidence=(text,)
    if route=="mean":
        values=[Fraction(x) for x in _APPLIED_NUMBER_FIND.findall(m[1])]
        if 2<=len(values)<=14:
            return _supported("arithmetic_mean",sum(values)/len(values),evidence)
    elif route=="bits":
        return _supported("byte_bit_count",f"{8*int(m[1])} bits (8 bits per byte).",evidence)
    elif route=="beat":
        bpm,beats=map(int,m.groups())
        if bpm==0:return _unknown("beat_duration",evidence)
        return _supported("beat_duration",f"{Fraction(60*beats,bpm)} seconds at the stated constant pulse.",evidence)
    elif route=="nucleus":
        protons,mass=map(int,m.groups())
        if not protons or mass<protons:return _unknown("nucleon_count",evidence,conflict=True)
        return _supported("nucleon_count",f"{mass-protons} neutrons, from the stated counts.",evidence)
    elif route=="map":
        scale=int(m[1]);length=Fraction(m[2])
        if not scale:return _unknown("map_scale",evidence,conflict=True)
        return _supported("map_scale",f"{length*scale/100000} km, assuming the stated map scale.",evidence)
    elif route=="recipe":
        amount,unit,ingredient,old,asked,new=m.groups()
        if ingredient.casefold()!=asked.casefold() or not int(old):return _unknown("ingredient_scaling",evidence)
        return _supported("ingredient_scaling",f"{Fraction(amount)*int(new)/int(old)} {'mL' if unit.casefold()=='ml' else 'g'} of {ingredient}, by proportional ingredient scaling; cooking time and safety temperatures do not scale this way.",evidence)
    return None


def solve(question, preferred_routes=(), *, _allow_embedded=True):
    """Activate existing direct paths first; interpret only a wholly matched
    fallback proposal. All accepted answers must re-pass a validated solver.
    An embedded question can nominate one additional verification, not recurse
    indefinitely or rewrite the supplied premises."""
    if isinstance(question,str) and len(question)<=400 and (relative:=_relative_chain(" ".join(question.strip().split()))) is not None:
        return Deduction(relative.operation,relative.status,relative.answer,(question,),"relative_clause")
    direct=_solve_existing(question, preferred_routes)
    if direct is not None:
        return direct
    if not isinstance(question,str) or not 1<=len(question)<=2000:
        return None
    text=" ".join(question.strip().split())
    # A one-sentence conditional date question is split at the explicit comma,
    # so every other normalization still needs a complete fact + query frame.
    text=re.sub(r"^(If today is (?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)),\s+(?=what day )",r"\1. ",text,flags=re.I)
    frames=_meaning_frames(text)
    candidates=[]
    if result:=_explicit_applied_quantities(text):
        candidates.append(result)
    if result:=_quantity_story(text):
        candidates.append(result)
    if typed := _typed_surface(text):
        candidates.append(typed)
    for frame in frames:
        result=_solve_existing(frame.canonical, preferred_routes)
        if result is not None:
            candidates.append(Deduction(result.operation,result.status,result.answer,frame.original))
    for verifier in (_temporal_order, _categorical_logic, _named_property, _relative_list_position):
        if (result := verifier(text)) is not None:
            candidates.append(result)
    # The new proofs activate only in their explicit grammar families.
    folded=text.casefold()
    if " then " in folded and " and " in folded:
        if (result := _conjunctive_logic(text)) is not None:
            candidates.append(result)
    if folded.startswith("relation "):
        if (result := _declared_transitive_relation(text)) is not None:
            candidates.append(result)
    contextual = _contextual_paths(text, preferred_routes)
    candidates.extend(contextual)
    # Birdsong-inspired segmentation and sequence ranking supply proposals,
    # not answers. Every complete competing motif is independently checked.
    from . import pattern_interpretation
    for proposal in pattern_interpretation.proposals(text, preferred_routes):
        result = (_solve_existing(proposal.canonical, preferred_routes)
                  if proposal.route != "motif_analogy" else
                  _context_transfer(tuple(p.strip() for p in re.split(r"[.;]+",proposal.canonical.strip(" .;")) if p.strip())))
        if result is not None:
            candidates.append(Deduction(result.operation,result.status,result.answer,
                                        proposal.evidence,proposal.route))
    if _allow_embedded and (frame:=_embedded_query_frame(text)) is not None:
        result=solve(frame.canonical,preferred_routes,_allow_embedded=False)
        if result is not None:
            candidates.append(Deduction(result.operation,result.status,result.answer,frame.original,result.pattern_path))
    if not candidates:
        return None
    if len({(r.status,r.answer) for r in candidates}) != 1:
        return _unknown("path_disagreement",tuple(dict.fromkeys(e for r in candidates for e in r.evidence)))
    return candidates[0]


# First semantic reference-frame experiment: no implicit world facts and no
# live knowledge write. The resulting proof is conditional on this turn.
def _context_verdict(op, parts, assumptions, links, exclusions, target, opposite):
    from mochi.knowledge_confidence import HypotheticalPremise, Justification, hypothetical_snapshot
    scope="hypothetical-turn"
    result=hypothetical_snapshot(
        tuple(HypotheticalPremise(claim,clause) for claim,clause in assumptions),
        tuple(Justification(scope,out,tuple(required)) for out,required in links),
        tuple(exclusions),(target,opposite))
    if not result.complete:
        return _unknown(op,parts)
    a,b=result.status(target),result.status(opposite)
    if "conflict" in (a,b):
        return _unknown(op,parts,conflict=True)
    if a=="supported" and b!="supported":
        return _supported(op,"Yes, from the supplied information.",parts)
    if b=="supported" and a!="supported":
        return _supported(op,"No, from the supplied information.",parts)
    return _unknown(op,parts)


# A predicate's opposite is defined only within one explicitly named axis.
_CONTEXT_OPPOSITES={"open":"closed","closed":"open","locked":"unlocked","unlocked":"locked",
                    "on":"off","off":"on","present":"absent","absent":"present"}

def _context_state(parts):
    if len(parts)<2:return None
    states="|".join(_CONTEXT_OPPOSITES)
    q=re.fullmatch(r"is ("+_OBJECT+r"|it) ("+states+r")(?: in (?:the )?("+_ENTITY+r"))?\?",parts[-1],re.I)
    if not q:return None
    pattern=re.compile(r"(?:(?:in (?:the )?)("+_ENTITY+r"), )?("+_OBJECT+r") is ("+states+r")",re.I)
    facts=[pattern.fullmatch(p) for p in parts[:-1]]
    if not all(facts) or any(not _plain_object_ref(m[2]) for m in facts):return None
    name=_object_key(q[1]); frame=(q[3] or "@turn").lower()
    if name=="it":
        names={_object_key(m[2]) for m in facts}
        if len(names)!=1:
            # The grammar is complete but its pronoun is ambiguous. Do
            # not send it on to an unrelated evidence/model guess.
            return _unknown("context_state",parts)
        name=next(iter(names))
    if not _plain_object_ref(name):return None
    def key(f,n,s):return f"{f}:{n}:{s}"
    # Do not allow raw arbitrary entity text to exceed proof ID limits.
    if len(name)>70:return None
    state=q[2].lower()
    assumptions=[(key((m[1] or "@turn").lower(),_object_key(m[2]),m[3].lower()),p)
                 for m,p in zip(facts,parts[:-1])]
    if any(len(c)>128 for c,_ in assumptions):return None
    target,opposite=key(frame,name,state),key(frame,name,_CONTEXT_OPPOSITES[state])
    return _context_verdict("context_state",parts,assumptions,[],[(target,opposite)],target,opposite)



# Meaning is scoped to the explicitly named source and the final event in
# a sequence. These signatures assert only what the supplied text reports.
# They cannot establish a world fact, execute a request or store a lesson.
_CONTEXT_STATE_WORDS="|".join(_CONTEXT_OPPOSITES)
_CONTEXT_ANONYMOUS={"i","you","he","she","we","they","it","me","them"}

def _context_state_sequence(parts):
    if len(parts)!=2 or " then " not in parts[0].lower():return None
    states=_CONTEXT_STATE_WORDS
    q=re.fullmatch(r"is ("+_OBJECT+r") ("+states+r")\?",parts[-1],re.I)
    m=re.fullmatch(r"("+_OBJECT+r") (?:is|was) ("+states+r"),? then (?:became |was |is )?("+states+r")",parts[0],re.I)
    if not q or not m:return None
    entity=_object_key(m[1])
    if entity in _CONTEXT_ANONYMOUS or not _plain_object_ref(m[1]) or entity!=_object_key(q[1]):return None
    first,last,want=(x.lower() for x in (m[2],m[3],q[2]))
    if first not in (last,_CONTEXT_OPPOSITES[last]) or want not in (last,_CONTEXT_OPPOSITES[last]):return None
    return _supported("context_state_sequence",("Yes" if want==last else "No")+", at the end of the stated sequence.",parts)

_SPEECH_ACTS={"said":"report","reported":"report","stated":"report","claimed":"claim","asked":"question"}
_SPEECH_ASK={"say":"report","report":"report","state":"report","claim":"claim","ask":"question"}
_CONTEXT_PRONOUNS=_CONTEXT_ANONYMOUS | {"my","your","our","their","his","her","its","us","him"}
def _named_context_actor(raw):
    return bool(re.fullmatch(_ENTITY,raw,re.I) and raw.casefold() not in (_CONTEXT_PRONOUNS | {"someone","somebody","anyone","anybody","nobody","unknown"})
                and _plain_object_ref(raw))

def _speech_literal(raw):
    """Keep an attributed proposition as text, not an accepted world claim."""
    raw=raw.strip()
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 '-]{1,139}",raw):
        return None
    words=raw.casefold().split()
    if (not 2<=len(words)<=18 or any(w in _CONTEXT_PRONOUNS for w in words)
            or re.search(r"\b(?:and then|but then|ignore|pretend|suppose|imagine|execute|delete|remember|teach)\b",raw,re.I)):
        return None
    return raw

def _speech_key(raw):
    return " ".join(raw.casefold().split())

def _question_payload(raw):
    if m:=re.fullmatch(r"(?:whether|if) (.+)",raw,re.I):
        return "polar",m[1]
    if re.fullmatch(r"(?:who|what|which|where|when|why|how) .+",raw,re.I):
        return "wh",raw
    return None


def _speech_frame(clause):
    """Literal named speaker, speech act and payload. Never unwrap as a fact."""
    if m:=re.fullmatch(rf"({_ENTITY}) ({'|'.join(_SPEECH_ACTS)}) (.+)",clause,re.I):
        speaker,verb,body=m.groups()
        if not _named_context_actor(speaker):
            return None
        act=_SPEECH_ACTS[verb.casefold()]
        subtype=""
        if act=="question":
            # Keep a polar question and a wh question separate, never
            # transform the interrogative content into an assertion.
            asked=_question_payload(body)
            if not asked:return None
            subtype,body=asked
        else:
            body=re.sub(r"^that ","",body,flags=re.I)
        if payload:=_speech_literal(body):
            return MeaningFrame(act,"attributed-utterance",(speaker,payload,subtype),(clause,),clause)
        return None
    # Beliefs and uncertain observations can motivate questions but cannot
    # serve as proof. The affirmative target is a *query comparison* only.
    if m:=re.fullmatch(rf"({_ENTITY}) (?:thinks|believes|suspects) (?:that )?(.+)",clause,re.I):
        if _named_context_actor(m[1]) and (payload:=_speech_literal(m[2])):
            return MeaningFrame("belief","attributed-utterance",(m[1],payload),(clause,),clause)
    if m:=re.fullmatch(rf"({_OBJECT}) (?:may|might|could) be (.+)",clause,re.I):
        if _object_key(m[1]) not in _CONTEXT_PRONOUNS and (payload:=_speech_literal(m[1]+" is "+m[2])):
            return MeaningFrame("uncertain","stated-possibility",("",payload),(clause,),clause)
    # A direct, bounded stated premise is distinct from a speech event.
    # It may coexist with an attributed utterance but does not identify a
    # speaker or establish independent verification.
    if re.fullmatch(rf"{_OBJECT} (?:is|was|are|were) .+",clause,re.I) and (payload:=_speech_literal(clause)):
        return MeaningFrame("direct","stated-premise",("",payload),(clause,),clause)
    return None

def _render_attribution(speakers,act,payload,subtype=""):
    who=" and ".join(speakers)
    verb={"report":"reported that","claim":"claimed that","question":"asked" if subtype=="wh" else "asked whether"}[act]
    return f"{who} {verb} {payload}."

def _context_reported_state(parts):
    q=parts[-1]
    by_speaker=re.fullmatch(rf"what did ({_ENTITY}) ({'|'.join(_SPEECH_ASK)})\?",q,re.I)
    by_content=re.fullmatch(rf"who ({'|'.join(_SPEECH_ACTS)}) (.+?)\?",q,re.I)
    proof=re.fullmatch(r"(?:do we know(?: that)?|can we conclude(?: that)?|has it been established that) (.+?)\?",q,re.I)
    if not any((by_speaker,by_content,proof)):return None
    frames=[_speech_frame(p) for p in parts[:-1]]
    if not all(frames) or not any(f.intent!="direct" for f in frames):
        return None
    if by_speaker:
        if not _named_context_actor(by_speaker[1]):return None
        wanted=_SPEECH_ASK[by_speaker[2].casefold()]
        selected=[f for f in frames if f.intent==wanted and f.arguments[0].casefold()==by_speaker[1].casefold()]
        payloads={(_speech_key(f.arguments[1]),f.arguments[2]):f.arguments[1] for f in selected}
        if len(payloads)!=1:return _unknown("context_speaker",parts)
        payload=next(iter(payloads.values()))
        return _supported("context_speaker",_render_attribution([selected[0].arguments[0]],wanted,payload,selected[0].arguments[2]),parts)
    if by_content:
        wanted=_SPEECH_ACTS[by_content[1].casefold()]
        raw=by_content[2]
        subtype=""
        if wanted=="question":
            asked=_question_payload(raw)
            if not asked:return None
            subtype,raw=asked
        else:
            raw=re.sub(r"^that ","",raw,flags=re.I)
        payload=_speech_literal(raw)
        if payload is None:return None
        selected=[f for f in frames if f.intent==wanted and f.arguments[2]==subtype and _speech_key(f.arguments[1])==_speech_key(payload)]
        speakers={f.arguments[0].casefold():f.arguments[0] for f in selected}
        if not speakers:return _unknown("context_speaker",parts)
        return _supported("context_speaker",_render_attribution(list(speakers.values()),wanted,selected[0].arguments[1],subtype),parts)
    # Reports, beliefs and possibilities are not independent verification.
    payload=_speech_literal(proof[1])
    if payload and any(f.intent in {"report","claim","belief","uncertain"} and _speech_key(f.arguments[1])==_speech_key(payload) for f in frames):
        return _unknown("context_speaker",parts)
    return None


def _possession_frame(clause):
    """Typed ownership and movement events. A holder is never inferred to own."""
    actor=_ENTITY
    obj=_OBJECT
    surface=re.sub(r"^(?:then|afterward|afterwards|finally),? ", "",clause,flags=re.I)
    ordered=surface!=clause
    patterns=(
        ("ownership",rf"({actor}) owns ({obj})",(1,2,0)),
        ("ownership",rf"({obj}) belongs to ({actor})",(2,1,0)),
        ("holder",rf"({actor}) has ({obj})",(1,2,0)),
        ("borrow",rf"({actor}) borrowed ({obj}) from ({actor})",(3,2,1)),
        ("borrow",rf"({actor}) lent ({obj}) to ({actor})",(1,2,3)),
        ("borrow",rf"({actor}) lent ({actor}) ({obj})",(1,3,2)),
        ("return",rf"({actor}) returned ({obj}) to ({actor})",(1,2,3)),
        ("handoff",rf"({actor}) handed ({obj}) to ({actor})",(1,2,3)),
    )
    for act,pattern,(giver,thing,recipient) in patterns:
        if m:=re.fullmatch(pattern,surface,re.I):
            a,o,b=m[giver],m[thing],m[recipient] if recipient else ""
            if not _named_context_actor(a) or (b and (not _named_context_actor(b) or a.casefold()==b.casefold())):
                return None
            if not _plain_object_ref(o) or _object_key(o) in _CONTEXT_PRONOUNS:
                if _object_key(o)!="it":return None
            return MeaningFrame(act,"possession-sequence" if ordered else "possession-roles",(a,o,b),(clause,),clause)
    return None


def _context_possession_roles(parts):
    # Bind the temporal qualifier before the greedy nominal phrase; "the
    # harp now" is not a different object named "harp now".
    demand=re.sub(r" (?:now|at the end(?: of the sequence)?)\?$","?",parts[-1],flags=re.I)
    q=re.fullmatch(rf"who (owns|borrowed|lent|has|received|returned) ({_OBJECT}|it)\?",demand,re.I)
    if not q:return None
    # The existing single-transfer grammar already handles its exact
    # ditransitive form. Do not duplicate the same proof with a new wording.
    if len(parts)==2 and _typed_surface(". ".join(parts)) is not None:
        return None
    frames=[_possession_frame(p) for p in parts[:-1]]
    if not all(frames):return None
    events=[f for f in frames if f.intent in {"borrow","return","handoff"}]
    if not events:return None  # preserve existing simple ownership/other paths
    # Resolve a literal pronoun only when one explicit object exists in the
    # entire supplied example, never by a guessed last-mentioned entity.
    names={_object_key(f.arguments[1]):_object_name(f.arguments[1]) for f in frames if _object_key(f.arguments[1])!="it"}
    if not names or (len(names)>1 and any(_object_key(f.arguments[1])=="it" for f in frames)):
        return _unknown("possession_transfer",parts)
    introduced=set()
    for f in frames:
        key=_object_key(f.arguments[1])
        if key=="it":
            if len(introduced)!=1:
                return _unknown("possession_transfer",parts)
        else:
            introduced.add(key)
    target=_object_key(q[2])
    if target=="it":
        if len(names)!=1:return _unknown("possession_transfer",parts)
        target=next(iter(names))
    if target not in names:return _unknown("possession_transfer",parts)
    def bound(f):
        key=_object_key(f.arguments[1])
        return next(iter(names)) if key=="it" else key
    relevant=[f for f in frames if bound(f)==target]
    owners={f.arguments[0].casefold():f.arguments[0] for f in relevant if f.intent=="ownership"}
    holders={}
    transfers=[]
    inconsistent=False
    for f in relevant:
        giver,_,receiver=f.arguments
        if f.intent=="holder":
            if holders and giver.casefold() not in holders:inconsistent=True
            holders={giver.casefold():giver}
        elif f.intent in {"borrow","return","handoff"}:
            if holders and giver.casefold() not in holders:inconsistent=True
            holders={receiver.casefold():receiver}
            transfers.append(f)
    ask=q[1].casefold()
    if ask=="owns":
        # Only ownership statements answer ownership. A loan or handoff does
        # not supply title. Multiple named owners do not establish sole title.
        if len(owners)!=1:return _unknown("ownership",parts)
        return _supported("ownership",next(iter(owners.values()))+", according to the stated ownership, not the transfer.",parts)
    if ask=="has":
        # "Now" cannot turn arbitrary reported events into a dated timeline.
        # Accept an explicit end-of-sequence demand or a marked event order.
        if len(transfers)>1 and "at the end" not in parts[-1].casefold() and any(
                f.relation!="possession-sequence" for f in transfers[1:]):
            return _unknown("possession_transfer",parts)
        if inconsistent:return _unknown("possession_transfer",parts,conflict=True)
        selected=holders
    else:
        rel={"borrowed":"borrow","lent":"borrow","returned":"return","received":None}[ask]
        selected={}
        for f in transfers:
            if rel is not None and f.intent!=rel:continue
            who=f.arguments[0] if ask in {"lent","returned"} else f.arguments[2]
            selected.setdefault(who.casefold(),who)
    if len(selected)!=1:return _unknown("possession_transfer",parts)
    suffix=", at the end of the supplied events." if ask=="has" else ", according to the stated event."
    return _supported("possession_transfer",next(iter(selected.values()))+suffix,parts)


def _context_membership(parts):
    # Simple explicit class rules, not noun similarity or general world knowledge.
    q=re.fullmatch(r"is ("+_ENTITY+r") (?:a|an) ("+_ENTITY+r")\?",parts[-1],re.I)
    if not q:return None
    subject,asked=q[1].lower(),q[2].lower()
    rule_pattern=re.compile(r"every ("+_ENTITY+r") is (?:a|an) ("+_ENTITY+r")",re.I)
    fact_pattern=re.compile(r"(?:(?:a|an) ("+_ENTITY+r") named )?("+_ENTITY+r") is (not )?(?:a|an) ("+_ENTITY+r")",re.I)
    rules=[]; facts=[]
    def key(c,negative=False):return ("not:" if negative else "is:")+c
    for clause in parts[:-1]:
        if (m:=rule_pattern.fullmatch(clause)):
            rules.append((m[1].lower(),m[2].lower()))
        elif (m:=fact_pattern.fullmatch(clause)):
            if m[2].lower()==subject:
                facts.append((key(m[4].lower(),bool(m[3])),clause))
                if m[1]:facts.append((key(m[1].lower()),clause))
        else:return None
    if not rules:return None
    classes={asked}|{x for r in rules for x in r}|{f[0].split(":",1)[1] for f in facts}
    return _context_verdict("context_membership",parts,facts,
        [(key(b),(key(a),)) for a,b in rules],
        [(key(c),key(c,True)) for c in sorted(classes)],key(asked),key(asked,True))


def _context_requirement(parts):
    q=re.fullmatch(r"(?:does ("+_OBJECT+r") meet its stated requirements|is ("+_OBJECT+r") ready)\?",parts[-1],re.I)
    if not q:return None
    entity=_object_key(q[1] or q[2])
    if not _plain_object_ref(entity):return None
    requirement=re.compile(r"("+_OBJECT+r") (?:requires|needs|must have) (.+)",re.I)
    fact=re.compile(r"("+_OBJECT+r"|it) (has|lacks|does not have) (.+)",re.I)
    def items(raw):
        names=re.split(r"\s+and\s+|,\s*(?:and\s+)?",raw)
        out=[]
        for name in names:
            m=re.fullmatch(r"(?:(?:a|an|the) )?("+_ENTITY+r"(?: "+_ENTITY+r"){0,2})",name,re.I)
            if m is None or not _plain_object_ref(m[1]) or re.search(r"\b(?:no|none|all|any|some|only|must|may|might|should|needs|requires)\b",m[1],re.I):
                return None
            out.append(m[1].lower())
        return out if 0<len(out)<=8 else None
    if entity=="it":
        anchor=requirement.fullmatch(parts[0])
        if anchor is None or not _plain_object_ref(anchor[1]):return None
        entity=_object_key(anchor[1])
    mixed=re.compile(r"("+_OBJECT+r"|it) has (.+) but no (.+)",re.I)
    required=set();assumptions=[];seen_require=False
    for clause in parts[:-1]:
        if (m:=requirement.fullmatch(clause)) and _object_key(m[1])==entity:
            values=items(m[2])
            if values is None:return None
            required.update(values);seen_require=True
        elif (m:=mixed.fullmatch(clause)) and (_object_key(m[1])==entity or _object_key(m[1])=="it" and seen_require):
            yes,no=items(m[2]),items(m[3])
            if yes is None or no is None or len(no)!=1:return None
            assumptions.extend(("has:"+v,clause) for v in yes)
            assumptions.append(("lacks:"+no[0],clause))
        elif (m:=fact.fullmatch(clause)) and (_object_key(m[1])==entity or _object_key(m[1])=="it" and seen_require):
            values=items(m[3])
            if values is None:return None
            # "lacks A and B" may negate both or just the conjunction; reject.
            if m[2].lower()!="has" and len(values)!=1:return None
            assumptions.extend((("has:" if m[2].lower()=="has" else "lacks:")+v,clause) for v in values)
        else:return None
    if not required or len(required)>8 or any(len(k)>128 for k,_ in assumptions):return None
    # Positive answer means meets the listed conditions, never proof of actual readiness.
    checks=[("meets",tuple("has:"+v for v in sorted(required)))] if q[1] else []
    checks.extend(("not-meets",("lacks:"+v,)) for v in sorted(required))
    conflicts=[("has:"+v,"lacks:"+v) for v in sorted(required)]
    return _context_verdict("context_requirement",parts,assumptions,checks,conflicts,"meets","not-meets")


_RELATION_VERBS = {"opens":"open", "unlocks":"unlock", "fits":"fit", "covers":"cover",
                   "reaches":"reach", "protects":"protect", "contains":"contain", "supports":"support"}


def _context_transfer(parts):
    # A role-mapping exercise, not creative analogy generation. Require
    # explicit same predicate and exactly two relationships.
    if len(parts)!=3:return None
    verbs="|".join(_RELATION_VERBS)
    pattern=re.compile(r"("+_OBJECT+r") ("+verbs+r") ("+_OBJECT+r")",re.I)
    a,b=(pattern.fullmatch(p) for p in parts[:2])
    q=re.fullmatch(r"in the second relationship, what corresponds to ("+_OBJECT+r")\?",parts[-1],re.I)
    if not a or not b or not q:return None
    if not all(_plain_object_ref(m[j]) for m in (a,b) for j in (1,3)) or not _plain_object_ref(q[1]):return None
    if a[2].lower()!=b[2].lower():return _unknown("relation_transfer",parts)
    roles=[j for j in (1,3) if _object_key(a[j])==_object_key(q[1])]
    if len(roles)!=1:return _unknown("relation_transfer",parts)
    return _supported("relation_transfer",_object_name(b[roles[0]]),parts)


def _contextual_paths(text, preferred_routes=()):
    parts=tuple(p.strip() for p in re.split(r"[.;]+",text.strip(" .;")) if p.strip())
    if not 2<=len(parts)<=16 or not parts[-1].endswith("?"):
        return []
    paths = (_context_state,_context_membership,_context_requirement,_context_transfer,_context_state_sequence,_context_reported_state,_context_possession_roles)
    results=[(fn,r) for fn in paths if (r:=fn(parts)) is not None]
    if len(results)>1:
        from .model.pathway_routing import resolve_order
        priority = {name:i for i,name in enumerate(resolve_order(preferred_routes))}
        results.sort(key=lambda entry:priority.get(entry[0].__name__,len(priority)))
    return [r for _,r in results]

# A thin live Infinity Chess path. Deterministic demand signatures activate
# only matching reviewed references; a graph proof follows the read-only
# provenance check. No arbitrary prose, provider answer, or user note becomes
# a graph premise. The state and geography frames are deliberately finite.
from mochi.knowledge_reconciliation import (STATE_SUBJECT as _STATE_SUBJECT, STATE_VALUE as _STATE_VALUE, LOCK_VALUE as _LOCK_VALUE,
    state_subject as _state_subject, reviewed_relation as _reviewed_relation, incompatible_values)


def reviewed_demand(text):
    """Parse bounded natural questions; the optional source prefix is explicit."""
    if not isinstance(text, str) or not 0 < len(text) <= 240:
        return None
    q = consolidation.normalized(text)
    prefix = re.match(r"(?:according to (?:my|your|the) (?:reviewed )?(?:sources|records)|based on (?:my|your|the) reviewed (?:sources|records)),? ", q)
    explicit = bool(prefix)
    if prefix:
        q = q[prefix.end():]
    # Polite wrappers are not temporal or uncertainty qualifiers on the fact.
    signature = consolidation.question_signature(q)
    bare = re.sub(r"^(?:(?:could|can|would) you tell me|please tell me|do you know) ", "", q)
    if signature[0] == "capital-of" and not consolidation._qualified(bare):
        return signature, None, explicit
    from mochi.claim_exchange import color_demand
    if color := color_demand(bare):
        return (*color, explicit)
    # Grammar-word spelling and question inversion are bounded to complete
    # state frames. Never correct a subject or remove a negation/time qualifier.
    wrapped = bare != q
    q = bare
    inverted = re.fullmatch(rf"(?:whether|if) (?:the )?({_STATE_SUBJECT}) is ({_STATE_VALUE})", q)
    if inverted and (wrapped or q.startswith("whether ")):
        q = f"is {inverted[1]} {inverted[2]}"
    lock = re.fullmatch(rf"is (?:the )?({_STATE_SUBJECT}) ({_LOCK_VALUE})", q)
    if lock and _state_subject(lock[1]):
        return ("lock-state", lock[1]), lock[2], explicit
    for pattern in (rf"is (?:the )?({_STATE_SUBJECT}) ({_STATE_VALUE})",
                    rf"what state is (?:the )?({_STATE_SUBJECT}) in",
                    rf"what is the state of (?:the )?({_STATE_SUBJECT})",
                    rf"is (?:the )?({_STATE_SUBJECT}) (open) or closed",
                    rf"what(?: is|'s) (?:the )?({_STATE_SUBJECT})'s (?:state|status)",
                    rf"what(?: is|'s) the (?:state|status) of (?:the )?({_STATE_SUBJECT})",
                    rf"is (?:the )?({_STATE_SUBJECT}) (clsoed)",
                    rf"is (?:the )?({_STATE_SUBJECT}) (opne)"):
        match = re.fullmatch(pattern, q)
        if match and _state_subject(match[1]):
            requested = match[2] if match.lastindex == 2 and not q.endswith(" or closed") else None
            requested = {"clsoed":"closed","opne":"open"}.get(requested,requested)
            return ("open-closed", match[1]), requested, explicit
    return None


def reviewed_followup(previous, question):
    """Expand only an explicit, same-frame follow-up. Always read current sources."""
    demand = reviewed_demand(previous)
    if not demand or not isinstance(question,str) or len(question)>240:
        return None
    (relation, subject), _, _ = demand
    q = consolidation.normalized(question)
    prefix = "According to my reviewed sources, "
    if relation == "lock-state":
        if q in {"what about now", "has that changed", "can you recheck that", "check again"}:
            return prefix + f"is the {subject} {demand[1]}?"
        if match := re.fullmatch(rf"is it ({_LOCK_VALUE})", q):
            return prefix + f"is the {subject} {match[1]}?"
        return None
    if q in {"what about now", "has that changed", "can you recheck that", "check again"}:
        return prefix + (f"what is the state of the {subject}?" if relation=="open-closed" else
                         f"what is the capital of {subject}?")
    if relation == "open-closed":
        if match := re.fullmatch(rf"is it ({_STATE_VALUE})", q):
            return prefix + f"is the {subject} {match[1]}?"
        if match := re.fullmatch(rf"(?:what about|and) (?:the )?({_STATE_SUBJECT})", q):
            if _state_subject(match[1]):
                return prefix + f"what is the state of the {match[1]}?"
    elif relation == "capital-of":
        # Named new geography questions must explicitly repeat the relation;
        # "what about X" could refer to a different attribute.
        if q in {"and its capital", "what's its capital", "what is its capital"}:
            return prefix + f"what is the capital of {subject}?"
    return None


def _near_subject(a,b):
    """One edit or adjacent transposition; suggestion only, never a match."""
    if min(len(a),len(b)) < 5 or a==b or abs(len(a)-len(b))>1:
        return False
    if len(a)==len(b):
        indexes=[i for i,(x,y) in enumerate(zip(a,b)) if x!=y]
        return len(indexes)==1 or (len(indexes)==2 and indexes[1]==indexes[0]+1 and
            a[indexes[0]]==b[indexes[1]] and a[indexes[1]]==b[indexes[0]])
    short,long=sorted((a,b),key=len)
    i=next((i for i,(x,y) in enumerate(zip(short,long)) if x!=y),len(short))
    return short==long[:i]+long[i+1:]



def reviewed_answer(application, owner, question):
    """Resolve a recognized demand from current reviewed records, or abstain.

    Only the known subject receives automatic activation. Explicitly requesting
    reviewed sources also gets an honest absence answer. This is a reference
    report, not factual certainty, live hardware observation or new training.
    """
    import os
    from mochi.knowledge_confidence import Justification, reason_snapshot
    demand = reviewed_demand(question)
    if not demand or os.environ.get("MOCHI_REVIEWED_REASONING", "on").lower() != "on":
        return None
    (relation, subject), _, explicit = demand
    if owner != "mochi-local" or application.runtime.consent_ledger is not None:
        return None

    def withheld(code, explanation, *, evidence=()):
        return {"text": explanation, "decision": {"code": code, "reason": explanation,
                "action": "withhold_conclusion"}, "reasoning": {"source": "reviewed_reference",
                "operation": relation, "status": code, "evidence": list(evidence),
                "explanation": explanation}}

    confidence = application.knowledge_confidence
    try:
        application.runtime._require_operator_session(None, "knowledge.review", legacy_authorized=True)
        application.runtime._assert_audit_healthy()
        fingerprint = confidence.archive_fingerprint()
        selected = []
        near = set()
        related_axis = False
        for claim in confidence.reconciliation.list_claims():
            sig = _reviewed_relation(claim["statement"])
            if (sig and sig[1]==subject and claim.get("lifecycle_status")=="active"
                    and {sig[0],relation}=={"open-closed","lock-state"}):
                related_axis = True
            if (sig and sig[0]==relation and claim.get("lifecycle_status")=="active"
                    and _near_subject(subject,sig[1]) and len(near)<5):
                near.add(sig[1])
            if sig and sig[:2] == (relation, subject):
                selected.append((claim["claim_id"], sig[2]))
                if len(selected) > 32:
                    return withheld("evidence_budget", "Too many matching reference records for a bounded check. Please review the relevant records before I answer.")
        if not selected:
            if confidence.archive_fingerprint() != fingerprint:
                raise ValueError("Reference state changed during selection")
            if related_axis:
                return withheld("information_gap", "I have a reviewed record about this object's other state, but opening and locking are distinct properties. I don't have reviewed support for the exact property you asked about.")
            if near:
                return withheld("clarify_subject", "I have no reviewed reference for that exact name. Did you mean "
                                + " or ".join(sorted(near)) + "? Ask again with the intended name; I won't select a similar subject.")
            return (withheld("information_gap", "I don't have a reviewed reference for that exact relationship. You can teach me or review a local source.") if explicit else None)
        scope = "chat-reference:" + hashlib.sha256(repr((relation, subject)).encode()).hexdigest()
        view = confidence.reviewed_focus(scope, tuple(cid for cid, _ in selected), operator_authorized=True)
        # Selection and projection must have observed the same archive, including
        # competing claims that might have appeared between reads.
        if fingerprint != confidence.archive_fingerprint():
            raise ValueError("Reference state changed during the check")
        values = dict(selected)
        by_value = {}
        for row in view.lineage:
            by_value.setdefault(values[row.claim_id], []).append(row)
        if not by_value:
            return withheld("information_gap", "I found previous references for that, but none have current reviewed support. I won't reuse an old answer. Please review the current source.")
        def key(value):
            return "relation:" + hashlib.sha256(repr((relation, subject, value)).encode()).hexdigest()
        # Preserve every reviewed wording in the lineage, but select just one
        # exact root for each (canonical value, source content digest). Copied
        # or paraphrased reports cannot exhaust the alternative-path budget
        # by appearing to be new evidence.
        unique = {}
        for value, rows in by_value.items():
            for row in rows:
                unique.setdefault((value, row.content_hash), row.claim_key)
        rules = tuple(Justification(scope, key(value), (root,))
                      for (value, _), root in unique.items())
        # A different capital is a potential disagreement, not an automatic
        # winner. For state, negation only excludes that exact positive value;
        # do not assume 'not open' means closed or infer flow from valve state.
        pairs = []
        for a, b in itertools.combinations(sorted(by_value), 2):
            if incompatible_values(relation, a, b):
                pairs.append((key(a), key(b)))
        if len(pairs) > 32:
            return withheld("evidence_budget", "Too many competing reference paths to check safely. Please review the records.")
        # This caller constructs only a shallow OR from authenticated current
        # reference roots to typed relation values, with exclusions exclusively
        # between those relation values. There are no chained prerequisites or
        # exclusions on roots. Thus an exact OR reduction can avoid the general
        # kernel's 16-alternative cap without sampling or promoting evidence.
        # Keep ordinary cases on the existing kernel (including its metrics).
        per_value = {}
        for value, _digest in unique:
            per_value[value] = per_value.get(value, 0) + 1
        aggregated = any(count > 16 for count in per_value.values())
        if aggregated:
            revisions = view.current_revisions
            roots = {(p.claim, p.origin, p.revision) for p in view.premises
                     if p.scope == scope and p.reviewed is True and revisions.get(p.origin) == p.revision}
            expected_roots = {(row.claim_key, "content:"+row.content_hash, row.content_hash)
                              for row in view.lineage}
            if roots != expected_roots or any(not root.startswith("reference:") for root,_,_ in roots):
                raise ValueError("Direct reviewed roots differ from verified lineage")
            active = {key(value) for value in by_value}
            if any(a not in active or b not in active for a,b in pairs):
                raise ValueError("Direct reviewed exclusion escapes typed scope")
            blocked = {claim for pair in pairs for claim in pair}
            def status(claim):
                return "conflict" if claim in blocked else "supported" if claim in active else "unknown"
            graph_steps = 0  # No general graph traversal; exact direct-root reduction.
        else:
            snapshot = reason_snapshot(scope, view.premises, view.current_revisions, rules, tuple(pairs), focus=tuple(key(v) for v in sorted(by_value)))
            if not snapshot.complete:
                return withheld("evidence_budget", "The bounded support check exhausted its budget. I won't use a partial conclusion.")
            status = snapshot.status
            graph_steps = snapshot.evaluations
        # Only currently projected rows may be displayed; copied source content
        # never increases the reported independent evidence count.
        def describe(rows):
            return "\n".join(f"- {r.statement} [source: {r.source_url}; revision {r.source_revision}]" for r in rows[:3])
        def lineage(rows):
            return [{"claim_id": r.claim_id, "review_id": r.review_id, "observation_id": r.observation_id,
                     "proposal_id": r.proposal_id, "source_revision": r.source_revision,
                     "content_hash": r.content_hash, "source_url": r.source_url} for r in rows]
        # The extended path must carry every current root receipt. Bound
        # actual serialized output, never return a truncated source list.
        def checked_receipt(reply):
            if not aggregated:
                return reply
            import json
            if len(json.dumps(reply, ensure_ascii=False, allow_nan=False).encode("utf-8")) > 24_000:
                return withheld("evidence_budget", "The complete reviewed source receipt exceeds its bounded size. Please narrow or review the records; I won't omit competing evidence.")
            return reply
        direct_metrics = ({"verification_method": "exact_direct_reviewed_or",
                           "direct_root_checks": len(view.lineage)} if aggregated else {})
        if aggregated and sum(len(r.source_url)+len(r.statement)+len(r.claim_id)+len(r.review_id)+len(r.observation_id)+len(r.proposal_id)
                              for r in view.lineage) > 24_000:
            return withheld("evidence_budget", "The complete reviewed source receipt exceeds its bounded size. Please narrow or review the records; I won't omit competing evidence.")
        disputed = [r for v, rows in by_value.items() if status(key(v)) == "conflict" for r in rows]
        if disputed:
            result=withheld("conflicting_evidence", "Current reviewed references disagree. I won't choose a winner based on repetition or recency.\n" + describe(disputed), evidence=lineage(view.lineage if aggregated else disputed))
            if aggregated:
                result["reasoning"].update(direct_metrics, disputed_values=sorted(v for v in by_value if status(key(v))=="conflict"),
                    reference_values=sorted(by_value), source_record_count=len(view.lineage),
                    distinct_content_digests=len({r.content_hash for r in view.lineage}), support_paths=len(unique), graph_steps=graph_steps)
            return checked_receipt(result)
        supported = [r for v, rows in by_value.items() if status(key(v)) == "supported" for r in rows]
        if not supported:
            return withheld("information_gap", "No reviewed reference path supports a conclusion for that question.")
        # The original exact reviewed wording, rather than synthesized facts,
        # is the answer. For a binary question, show what is supported without
        # guessing any unstated opposite or physical consequence.
        explanation = ("My current reviewed reference" + ("s report:\n" if len(supported) > 1 else " reports:\n") + describe(supported)
                       + "\nThis is reference support, not independent proof or a live observation.")
        if len(supported) > 3:
            explanation += f" ({len(supported)} matching source records; showing three.)"
        return checked_receipt({"text": explanation, "reasoning": {"source": "reviewed_reference", "operation": relation,
                "status": "supported", "evidence": lineage(supported), "explanation": explanation,
                "distinct_content_digests": len({r.content_hash for r in supported}),
                "graph_steps": graph_steps, "support_paths": len(unique), **direct_metrics,
                "relation_values": sorted(v for v in by_value if status(key(v)) == "supported")}})
    except (ValueError, KeyError, TypeError, OSError, PermissionError):
        return withheld("reference_check_failed", "I couldn't safely complete the current reviewed reference check. I won't guess or reuse a stale answer.")


def reviewed_lesson_value(question, answer):
    """Return an exact typed owner teaching, never an evidence root."""
    demand = reviewed_demand(question)
    if demand is None:
        return None
    (relation, subject), requested, _ = demand
    candidate = None
    normalized = consolidation.statement_normalized(answer)
    sig = _reviewed_relation(answer)
    if sig and sig[:2] == (relation, subject):
        candidate = sig[2]
    elif relation == "capital-of" and consolidation._plain_object(normalized) and not consolidation._qualified(normalized):
        # A short bare answer can name a capital, but cautious wording or an
        # arbitrary sentence is not an assertion of a city.
        if len(normalized.split()) <= 5 and not re.search(r"\b(?:unknown|unsure|know|think|believe|maybe|could|probably|perhaps|guess|yes|no|none|is|was|are|will|would)\b", normalized):
            candidate = normalized
    elif relation == "lock-state":
        if normalized in {"locked","unlocked","not locked","not unlocked"}:
            candidate = normalized
        elif requested in {"locked","unlocked"} and normalized in {"yes","no"}:
            candidate = requested if normalized == "yes" else "not " + requested
    elif relation == "open-closed":
        if normalized in {"open", "closed", "not open", "not closed"}:
            candidate = normalized
        elif requested in {"open", "closed"} and normalized in {"yes", "no"}:
            candidate = requested if normalized == "yes" else "not " + requested
    return (relation, subject, candidate) if candidate is not None else None


def reviewed_lesson_check(application, owner, question, answer):
    """Compare explicit owner teaching with the separate reviewed-reference graph.

    A user lesson is not an evidence root. This function only returns a review
    notice; it cannot revise a source, erase a teaching, or confirm a fact.
    """
    demand = reviewed_demand(question)
    if not demand:
        return ""
    response = reviewed_answer(application, owner, question)
    if response is None:
        return ""
    (relation, subject), _, _ = demand
    proof = response["reasoning"]
    def impact():
        return skills.teaching_impact(application, owner, tuple(row["claim_id"] for row in proof.get("evidence", ()) if "claim_id" in row))
    if proof["status"] != "supported":
        return ("Reviewed-reference check: " + response["text"] +
                " Your teaching remains separate; review the source before treating it as a fact." +
                (impact() if proof["status"]=="conflicting_evidence" else ""))
    values = set(proof["relation_values"])
    typed = reviewed_lesson_value(question,answer)
    candidate=typed[2] if typed else None
    conflict=False
    if candidate is None:
        comparison = "I couldn't compare the exact meaning of your teaching with the reviewed records."
    elif candidate in values:
        comparison = "Your teaching matches a current reviewed relation, but the match is not independent proof."
    elif any(incompatible_values(relation, candidate, v) for v in values):
        comparison = "Your teaching conflicts with a current reviewed reference. I won't choose a winner or change either record."
        conflict=True
    else:
        comparison = "Your teaching differs, but the reviewed relationship does not establish a contradiction."
    return "Reviewed-reference check: " + comparison + "\n" + response["text"] + (impact() if conflict else "")


# Reuse the existing structural role-transfer operation over selected local
# records, instead of guessing a new association from words or embeddings.
# The query names both directed object pairs; the actual predicate must be
# present in active owner notes or currently reviewed claims for each pair.


def analogy_demand(text):
    if not isinstance(text, str) or len(text) > 400:
        return None
    q = " ".join(text.strip().split()).rstrip("?")
    patterns = (
        rf"recall analogy:\s*({_OBJECT})\s*->\s*({_OBJECT})\s*;\s*({_OBJECT})\s*->\s*({_OBJECT})\s*;\s*({_OBJECT})",
        rf"compare (?:the relationship between )?({_OBJECT}) and ({_OBJECT}) with (?:the relationship between )?({_OBJECT}) and ({_OBJECT})[.;,] what corresponds to ({_OBJECT})",
    )
    for pattern in patterns:
        match = re.fullmatch(pattern, q, re.I)
        if match and all(_plain_object_ref(x) for x in match.groups()):
            a,b,c,d,asked = (_object_key(x) for x in match.groups())
            if a != b and c != d and (a,b) != (c,d) and asked in (a,b):
                return ((a,b),(c,d)), asked
    return None


def _analogy_record(statement):
    """Exact affirmative or negative clauses, preserving directed roles."""
    if not isinstance(statement,str) or len(statement)>400:
        return None
    text = consolidation.statement_normalized(statement)
    positive = re.fullmatch(rf"({_OBJECT}) ({'|'.join(_RELATION_VERBS)}) ({_OBJECT})", text, re.I)
    negative = re.fullmatch(rf"({_OBJECT}) (?:does not|doesn't) ({'|'.join(_RELATION_VERBS.values())}) ({_OBJECT})", text, re.I)
    found = positive or negative
    if not found or not all(_plain_object_ref(found[i]) for i in (1,3)):
        return None
    verb = found[2].lower() if positive else next(v for v,b in _RELATION_VERBS.items() if b == found[2].lower())
    return (_object_key(found[1]),_object_key(found[3])), verb, bool(positive)


def recalled_analogy(application, owner, question):
    """Use compiled owner notes and current reviewed sources without learning a fact."""
    demand = analogy_demand(question)
    explicit = isinstance(question,str) and question.strip().lower().startswith("recall analogy:")
    if not demand and not explicit:
        return None
    def refuse(code, message):
        return {"text":message, "decision":{"code":code,"reason":message,"action":"withhold_conclusion"},
                "reasoning":{"source":"reviewed_analogy","operation":"recall_relation_transfer","status":code,"evidence":[],"explanation":message}}
    import os
    if os.environ.get("MOCHI_REVIEWED_REASONING", "on").lower() != "on":
        return refuse("reference_check_failed", "The reviewed local analogy pathway is disabled.")
    if owner != "mochi-local" or application.runtime.consent_ledger is not None:
        return refuse("reference_check_failed", "Analogy recall requires authorized local owner access.")
    if not demand:
        return refuse("information_gap","Use Recall analogy: first object -> second object; third object -> fourth object; object to compare. Each directed relation needs a recorded predicate.")
    pairs, asked = demand
    runtime = application.runtime
    confidence = application.knowledge_confidence
    try:
        runtime._require_operator_session(None,"knowledge.review",legacy_authorized=True)
        runtime._assert_audit_healthy()
        before = confidence.archive_fingerprint()
        def owned_notes():
            return [r for r in retrieval.owned(runtime.memory,owner) if r.get("trust")=="local" and r.get("category")=="note"]
        notes = owned_notes()
        claims = confidence.reconciliation.list_claims()
        if len(notes)>1000 or len(claims)>1000:
            return refuse("evidence_budget","The analogy archive exceeds the bounded check. Use more specific local evidence.")
        matches = {pair: [] for pair in pairs}
        used = set()
        def add(row, signature, origin_key):
            pair,verb,positive=signature
            key=(pair,verb,positive,origin_key)
            if key not in used:
                used.add(key)
                matches[pair].append((verb,positive,row))
        # Compiled concept grouping is retrieval/dedup only. Every matching
        # variant must independently contain the exact directional relation.
        for concept in consolidation.compile_owned(runtime.memory, owner, notes):
            for row in concept.records:
                sig = _analogy_record(row.get("content"))
                if sig and sig[0] in matches:
                    add({"statement":row["content"],"kind":"owner note","memory_id":row["memory_id"],
                         "concept_id":concept.concept_id},sig,"memory:"+concept.concept_id)
        selected=tuple(c["claim_id"] for c in claims if (sig:=_analogy_record(c["statement"])) and sig[0] in matches)
        if len(selected)>32:
            return refuse("evidence_budget","Too many competing source records for a bounded analogy check.")
        if selected:
            scope="analogy:"+hashlib.sha256(repr(demand).encode()).hexdigest()
            view=confidence.reviewed_focus(scope,selected,operator_authorized=True)
            for row in view.lineage:
                sig=_analogy_record(row.statement)
                if sig and sig[0] in matches:
                    add({"statement":row.statement,"kind":"reviewed source","claim_id":row.claim_id,"source_url":row.source_url,
                         "source_revision":row.source_revision,"review_id":row.review_id,"observation_id":row.observation_id,
                         "content_hash":row.content_hash},sig,"content:"+row.content_hash)
        if confidence.archive_fingerprint()!=before or notes!=owned_notes():
            return refuse("reference_check_failed","Local records changed during the analogy check. Ask again; I won't reuse an earlier conclusion.")
        if sum(map(len,matches.values()))>32:
            return refuse("evidence_budget","Too many matching records for the bounded analogy check.")
        verbs=[]; evidence=[]; statements=[]
        for pair in pairs:
            rows=matches[pair]
            pos={v for v,p,_ in rows if p}; neg={v for v,p,_ in rows if not p}
            if pos & neg or len(pos)>1:
                return refuse("conflicting_evidence","The saved directional relationship is disputed or has more than one predicate. I won't choose a role mapping by repetition.")
            if len(pos)!=1:
                return refuse("information_gap","One requested directional relationship has no current supporting record. Teach or review that relationship before I compare them.")
            verb=next(iter(pos));verbs.append(verb)
            sources=[row for v,positive,row in rows if positive and v==verb]
            evidence.extend(sources)
            statements.append(consolidation.statement_normalized(sources[0]["statement"]))
        if verbs[0]!=verbs[1]:
            return refuse("insufficient_evidence","The two current records have different predicates. They do not establish the requested structural analogy.")
        # The original bounded role-transfer solver performs the mapping.
        result=_context_transfer((statements[0],statements[1],f"In the second relationship, what corresponds to the {asked}?"))
        if result is None or result.status!="supported":
            return refuse("insufficient_evidence","The exact role mapping is not uniquely supported.")
        lines=[f"The corresponding role is **{result.answer}**. Both recorded relationships use '{verbs[0]}'."]
        for row in evidence[:4]:
            label=f"owner note {row['memory_id']}" if row["kind"]=="owner note" else f"reviewed source {row['source_url']}; revision {row['source_revision']}"
            lines.append(f"- {row['statement']} [{label}]")
        lines.append("This is a structural analogy based on local records, not proof that other properties transfer. Nothing was saved or executed.")
        reply="\n".join(lines)
        return {"text":reply,"reasoning":{"source":"reviewed_analogy","operation":"recall_relation_transfer","status":"supported","evidence":evidence,"explanation":reply,
                "role":result.answer,"predicate":verbs[0]}}
    except (KeyError,ValueError,TypeError,AttributeError,OSError,PermissionError):
        return refuse("reference_check_failed","I couldn't safely check the current local analogy records. I won't guess.")


# Conditional reviewed multi-premise path (no model/provider calls).
# Bounded relation grammar; no automatic extraction from arbitrary prose.
_CHAIN_ENTITY=r"[A-Za-z][A-Za-z-]{1,30}(?: [A-Za-z][A-Za-z-]{1,30}){0,4}"
_CHAIN_BAD=set("not never no only unless if or and possible possibly maybe probably former formerly old previous previously historic historical before after current currently may might could should now except but when while because either both neither than sometimes usually often always yet as since until whether where near beside around would must perhaps purported apparently reportedly approximately temporary temporarily allegedly alleged".split())
def _chain_entity(s):
    s=" ".join(s.split()).casefold()
    if set(s.split())&_CHAIN_BAD:return None
    return s
_CHAIN_FRAMES=(
 ("storage",rf"(?:The )?({_CHAIN_ENTITY}) (?:are|is) stored (?:at|in) (?:the )?({_CHAIN_ENTITY})"),
 ("district",rf"(?:The )?({_CHAIN_ENTITY}) (?:is located in|is in) (?:the )?({_CHAIN_ENTITY}) district"),
 ("region",rf"(?:The )?({_CHAIN_ENTITY}) district (?:is located in|is in|lies in|is within) (?:the )?({_CHAIN_ENTITY}) region"),
 ("province",rf"(?:The )?({_CHAIN_ENTITY}) district (?:is located in|is in|lies in|is within) (?:the )?({_CHAIN_ENTITY}) province"),
 ("supplier",rf"(?:The )?({_CHAIN_ENTITY}) (?:are|is) supplied by (?:the )?({_CHAIN_ENTITY})"),
 ("material",rf"(?:The )?({_CHAIN_ENTITY}) uses ({_CHAIN_ENTITY}) material"),
)
_CHAIN_DEMANDS=(
 ("location",rf"which district contains the archive storing (?:the )?({_CHAIN_ENTITY})"),
 ("location",rf"in which district is the archive that stores (?:the )?({_CHAIN_ENTITY})"),
 ("location",rf"which district is home to the archive storing (?:the )?({_CHAIN_ENTITY})"),
 ("regional_location",rf"(?:which|what) region contains the archive storing (?:the )?({_CHAIN_ENTITY})"),
 ("regional_location",rf"in which region is the archive that stores (?:the )?({_CHAIN_ENTITY})"),
 ("regional_location",rf"which region is home to the archive storing (?:the )?({_CHAIN_ENTITY})"),
 ("provincial_location",rf"(?:which|what) province contains the archive storing (?:the )?({_CHAIN_ENTITY})"),
 ("provincial_location",rf"in which province is the archive that stores (?:the )?({_CHAIN_ENTITY})"),
 ("provincial_location",rf"which province is home to the archive storing (?:the )?({_CHAIN_ENTITY})"),
 ("composition",rf"which material does the supplier of (?:the )?({_CHAIN_ENTITY}) use"),
 ("composition",rf"what material is used by the supplier of (?:the )?({_CHAIN_ENTITY})"),
 ("composition",rf"what material does the supplier providing (?:the )?({_CHAIN_ENTITY}) use"),
)
# Compile this fixed reviewed-demand grammar once: sequentially probing its
# patterns must not evict unrelated hot expressions in the interpreter cache.
_CHAIN_DEMAND_PATTERNS=tuple((kind,re.compile(pattern,re.I)) for kind,pattern in _CHAIN_DEMANDS)
# Ordered typed hops followed by the display noun. The types prevent a district,
# region and province from being silently treated as interchangeable.
_CHAIN_COMPOSE={"location":("storage","district","district"),
                "composition":("supplier","material","material"),
                "regional_location":("storage","district","region","region"),
                "provincial_location":("storage","district","province","province")}

def _chain_parse(statement):
    for kind,pattern in _CHAIN_FRAMES:
        m=re.fullmatch(pattern+r"[.]?",statement.strip(),re.I)
        if m and (left:=_chain_entity(m[1])) and (right:=_chain_entity(m[2])):
            return kind,left,right
    return None

def reviewed_chain_demand(question):
    if not isinstance(question,str) or len(question)>240:return None
    q=question.strip().rstrip("?").strip()
    m=re.match(r"(?:according to|based on) (?:my|the|your) reviewed (?:sources|records),? ",q,re.I)
    explicit=bool(m)
    if m:q=q[m.end():]
    for kind,pattern in _CHAIN_DEMAND_PATTERNS:
        if (m:=pattern.fullmatch(q)) and (subject:=_chain_entity(m[1])):
            return kind,subject,explicit
    return None

def _chain_key(*value):
    return "typed:"+hashlib.sha256(repr(value).encode()).hexdigest()

@dataclass(frozen=True)
class ReviewedChain:
    status:str
    kind:str
    subject:str
    value:str=""
    source_rows:tuple=()
    fingerprint:tuple=()
    graph_steps:int=0
    basis_size:int=0
    basis_roots:tuple=()
    basis_shape:dict|None=None

def reviewed_chain(application,owner,question):
    import os
    from collections import defaultdict
    from mochi.knowledge_confidence import Justification, reason_snapshot
    from . import consent
    if os.environ.get("MOCHI_REVIEWED_REASONING", "on").lower() != "on":return None
    d=reviewed_chain_demand(question)
    if not d or owner!="mochi-local" or application.runtime.consent_ledger is not None:return None
    if consent.sensitive(question) or consent.protected_memory_text(question):return None
    kind,subject,explicit=d
    hops=_CHAIN_COMPOSE[kind][:-1]
    first=hops[0]
    conf=application.knowledge_confidence
    def stop(status,fp=(),steps=0):return ReviewedChain(status,kind,subject,fingerprint=fp,graph_steps=steps)
    try:
        application.runtime._require_operator_session(None,"knowledge.review",legacy_authorized=True)
        application.runtime._assert_audit_healthy()
        fp=conf.archive_fingerprint()
        claims=conf.reconciliation.list_claims()
        claim_map={row["claim_id"]:row for row in claims}
        if len(claim_map)!=len(claims):return stop("failed",fp)
        parsed={}
        for row in claims:
            if row.get("lifecycle_status")!="active" or consent.protected_memory_text(row["statement"]) or consent.sensitive(row["statement"]):continue
            relation=_chain_parse(row["statement"])
            if relation:parsed[row["claim_id"]]=relation
        initial=tuple(cid for cid,(r,a,b) in parsed.items() if r==first and a==subject)
        if not initial:return stop("missing",fp) if explicit else None
        # Expand each typed frontier only through current reviewed roots.
        # Superseded/outdated predecessors remain archived but may not activate
        # their former descendants (or their conflicts). Preserve the same
        # total raw candidate budget and never omit a live competing branch.
        scope="private-proof:"+hashlib.sha256(repr((kind,subject)).encode()).hexdigest()
        frontier={subject}; ids=[]; live={}; premises=set(); revisions={}
        state=conf._reference_state()
        for relation in hops:
            selected=tuple(cid for cid,(r,a,b) in parsed.items() if r==relation and a in frontier)
            if not selected:break
            ids.extend(selected)
            if len(ids)>32:return stop("bounded",fp)
            projection=conf._project_reviewed(scope,selected,claim_map,state)
            live.update((r.claim_id,r) for r in projection.lineage)
            premises.update(projection.premises)
            revisions.update(projection.revisions)
            frontier={parsed[r.claim_id][2] for r in projection.lineage}
            if not frontier:break
        if conf.archive_fingerprint()!=fp:return stop("changed")
        # Do not ignore contradictions merely because their wording is
        # outside this narrow positive grammar. Reuse the existing reviewed
        # confidence assessment for all current roots; heuristic conflict
        # blocks the path, never picks a winner or infers an opposite.
        if not live:return stop("missing",fp)
        checks={r["claim_id"]:r for r in conf.assess_all(selected_ids=tuple(live))}
        if conf.archive_fingerprint()!=fp:return stop("changed")
        if any(cid not in checks for cid in live):return stop("changed")
        if any(checks[cid].get("has_conflicts") or checks[cid]["confidence_status"]=="conflicting_sources"
               for cid in live):
            return stop("conflict",fp)
        # Build explicit typed relation nodes from *each* current projected root.
        by_edge=defaultdict(list);by_axis=defaultdict(set)
        for cid,row in live.items():
            edge=parsed[cid]
            by_edge[edge].append(row)
            by_axis[edge[:2]].add(edge[2])
        rules=[]
        for edge,rows in by_edge.items():
            # Duplicate content cannot create a distinct premise basis.
            for row in {r.claim_key:r for r in rows}.values():
                rules.append(Justification(scope,_chain_key(*edge),(row.claim_key,)))
        pairs=[]
        for axis,values in by_axis.items():
            for x,y in itertools.combinations(sorted(values),2):
                pairs.append((_chain_key(*axis,x),_chain_key(*axis,y)))
        # Each prefix is a typed graph node. Reusing it avoids enumerating
        # all possible paths while the existing proof kernel retains minimal
        # original support bases. Conflicts at *any* reached axis block the
        # conclusion, even when another branch has a complete path.
        frontier={subject:None}
        for depth,relation in enumerate(hops):
            following={}
            for entity,prior in frontier.items():
                values=by_axis.get((relation,entity),())
                if len(values)>1:
                    return stop("conflict",fp)
                for value in values:
                    edge=_chain_key(relation,entity,value)
                    if prior is None:
                        following[value]=edge
                    else:
                        out=_chain_key(kind,subject,depth,value)
                        following[value]=out
                        rules.append(Justification(scope,out,(prior,edge)))
            frontier=following
            if not frontier:return stop("missing",fp)
        possible={key:value for value,key in frontier.items()}
        snap=reason_snapshot(scope,tuple(sorted(premises,key=lambda r:(r.claim,r.origin))),
                             revisions,tuple(rules),tuple(pairs),focus=tuple(possible))
        if not snap.complete:return stop("bounded",fp,snap.evaluations)
        # A disputed contributing route is not a license to choose another.
        # Report a gap or disagreement; do not infer author's intent.
        if snap.conflicts or len(by_axis.get((first,subject),()))>1:
            return stop("conflict",fp,snap.evaluations)
        supported=[(k,v) for k,v in possible.items() if snap.status(k)=="supported"]
        if len(supported)!=1:return stop("conflict" if len(supported)>1 else "missing",fp,snap.evaluations)
        target,value=supported[0]
        # Select one complete minimal support set from the kernel's actual bases.
        basis=sorted(snap.support[target],key=lambda b:(len(b),b))[0]
        if len(basis)!=len(hops):return stop("missing",fp,snap.evaluations)
        # Match the actual content/revision/claim triple, not just the
        # statement key. Alternate/copy rows remain in the source archive;
        # carry one exact representative per selected proof root.
        selected_roots=set(basis)
        representatives={}
        for row in sorted(live.values(),key=lambda r:(hops.index(_chain_parse(r.statement)[0]),r.source_url,r.claim_id)):
            root=("content:"+row.content_hash,row.content_hash,row.claim_key)
            if root in selected_roots:
                representatives.setdefault(root,row)
        if set(representatives)!=selected_roots:
            return stop("missing",fp,snap.evaluations)
        source_rows=tuple(representatives.values())
        # Counts describe support dependencies only, not independent proof.
        return ReviewedChain("supported",kind,subject,value,source_rows,fp,snap.evaluations,
                             len(basis),basis,snap.support_shape(target))
    except (ValueError,KeyError,TypeError,OSError,PermissionError):
        return stop("failed")
