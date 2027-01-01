"""Bounded, source-retaining offline passage preview.

This is deterministic only. A request never loads a model, fetches a source,
retrieves a stored document, speaks, writes memory, or modifies the original.
An independent segment match cannot verify a whole passage's contextual meaning.
"""
from __future__ import annotations

import re
from . import consent, translation_display

SCHEMA = "mochi.passage-translation/1"
MAX_CHARS = 2400
MAX_SEGMENTS = 24
MAX_UNIT = 200
CODES = frozenset(translation_display.TARGETS.values())
BOUNDARY = re.compile(r"(?<=[.!?])\s+|\r?\n[ \t]*\r?\n")
# Obvious abbreviation/initial/decimal cases are not safe sentence breaks.
ABBREVIATIONS = frozenset({"mr","mrs","ms","dr","prof","sr","jr","st","etc","e.g","i.e",
                           "cf","fig","vol","no","p","pp","cap","sig","dott","avv","art"})
ITALIAN_SECRET = re.compile(r"\b(?:parol[ae] d['’]accesso|chiav[ei] (?:api|privat[ae])|codic[ei] (?:pin|segreti|di recupero)|credenzial[ei])\b",re.I)


def _protected(text):
    # Whole selection first (including normalized whitespace): a credential
    # or private request must not become harmless-looking after segmentation.
    normalized=" ".join(consent._boundary_text(text).split())
    return (consent.sensitive(text) or consent.protected_memory_text(text)
            or consent.sensitive(normalized) or consent.protected_memory_text(normalized)
            or bool(ITALIAN_SECRET.search(normalized)))


def _uncertain_period(text, end):
    if end<1 or text[end-1]!=".":return False
    before=text[:end-1]
    token=re.search(r"([\w.]+)$",before)
    if not token:return True
    word=token[1].casefold()
    return (word in ABBREVIATIONS or len(word)==1 or word[-1:].isdigit()
            or "." in word or word.endswith("."))


def _parts(text):
    """Yield exact contiguous source ranges, retaining all separators.

    Paragraph breaks are explicit boundaries. Sentence endings are considered
    only when followed by whitespace and not obvious abbreviations. Ambiguous
    quote/markup or newline-wrapped clauses remain a single unsupported unit
    rather than silently treating fragments as complete sentences.
    """
    boundaries=[0]
    for match in BOUNDARY.finditer(text):
        if not text[match.end():].strip():break
        if not text[boundaries[-1]:match.start()].strip():continue
        # A paragraph break is a clear user-supplied boundary; otherwise
        # refuse to break inside obvious dotted forms, ellipses or initials.
        if not re.search(r"\r?\n[ \t]*\r?\n",match[0]) and _uncertain_period(text,match.start()):
            continue
        boundaries.append(match.end())
        if len(boundaries)>MAX_SEGMENTS:
            raise ValueError("Choose at most 24 passage units; select a shorter excerpt.")
    boundaries.append(len(text))
    return tuple(zip(boundaries,boundaries[1:]))


def preview(text, source, target):
    if not isinstance(source,str) or source not in CODES or not isinstance(target,str) or target not in translation_display.TARGETS:
        raise ValueError("Choose English, Italian, Latin or Sumerian as source and target.")
    if not isinstance(text,str) or not text.strip() or len(text)>MAX_CHARS:
        raise ValueError("Select a nonempty passage of at most 2400 characters.")
    target_code=translation_display.TARGETS[target]
    base={"schema":SCHEMA,"source_language":source,"target_language":target_code,
          "offset_unit":"unicode_codepoint","source_length":len(text),
          "limitations":["Segment previews use bounded local rules, not contextual or full-document fluency.",
                         "Lexical references are not translations; unsupported text remains in the original.",
                         "Nothing is saved or sent to a provider."]}
    if _protected(text):
        return {**base,"status":"withheld","segments":[],"counts":{},
                "reason":"Protected or sensitive passage withheld. Original remains unchanged."}
    parts=_parts(text)
    counts={"meaning_preserved":0,"original":0,"lexical_reference":0,"unavailable":0}
    segments=[]
    for index,(start,end) in enumerate(parts,1):
        original=text[start:end]
        unit=original.strip()
        result={"index":index,"start":start,"end":end,"source":original,"status":"unavailable","translation":None}
        if source==target_code:
            result.update(status="original",translation=original)
        elif (len(unit)>MAX_UNIT or "\n" in unit or "\r" in unit or "<" in unit or ">" in unit
              or any(ord(c)<32 and c!="\t" for c in unit)):
            result["reason"]="Passage unit too long or not a complete plain-text unit; select a shorter complete passage."
        else:
            try:
                item=translation_display.preview_with_local_model(unit,target,None,"mochi-local",enabled=False,source=source)
            except (OSError,ValueError,TypeError):
                item={"status":"unavailable"}
            if item["status"]=="meaning_preserved" and isinstance(item.get("translation"),str):
                result.update(status="meaning_preserved",translation=item["translation"])
            elif item["status"]=="lexical_reference" and isinstance(item.get("lexical_reference"),str):
                result.update(status="lexical_reference",lexical_reference=item["lexical_reference"],
                              lexical_interpretation=item.get("lexical_interpretation"))
            else:
                if item.get("reason")=="ambiguous_context":
                    result["reason"]="Multiple possible readings; contextual translation unavailable."
                    result["alternatives"]=item.get("alternatives",[])
                else:result["reason"]="No supported local translation for this unit."
        counts[result["status"]]+=1
        segments.append(result)
    if source==target_code:status="original"
    elif counts["meaning_preserved"]==len(parts):status="verified_segments"
    elif counts["lexical_reference"]==len(parts):status="lexical_only"
    elif counts["meaning_preserved"] or counts["lexical_reference"]:status="partial"
    else:status="unavailable"
    return {**base,"status":status,"segments":segments,"counts":counts}
