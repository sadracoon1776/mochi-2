"""Which expression the interface should show. Read-only: it sets no feelings."""
from mochi.temporary_state import TemporaryState

# MOCHI's mood names -> the interface's expression names
MOODS = {
    "happy": "happy", "proud": "happy", "grateful": "happy", "excited": "excited", "affectionate": "love",
    "caring": "love", "curious": "curious", "confused": "curious", "surprised": "surprised", "awe": "amazed",
    "calm": "comfortable", "content": "comfortable", "satisfied": "comfortable", "relieved": "comfortable",
    "playful": "playful", "nostalgic": "dreamy", "hopeful": "hopeful", "determined": "determined",
    "sad": "sad", "lonely": "sad", "regretful": "sad", "disappointed": "sad", "angry": "angry",
    "frustrated": "pouty", "jealous": "pouty", "disgusted": "pouty", "anxious": "worried",
    "afraid": "worried", "overwhelmed": "worried", "guilty": "embarrassed", "embarrassed": "embarrassed",
    "bored": "tired",
}
# Passing signals from your wording. Your frustration makes her concerned, not cross.
SIGNALS = {"frustration": "worried", "uncertainty": "curious", "confidence": "happy",
           "curiosity": "curious", "excitement": "excited", "concentration": "determined",
           "anger": "worried", "anxiety": "worried", "grief": "sad"}


def expression(application, owner):
    """A mood you set wins over a passing signal, except a loss. None means nothing in particular."""
    state = getattr(application, "temporary_state", None) or TemporaryState(application.runtime.memory)
    signals = state.read(owner)
    if "grief" in signals:
        return "sad"
    profile = getattr(application, "temperament", None)
    if profile and profile.parameters_for(owner)["expression"] == 0:
        return None  # suppress decorative expression, never serious chat guidance
    if application.emotions is not None:
        levels = {k: v for k, v in application.emotions.read(owner)["intensities"].items() if v}
        if levels:
            return MOODS.get(max(levels, key=levels.get))
    return SIGNALS.get(max(signals, key=signals.get)) if signals else None
