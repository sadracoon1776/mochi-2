"""Bounded motif/sequence interpretation for the existing Infinity Chess paths.

Inspired by vocal-event segmentation and sequence models, not trained on
bird calls or third-party weights. A tiny smoothed hidden-state model ranks
clause sequences; exact typed templates generate proposals. Neither model
scores nor superficial matches can certify a fact or cause an action.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import math
import re

STATES=("location","comparison","relationship","question","other")
MAX_SEGMENTS=16
ENTITY=r"[A-Za-z][A-Za-z0-9_-]{0,39}"
REF=rf"(?:(?:the) {ENTITY}(?: {ENTITY}){{0,2}}|{ENTITY})"
BAD=re.compile(r"\b(?:not|never|no|unless|if|maybe|possibly|might|could be|may|or|but|without|and|it|they|this|that)\b",re.I)

# Every training sequence is written in-house. Whole synthetic episodes
# are used as units; no personal conversations or external corpus.
TRAINING=(
    (("location","the pin is inside the case"),("location","the case is kept in the chest"),("question","where is the pin")),
    (("location","the tray contains the cup"),("location","the tray is stored in the cupboard"),("question","where can the cup be found")),
    (("location","a token is within the jar"),("question","where is the token")),
    (("location","the pencil is placed inside the bag"),("location","the bag is inside the cabinet"),("question","where would you find the pencil")),
    (("comparison","Ada stands taller than Bea"),("comparison","Bea is taller than Cal"),("question","who is shortest")),
    (("comparison","the red stone weighs more than the green stone"),("comparison","the green stone weighs more than the blue stone"),("question","which is the heaviest")),
    (("comparison","the tree is older than the bush"),("question","which is the oldest")),
    (("comparison","Eve runs faster than Fay"),("comparison","Fay is faster than Gia"),("question","who is slowest")),
    (("relationship","the lever opens the gate"),("relationship","the window is opened by the handle"),("question","what corresponds to the lever in the second relationship")),
    (("relationship","the roof protects the porch"),("relationship","the shield protects the tent"),("question","what plays the same role as the porch in the second relationship")),
    (("relationship","the box contains the bead"),("relationship","the seed is contained by the pod"),("question","in the second relationship what corresponds to the bead")),
    (("relationship","the pole supports the canopy"),("relationship","the platform supports the speaker"),("question","what corresponds to the pole in the second relationship")),
    (("other","hello how are you"),("other","I had coffee today")),
    (("other","the weather is nice"),("question","what shall we do")),
    (("other","I don't know the answer"),("question","can you explain this")),
    (("other","write a story about a garden"),),
)


@dataclass(frozen=True)
class Proposal:
    route: str
    canonical: str
    evidence: tuple[str,...]


def segments(text):
    """Preserve full clauses and contrast/negation. No freeform noise deletion."""
    if not isinstance(text,str) or not 0<len(text)<=2000 or any(c in text for c in ('"', '“','”','\n','\r')):
        return ()
    cleaned=" ".join(text.strip().split())
    # Supported separators delimit complete clauses; if the resulting spans
    # cannot be fully parsed, the proposal is rejected, not partially used.
    parts=tuple(p.strip() for p in re.split(r"\s*[.;]\s*|,\s*(?:then|and then|and)\s+|,\s*(?=(?:where|who|which|what)\b)",cleaned,flags=re.I) if p.strip())
    if not 1<=len(parts)<=MAX_SEGMENTS:
        return ()
    return parts


def _features(text):
    words=re.findall(r"[a-z]+",text.casefold())[:60]
    return set(words+[a+"_"+b for a,b in zip(words,words[1:])])


@lru_cache(maxsize=1)
def _fit():
    emissions={s:Counter() for s in STATES}
    transitions={s:Counter() for s in ("start",*STATES)}
    vocabulary=set()
    for sequence in TRAINING:
        previous="start"
        for label,text in sequence:
            features=_features(text)
            emissions[label].update(features)
            vocabulary.update(features)
            transitions[previous][label]+=1
            previous=label
    return emissions,transitions,frozenset(vocabulary)


def sequence_hint(text):
    """Viterbi best path over clause observations; diagnostic/advisory only.

    Unknown vocabulary never forces a known motif. Smoothed transition
    estimates are finite, and no path is accepted as evidence.
    """
    parts=segments(text)
    if not parts:
        return None
    emissions,transitions,vocab=_fit()
    # Ignore unseen words as observations, not as original evidence. In an
    # entirely unseen segment, explicitly favor the 'other' state.
    def emission(label,part):
        features=_features(part)&vocab
        if not features:
            return 0. if label=="other" else -4.
        counts=emissions[label]
        denominator=sum(counts.values())+len(vocab)
        return sum(math.log((counts[x]+1)/denominator) for x in features)
    def transition(previous,label):
        row=transitions[previous]
        return math.log((row[label]+1)/(sum(row.values())+len(STATES)))
    paths={s:(transition("start",s)+emission(s,parts[0]),(s,)) for s in STATES}
    for part in parts[1:]:
        next_paths={}
        for state in STATES:
            score,trail=max(((prevscore+transition(prev,state),trail) for prev,(prevscore,trail) in paths.items()),key=lambda v:v[0])
            next_paths[state]=(score+emission(state,part),(*trail,state))
        paths=next_paths
    _,trail=max(paths.values(),key=lambda v:v[0])
    return {"segments":len(parts),"labels":list(trail),"source":"house_authored_smoothed_sequence",
            "authority":"none","novelty":any(label=="other" for label in trail)}


def _name(ref):
    return re.sub(r"^the ","",ref,flags=re.I)


def _key(ref):
    return _name(ref).casefold()


def _ok(ref):
    return isinstance(ref,str) and not BAD.search(ref)


def _query(parts):
    q=parts[-1]
    # Strip only explicit polite question wrappers. They cannot alter the
    # asserted premises or the polarity/query target.
    wrapped=re.fullmatch(r"(?:could|can|would) you (?:please )?tell me (.+)",q,re.I)
    if wrapped:q=wrapped[1]
    if q.lower().startswith("please "): q=q[7:]
    # Correct a few unambiguous, transposed cue words only at the question
    # boundary. Never fuzzy-match an entity, predicate polarity, or number.
    q=re.sub(r"^(?:wher|whre|wheer)\b","where",q,flags=re.I)
    q=re.sub(r"^wich\b","which",q,flags=re.I)
    return q


def _location_clause(clause):
    a=re.fullmatch(rf"({REF}) (?:is (?:kept|stored|stroed|placed|located) (?:in|inside|insdie|within)|is (?:in|inside|insdie|within)|sits inside) ({REF})",clause,re.I)
    b=re.fullmatch(rf"({REF}) (?:contains|contians) ({REF})",clause,re.I)
    if a and all(_ok(x) for x in a.groups()):
        return a[1],a[2]
    if b and all(_ok(x) for x in b.groups()):
        return b[2],b[1]
    return None


def _location(parts,q):
    m=re.fullmatch(rf"(?:where (?:is|can I find|would I find|can you find) ({REF})|where can ({REF}) be found|where ({REF}) is)\?",q,re.I)
    if not m:return None
    target=next(x for x in m.groups() if x)
    pairs=[_location_clause(p) for p in parts[:-1]]
    if not _ok(target) or not all(pairs):return None
    # Each relation's subject/object and direction is explicit. The existing
    # containment checker checks cycles, unknown names and inconsistent paths.
    canonical=". ".join(f"{a} is inside {b}" for a,b in pairs)+f". Where is {target}?"
    return Proposal("motif_containment",canonical,parts[:-1])


COMPARATIVES=("taller","shorter","older","younger","heavier","lighter","faster","slower","longer")
EXTREMES=("tallest","shortest","oldest","youngest","heaviest","lightest","fastest","slowest","longest")
ALIASES={"stands taller than":"taller","stands shorter than":"shorter","weighs more than":"heavier","weighs less than":"lighter","runs faster than":"faster","runs slower than":"slower"}


def _comparison_clause(clause):
    m=re.fullmatch(rf"({REF}) is ({'|'.join(COMPARATIVES)}) than ({REF})",clause,re.I)
    a=re.fullmatch(rf"({REF}) ({'|'.join(ALIASES)}) ({REF})",clause,re.I)
    p=m or a
    if not p or not _ok(p[1]) or not _ok(p[3]):return None
    return p[1],(p[2].lower() if m else ALIASES[p[2].lower()]),p[3]


def _comparison(parts,q):
    m=re.fullmatch(rf"(?:who|which(?: (?:object|item|person|animal|option|one))?) is (?:the )?({'|'.join(EXTREMES)})\?",q,re.I)
    a=re.fullmatch(r"(?:who|which(?: object| item| person| one)?) (?:has (?:the )?(most|least) weight|weighs (?:the )?(most|least))\?",q,re.I)
    if not (m or a):return None
    extreme=m[1].lower() if m else ("heaviest" if (a[1] or a[2]).lower()=="most" else "lightest")
    facts=[_comparison_clause(p) for p in parts[:-1]]
    if not all(facts):return None
    canonical=". ".join(f"{left} is {role} than {right}" for left,role,right in facts)+f". Which object is {extreme}?"
    return Proposal("motif_comparison",canonical,parts[:-1])


VERBS={"opens":"opened","unlocks":"unlocked","fits":"fitted","covers":"covered",
       "protects":"protected","contains":"contained","supports":"supported"}
def _relation_clause(clause):
    a=re.fullmatch(rf"({REF}) ({'|'.join(VERBS)}) ({REF})",clause,re.I)
    b=re.fullmatch(rf"({REF}) is ({'|'.join(v for v in VERBS.values() if v!='fitted')}) by ({REF})",clause,re.I)
    p=a or b
    if not p or not _ok(p[1]) or not _ok(p[3]):return None
    if a:return p[1],p[2].lower(),p[3]
    verb=next(v for v,past in VERBS.items() if past==p[2].lower())
    return p[3],verb,p[1]


def _analogy(parts,q):
    if len(parts)!=3:return None
    m=re.fullmatch(rf"(?:in the second relationship,? what corresponds to ({REF})|what (?:corresponds to|plays the same role as) ({REF}) in the second relationship)\?",q,re.I)
    if not m:return None
    target=next(x for x in m.groups() if x)
    facts=[_relation_clause(p) for p in parts[:-1]]
    if not _ok(target) or not all(facts):return None
    canonical=". ".join(f"{left} {verb} {right}" for left,verb,right in facts)+f". In the second relationship, what corresponds to {target}?"
    return Proposal("motif_analogy",canonical,parts)


def proposals(text,preferred=()):
    parts=segments(text)
    if len(parts)<2 or not parts[-1].endswith("?"):
        return ()
    q=_query(parts)
    # Only a recognized initial scope wrapper is omitted. All original
    # asserted clauses have to match the chosen typed motif.
    original=parts
    if re.match(r"^given that ",parts[0],re.I):
        parts=(parts[0][11:],*parts[1:])
    candidates=[]
    for parser in (_location,_comparison,_analogy):
        found=parser(parts,q)
        if found is not None:
            evidence=original if found.route=="motif_analogy" else original[:-1]
            candidates.append(Proposal(found.route,found.canonical,evidence))
    # With zero or one complete proposal, a sequence rank cannot alter its
    # position. All motif verifiers have already run; do not infer needlessly.
    if len(candidates)<2:
        return tuple(candidates)
    from .model.pathway_routing import resolve_order
    hints=sequence_hint(text) or {}
    labels=hints.get("labels",[])
    expected={"motif_containment":"location","motif_comparison":"comparison","motif_analogy":"relationship"}
    rank={name:i for i,name in enumerate(resolve_order(preferred))}
    # Never filter competing candidates by a probability or an owner vote.
    return tuple(sorted(candidates,key=lambda p:(rank.get(p.route,len(rank)),-labels.count(expected[p.route]),p.route)))


def containment_followup(evidence,question):
    """Resolve explicit named targets in a recent, supported turn only."""
    if not isinstance(question,str) or not isinstance(evidence,(list,tuple)) or not 1<=len(evidence)<MAX_SEGMENTS:
        return None
    q=re.fullmatch(rf"(?:and where is ({REF})|where is ({REF}) then)\?",question.strip(),re.I)
    if not q:return None
    target=next(x for x in q.groups() if x)
    if not _ok(target):return None
    facts=tuple(re.sub(r"^given that ","",str(p),flags=re.I) if i==0 else str(p) for i,p in enumerate(evidence))
    pairs=[_location_clause(p) for p in facts]
    if not all(pairs) or _key(target) not in {_key(x) for pair in pairs for x in pair}:
        return None
    return ". ".join(str(p) for p in evidence)+f". Where is {target}?"
