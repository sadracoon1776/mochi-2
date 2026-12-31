"""House-built distinction reviewer. Pure bounded proposals; never truth or authority."""
from __future__ import annotations
import re
from decimal import Decimal
from mochi.consolidation import speaker_frame


_KEYWORD_ALIASES={
    "kid":"child","boy":"child","girl":"child","children":"child",
    "youngster":"child","schoolchild":"child",
    # Preserve vehicle subtypes. A lorry is a truck; a bus is not a car.
    "automobile":"car","automobiles":"car","cars":"car",
    "lorry":"truck","lorries":"truck","trucks":"truck","buses":"bus","motorcoach":"bus",
    "hit":"collision","struck":"collision","crash":"collision","accident":"collision",
    "eroding":"erosion","eroded":"erosion","migratory":"migration","migrating":"migration","cranes":"crane",
    "timetable":"schedule","draught":"draft","inundated":"flood","flooded":"flood","flooding":"flood",
    "fiction":"fictional","story":"fictional","stories":"fictional",
}
_KEYWORD_STOP=set("the a an that this was is were been by to of for and or it in "
                  "unknown unidentified unnamed reportedly context outcome report incident person "
                  "what when which who where how new could would should found out after all "
                  "just really real got someone something about told i you they we "
                  "changed altered reported reportedly delayed observed allegedly damaged "
                  "happened update latest did has have had get hear heard any after still involved ".split())


def report_words(text):
    text=re.sub(r"\briverbanks?\b","river bank",text.casefold())
    # This established idiom is a different sense, not a river/finance bank.
    text=re.sub(r"\bbanks? of (?:fog|mist|clouds)\b","atmospheric fog",text)
    normalized={_KEYWORD_ALIASES.get(word,word) for word in re.findall(r"[a-z][a-z0-9-]{2,40}",text)
                if word not in _KEYWORD_STOP}
    # Classification and generic review words are cues to recheck, not topic
    # identity. Otherwise any unrelated fictional question wakes every story.
    return normalized-{"fictional","account","said","classification","verified","unverified"}


def report_numbers(text):
    # Label numbers are discriminators, not evidence. Never let numbers alone
    # select a report or merge separately identified events.
    return set(re.findall(r"(?<!\w)\d{1,8}(?!\w)",text))


VEHICLES={"bus","car","truck"}
CONTRASTED=({"guitar","drum","fish"}, {"bird","construction"}, {"marine","document"},
            {"garden","hospital"}, {"window","letter"}, {"river","savings"})

def report_query(text):
    return (report_words(text),report_numbers(text),
            bool(re.search(r"\b(?:found out what happened|turns out|it was just a story|new evidence about|correction to)\b",text,re.I)),
            bool(re.search(r"\b(?:and|or|versus|vs|both|compare|between)\b",text,re.I)))


def report_overlap(query,known,label_numbers):
    """Return contextual lexical candidate tokens, or no eligible match."""
    words,numbers,correction,multi_topic=query
    overlap=words&known
    if numbers and label_numbers and not numbers&label_numbers:
        return None
    asked_vehicle=words&VEHICLES
    saved_vehicle=known&VEHICLES
    if asked_vehicle and saved_vehicle and not asked_vehicle&saved_vehicle:
        return None
    if any(words&group and known&group and not (words&known&group) for group in CONTRASTED):
        return None
    if not multi_topic and any(len(words&group)>1 and known&group and (words&group)!=(known&group) for group in CONTRASTED):
        return None
    if "draft" in known and known&{"window","letter"} and not words&known&{"window","letter"}:
        return None
    if saved_vehicle and "collision" in known:
        if not (asked_vehicle or "vehicle" in words or "collision" in words or correction):
            return None
        if "vehicle" in words:
            overlap.add("vehicle")
    if len(overlap)>=2 or (len(overlap)==1 and correction):
        return tuple(sorted(overlap | (numbers & label_numbers)))
    return None


_CONCEPT_PAIRS={
    frozenset(("observation","inference")):"An observation is directly recorded; an inference is a conclusion drawn from evidence.",
    frozenset(("intent","objective")):"Intent describes the purpose or motivation; an objective is the target outcome.",
    frozenset(("capability","allowance")):"Capability describes ability; allowance describes permission or a limit.",
    frozenset(("relevance","reliability")):"Relevance describes whether information bears on the question; reliability describes how dependable its support is.",
    frozenset(("activation","reliability")):"Activation describes what is relevant now; reliability describes how dependable it is.",
    frozenset(("memory","prediction")):"Memory retains earlier information; prediction estimates an outcome not yet observed.",
    frozenset(("propagation","convergence")):"Propagation spreads a signal outward; convergence brings paths or information together.",
    frozenset(("reinforcement","reward")):"Reinforcement adjusts future route preference; a reward is an outcome signal used to guide that adjustment.",
    frozenset(("repeatability","correctness")):"Repeatability measures consistency; correctness requires a valid answer or evidence.",
    frozenset(("chilly","cold")):"Chilly and cold overlap in meaning, but chilly often indicates mild cold; neither specifies an exact temperature.",
}
_NEGATIONS={"not","never","no","without","cannot","can't","dont","don't","isn't","wasn't"}
_TIMES={"yesterday","today","tomorrow","formerly","previously","currently","now","later"}

def _normalized(text):
    return " ".join(text.casefold().replace("’","'").strip().rstrip(".?! ").split())


def work_exchange(text):
    """The start of a speaker-aware dialogue, using the shared syntax cue."""
    frame=speaker_frame(text)
    if frame == ("owner","report","work","simple"):
        return ("owner","report","employment")
    if frame == ("owner","report","working","activity"):
        return ("owner","report","activity")
    if frame and frame[0]=="assistant" and frame[2] in {"work","working"}:
        if frame[3] in {"where","what"} or frame[3].startswith(("yes_no:", "past_")):
            return ("assistant","question","employment")
        if frame[3] in {"activity","yes_no","simple"}:
            return ("assistant","question","function")
    if not isinstance(text,str) or len(text)>120:
        return None
    q=_normalized(text)
    if re.fullmatch(r"(?:how long have you worked(?: there| at .+| for .+)?|where did you work previously|when did you (?:last )?change jobs)",q):
        return ("assistant","question","employment")
    if re.fullmatch(r"(?:what do you do for work|do you have a job|what is your job|what's your job)",q):
        return ("assistant","question","employment")
    if re.fullmatch(r"(?:do you work|you work|you working)(?: right now| now)",q):
        return ("assistant","question","function")
    return None


def _tokens(text):
    return re.findall(r"[a-z][a-z0-9'-]*|[+-]?\d+(?:\.\d+)?",text)

def pair_fingerprint(left,right):
    import hashlib
    import json
    return hashlib.sha256(json.dumps(sorted((_normalized(left),_normalized(right))),
                                    ensure_ascii=False,separators=(",",":")).encode("utf-8")).hexdigest()


def compare(left,right):
    """Bounded lexical/structural distinction. Not a semantic truth classifier."""
    if not all(isinstance(v,str) and 0<len(v.strip())<=240 for v in (left,right)):
        return None
    a,b=map(_normalized,(left,right))
    def result(kind,reason,features=()):
        return {"classification":kind,"reason":reason,"features":list(features),
                "source":"house_distinction_reviewer","authority":"none"}
    sa,sb=speaker_frame(left),speaker_frame(right)
    if sa and sb and sa[2]==sb[2] and sa[0]!=sb[0]:
        return result("speaker_subject_difference","The action matches, but the owner and assistant are different subjects. Do not transfer facts between them.",(sa[0],sb[0],sa[2]))
    if sa and sb and sa[0]==sb[0] and sa[2]==sb[2] and sa[1]!=sb[1]:
        return result("speech_act_difference","One clause asks and another reports. A question is not an asserted fact.",(sa[1],sb[1],sa[2]))
    if a==b:
        return result("same_wording","The normalized wording matches. This does not verify the underlying claim.")
    from mochi.consolidation import demand_signature
    if left.rstrip().endswith("?") and right.rstrip().endswith("?"):
        dl,dr=demand_signature(left),demand_signature(right)
        if dl==dr and dl[0]!="literal":
            return result("same_question_intent","Both questions resolve to the same bounded demand. Re-evaluate current evidence; this is not a cached answer.")
    if definition:=_CONCEPT_PAIRS.get(frozenset((a,b))):
        return result("related_distinct",definition)
    ta,tb=_tokens(a),_tokens(b)
    if len(ta)==len(tb):
        differences=[(x,y) for x,y in zip(ta,tb) if x!=y]
        if len(differences)==1 and (definition:=_CONCEPT_PAIRS.get(frozenset(differences[0]))):
            return result("related_distinct",definition)
    # Exact signed decimal values in common metric dimensions only. A
    # subject or remaining phrase must match; no density/volume guesses.
    units={"mm":("length",Decimal("0.001")),"cm":("length",Decimal("0.01")),
           "m":("length",Decimal(1)),"km":("length",Decimal(1000)),
           "mg":("mass",Decimal("0.001")),"g":("mass",Decimal(1)),"kg":("mass",Decimal(1000)),
           "ml":("volume",Decimal("0.001")),"l":("volume",Decimal(1))}
    metric=r"([+-]?\d{1,12}(?:\.\d{1,8})?)\s*(mm|cm|km|mg|kg|ml|m|g|l)\b(.*)"
    ma,mb=re.fullmatch(metric,a),re.fullmatch(metric,b)
    if ma and mb and ma[3].strip()==mb[3].strip():
        da,fa=units[ma[2]];db,fb=units[mb[2]]
        if da!=db:
            return result("dimension_difference","These quantities measure different dimensions; do not equate them.")
        if Decimal(ma[1])*fa==Decimal(mb[1])*fb:
            return result("same_numeric_value","The explicit metric quantities convert to the same value for the same subject.",(da,))
        return result("quantity_difference","The explicit metric quantities have different converted values.",(da,))
    math_frame=r"([+-]?\d+(?:\.\d+)?)\s*([+*/-])\s*([+-]?\d+(?:\.\d+)?)"
    x=re.fullmatch(math_frame,a.translate(str.maketrans({"×":"*","÷":"/","−":"-"})))
    y=re.fullmatch(math_frame,b.translate(str.maketrans({"×":"*","÷":"/","−":"-"})))
    if x and y and (x[1],x[3])==(y[1],y[3]) and x[2]!=y[2]:
        return result("operator_difference","The operands match but the mathematical operators differ; don't collapse them.")
    from .pattern_interpretation import _relation_clause
    one,two=_relation_clause(a),_relation_clause(b)
    if one and two:
        if one==two:
            return result("same_typed_demand","The supported active/passive role mapping matches; this is not factual proof.",(one[1],))
        if one[1]==two[1] and (one[0],one[2])==(two[2],two[0]) and one[0]!=one[2]:
            return result("role_direction_difference","The same predicate and entities have reversed roles. Do not substitute one claim for the other.")
        if one[0]==two[0] and one[2]==two[2] and one[1]!=two[1]:
            return result("predicate_difference","The entities match, but the predicates differ. Do not infer they are equivalent.")
    if len(ta)==len(tb)==1:
        ca,cb=(_KEYWORD_ALIASES.get(ta[0],ta[0]),_KEYWORD_ALIASES.get(tb[0],tb[0]))
        if ca==cb and ca not in {"collision","fictional"}:
            return result("lexical_equivalent","These are recognized word variants in this limited frame; not proof that two events are identical.",(ca,))
    from mochi.knowledge_reconciliation import reviewed_relation, incompatible_values
    first,second=reviewed_relation(left),reviewed_relation(right)
    if first and second and first[:2]==second[:2]:
        if incompatible_values(first[0],first[2],second[2]):
            return result("incompatible_values","The exact typed subject has incompatible stated values. Current evidence must decide.",(first[0],))
        if first[2]==second[2]:
            return result("same_typed_demand","The bounded relation and value match; independent support is not established.",(first[0],))
    na,nb=set(ta)&_NEGATIONS,set(tb)&_NEGATIONS
    if na!=nb and [v for v in ta if v not in _NEGATIONS]==[v for v in tb if v not in _NEGATIONS]:
        return result("polarity_difference","These statements differ in negation; do not merge them.")
    qa,qb=[v for v in ta if re.fullmatch(r"[+-]?\d+(?:\.\d+)?",v)],[v for v in tb if re.fullmatch(r"[+-]?\d+(?:\.\d+)?",v)]
    if qa!=qb and qa and qb and [v for v in ta if v not in qa]==[v for v in tb if v not in qb]:
        if len(qa)==len(qb) and all(Decimal(x)==Decimal(y) for x,y in zip(qa,qb)):
            return result("same_numeric_value","The decimal representations differ but the literal numeric values and surrounding wording match.")
        return result("quantity_difference","The literal quantities differ. No unit conversion or equivalence was assumed.")
    time_a,time_b=set(ta)&_TIMES,set(tb)&_TIMES
    if time_a!=time_b and time_a and time_b and [v for v in ta if v not in _TIMES]==[v for v in tb if v not in _TIMES]:
        return result("temporal_difference","The time qualifiers differ; preserve separate versions.")
    wa,wb=report_words(left),report_words(right)
    if any(wa&group and wb&group and not wa&wb&group for group in (VEHICLES,*CONTRASTED)):
        return result("context_difference","Related words carry different subtype or contextual markers. Do not merge these reports.")
    if wa and wb and wa&wb:
        return result("related_uncertain","There is shared vocabulary, but no supported equivalence. Retain both until context or evidence distinguishes them.",tuple(sorted(wa&wb)))
    return result("uncertain","No supported equivalence or contrast was identified in the bounded local reviewer.")
