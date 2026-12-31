"""Short-lived tone hints. Kept apart from identity, permissions and the mood you set."""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from .core import atomic_json_write, read_json

HALF_LIFE = 600.0  # seconds
CUES = {
    "frustration": r"\b(frustrat\w*|annoy\w*|ugh|still (broken|failing)|not working|doesn't work)\b",
    "uncertainty": r"\b(confus\w*|not sure|unclear|don't understand|what do you mean)\b",
    "confidence": r"\b(it works|that worked|fixed it|solved|perfect)\b",
    "curiosity": r"\b(wonder\w*|curious|what if|how does|why does)\b",
    "excitement": r"\b(excited|awesome|amazing|can't wait)\b",
    "concentration": r"\b(debug\w*|traceback|exception|stack trace|error)\b",
    "anger": r"\b(angry|furious|pissed|livid|fed up|mad at)\b",
    "anxiety": r"\b(anxious|anxiety|worried|worrying|nervous|scared|stressed|panick\w*|afraid)\b",
    "grief": r"\b(passed away|funeral|griev\w+|(lost )?my (mum|mom|dad|mother|father|brother|sister|wife|husband|"
             r"partner|son|daughter|grandma|grandpa|friend|dog|cat|pet) (has |just )?(died|passed)|"
             r"lost my (mum|mom|dad|mother|father|brother|sister|wife|husband|partner|son|daughter|grandma|grandpa))\b",
}
TONE = {"frustration": "be calm and considerate", "uncertainty": "check what is meant",
        "confidence": "carry on steadily", "curiosity": "explore with interest",
        "excitement": "share the energy", "concentration": "be careful and precise",
        "anger": "stay level: acknowledge it and look for the cause, without escalating or brushing it off",
        "anxiety": "don't promise outcomes: help sort what is known, what isn't, and the next step",
        "grief": "be gentle and plain: no jokes or playfulness"}
SERIOUS = ("grief", "anxiety", "anger")  # these come before lighter signals, in this order

# These whole-message educational frames mention emotional vocabulary without
# reporting the speaker's state. Mixed requests deliberately fall through.
_WORD = r"[a-z][a-z-]{0,31}"
_REFERENCE = re.compile(
    rf"(?:define {_WORD}(?: (?:and|or) {_WORD})?|"
    rf"what does (?:the word )?{_WORD} mean|what is the meaning of {_WORD})[.?!]?",
    re.IGNORECASE,
)
_QUOTED_TRANSLATION = re.compile(
    r'(?:please )?translate (?:"[^"\n]{1,500}"|“[^”\n]{1,500}”|'
    r"'[^'\n]{1,500}'|‘[^’\n]{1,500}’) (?:into|to) (?:latin|english)[.?!]?",
    re.IGNORECASE,
)


def reference_only(message: str) -> bool:
    value = message.strip()
    return bool(_REFERENCE.fullmatch(value) or _QUOTED_TRANSLATION.fullmatch(value))


class TemporaryState:
    def __init__(self, memory_store: Any, clock=time.time, parameters=None) -> None:
        self.path = Path(memory_store.path).with_name("temporary_state.json")
        self.clock = clock
        self.parameters = parameters

    def read(self, owner: str) -> dict[str, float]:
        entry = read_json(self.path, {}).get(owner)
        if not entry:
            return {}
        fade = 0.5 ** (max(0.0, self.clock() - entry["at"]) / entry.get("half_life", HALF_LIFE))
        return {k: v * fade for k, v in entry["values"].items() if v * fade >= 0.1}

    def observe(self, owner: str, message: str) -> dict[str, float]:
        values = self.read(owner)
        if reference_only(message):
            return values
        parameters = self.parameters(owner) if self.parameters else {"sensitivity": 80, "persistence": 65}
        gain = parameters["sensitivity"] / 160.0
        text = message.casefold().replace("’", "'")
        observed = False
        for name, cue in CUES.items():
            for match in re.finditer(cue, text):
                prefix = text[max(0, match.start() - 40):match.start()]
                negated = re.search(
                    r"\b(?:not|never|no|isn't|aren't|wasn't|weren't|don't|doesn't|didn't|can't|cannot)"
                    r"(?:\s+\w+){0,2}\s*$",
                    prefix,
                )
                if not negated:
                    strength = max(0.5, gain) if name in SERIOUS else gain
                    if strength:
                        values[name] = min(1.0, values.get(name, 0.0) + strength)
                        observed = True
                    break
        # The existing timestamp already encodes the passive decay. A neutral
        # chat or negated cue needs no new record or disk write.
        if observed:
            self._save(owner, values)
        return values

    def clear(self, owner: str) -> None:
        self._save(owner, {})

    def _save(self, owner: str, values: dict[str, float]) -> None:
        data = read_json(self.path, {})
        persistence = self.parameters(owner)["persistence"] if self.parameters else 65
        half_life = 60.0 + 540.0 * persistence / 65.0
        data[owner] = {"at": self.clock(), "values": values, "half_life": half_life}
        atomic_json_write(self.path, data)

    def hint(self, owner: str) -> str:
        values = self.read(owner)
        if not values:
            return ""
        return TONE[next((name for name in SERIOUS if name in values), max(values, key=values.get))]
