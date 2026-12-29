"""Context-sensitive affect expression, separate from reasoning and policy."""
from __future__ import annotations

class PersonalityEngine:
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
