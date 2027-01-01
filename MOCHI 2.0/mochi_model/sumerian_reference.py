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
DIGEST="977eb0c4250bf6e2f2778d919bff270e69d8d1d802dbe4ed48c9c33db413be62"
SOURCE="ePSD2/ORACC lexical guide, selected entries only (CC BY-SA 3.0); Oracc Sign List CC0."


def _digest():
    return hashlib.sha256(json.dumps(ROWS,ensure_ascii=False,separators=(",",":")).encode("utf-8")).hexdigest()


def _key(value):
    # Preserve consonants and sign numbers. Only normalize equivalent
    # Unicode forms and explicit ASCII digits to subscript digits.
    return unicodedata.normalize("NFC",value).strip().casefold().translate(str.maketrans("0123456789","₀₁₂₃₄₅₆₇₈₉"))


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
    if _digest()!=DIGEST:
        return "The offline Sumerian reference failed its integrity check. I won't use it."
    key=_key(found[1].rstrip(".?!"))
    if not key or len(key)>50 or not re.fullmatch(r"[\wŋšḫĝ₂₃₄₅₆₇₈₉₀₁'-]+",key):
        return "I can only look up a single known Sumerian transliteration or English guide word, not translate sentences."
    if direction=="sux-en":
        matches=[row for row in ROWS if key in {_key(row[0]),*map(_key,row[1])}]
    else:
        matches=[row for row in ROWS if key in map(_key,row[2])]
    if not matches:return "I don't have that entry in my small offline Sumerian glossary. I won't guess."
    lines=[]
    for lemma,forms,words,oid in matches:
        lines.append(f"{lemma} (selected writings: {', '.join(forms)}): {', '.join(words)} [ePSD2 {oid}]")
    return ("Possible lexical matches (not a contextual translation):\n"+"\n".join(lines)+
            "\n"+SOURCE+" Other readings or senses may exist; context and scholarly analysis are necessary.")
