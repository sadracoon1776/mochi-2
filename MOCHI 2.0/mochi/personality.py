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
    "positive": ("excited", "proud", "happy", "glad", "thrilled", "relieved", "pleased"),
    "difficulty": ("frustrated", "disappointed", "upset", "discouraged", "overwhelmed", "annoyed"),
    "anxiety": ("nervous", "anxious", "worried", "stressed", "scared", "afraid"),
    "sadness": ("sad", "lonely", "unhappy"),
    "anger": ("angry", "furious", "livid"),
    "certainty": ("certain", "sure", "confident", "convinced"),
    "uncertainty": ("uncertain", "confused", "unsure"),
}
_SELF_REPORT_LABELS = {label: group for group, labels in _SELF_REPORT_GROUPS.items() for label in labels}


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


def guidance_signals(prompt):
    """Project an explicit self-report into host guidance, never diagnosis."""
    report=explicit_self_report(prompt)
    if report is None:
        return None
    import re
    _,group,tail=report
    groups={group}
    mixed=re.match(r"^,?\s*and\s+(?:(?:i feel|i am|i'm) )?("+ "|".join(sorted(_SELF_REPORT_LABELS,key=len,reverse=True))+r")\b",tail,re.I)
    if mixed:
        groups.add(_SELF_REPORT_LABELS[mixed[1].casefold()])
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
    mixed=re.match(r"^,?\s*and\s+(?:(?:i feel|i am|i'm) )?("+ "|".join(sorted(_SELF_REPORT_LABELS,key=len,reverse=True))+r")\b",
                  tail,re.I)
    second=mixed[1].casefold() if mixed else None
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
