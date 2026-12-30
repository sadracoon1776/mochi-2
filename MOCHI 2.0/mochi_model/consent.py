"""Ask before saving something sensitive.

A word list, so it misses things. It covers what you ask MOCHI to save, and what would
be approved without you. It does not remove anything from conversation history you keep.
"""
import re

SENSITIVE = re.compile(
    # health
    r"\b(diagnos\w*|diabet\w*|cancer|hiv|depress\w*|anxiety|adhd|autis\w*|bipolar|schizo\w*|ptsd|"
    r"therap(?:y|ist)|counsell?(?:or|ing)|medications?|prescriptions?|allerg\w*|intoleran\w*|pregnan\w*|"
    r"surgery|disabilit\w*|disabled|disorder|asthma|epilep\w*|addict\w*|sober|"
    # who someone is
    r"gay|lesbian|bisexual|transgender|queer|sexuality|pronouns|religion|christian|muslim|jewish|hindu|"
    r"buddhist|sikh|atheist|ethnicity|immigra\w*|citizenship|union member|"
    # politics and money
    r"i vote[ds]?|liberals?|conservatives?|republicans?|democrats?|salary|income|debts?|bankrupt\w*|"
    r"credit score|bank account|"
    # secrets
    r"passwords?|passcode|pin (?:number|code|is)|social insurance|social security|ssn|credit card|card number)\b"
    r"|\bi (?:earn|make) \$?\d"
    r"|\b(?:\d[ -]?){12,18}\d\b|\b\d{3}-\d{2}-\d{4}\b|\b\d{3}[ -]\d{3}[ -]\d{3}\b", re.I)

# Chat commands that keep what follows them
# Every chat command that writes down your words. A new one belongs here.
SAVES = re.compile(
    r"\s*(?:remember\b|teach:|share:|(?:correct|change|update) note \d|the answer is\b|plan:|"
    r"(?:new )?objective:|(?:step )?blocked (?:step )?\d|change (?:your )?(?:personality|style|role)\s*:|"
    r"dependencies\b|(?:step )?done (?:step )?\d|(?:retry|revise|start) step \d|"
    r"fact from \d|from now on\b)", re.I)
YES = {"yes", "y", "yes please", "yes save it", "save it"}
NO = {"no", "n", "no thanks", "don't save it", "dont save it"}
ASK = ("That sounds sensitive, so I haven't saved it. Saved things are kept unencrypted on this computer. "
       "Save it? (yes / no)")


def sensitive(text):
    return bool(SENSITIVE.search(text))
