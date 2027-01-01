"""Tiny, explicit Sumerian scholarly guide-word reference, not translation.

Manually selected *lexical labels*, not article prose or corpus translations.
ePSD2 (electronic Pennsylvania Sumerian Dictionary, ORACC), article IDs
below; accessed via articles advertising version 2.7.2 (2024-08-31).
ORACC default CC BY-SA 3.0:
https://oracc.museum.upenn.edu/doc/about/aboutoracc/
Oracc Sign List v1.0 (2025-11-14), CC0:
https://oracc.museum.upenn.edu/osl/signlist/l0069/o0000180/index.html
https://oracc.museum.upenn.edu/osl/signlist/l0071/o0000202/
The guide-word table is offered separately under CC BY-SA 3.0 with source
attribution. No Oxford ETCSL modern translated passages are redistributed.
"""
import hashlib,json,re,unicodedata

# lemma, selected writing variants, English guide words, ePSD2 stable ID.
# This is deliberately a sample, not a complete sense inventory.
ROWS=(
 ("lugal",("lugal","lu₂-gal"),("king","lord","owner","master"),"o0033341"),
 ("ninda",("ninda",),("bread","food"),"o0036239"),
 ("ninda",("ninda","ninda₂"),("seed-funnel",),"o0036247"),
 ("ninda",("ninda₂",),("bull",),"o0036242"),
 ("e",("e₂",),("house","temple"),"o0026529"),
 ("a",("a","e₂","a₂"),("water",),"o0023102"),
 ("e",("e","e₂","e₃"),("leave",),"o0026543"),
 ("ah",("e₂",),("dry",),"o0023784"),
 ("diŋir",("diŋir","dingir"),("deity","god","goddess"),"o0025832"),
 ("šag",("šag","šag₄","šag₃"),("heart","interior"),"o0038583"),
 ("šu",("šu",),("hand",),"o0039506"),
 ("saŋ",("saŋ",),("head",),"o0037222"),
 ("niŋ",("niŋ","niŋ₂"),("thing",),"o0035543"),
 ("niŋ",("niŋ₂",),("container",),"o0035541"),
)
# Small authored guide-word bridges, not a Sumerian sentence grammar.
# Standard Italian vocabulary checked against Cambridge Italian-English
# Dictionary; Latin against Lewis & Short (1879), Perseus/CLD. Only basic
# headwords with an explicit existing English guide label are mapped.
# No dictionary article text is copied. Unknown senses remain in English.
GUIDE_EQUIVALENTS=(
    ("king","re","rex"),
    ("bread","pane","panis"),
    ("food","cibo","cibus"),
    ("bull","toro","taurus"),
    ("house","casa","domus"),
    ("temple","tempio","templum"),
    ("water","acqua","aqua"),
    ("deity","divinità",None),
    ("god","dio","deus"),
    ("goddess","dea","dea"),
    ("heart","cuore","cor"),
    ("hand","mano","manus"),
    ("head","testa","caput"),
)
GUIDE_DIGEST="4797ad2375179a031e1fe1fab8b0f389a5659eb2791958f74a70d784be4f97b1"
GUIDE_SOURCES=("Italian/Latin guide-word equivalents: Cambridge Italian–English Dictionary and "
               "Lewis & Short (1879), Perseus/CLD; selected basic headwords only.")
DIGEST="977eb0c4250bf6e2f2778d919bff270e69d8d1d802dbe4ed48c9c33db413be62"
SOURCE="ePSD2/ORACC lexical guide, selected entries only (CC BY-SA 3.0); Oracc Sign List CC0."


def _digest():
    return hashlib.sha256(json.dumps(ROWS,ensure_ascii=False,separators=(",",":")).encode("utf-8")).hexdigest()


def _key(value):
    # Preserve consonants and sign numbers. Only normalize equivalent
    # Unicode forms and explicit ASCII digits to subscript digits.
    return unicodedata.normalize("NFC",value).strip().casefold().translate(str.maketrans("0123456789","₀₁₂₃₄₅₆₇₈₉"))


def lookup(text,direction):
    """Read-only exact one-word lookup; never a sentence translation."""
    if direction not in {"sux-en","en-sux"}:
        return "invalid",None
    if _digest()!=DIGEST:
        return "integrity_failed",None
    if not isinstance(text,str) or not 0<len(text)<=100 or "\n" in text or "\r" in text:
        return "invalid",None
    key=_key(text.strip().rstrip(".?!"))
    if not key or len(key)>50 or not re.fullmatch(r"[\wŋšḫĝ₂₃₄₅₆₇₈₉₀₁'-]+",key):
        return "invalid",None
    if direction=="sux-en":
        matches=[row for row in ROWS if key in {_key(row[0]),*map(_key,row[1])}]
    else:
        matches=[row for row in ROWS if key in map(_key,row[2])]
    if not matches:return "not_found",None
    lines=[]
    for lemma,forms,words,oid in matches:
        lines.append(f"{lemma} (selected writings: {', '.join(forms)}): {', '.join(words)} [ePSD2 {oid}]")
    return ("matched","Possible lexical matches (not a contextual translation):\n"+"\n".join(lines)+
            "\n"+SOURCE+" Other readings or senses may exist; context and scholarly analysis are necessary.")


def cross_lookup(text,source,target):
    """Exact Italian/Latin ↔ Sumerian guide-word lookup with all senses visible."""
    if (source,target) not in {("it","sux"),("la","sux"),("sux","it"),("sux","la")}:
        return "invalid",None
    if (_digest()!=DIGEST or hashlib.sha256(json.dumps(GUIDE_EQUIVALENTS,ensure_ascii=False,
            separators=(",",":")).encode("utf-8")).hexdigest()!=GUIDE_DIGEST):
        return "integrity_failed",None
    if not isinstance(text,str) or not 0<len(text.strip())<=100 or "\n" in text or "\r" in text:
        return "invalid",None
    key=_key(text.strip().rstrip(".?!"))
    if not key or len(key)>50 or not re.fullmatch(r"[\wŋšḫĝ₂₃₄₅₆₇₈₉₀₁'-]+",key):
        return "invalid",None
    index=1 if "it" in (source,target) else 2
    language="Italian" if index==1 else "Latin"
    mapping={row[0]:row[index] for row in GUIDE_EQUIVALENTS if row[index] is not None}
    if source=="sux":
        matches=[row for row in ROWS if key in {_key(row[0]),*map(_key,row[1])}]
    else:
        guides={english for english,word in mapping.items() if key==_key(word)}
        matches=[row for row in ROWS if guides.intersection(row[2])]
    if not matches:return "not_found",None
    if source=="sux" and not any(guide in mapping for row in matches for guide in row[2]):
        return "not_found",None
    lines=[]
    for lemma,forms,words,oid in matches:
        equivalents=", ".join(f"{guide} → {mapping[guide]}" if guide in mapping else f"{guide} (no mapped {language} guide word)"
                              for guide in words)
        lines.append(f"{lemma} (selected writings: {', '.join(forms)}): {equivalents} [ePSD2 {oid}]")
    return ("matched","Possible lexical matches (not a contextual translation):\n"+"\n".join(lines)+
            "\n"+SOURCE+" "+GUIDE_SOURCES+" Other readings or senses may exist; context is necessary.")


def handle(text):
    if not isinstance(text,str) or len(text)>400:return None
    q=text.strip()
    if q.casefold().rstrip(".?!") in {"sumerian help","sumerian dictionary","sumerian language help"}:
        return ("I have a small offline Sumerian scholarly glossary (14 selected lexical entries), not Sumerian fluency. "
                "Try Sumerian lookup: lugal or Sumerian word for: bread. "
                "Transliteration can have multiple meanings; I cannot translate sentences, reconstruct pronunciation or decipher tablets. "+SOURCE)
    direction=None
    found=re.fullmatch(r"(?:sumerian (?:lookup|define)|translate (?:from )?sumerian to english)\s*:\s*(.+)",q,re.I|re.S)
    if found:direction="sux-en"
    else:
        found=re.fullmatch(r"(?:sumerian word for|translate (?:english )?to sumerian|translate from english to sumerian)\s*:\s*(.+)",q,re.I|re.S)
        if found:direction="en-sux"
    if not direction:return None
    status,result=lookup(found[1],direction)
    if status=="integrity_failed":
        return "The offline Sumerian reference failed its integrity check. I won't use it."
    if status=="invalid":
        return "I can only look up a single known Sumerian transliteration or English guide word, not translate sentences."
    if status=="not_found":
        return "I don't have that entry in my small offline Sumerian glossary. I won't guess."
    return result
