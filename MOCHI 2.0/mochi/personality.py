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

        return {"expressive_state": emotion, "tone": tone, "guidance": guidance,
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
