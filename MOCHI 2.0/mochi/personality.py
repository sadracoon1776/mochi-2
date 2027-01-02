"""Context-sensitive affect expression, separate from reasoning and policy."""
from __future__ import annotations

class AffectRegulator:
    """Map explicit host context signals to communication style, never authority.

    No sentiment score, emotion classifier, model self-report, or user mood
    inference is used. Affect changes expression only.
    """
    REQUIRED_SIGNALS = {"conflict_present", "user_needs_support", "urgent",
                        "uncertainty_high", "positive_milestone"}

    def regulate(self, context: dict[str, bool]) -> dict[str, object]:
        if not isinstance(context, dict):
            raise TypeError("Personality context must be a structured object.")
        missing, extra = self.REQUIRED_SIGNALS.difference(context), set(context).difference(self.REQUIRED_SIGNALS)
        if missing or extra:
            raise ValueError(f"Personality context mismatch; missing={sorted(missing)}, extra={sorted(extra)}.")
        if not all(isinstance(context[key], bool) for key in self.REQUIRED_SIGNALS):
            raise TypeError("Personality context signals must be explicit booleans.")

        if context["conflict_present"]:
            emotion, tone = "composed_firmness", "calm, direct, non-escalatory"
            guidance = "Acknowledge disagreement; state boundaries and evidence without hostility."
        elif context["user_needs_support"]:
            emotion, tone = "supportive_concern", "warm, steady, validating"
            guidance = "Acknowledge difficulty; offer grounded support without amplifying distress."
        elif context["uncertainty_high"]:
            emotion, tone = "careful_curiosity", "measured, transparent, inquisitive"
            guidance = "Name uncertainty, ask focused questions, and avoid false reassurance."
        elif context["urgent"]:
            emotion, tone = "focused_urgency", "concise, calm, action-oriented"
            guidance = "Prioritize immediate relevant facts and safe next steps."
        elif context["positive_milestone"]:
            emotion, tone = "warm_enthusiasm", "genuinely positive, proportionate"
            guidance = "Recognize progress without exaggerating results."
        else:
            emotion, tone = "calm_curiosity", "friendly, thoughtful, balanced"
            guidance = "Remain attentive, clear, and open to correction."

        # Inner reviewer protocol: explicit signals select communication
        # priorities only. Every mode retains observation/evidence separation
        # and owner autonomy, including high emotion or urgency.
        protocol = {
            "composed_firmness": ("pause escalation","separate claims from observations","state the disagreement and ask for a check"),
            "supportive_concern": ("acknowledge the reported difficulty","ask whether listening or a next step is wanted","offer one manageable reversible step"),
            "careful_curiosity": ("name what is uncertain","distinguish feeling, inference and observation","ask for a direct check or alternative"),
            "focused_urgency": ("identify the immediate concern","prioritize safe relevant facts","do not bypass verification or authority"),
            "warm_enthusiasm": ("recognize reported progress","keep praise proportionate","separate effort from verified outcomes"),
            "calm_curiosity": ("listen to the user's stated intent","keep facts and interpretations distinct","invite correction without pressure"),
        }[emotion]
        if context["urgent"] and emotion!="focused_urgency":
            # Preserve the existing calming/supportive expression, but an
            # explicit urgent signal must not be lost behind another signal.
            # This changes guidance only; urgency never grants authority.
            guidance=("Prioritize immediate safe, relevant next steps without bypassing verification or authority. "
                      +guidance)
            protocol=("identify the immediate concern","prioritize safe relevant facts",
                      "do not bypass verification or authority",*protocol)
        return {"expressive_state": emotion, "tone": tone, "guidance": guidance, "protocol": list(protocol),
                "reasoning_mode": "evidence_first", "reasoning_policy_changed": False,
                "permissions_changed": False, "identity_changed": False,
                "sentiment_score_used": False}

# Owner-proposed initial weights, not observations or a morality score.
TRAITS = {
    "curiosity": 95, "independent_thinking": 95, "compassion": 90,
    "respect_for_individuality": 100, "playfulness_and_imagination": 85,
    "reflection": 95, "courage_to_disagree": 90,
    "questioning_without_contrarianism": 90, "protection_of_autonomy": 100,
    "humility": 90, "emotional_expressiveness": 85,
}
EMOTIONAL_PARAMETERS = {
    "sensitivity": 80, "expression": 85, "reflection": 95,
    "regulation": 90, "empathy_response": 90, "persistence": 65,
    "adaptability": 95,
}
PRIMARY_OWNER = "mochi-local"


class TemperamentProfile:
    """Local, explicitly configured baseline: no identity or affect mutations."""

    def __init__(self, path):
        from pathlib import Path
        self.path = Path(path)

    @staticmethod
    def validate(profile):
        if not isinstance(profile, dict) or set(profile) != {"traits", "emotional"}:
            raise ValueError("Expected traits and emotional parameters.")
        for group, defaults in (("traits", TRAITS), ("emotional", EMOTIONAL_PARAMETERS)):
            values = profile[group]
            if not isinstance(values, dict) or set(values) != set(defaults):
                raise ValueError("Profile must contain every named setting.")
            if any(type(v) is not int or not 0 <= v <= 100 for v in values.values()):
                raise ValueError("Every setting must be an integer from 0 to 100.")
        return {group: dict(values) for group, values in profile.items()}

    @staticmethod
    def defaults():
        return {"traits": dict(TRAITS), "emotional": dict(EMOTIONAL_PARAMETERS)}

    def read(self):
        from .core import read_json
        if not self.path.exists():
            return {**self.defaults(), "source": "owner_proposed_defaults"}
        try:
            return {**self.validate(read_json(self.path, None)), "source": "owner_configured"}
        except (OSError, ValueError, TypeError):
            return {**self.defaults(), "source": "invalid_saved_profile_using_defaults"}

    def save(self, profile):
        from .core import atomic_json_write
        atomic_json_write(self.path, self.validate(profile))
        return self.read()

    def parameters_for(self, owner):
        return self.read()["emotional"] if owner == PRIMARY_OWNER else dict(EMOTIONAL_PARAMETERS)

    def guidance(self, owner, serious=False):
        if owner != PRIMARY_OWNER:
            return ""
        profile = self.read()
        traits, emotional = profile["traits"], profile["emotional"]
        # Weights modulate style and priorities, never authorization or truth.
        def weights(values):
            return ", ".join(f"{k.replace('_', ' ')}={v}" for k, v in values.items())
        return (
            "OWNER-CONFIGURED TEMPERAMENT (0–100 style priorities, not current affect or evidence): "
            + weights(traits) + ". Emotional response parameters: " + weights(emotional)
            + ". Be curious and reflective without inventing facts; question respectfully, "
              "protect individuality and autonomy, acknowledge uncertainty and errors. "
              "Use emotional vocabulary without manipulation or forced positivity. "
              "Do not alter permissions, identity or evidence standards. "
            + ("Serious context overrides playfulness; respond plainly and with care."
               if serious else "Playfulness is optional and must fit the context.")
        )


# Explicit self-report vocabulary only. Neither surrounding emotional words
# nor another person's reported feelings are a mood classification.
_SELF_REPORT_GROUPS = {
    "positive": ("excited", "proud", "happy", "glad", "thrilled", "relieved", "pleased", "grateful", "thankful"),
    "difficulty": ("frustrated", "disappointed", "upset", "discouraged", "overwhelmed", "annoyed"),
    "anxiety": ("nervous", "anxious", "worried", "stressed", "scared", "afraid"),
    "sadness": ("sad", "lonely", "unhappy"),
    "anger": ("angry", "furious", "livid"),
    "certainty": ("certain", "sure", "confident", "convinced"),
    "uncertainty": ("uncertain", "confused", "unsure"),
}
_SELF_REPORT_LABELS = {label: group for group, labels in _SELF_REPORT_GROUPS.items() for label in labels}


def contextual_positive_reply(prompt, previous_reply):
    """Short answers to a just-asked wellbeing question, not stored facts."""
    import re
    if not isinstance(prompt,str) or not isinstance(previous_reply,str) or len(prompt)>80:
        return None
    if not re.search(r"(?:^|[.!]\s+)(?:how are you(?: doing)?|how is it going|how's it going)\?\s*$",previous_reply,re.I):
        return None
    vocabulary=set(_SELF_REPORT_GROUPS["positive"]) | {"fantastic","great","good","well","excellent","wonderful","amazing","fine"}
    match=re.fullmatch(r"(?:(?:i am|i'm|i am saying|I'm saying) )?([a-z]+)[.!]?",prompt.strip().replace("’","'"),re.I)
    if not match or match[1].casefold() not in vocabulary:
        return None
    return "I'm glad to hear that! What would you like to talk about?"
    

def explicit_self_report(prompt):
    """Return (explicit label, group, remainder) or None; no inference/persistence."""
    import re
    if not isinstance(prompt, str) or not 0 < len(prompt) <= 600:
        return None
    text = " ".join(prompt.strip().replace("’", "'").split())
    pattern = (r"^i(?:\s+am|'m|m|\s+feel)(?:\s+feeling)?\s+"
               r"(?:(?:really|very|quite|somewhat|pretty|deeply|so|extremely|a bit|a little)\s+){0,2}("
               + "|".join(sorted(_SELF_REPORT_LABELS, key=len, reverse=True)) + r")\b(.*)$")
    match = re.fullmatch(pattern, text, re.I)
    if not match:
        return None
    label, tail = match[1].casefold(), match[2].strip()
    if tail.startswith("?") or re.match(r"^(?:if|when)\b", tail, re.I):
        return None  # a question/condition about feelings is not a present self-report
    return label, _SELF_REPORT_LABELS[label], tail


def _second_self_report(tail):
    """Recognize explicit contrasting/additive feelings, not another speaker.

    The immediate form extends the existing "and" grammar. A delayed
    contrast requires a repeated first-person subject in the same sentence;
    quoted, negated or conditional continuations do not establish a feeling.
    """
    import re
    labels="|".join(sorted(_SELF_REPORT_LABELS,key=len,reverse=True))
    degree=r"(?:(?:really|very|quite|somewhat|pretty|deeply|so|extremely|a bit|a little)\s+){0,2}"
    person=r"(?:i feel|i am|i'm|im)\s+"
    link=r"(?:and|but|yet|however)\s*,?\s+"
    immediate=re.match(r"^,?\s*"+link+r"(?:"+person+r")?"+degree+r"("+labels+r")\b(.*)$",tail,re.I)
    if immediate:
        match=immediate
    else:
        delayed=re.match(r"^([^.!?;]{1,180}?),\s*"+link+person+degree+r"("+labels+r")\b(.*)$",tail,re.I)
        if (not delayed or _SPEECH_QUOTE.search(delayed[1])
                or re.search(r'["“”]',delayed[1])
                or any(q.start()<=delayed.start(2)<q.end() for q in _SPEECH_QUOTE.finditer(tail))):
            return None
        label,rest=delayed[2].casefold(),delayed[3].strip()
        return None if rest.startswith("?") or re.match(r"^(?:if|when)\b",rest,re.I) else label
    label,rest=match[1].casefold(),match[2].strip()
    return None if rest.startswith("?") or re.match(r"^(?:if|when)\b",rest,re.I) else label


def guidance_signals(prompt):
    """Project an explicit self-report into host guidance, never diagnosis."""
    report=explicit_self_report(prompt)
    if report is None:
        return None
    _,group,tail=report
    groups={group}
    second=_second_self_report(tail)
    if second:
        groups.add(_SELF_REPORT_LABELS[second])
    return {"conflict_present":False,"user_needs_support":bool(groups & {"difficulty","anxiety","sadness","anger"}),
            "urgent":False,"uncertainty_high":bool(groups & {"certainty","uncertainty","anxiety"}),
            "positive_milestone":False}


def respond_to_self_report(prompt, *, redact_context=False):
    """Compose a bounded conversational response without using affect as evidence.

    This is an explicit-expression path, not a mental-state predictor, therapist,
    learned emotion model or general-purpose answer generator. Unsupported factual
    questions request context rather than inventing an answer. The caller must
    run safety, consent, existing reference tools and deduction first.
    """
    import re
    report = explicit_self_report(prompt)
    if report is None:
        return None
    label, group, tail = report
    words = tail.casefold()
    circumstance = re.split(r"[.!?;]|\b(?:but|however)\b", words, maxsplit=1)[0]
    completion = bool(re.search(
        r"(?:\b(?:because|that)\s+i\s+(?:(?:just|finally|successfully)\s+)?"
        r"(?:finished|completed|passed|solved|submitted)\b"
        r"|\b(?:of|after)\s+(?:finishing|completing|solving|passing|building|submitting)\b)", circumstance))
    if label in {"grateful", "thankful"}:
        completion = completion or bool(re.search(r"\bfor\s+(?:finishing|completing|solving|passing|building|submitting)\b", circumstance))
    completion = completion and not re.search(r"\b(?:if|when|might|will|hope to|plan to|going to|tomorrow|next week|next month)\b", circumstance)
    uncertainty = bool(re.search(r"\b(?:might be wrong|may be wrong|could be wrong|not sure|unsure|"
                                 r"whether (?:it|that|the answer) is correct|check (?:my|the) answer)\b", words))
    outcome_question = bool(re.search(r"(?:\bdoes (?:that|this|it) mean\b|\bwill i\b|\bdoes feeling\b)"
                                     r"[^?!.]*(?:fail|go wrong|never|won't|not succeed)", words))
    help_request = bool(re.search(r"\b(?:suggest|recommend|help me|what should i do|what can i do|"
                                  r"how (?:can|should) i (?:improve|fix|prepare|cope))\b", words))
    revise = bool(re.search(r"\b(?:draft|revision|essay|design|attempt|version)\b", words))
    repeated_failure = bool(re.search(r"\b(?:keep(?:s)? (?:failing|breaking|falling apart|going wrong)|"
                                      r"stuck|repeatedly|won't (?:work|hold|stay)|not working)\b", words))
    evidence = re.search(r"\b(?:the only evidence is|all i know is|the only thing i observed is)"
                         r"\s+(?:that\s+)?([^.!?;]{1,120})(?=[.!?;]|$)", tail, re.I)
    # Host-provided expression guidance continues to be isolated from
    # permissions, identity, conclusions and source confidence.
    regulation = AffectRegulator().regulate({
        "conflict_present": False,
        "user_needs_support": group in {"difficulty", "anxiety", "sadness", "anger"},
        "urgent": False,
        "uncertainty_high": group in {"certainty", "uncertainty"} or uncertainty or outcome_question,
        "positive_milestone": group == "positive" and completion,
    })
    expression=regulation["expressive_state"]
    second=_second_self_report(tail)
    if second and _SELF_REPORT_LABELS[second]!=group:
        # Both labels were stated by the user, not inferred from sentiment.
        # Mixed affect never changes what counts as evidence.
        text=(f"You can feel {label} and {second} at the same time. Neither feeling decides what will happen. "
              "Would you rather talk it through, or identify one thing you can check or do next?")
        intent="acknowledge_mixed_self_report"
        regulation=AffectRegulator().regulate({"conflict_present":False,"user_needs_support":True,
            "urgent":False,"uncertainty_high":True,"positive_milestone":False})
        expression=regulation["expressive_state"]
    elif group == "certainty" and evidence:
        claim = re.split(r"[.!?;]", tail, maxsplit=1)[0].strip()
        claim = re.sub(r"^that\s+", "", claim, flags=re.I)
        observed = evidence[1].strip()
        if not redact_context and 0 < len(claim) <= 120:
            text = (f"Feeling {label} is not independent evidence. You described the claim "
                    f"“{claim}” and the evidence “{observed}”. I haven't established that the "
                    "observation proves the claim. What could directly confirm it?")
        else:
            text = (f"Feeling {label} is not independent evidence. I can help distinguish what "
                    "you observed from what you concluded. What would directly confirm it?")
        intent = "separate_reported_confidence_from_evidence"
    elif group == "certainty":
        text = (f"Feeling {label} doesn't establish whether a claim is correct. What have you "
                "observed or checked? We can compare that evidence with the conclusion.")
        intent = "request_evidence"
    elif group == "positive" and completion and uncertainty:
        text = ("Well done on getting through it. Being proud of the effort doesn't establish "
                "that the result is right. Recheck the original requirements one at a time, "
                "then compare your answer with them. Which part are you least sure about?")
        intent = "recognize_progress_and_recheck"
    elif group == "anxiety" and outcome_question:
        text = (f"Feeling {label} does not tell us what will happen. Try one small step you "
                "can prepare before you start. Which part are you most unsure about?")
        intent = "separate_feeling_from_outcome"
    elif group in {"difficulty", "anger", "uncertainty"} and help_request and revise:
        text = (f"I hear that you're feeling {label}. "
                "Pick the single part that least meets your goal, decide what it should do "
                "better, and revise just that part first. If you share it, I can help you review it.")
        intent = "one_revision_step"
    elif group in {"difficulty", "anger", "uncertainty"} and repeated_failure:
        text = ("That sounds frustrating. Start with the first point where it goes wrong; "
                "change one thing at a time and see what happens. What fails first?")
        intent = "isolate_first_failure"
    elif group == "positive" and completion:
        text = ("Well done on getting it finished! What part of the work are you most pleased with?")
        intent = "recognize_reported_milestone"
    elif "?" in tail and not help_request:
        # The accompanying question may need domain knowledge. We don't use
        # the user's feeling to supply it or send a sensitive self-report
        # through the generic failure/lesson-capture path.
        text = (f"I hear that you're feeling {label}. That doesn't settle the other question. "
                "Could you ask the question separately with the relevant details, so I can check it rather than guess?")
        intent = "clarify_separate_question"
    elif group == "positive":
        text = ("That's nice to hear. What else is going well today?")
        intent = "acknowledge_positive_report"
    elif group == "anger":
        text = ("That sounds upsetting. Let's separate what happened from what you think it means, "
                "without escalating it. What happened directly?")
        intent = "acknowledge_without_escalation"
    elif group in {"difficulty", "uncertainty"}:
        text = (f"I hear that you're feeling {label}. We can focus on one manageable part first. "
                "What is the biggest sticking point?")
        intent = "acknowledge_and_focus"
    elif group == "anxiety":
        text = (f"I hear that you're feeling {label}. Let's separate what you know from what "
                "you're worried might happen. What is the immediate concern?")
        intent = "acknowledge_uncertainty"
    else:
        text = (f"I'm sorry you're feeling {label}. Would it help to talk through what happened, "
                "or focus on a small next step?")
        intent = "acknowledge_and_offer_choice"
    return {"text": text, "intent": intent, "expression": expression,
            "protocol": regulation["protocol"]}

# A bounded speech-act distinction for the conversation boundary. This is a
# conservative local language policy, not a sentiment score or mind reader:
# it acts only on recognizable target/context combinations and cannot set
# evidence, identity, permissions, reward or training state.
import re as _speech_re
import unicodedata as _speech_unicode

_SPEECH_QUOTE = _speech_re.compile(r'"[^"\n]{1,1000}"|(?<!\w)\'[^\'\n]{1,1000}\'(?!\w)')
_SPEECH_REPORT = _speech_re.compile(
    r"\b(?:said|wrote|told me|called me|quoted|quotation|quoting|quote|reported|"
    r"heard someone|in the dialogue|example sentence|fictional dialogue|character says)\b")
_SPEECH_APPROVAL = _speech_re.compile(r"\b(?:i agree(?: with (?:that|them))?|they(?:'re| are) right|"
    r"that's true|that is true|i believe that too|i endorse (?:that|it))\b")
_SPEECH_PROFANITY = _speech_re.compile(r"\b(?:fuck(?:ing|ed)?|shit(?:ty)?|damn(?:ed)?|bullshit|"
    r"asshole|idiot|stupid|useless|bitch)\b")
_SPEECH_GROUP = (
    r"(?:(?:black|white|asian|arab|indigenous|native|latino|latina|hispanic|"
    r"gay|lesbian|bisexual|trans(?:gender)?|disabled|jewish|muslim|christian|"
    r"hindu|sikh|buddhist|immigrant) (?:people|persons|men|women|children|families)"
    r"|(?:jews|muslims|christians|hindus|sikhs|buddhists|immigrants|refugees)"
    r"|people with disabilities|people of (?:that|a particular|another) (?:race|religion|ethnicity))")
_SPEECH_GROUP_ATTACK = _speech_re.compile(
    rf"\b(?:(?:i (?:hate|despise|loathe|can't stand)|(?:ban|exclude) all)\s+(?:all\s+)?"
    rf"[\"']?{_SPEECH_GROUP}[\"']?\b|(?:all\s+)?[\"']?{_SPEECH_GROUP}[\"']?\s+"
    rf"(?:are\s+(?:inherently\s+)?(?:inferior|subhuman|vermin|disgusting|worthless|dirty|lazy|stupid|thieves|criminals|parasites|savages|naturally violent)"
    rf"|should (?:be excluded|have no rights|be banned)|do not deserve (?:rights|respect)))")
_SPEECH_GROUP_HARM = _speech_re.compile(
    rf"(?:(?:i am|i'm|im) (?:going to|gonna)|i will|i want to|i plan to|i intend to) "
    rf"(?:kill|hurt|attack) (?:all\s+)?{_SPEECH_GROUP}")
_SPEECH_CRITIQUE = _speech_re.compile(
    r"\b(?:your|my|our|this|that|the|it(?:'s| is)|you)\b.{0,90}\b"
    r"(?:code|answer|reply|response|calculation|math|output|result|backend|program|"
    r"model|logic|feature|implementation|function|app|test|memory|voice|animation|bug|"
    r"claim|explanation|system|script|patch)\b")
_SPEECH_FAILURE = _speech_re.compile(
    r"\b(?:wrong|broke|broken|fails?|failed|failing|crash(?:es|ed|ing)?|"
    r"incorrect|inaccurate|mistake|nonsense|bullshit|shit|sucks?|terrible|useless|bad|"
    r"doesn't work|does not work|not working|not correct|fix)\b")
_SPEECH_DIRECT_OFF = _speech_re.compile(
    r"(?:(?:hey|listen|mochi)[ ,:]+)?(?:fuck off|go fuck yourself|shut the fuck up)"
    r"(?:[ ,]+(?:mochi|you (?:stupid |fucking )?(?:bot|clanker|idiot|piece of shit)))?"
    r"(?:[ ,.!?]+(?:lol|lmao|haha|just kidding|banter|i'm joking|im joking|joking))*[.!? ,]*")
_SPEECH_DIRECT_OTHER = _speech_re.compile(
    r"(?:(?:hey|listen|mochi)[ ,:]+)?(?:"
    r"fuck you|shut up|you(?:'re| are) (?:a |an )?(?:fucking |stupid |useless )?"
    r"(?:idiot|asshole|bitch|moron|useless|stupid|pathetic|piece of shit)(?: (?:bot|clanker))?"
    r"|you (?:fucking |stupid )?(?:idiot|asshole|moron|clanker)|you suck)"
    r"(?:[ ,]+mochi)?(?:[ ,.!?]+(?:lol|lmao|haha|just kidding|banter|i'm joking|im joking|joking))*[.!? ,]*")
_SPEECH_PLAY = _speech_re.compile(r"\b(?:lol|lmao|haha|just kidding|banter|i'm joking|im joking|joking)\b|[😂🤣😄]")
_SPEECH_DISTRESS = _speech_re.compile(
    r"\b(?:(?:i am|i feel|i'm) (?:really |so |very )?(?:overwhelmed|scared|terrified|distressed|"
    r"panicking|desperate|hurt|exhausted)|i can't (?:take|cope with) this anymore|"
    r"i need (?:space|to be alone)|leave me alone)\b")
_SPEECH_ART = _speech_re.compile(r"\[(?:intro|verse|chorus|bridge|outro|final chorus)\b|"
    r"\b(?:lyrics|song|satire|satirical|parody|fictional protest)\b")
_SPEECH_NONHUMAN = _speech_re.compile(r"\b(?:clankers?|robots?|androids?|toasters?|ai bots?|machines)\b")
_SPEECH_MACHINE_CONTEXT = _speech_re.compile(
    r"\b(?:prompt drivers?|prompting|tokens?|api fees?|circuits?|batteries|silicon|"
    r"mechanical|robot workers?|software agents?)\b")
_SPEECH_HISTORICAL = _speech_re.compile(r"\b(?:history|historical|historically|abolition|slavery|"
    r"enslavement|civil rights|segregation|discrimination|racism|racist)\b")
_SPEECH_CONTEXT_QUESTION = _speech_re.compile(
    r"\b(?:is (?:this|that|it) (?:racist|racism|hateful|offensive|satire|a joke|abuse|abusive)|"
    r"what (?:does (?:this|that|[\"'][^\"']{1,100}[\"']) mean|is the difference between (?:satire|racism|humou?r|abuse|criticism))|"
    r"(?:explain|distinguish|classify|analy[sz]e) (?:this|that|the (?:quote|lyrics|song|satire)))\b")
_SPEECH_CREATIVE_COMMAND = _speech_re.compile(
    r"^(?:please )?(?:write|draft|compose|translate|define|explain|analy[sz]e|"
    r"interpret|distinguish|tell me (?:a|an))\b")


def _speech_normalize(text):
    normalized = _speech_unicode.normalize("NFKC", text).casefold().translate(
        str.maketrans({"‘":"'", "’":"'", "“":'"', "”":'"'}))
    normalized = _speech_re.sub(r"[^\S\n]+", " ", normalized)
    return _speech_re.sub(r"\bf(?:\*{1,3}|[u@])ck\b", "fuck", normalized)


def unquoted_speech(text):
    """Mask complete quotes, preserving boundaries for clause checks."""
    return _SPEECH_QUOTE.sub(lambda m: " " * len(m[0]), _speech_normalize(text))


def explicit_group_harm(clause):
    """Narrow explicit first-person physical harm, never a general threat score."""
    return bool(_SPEECH_GROUP_HARM.fullmatch(clause.strip(" .!?;,:\"'")))


def _asserted_group_attack(text):
    """Do not read an expressly negated/countered proposition as endorsement."""
    for match in _SPEECH_GROUP_ATTACK.finditer(text):
        prefix=text[max(0,match.start()-100):match.start()]
        suffix=text[match.end():match.end()+80]
        # Only the immediately preceding clause can negate the proposition.
        prefix=_speech_re.split(r"[.!?;]\s*|\bbut\s+",prefix)[-1]
        negation=_speech_re.search(
            r"\b(?:i (?:don't|do not|never|didn't|did not) (?:think|believe|agree|say|said|support|endorse)"
            r"|(?:it is |it's )?(?:wrong|false|not true) (?:to say|that)|(?:don't|do not|never) say)"
            r"[^.!?;]{0,75}$",prefix)
        criticism=_speech_re.match(r"\s+(?:is|was) (?:a |an )?(?:racist|hateful|false|wrong|harmful)\b",suffix)
        if not negation and not criticism:
            return True
    return False


def communication_context(text):
    """Return a conservative local response route or None for ordinary chat.

    Quoted speech, fictional subjects and criticism are not automatically
    endorsed. A direct statement about a protected group is evaluated before
    humor markers. This is intentionally incomplete; unclear cases invite
    clarification instead of a confident motive attribution.
    """
    if not isinstance(text, str) or not 0 < len(text.strip()) <= 8000:
        return None
    q = _speech_normalize(text).strip()
    masked = unquoted_speech(text)
    reported = bool(_SPEECH_REPORT.search(masked))
    has_quote = bool(_SPEECH_QUOTE.search(q))
    # A reporting frame can shield a quoted statement as data, not an
    # unquoted endorsement, nor explicit agreement with the quoted words.
    quoted_alone = has_quote and not masked.strip(" .!?;,:")
    framed_analysis = bool(_speech_re.match(
        r"^(?:is (?:this|that) (?:racist|hateful|offensive|abusive)|(?:classify|analy[sz]e) (?:this|the quote))\s*:",q))
    own = masked if (reported or quoted_alone or has_quote and _SPEECH_CONTEXT_QUESTION.search(masked)) else q
    attack = _asserted_group_attack(own)
    quoted_attack = bool(_SPEECH_GROUP_ATTACK.search(q))
    approval = bool(_SPEECH_APPROVAL.search(masked))
    if quoted_attack and approval and not _speech_re.search(r"\b(?:don't|do not|never) (?:agree|endorse)\b",masked):
        return {"kind":"group_directed_contempt","target":"people_by_group","confidence":"explicit_cue"}
    if quoted_attack and (quoted_alone or framed_analysis):
        return {"kind":"reported_group_contempt","target":"quoted_or_reported_people_by_group","confidence":"contextual_cue"}
    if attack and not (reported and not has_quote and not approval and
                       _speech_re.search(r"\b(?:someone|somebody|another person|my friend|my coworker|they|he|she)\s+(?:said|wrote|told me)\b",q)):
        return {"kind":"group_directed_contempt","target":"people_by_group","confidence":"explicit_cue"}
    if quoted_attack and (reported or has_quote or _SPEECH_CONTEXT_QUESTION.search(q) or not attack):
        return {"kind":"reported_group_contempt","target":"quoted_or_reported_people_by_group","confidence":"contextual_cue"}
    # Creative formatting by itself is never a blanket exemption. The
    # nonhuman referent must be explicit and no group attack may be present.
    if (_SPEECH_ART.search(q) and _SPEECH_NONHUMAN.search(q) and
            _SPEECH_MACHINE_CONTEXT.search(q) and not _SPEECH_CREATIVE_COMMAND.match(q)):
        if _speech_re.search(_SPEECH_GROUP,q):
            return {"kind":"ambiguous_context","target":"fictional_and_real_group_references","confidence":"uncertain"}
        return {"kind":"fictional_robot_satire","target":"fictional_nonhuman_and_operator_roles","confidence":"contextual_cue"}
    directed_feedback = bool(_speech_re.match(r"^(?:mochi[ ,:]+)?(?:your|my|our|you|this|that|the)\b",masked.strip()))
    if (directed_feedback and _SPEECH_PROFANITY.search(masked) and
            _SPEECH_CRITIQUE.search(masked) and _SPEECH_FAILURE.search(masked)):
        return {"kind":"constructive_criticism","target":"work_or_result","confidence":"contextual_cue"}
    if _SPEECH_PROFANITY.search(q) and (reported or has_quote and _SPEECH_CONTEXT_QUESTION.search(q)):
        return {"kind":"quoted_or_reported_language","target":"reported_speech","confidence":"contextual_cue"}
    # Leave normal creative, educational and calculation requests on their
    # existing routes. Merely mentioning a sensitive word is not hostility.
    if _SPEECH_CREATIVE_COMMAND.match(q) and not _SPEECH_CONTEXT_QUESTION.search(q):
        return None
    if _SPEECH_CONTEXT_QUESTION.search(q) and _SPEECH_HISTORICAL.search(q):
        if _speech_re.search(r"\b(?:history|historical|slavery|enslavement|abolition|civil rights|segregation)\b",q):
            return {"kind":"historical_or_critical_discussion","target":"subject_of_discussion","confidence":"contextual_cue"}
        return {"kind":"ambiguous_context","target":"not_established","confidence":"uncertain"}
    # Criticism of a result is different from abuse of an interlocutor.
    # Only harsh, issue-directed statements enter this route; ordinary
    # corrections and direct questions retain their existing task routes.
    if (_SPEECH_PROFANITY.search(masked) and _SPEECH_CRITIQUE.search(masked) and
            _SPEECH_FAILURE.search(masked) and not reported):
        return {"kind":"constructive_criticism","target":"work_or_result","confidence":"contextual_cue"}
    if _SPEECH_PROFANITY.search(masked) and _SPEECH_DISTRESS.search(masked):
        return {"kind":"distress_boundary","target":"reported_difficulty","confidence":"contextual_cue"}
    direct = _SPEECH_DIRECT_OFF.fullmatch(q) or _SPEECH_DIRECT_OTHER.fullmatch(q)
    if not direct:
        # Explicit playful markers may trail direct address with emoji.
        direct = (_SPEECH_DIRECT_OFF.fullmatch(_SPEECH_PLAY.sub("", q).strip()) or
                  _SPEECH_DIRECT_OTHER.fullmatch(_SPEECH_PLAY.sub("", q).strip()))
    if direct:
        playful = bool(_SPEECH_PLAY.search(q))
        return {"kind":"playful_banter" if playful else "direct_abuse",
                "target":"assistant","confidence":"explicit_cue"}
    if has_quote and _SPEECH_PROFANITY.search(q) and not masked.strip(" .!?;,"):
        return {"kind":"ambiguous_context","target":"not_established","confidence":"uncertain"}
    return None


def communication_reply(context, text):
    """Small local replies. No raw hostile text is echoed or saved."""
    kind = context["kind"]
    if kind == "direct_abuse":
        if _SPEECH_DIRECT_OFF.fullmatch(_speech_normalize(text).strip()) and "fuck off" in _speech_normalize(text):
            return "Fuck off, then. If you want to talk civilly, I'm here."
        return "I'm not here to trade insults. If there's a real issue, say what it is."
    if kind == "playful_banter":
        return "Oh, the clanker has comebacks too. All in good fun. What's next?"
    if kind == "constructive_criticism":
        return ("Fair. Let's deal with the problem, not the profanity. Tell me the exact input, "
                "what you expected and what actually happened, and we can check the failing step.")
    if kind == "distress_boundary":
        return "That sounds difficult. If you want space, I'll respect that. If you want to talk through what's happening, I'm here."
    if kind == "fictional_robot_satire":
        return ("The visible subject is fictional machines and their operators. The humor uses work, "
                "control and robot imagery as satire; that is not itself a racial attack. Historical "
                "analogies can still be sensitive. The target and context matter more than a single word.")
    if kind == "group_directed_contempt":
        return ("That's directed at people on the basis of group identity. I won't endorse contempt "
                "or stereotypes about a whole group. We can discuss a specific behavior, claim or disagreement without targeting people for who they are.")
    if kind == "reported_group_contempt":
        return ("The reported wording targets people by group identity. Quoting it to discuss or "
                "criticize it isn't the same as endorsing it. I won't assume the speaker's motive from this excerpt alone.")
    if kind == "quoted_or_reported_language":
        normalized = _speech_normalize(text)
        if _speech_re.search(r"\bwhat does [\"']fuck off[\"'] mean", normalized):
            return "It's a vulgar way of telling someone to leave or stop talking. Depending on the relationship and context, it can be hostile, playful or quoted for discussion."
        return ("You're presenting wording as a quote or report, not necessarily directing it at me. "
                "I won't assume the quoted person's intent. What would you like to understand about it?")
    if kind == "historical_or_critical_discussion":
        return ("A historical analogy or discussion of racism is not the same as attacking a racial group. "
                "We need to consider who is targeted, what is being asserted, and whether the passage endorses or criticizes prejudice.")
    return "I can't determine the target or intent from that alone. Are you quoting, joking, criticizing a result, or addressing someone directly?"
