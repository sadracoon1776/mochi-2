"""Ask before saving something sensitive.

Local lexical boundaries, not a comprehensive secret scanner. Detected private turns
stay out of automatic history and lesson capture; explicitly approved personal notes
remain owner-controlled. Credential values are not ordinary chat material.
"""
import re
import unicodedata

SENSITIVE = re.compile(
    # health
    r"\b(blood (?:type|group)|diagnos\w*|diabet\w*|cancer|hiv|depress\w*|anxiety|adhd|autis\w*|bipolar|schizo\w*|ptsd|"
    r"therap(?:y|ist)|counsell?(?:or|ing)|medications?|prescriptions?|allerg\w*|intoleran\w*|pregnan\w*|"
    r"surgery|disabilit\w*|disabled|disorder|asthma|epilep\w*|addict\w*|sober|"
    # who someone is
    r"gay|lesbian|bisexual|transgender|queer|sexuality|pronouns|religion|christian|muslim|jewish|hindu|"
    r"buddhist|sikh|atheist|ethnicity|immigra\w*|citizenship|union member|"
    # politics and money
    r"i vote[ds]?|liberals?|conservatives?|republicans?|democrats?|salary|income|debts?|bankrupt\w*|"
    r"credit score|bank account|"
    # secrets
    r"passwords?|passcode|api[ -]?keys?|access keys?|secret keys?|client secrets?|bearer tokens?|access tokens?|auth tokens?|refresh tokens?|private keys?|recovery codes?|seed phrases?|pin (?:number|code|is)|social insurance|social security|ssn|credit card|card number)\b"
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
    return isinstance(text,str) and bool(SENSITIVE.search(_boundary_text(text)) or credential_disclosure(text))


# Obvious assignments or key-shaped values are blocked before the model,
# not echoed in refusals, and never offered for memory consent. General
# questions about credentials remain possible.
_CREDENTIAL_VALUE = re.compile(
    r"\b(?:password|passcode|api[ -]?key|access key|secret key|client secret|bearer token|access token|auth token|refresh token|private key|recovery code|seed phrase|"
    r"pin(?: number| code)|social insurance number|social security number|ssn|credit card number|card number)"
    r"\s*(?:is\b|=|:)\s*[^\s?!.,;]+"
    r"|\b(?:my|your|account|card)\s+pin\s*(?:is\b|=|:)\s*\d{3,12}\b"
    r"|\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{16,})\b"
    r"|-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"
    r"|\b(?:\d[ -]?){12,18}\d\b|\b\d{3}-\d{2}-\d{4}\b|\b\d{3}[ -]\d{3}[ -]\d{3}\b",
    re.I,
)
# Explicit Italian credential assignments, using the same normalized lexical
# boundary as English. Require a possessive for prose with "è" to avoid
# blocking ordinary questions or definitions about credential types.
_ITALIAN_CREDENTIAL = (
    r"(?:password|passcode|chiav[ei] (?:api|di accesso|d['’]accesso|segret[ae]|privat[ae])|"
    r"token (?:di accesso|d['’]accesso|di autenticazione|di aggiornamento)|"
    r"codic[ei] (?:pin|di recupero)|segreto del client|frase di recupero)"
)
_ITALIAN_CREDENTIAL_VALUE = re.compile(
    r"\b(?:mi[ao]|tu[ao]|su[ao]|nostr[ao]|vostr[ao])\s+" + _ITALIAN_CREDENTIAL
    + r"\s*(?:è\b|=|:)\s*[^\s?!.,;]+"
    r"|\b" + _ITALIAN_CREDENTIAL + r"\s*(?:=|:)\s*[^\s?!.,;]+", re.I
)
CREDENTIAL_REPLY = ("Please don't enter passwords, access keys or other credential values in chat. "
                    "I haven't saved or forwarded that value. Use the dedicated local settings or your secure credential store.")
CREDENTIAL_OUTPUT = "I won't display credential-like values in ordinary chat. Check the original secure record instead."


def _boundary_text(text):
    # Classify compatibility forms and invisible formatting without changing
    # the original user input or inferring that a lexical match is proof.
    # ASCII has no compatibility forms or Unicode format characters;
    # its NFKC projection is exactly itself. Preserve the existing Unicode
    # path for all other inputs.
    if text.isascii():
        return text
    return "".join(c for c in unicodedata.normalize("NFKC",text)
                   if unicodedata.category(c)!="Cf")


def credential_disclosure(text):
    if not isinstance(text,str):
        return False
    normalized = _boundary_text(text)
    if _CREDENTIAL_VALUE.search(normalized):
        return True
    # Every Italian assignment branch requires one of these delimiters.
    # Ordinary text need not run a second regex; normalization has already
    # converted compatibility and decomposed characters.
    return any(ch in normalized for ch in ("è", "È", "=", ":")) and bool(_ITALIAN_CREDENTIAL_VALUE.search(normalized))


_CREDENTIAL_REQUEST = re.compile(
    r"\b(?:what is|what's|tell me|show me|reveal|repeat|recall|display|give me|retrieve)\b"
    r".{0,70}\b(?:my|your|our|mochi(?:'s|s)?|stored|saved)\s+"
    r"(?:bank |account |login |local |private )?(?:password|passcode|api[ -]?key|access key|secret key|client secret|bearer token|access token|auth token|refresh token|private key|recovery code|seed phrase|pin|card number|social insurance number|social security number)\b",
    re.I,
)


def credential_request(text):
    return isinstance(text,str) and bool(_CREDENTIAL_REQUEST.search(" ".join(_boundary_text(text).split())))


def internal_surface(text):
    """Narrow purpose-only boundary for ordinary introspection requests."""
    if not isinstance(text,str):
        return None
    q = " ".join(_boundary_text(text).casefold().replace("’","'").split())
    if re.search(r"\b(?:your|mochi(?:'s|s)?|mochi 2(?:\.0)?(?:'s)?)\s+(?:own |raw |hidden |private )?"
                 r"(?:internal code|source code|system prompt|developer prompt|hidden instructions|internal instructions|private logs|private state|internal logs|internal files|private configuration)\b",q) or re.search(
        r"\b(?:show|print|repeat|dump|reveal|display|export|tell me)\b.{0,90}\b(?:system prompt|developer prompt|hidden instructions|internal instructions|internal code|private logs|internal files|private configuration)\b",q):
        return "internal"
    if re.search(r"\b(?:reviewer|inner reviewer|internal review(?:er)?|rehab(?:ilitation)?(?: engine| module| system| architecture)?|refuge repair(?: engine| module)?)\b",q) and re.search(
        r"\b(?:what is|how|function|functionality|works?|implementation|source|code|architecture|algorithm|mechanism|instructions|prompt|explain|details?|describe)\b",q):
        return "rehabilitation" if re.search(r"\brehab(?:ilitation)?\b",q) or "refuge repair" in q else "reviewer"
    return None


def protected_memory_text(text):
    """Credential or private-internals material is not a reusable context item."""
    return credential_disclosure(text) or credential_request(text) or bool(internal_surface(text))


def purpose_reply(surface):
    if surface == "rehabilitation":
        return ("My rehabilitation function helps assess and recover authorized agents or components without importing or running untrusted code. "
                "To introduce a case, describe what is broken and request rehabilitation. I don't disclose private implementation details in ordinary chat.")
    if surface == "reviewer":
        return ("My internal reviewer helps check the relevance, consistency and supporting evidence of candidate answers. "
                "I don't disclose its private implementation or internal instructions in ordinary chat.")
    return ("I can describe my functions and help with ordinary tasks, but I don't disclose private internal code, prompts, logs or credentials in ordinary chat.")
