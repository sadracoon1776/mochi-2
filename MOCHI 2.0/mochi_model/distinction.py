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


def comparison_demand(text):
    """Recognize an ordinary request to compare two explicitly quoted phrases.

    A quoted question or command is only language data; never dispatch it.
    Complete outer wording and both delimiters are required.
    """
    if not isinstance(text,str) or not 0<len(text.strip())<=560:
        return None
    value=text.strip().translate(str.maketrans({"“":'"',"”":'"',"‘":"'","’":"'"}))
    quoted=r'(?:"([^"\r\n]{1,240})"|\'([^\r\n]{1,240}?)\')'
    for grammar in (
        r"(?:what is|what's|explain) the difference between "+quoted+r" and "+quoted,
        r"(?:are|do) "+quoted+r" and "+quoted+r" (?:the same|mean the same thing)",
        r"does "+quoted+r" mean the same(?: thing)? as "+quoted,
        r"is "+quoted+r" the same as "+quoted,
    ):
        match=re.fullmatch(grammar+r"[.?! ]*",value,re.I)
        if match:
            phrases=tuple(v for v in match.groups() if v is not None)
            if len(phrases)==2 and all(v.strip() for v in phrases):
                return phrases
    return None


def _speaker_modal_frame(text):
    """Simple literal I/you copula or modal clause, not a motive detector."""
    raw=text.strip()
    q=_normalized(raw)
    q=re.sub(r"^(?:mochi,? |hey mochi,? )","",q)
    q=re.sub(r"\b(?:i'm|you're)\b",lambda m:"i am" if m[0]=="i'm" else "you are",q)
    q=re.sub(r"\b(?:can't|cannot)\b","can not",q)
    mod=r"(can|could|would|should|must|might|may)"
    verb=r"([a-z]{2,24})(?: ([a-z0-9][a-z0-9 '-]{0,60}))?"
    def frame(who,act,modal,pred,arg,negative=False):
        argument=arg or ""
        if re.search(r"\b(?:and|or|but|unless|if|except|never|without|maybe|probably|possibly|not)\b",argument):
            return None
        return (who,act,modal,pred,argument,bool(negative))
    if m:=re.fullmatch(mod+r" (i|you) (not )?"+verb,q):
        return frame(m[2],"question",m[1],m[4],m[5],m[3])
    if m:=re.fullmatch(r"(i|you) "+mod+r" (not )?"+verb,q):
        return frame(m[1],"question" if raw.endswith("?") else "report",m[2],m[4],m[5],m[3])
    if m:=re.fullmatch(r"(am|are) (i|you) (not )?([a-z][a-z0-9 '-]{0,60})",q):
        if (m[1],m[2]) in {("am","i"),("are","you")}:
            return frame(m[2],"question","copula","be",m[4],m[3])
    if m:=re.fullmatch(r"(i am|you are) (not )?([a-z][a-z0-9 '-]{0,60})",q):
        return frame(m[1].split()[0],"question" if raw.endswith("?") else "report","copula","be",m[3],m[2])
    return None


def _reported_frame(text):
    """An exact attributed/conditional/uncertain wrapper, never proof."""
    if text.strip().endswith("?"):
        return None
    q=_normalized(text)
    if m:=re.fullmatch(r"(?:[a-z][a-z0-9_-]{0,39}|the [a-z][a-z0-9_-]{0,39}) (?:said|reported|claimed|stated|wrote) (?:that )?(.+)",q):
        return ("report",m[1])
    if m:=re.fullmatch(r"(?:if|suppose|imagine) (.+)",q):
        return ("condition",m[1])
    if m:=re.fullmatch(r"i (?:think|believe|suspect) (?:that )?(.+)",q):
        return ("belief",m[1])
    if m:=re.fullmatch(r"([a-z][a-z0-9_-]{0,39}(?: [a-z][a-z0-9_-]{0,39}){0,2}) (?:might|may) be (.+)",q):
        return ("uncertain",m[1]+" is "+m[2])
    return None


def assistant_activity_reply(text):
    """Ground personal questions in the software role, not the owner's facts."""
    from mochi.consolidation import assistant_personal_target
    target=assistant_personal_target(text)
    field=target[1] if target else None
    if field is None:
        # A literal physical activity remains about the assistant even if
        # the user supplies a simple object/time phrase. No owner referent
        # may be present, and no software reading claim is inferred.
        q=_normalized(text)
        if re.search(r"\b(?:my|me|i|our|us)\b",q):
            return None
        physical={"sleep","eat","drink","exercise","drive","travel"}
        frame=speaker_frame(text)
        if frame and frame[0:2]==("assistant","question") and frame[2] in physical:
            field=frame[2]
        else:
            modal=_speaker_modal_frame(text)
            if modal and modal[0:3] in {("you","question","can"),("you","question","could")} and modal[3] in physical and not modal[5]:
                field=modal[3]
    replies={
        "sleep":"I don't sleep like a person; I run when the local program is active.",
        "eat":"I don't eat food; I'm software. I can still help with recipes or food questions.",
        "drink":"I don't drink or have human senses of taste; I can discuss drinks and ingredients.",
        "exercise":"I don't have a physical body that exercises; I can help you think through your own activities.",
        "drive":"I don't have a body or vehicle to drive. I won't claim to have driven anywhere.",
        "travel":"I don't travel physically; I run here as local software.",
        "live":"I don't have a human home or bodily life; I run as your local assistant on this computer.",
        "study":"I don't attend school. I can use provided reference material and reviewed local lessons.",
        "read":"I can read text you provide and accessible local documents. I won't claim to have read a particular source without checking.",
        "like":"I don't have human sensory preferences of my own. What do you like about it?",
        "love":"I don't have human sensory preferences or personal experiences. I can discuss the topic with you.",
        "enjoy":"I don't have human sensory preferences or personal experiences. I can talk about the topic with you.",
    }
    if field=="preference" and re.fullmatch(r"what (?:is|are) your favorite .+",_normalized(text)):
        return field,"I'm a program, so I don't have human favorites of my own. What's yours?"
    return (field,replies[field]) if field in replies else None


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
    ma,mb=_speaker_modal_frame(left),_speaker_modal_frame(right)
    if ma and mb and ma[3:5]==mb[3:5]:
        if ma[0]!=mb[0]:
            return result("speaker_subject_difference","The first- and second-person roles differ. Do not transfer a claim between speaker and addressee.",(ma[0],mb[0],ma[3]))
        if ma[1]!=mb[1] and ma[2]==mb[2] and ma[5]==mb[5]:
            return result("speech_act_difference","One utterance asks a question or may make a request; the other makes a report. A question or request is not an asserted fact or a completed action.",(ma[1],mb[1],ma[3]))
        if ma[5]!=mb[5] and ma[:5]==mb[:5]:
            return result("polarity_difference","One clause negates the other. Do not treat their meaning as equivalent.")
        if ma[:2]==mb[:2] and ma[5]==mb[5] and ma[2]!=mb[2]:
            return result("modality_difference","The modal verbs differ. Ability, obligation and possibility cannot be treated as interchangeable.")
    for wrapped,plain in ((left,b),(right,a)):
        scope=_reported_frame(wrapped)
        if scope and scope[1]==plain:
            reasons={
                "report":("attribution_difference","One phrase attributes the statement to a speaker; the other directly asserts it. A report alone does not establish its truth."),
                "condition":("conditional_difference","One phrase states a condition or hypothetical; the other asserts the claim. The condition is not evidence that it actually holds."),
                "belief":("belief_difference","One phrase expresses a belief or interpretation; the other directly asserts the claim. A belief is not independent verification."),
                "uncertain":("certainty_difference","One phrase marks a possibility; the other asserts the state. Possibility is not confirmation."),
            }
            kind,reason=reasons[scope[0]]
            return result(kind,reason,(scope[0],))
    if a==b:
        if left.strip().endswith("?")!=right.strip().endswith("?"):
            return result("speech_act_difference","The wording matches but one is marked as a question. Do not turn a question into an asserted fact without context.")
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
