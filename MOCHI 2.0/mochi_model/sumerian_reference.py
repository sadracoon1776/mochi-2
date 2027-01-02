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
 # These entries overlap in actual attestations; the ETCSL sign-number
 # examples are conventions, not a rule that a writing fixes a lexical sense.
 ("gu",("gu","gu₂"),("cord","thread"),"o0028484"),
 ("gu",("gu₂","gu","gu₃"),("neck",),"o0028495"),
 ("gu",("gu₃","gu₂","gu"),("voice",),"o0028503"),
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
    ("thread","filo","filum"),
    ("neck","collo","collum"),
    ("voice","voce","vox"),
)
GUIDE_DIGEST="26df6b5ced8ede83724083d011f63194f219cfd0f2d75881f7ce939d66160514"
GUIDE_SOURCES=("Italian/Latin guide-word equivalents: Cambridge Italian–English Dictionary and "
               "Lewis & Short (1879), Perseus/CLD; selected basic headwords only.")
DIGEST="a8e407a284517cd0b0c3f91823924a6b97aad41b0eb5cb045713a6bae0f8185b"
SOURCE="ePSD2/ORACC lexical guide, selected entries only (CC BY-SA 3.0); Oracc Sign List CC0."


def _digest():
    return hashlib.sha256(json.dumps(ROWS,ensure_ascii=False,separators=(",",":")).encode("utf-8")).hexdigest()


def _key(value):
    # Preserve consonants and sign numbers. Only normalize equivalent
    # Unicode forms and explicit ASCII digits to subscript digits.
    return unicodedata.normalize("NFC",value).strip().casefold().translate(str.maketrans("0123456789","₀₁₂₃₄₅₆₇₈₉"))


# Pinned citation identifiers, not runtime downloads. The sign list also
# confirms that these exact written forms can have multiple lexical readings.
SIGN_EVIDENCE={
    "e₂":"https://oracc.museum.upenn.edu/osl/signlist/l0069/o0000180/",
    "ninda₂":"https://oracc.museum.upenn.edu/osl/signlist/l0078/o0000483/",
}
ARTICLE_BASE="https://oracc.museum.upenn.edu/epsd2/sux/"
PROJECT_SOURCE={
    "edition":"ePSD2/ORACC, selected lexical guide entries",
    "attribution":"Steve Tinney, project director; Philip Jones, Niek Veldhuis and contributors",
    "project_url":"https://oracc.museum.upenn.edu/projectlist.html",
    "license":"CC BY-SA 3.0",
    "license_url":"https://oracc.museum.upenn.edu/doc/about/licensing/",
    "convention_url":"https://oracc.museum.upenn.edu/doc/help/languages/sumerian/sumerianprimer/index.html",
}


def interpretation(text,source,target):
    """Return selected lexical candidates, never a ranked contextual translation.

    Match citation forms and attested selected writings separately. In reverse,
    retain only matching guide-word evidence; other senses of that entry do not
    become alternative meanings of the original input. No inferred ranking.
    """
    if (not isinstance(source,str) or not isinstance(target,str) or source==target
            or "sux" not in (source,target) or not {source,target}<={"en","it","la","sux"}):
        return "invalid",None
    if _digest()!=DIGEST:
        return "integrity_failed",None
    cross="en" not in (source,target)
    if cross and hashlib.sha256(json.dumps(GUIDE_EQUIVALENTS,ensure_ascii=False,
            separators=(",",":")).encode("utf-8")).hexdigest()!=GUIDE_DIGEST:
        return "integrity_failed",None
    if not isinstance(text,str) or not 0<len(text)<=100 or "\n" in text or "\r" in text:
        return "invalid",None
    key=_key(text.strip().rstrip(".?!"))
    # Older transliteration convention explicitly documented in ETCSL §2.2.
    # Never strip accents generally, or reinterpret Italian/Latin inputs.
    if source=="sux":
        key={"gú":"gu₂","gù":"gu₃"}.get(key,key)
    if not key or len(key)>50 or not re.fullmatch(r"[\wŋšḫĝ₂₃₄₅₆₇₈₉₀₁'-]+",key):
        return "invalid",None
    index=1 if "it" in (source,target) else 2
    language="Italian" if index==1 else "Latin"
    mapping={row[0]:row[index] for row in GUIDE_EQUIVALENTS if row[index] is not None} if cross else {}
    result=[]
    for lemma,forms,words,oid in ROWS:
        if source=="sux":
            bases=[]
            if key==_key(lemma):bases.append("citation_form")
            if key in map(_key,forms):bases.append("selected_writing")
            if not bases:continue
            matched_guides=[]
        else:
            matched_guides=[guide for guide in words if key==_key(mapping.get(guide,"") if cross else guide)]
            if not matched_guides:continue
            bases=["guide_word"]
        result.append({
            "lemma":lemma,"selected_writings":list(forms),"english_guide_words":list(words),
            "match_basis":bases,"matched_english_guides":matched_guides,
            "entry_id":oid,"source_url":ARTICLE_BASE+oid,
            "mapped_guides":[{"english":guide,"equivalent":mapping.get(guide)} for guide in words] if cross else [],
        })
    if not result:return "not_found",None
    if source=="sux" and cross and not any(guide["equivalent"] is not None
            for row in result for guide in row["mapped_guides"]):
        return "not_found",None
    return "matched",{
        "source_language":source,"target_language":target,"normalized_input":key,
        "candidates":result,"candidate_count":len(result),
        "multiple_entries":len(result)>1,
        "multiple_selected_senses":any(len(row["english_guide_words"])>1 for row in result),
        "context_resolved":False,"complete_sense_inventory":False,
        "provenance":dict(PROJECT_SOURCE),
        "sign_evidence":{"url":SIGN_EVIDENCE[key],"license":"CC0"} if source=="sux" and key in SIGN_EVIDENCE else None,
        "guide_equivalent_source":GUIDE_SOURCES if cross else None,
        "guide_language":language if cross else None,
    }


def render_interpretation(data):
    lines=[]
    for entry in data["candidates"]:
        words=entry["english_guide_words"]
        if data["guide_language"]:
            language=data["guide_language"]
            words=[f'{g["english"]} → {g["equivalent"]}' if g["equivalent"] is not None
                   else f'{g["english"]} (no mapped {language} guide word)' for g in entry["mapped_guides"]]
        if data["source_language"]!="sux":
            match="; input matches guide: "+", ".join(entry["matched_english_guides"])
        else:
            match=""
            if entry["match_basis"]==["citation_form"]:match="; citation form, not a selected writing"
        lines.append(f'{entry["lemma"]} (selected writings: {", ".join(entry["selected_writings"])}): {", ".join(words)} [ePSD2 {entry["entry_id"]}{match}]')
    notice=""
    if data["multiple_entries"]:
        notice=" Multiple distinct dictionary entries match; no preferred reading is inferred."
    if data["multiple_selected_senses"]:
        notice+=" Several selected guide senses occur within at least one entry."
    if data["source_language"]!="sux":
        notice+=" Other listed senses are entry information, not equivalents of the input."
    if data["sign_evidence"]:
        notice+=" The Oracc Sign List also attests distinct readings for this writing."
    guide=" "+GUIDE_SOURCES if data["guide_language"] else ""
    if data["source_language"]=="sux" and data["normalized_input"] in {"gu","gu₂","gu₃"}:
        notice+=(" ETCSL convention examples distinguish gu (thread), gu₂ (neck), "
                 "and gu₃ (voice); ePSD2 also attests overlapping spellings, so the sign number "
                 "alone cannot settle the meaning. See https://etcsl.orinst.ox.ac.uk/edition2/etcslmanual.php (section 2.2).")
    return ("Possible lexical matches (not a contextual translation):\n"+"\n".join(lines)+
            "\n"+SOURCE+guide+notice+" Other readings or senses may exist; context and scholarly analysis are necessary.")


def lookup(text,direction):
    """Compatibility entry point: read-only exact one-word reference."""
    if direction not in {"sux-en","en-sux"}:return "invalid",None
    state,data=interpretation(text,*direction.split("-"))
    return state,render_interpretation(data) if data else None


def cross_lookup(text,source,target):
    """Compatibility entry point: exact Italian/Latin ↔ Sumerian lookup."""
    if (source,target) not in {("it","sux"),("la","sux"),("sux","it"),("sux","la")}:
        return "invalid",None
    state,data=interpretation(text,source,target)
    return state,render_interpretation(data) if data else None

def handle(text):
    if not isinstance(text,str) or len(text)>400:return None
    q=text.strip()
    if q.casefold().rstrip(".?!") in {"sumerian help","sumerian dictionary","sumerian language help"}:
        return ("I have a small offline Sumerian scholarly glossary (17 selected lexical entries), not Sumerian fluency. "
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
