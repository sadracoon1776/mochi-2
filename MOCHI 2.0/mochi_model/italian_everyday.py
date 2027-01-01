"""Exact small everyday English/Italian grammar and conservative draft checks.

No arbitrary sentence interpretation, personal data, provider calls or learned
weights. Only full matched clauses with explicit meaning slots are translated.
"""
from collections import Counter
from functools import lru_cache
import re
import unicodedata
from . import italian

# Explicit speech act/person/tense/polarity; Italian may omit the unambiguous
# first-person subject. No assumptions about the speaker's gender.
_REQUESTS=(
 ("i bought","ho comprato"),("we bought","abbiamo comprato"),
 ("i didn't buy","non ho comprato"),("we didn't buy","non abbiamo comprato"),
 ("i need","mi servono"),("we need","ci servono"),
 ("i would like","vorrei"),("we would like","vorremmo"),
 ("i don't need","non mi servono"),("we don't need","non ci servono"),
)
# Quantity one and half take singular forms; "mi serve" is singular.
_COUNT_NOUNS=(
 ("apple","apples","mela","mele","f"),
 ("pear","pears","pera","pere","f"),
 ("ticket","tickets","biglietto","biglietti","m"),
 ("notebook","notebooks","quaderno","quaderni","m"),
 ("bottle","bottles","bottiglia","bottiglie","f"),
 ("egg","eggs","uovo","uova","m"),
 ("loaf of bread","loaves of bread","pagnotta di pane","pagnotte di pane","f"),
)
# Canonically render named units without ever converting them.
_UNITS=(
 ("kilo","kilos","chilo","chili","kilogram"),
 ("kilogram","kilograms","chilogrammo","chilogrammi","kilogram"),
 ("gram","grams","grammo","grammi","gram"),
 ("litre","litres","litro","litri","litre"),
 ("millilitre","millilitres","millilitro","millilitri","millilitre"),
)
_FOOD=(
 ("potatoes","patate"),("apples","mele"),("flour","farina"),
 ("rice","riso"),("water","acqua"),("milk","latte"),("juice","succo"),
 ("sugar","zucchero"),("pasta","pasta"),
)
_NUMBERS=(
 ("one","uno"),("two","due"),("three","tre"),("four","quattro"),("five","cinque"),
 ("six","sei"),("seven","sette"),("eight","otto"),("nine","nove"),("ten","dieci"),
 ("eleven","undici"),("twelve","dodici"),
)
_NOUNS=(("notebook","quaderno","il","m"),("book","libro","il","m"),
        ("bag","borsa","la","f"),("jacket","giacca","la","f"),
        ("umbrella","ombrello","l'","m"),("bottle","bottiglia","la","f"))
_COLORS=(("blue","blu","blu"),("red","rosso","rossa"),("black","nero","nera"),
         ("green","verde","verde"),("white","bianco","bianca"),("yellow","giallo","gialla"))
_LOCI=(("on the kitchen table","sul tavolo della cucina"),("on the desk","sulla scrivania"),
       ("next to the window","accanto alla finestra"),("near the door","vicino alla porta"),
       ("in the bag","nella borsa"),("on the chair","sulla sedia"))
_LEAVE=(("i left","ho lasciato"),("we left","abbiamo lasciato"),
        ("i didn't leave","non ho lasciato"),("we didn't leave","non abbiamo lasciato"))
_POSS=(("my","mio","mia"),("our","nostro","nostra"),("the","",""))


@lru_cache(maxsize=1)
def _objects():
    """Indexes map exact surface form to semantic record(s); no fuzzy match."""
    en={};it={}
    def add(record,english,italian_text):
        for key in english:en.setdefault(key,set()).add(record)
        for key in italian_text:it.setdefault(key,set()).add(record)
    for singular,plural,isg,ipl,gender in _COUNT_NOUNS:
        for number,(nw,iw) in enumerate(_NUMBERS,1):
            word=singular if number==1 else plural
            iw="una" if number==1 and gender=="f" else "un" if number==1 else iw
            itali=isg if number==1 else ipl
            record=("count",str(number),singular,nw+" "+word,iw+" "+itali)
            aliases=[nw+" "+word,str(number)+" "+word]
            if number==1:aliases.append(("an" if singular.startswith("egg") else "a")+" "+word)
            add(record,aliases,[iw+" "+itali,str(number)+" "+itali])
    for singular,plural,isg,ipl,unit in _UNITS:
        for food,food_it in _FOOD:
            # Units are restricted to ordinary supported dimensions.
            if (unit in {"litre","millilitre"}) != (food in {"water","milk","juice"}):continue
            for number,(nw,iw) in enumerate(_NUMBERS,1):
                word=singular if number==1 else plural
                iw="un" if number==1 else iw
                itali=isg if number==1 else ipl
                record=("measure",str(number),unit+":"+food,nw+" "+word+" of "+food,iw+" "+itali+" di "+food_it)
                aliases=[record[3],str(number)+" "+word+" of "+food]
                if number==1:aliases.append("a "+word+" of "+food)
                if unit in {"litre","millilitre"}:
                    aliases.extend(a.replace("litre","liter") for a in aliases[:])
                add(record,aliases,[record[4],str(number)+" "+itali+" di "+food_it])
            record=("measure","1/2",unit+":"+food,"half a "+singular+" of "+food,"mezzo "+isg+" di "+food_it)
            aliases=[record[3]]
            if unit in {"litre","millilitre"}:aliases.append(record[3].replace("litre","liter"))
            add(record,aliases,[record[4]])
    return en,it


def _shopping(q,language):
    records=[]
    ix=0 if language=="en" else 1
    index=_objects()[ix]
    for ident,pair in enumerate(_REQUESTS):
        starts=[pair[ix]]
        if language=="it" and ident in {4,5,8,9}:
            starts.append(pair[1].replace("servono","serve"))
        for prefix in starts:
            if not q.startswith(prefix+" "):continue
            tail=q[len(prefix)+1:]
            polite=False
            suffix=", please" if language=="en" else ", per favore"
            if tail.endswith(suffix):tail=tail[:-len(suffix)];polite=True
            items=tail.split(" and " if language=="en" else " e ")
            if not 1<=len(items)<=2:continue
            sets=[index.get(item,set()) for item in items]
            if any(len(x)!=1 for x in sets):continue
            values=tuple(next(iter(x)) for x in sets)
            # Italian 'serve/servono' must agree with one singular item or a
            # coordinated pair/plural item. The source English is invariant.
            singular=len(values)==1 and values[0][1] in {"1","1/2"}
            if language=="it" and ident in {4,5,8,9} and (prefix.endswith("serve")!=singular):
                continue
            records.append(("shopping",ident,values,polite))
    return records


def _object_phrase(noun,color,poss,language):
    en,it,article,gender=noun
    ec,mc,fc=color
    ep,mp,fp=poss
    if language=="en":return ep+" "+ec+" "+en
    adjective=mc if gender=="m" else fc
    possessive=mp if gender=="m" else fp
    if possessive:return ("la" if gender=="f" else "il")+" "+possessive+" "+it+" "+adjective
    return article+("" if article.endswith("'") else " ")+it+" "+adjective


@lru_cache(maxsize=2)
def _object_index(language):
    result={}
    for ni,noun in enumerate(_NOUNS):
        for ci,color in enumerate(_COLORS):
            for pi,poss in enumerate(_POSS):
                key=_object_phrase(noun,color,poss,language)
                result.setdefault(key,set()).add((ni,ci,pi))
    return result


def _location(q,language):
    ix=0 if language=="en" else 1;records=[]
    for vi,verb in enumerate(_LEAVE):
        if not q.startswith(verb[ix]+" "):continue
        rest=q[len(verb[ix])+1:]
        for li,loc in enumerate(_LOCI):
            if not rest.endswith(" "+loc[ix]):continue
            key=rest[:-len(loc[ix])-1]
            for obj in _object_index(language).get(key,()):
                records.append(("location",vi,obj,li))
    return records


def _parse(text,language):
    q=italian.normalize(text)
    return set(_shopping(q,language)+_location(q,language))


def _render(signature,language):
    ix=0 if language=="en" else 1
    if signature[0]=="shopping":
        _,vi,items,polite=signature
        verb=_REQUESTS[vi][ix]
        if language=="it" and vi in {4,5,8,9} and len(items)==1 and items[0][1] in {"1","1/2"}:
            verb=verb.replace("servono","serve")
        text=verb+" "+(" and " if language=="en" else " e ").join(item[3+ix] for item in items)
        if polite:text+=", please" if language=="en" else ", per favore"
    else:
        _,vi,(ni,ci,pi),li=signature
        text=_LEAVE[vi][ix]+" "+_object_phrase(_NOUNS[ni],_COLORS[ci],_POSS[pi],language)+" "+_LOCI[li][ix]
    return text[:1].upper()+text[1:]


def translate(text,source,target):
    """Only a unique full-clause parse and target reparse may be returned."""
    if (source,target) not in {("en","it"),("it","en")} or not isinstance(text,str) or not 0<len(text)<=200:
        return None
    if "\n" in text or "\r" in text or text.endswith("?") or re.search(r"[.!?]",text[:-1]):return None
    signatures=_parse(text,source)
    if len(signatures)!=1:return None
    signature=next(iter(signatures))
    result=_render(signature,target)+("!" if text.endswith("!") else ".")
    if _parse(result,target)!=signatures:return None
    return result


def ambiguity(text,source,target):
    """Explicit conventional readings; not a contextual selection."""
    if (source,target) not in {("it","en"),("en","it")} or not isinstance(text,str) or len(text)>800:return None
    if source=="en":
        q=italian.normalize(text)
        if re.search(r"\bglasses\b",q) and not re.search(r"\b(?:eyeglasses|reading|wear|wearing|sunglasses|drinking|wine|water|juice|beer|empty|full)\b",q):
            return ("occhiali (eyeglasses)","bicchieri (drinking glasses)")
        return None
    # Common Italian food terms can name either an unfilled roll or a sandwich.
    # Offer both unless the wording itself supplies a clear filling context.
    q=italian.normalize(text)
    if re.search(r"\bpanin[oi]\b",q) and not re.search(r"\b(?:farcit[oi]|prosciutto|formaggio|salame)\b",q):
        return ("bread roll(s)","sandwich(es)")
    # Entire clause, not substring: a longer clause may provide context.
    for part in re.split(r"(?<=[.!?])\s+|[\r\n]+",text.strip()):
        if italian.normalize(part)=="ci siamo":
            if part.rstrip().endswith("?"):
                return ("Are we all set?","Are we there yet?","Is this it?")
            return ("We are ready.","We have arrived.","Here we are.")
        if italian.normalize(part)=="pronto" and part.rstrip().endswith("?"):
            return ("Hello? (answering the phone)","Ready?")
    return None


# Conservative surface checks for local model output. These do not prove
# semantic equivalence, context, grammar, scope or fluency. They identify
# explicit high-risk mismatches and abstain instead of repairing model text.
_UNIT_WORDS={
 "en":{"kilogram":("kilo","kilos","kilogram","kilograms","kg"),"pound":("pound","pounds","lbs","lb"),
       "gram":("gram","grams"),"litre":("litre","litres","liter","liters"),
       "millilitre":("millilitre","millilitres","milliliter","milliliters","ml"),
       "minute":("minute","minutes"),"hour":("hour","hours")},
 "it":{"kilogram":("chilo","chili","chilogrammo","chilogrammi","kg"),"pound":("libbra","libbre","lbs","lb"),
       "gram":("grammo","grammi"),"litre":("litro","litri"),
       "millilitre":("millilitro","millilitri","ml"),"minute":("minuto","minuti"),"hour":("ore",)},
}
_ANCHORS={
 "en":{"blue":("blue",),"red":("red",),"white":("white",),"green":("green",),"black":("black",),"yellow":("yellow",),
       "notebook":("notebook","notebooks"),"loaf":("loaf","loaves"),"little_girl":("little girl",),
       "sister":("sister","sisters"),"brother":("brother","brothers"),"riverbank":("riverbank","river bank","bank by the river","bank of the river"),
       "poss_my":("my",),"poss_our":("our",),"poss_your":("your",),"walking":("walk","walked","walking","on foot")},
 "it":{"blue":("blu",),"red":("rosso","rossa","rossi","rosse"),"white":("bianco","bianca","bianchi","bianche"),
       "green":("verde","verdi"),"black":("nero","nera","neri","nere"),"yellow":("giallo","gialla","gialli","gialle"),
       "notebook":("quaderno","quaderni","taccuino","taccuini"),"loaf":("pagnotta","pagnotte"),
       "little_girl":("bambina","bambine"),"sister":("sorella","sorelle"),"brother":("fratello","fratelli"),
       "riverbank":("riva del fiume","sponda del fiume"),
       "poss_my":("mio","mia","miei","mie"),"poss_our":("nostro","nostra","nostri","nostre"),
       "poss_your":("tuo","tua","tuoi","tue","vostro","vostra","vostri","vostre"),"walking":("a piedi","cammino","camminavo","camminare","camminato")},
}
_NUM_MAP={
 "en":{**{w:str(n) for n,(w,_) in enumerate(_NUMBERS,1)},"zero":"0","half":"1/2",
       "thirteen":"13","fourteen":"14","fifteen":"15","sixteen":"16","seventeen":"17","eighteen":"18",
       "nineteen":"19","twenty":"20","thirty":"30","forty":"40","fifty":"50","sixty":"60"},
 "it":{**{w:str(n) for n,(_,w) in enumerate(_NUMBERS,1)},"zero":"0","mezzo":"1/2","mezza":"1/2",
       "tredici":"13","quattordici":"14","quindici":"15","sedici":"16","diciassette":"17","diciotto":"18",
       "diciannove":"19","venti":"20","trenta":"30","quaranta":"40","cinquanta":"50","sessanta":"60"},
}
_NEG={"en":r"\b(?:not|no|never|without|nothing|nobody|nowhere)\b|n['’]t\b",
      "it":r"\b(?:non|no|mai|senza|niente|nulla|nessuno|nessuna|nessun)\b"}


def _matches(text,table):
    return {key for key,words in table.items() if any(re.search(r"(?<!\w)"+re.escape(word)+r"(?!\w)",text) for word in words)}


def _numeric(text,lang):
    tokens=re.findall(r"(?<!\w)\d+(?:[.,]\d+)?(?!\w)|[^\W\d_]+",text)
    result=Counter()
    for i,t in enumerate(tokens):
        if lang=="it" and t=="sei":
            # 'sei' can be the second-person form of essere; only read
            # as a number before an explicitly supported quantity noun.
            following=tokens[i+1] if i+1<len(tokens) else ""
            if following not in {row[3].split()[0] for row in _COUNT_NOUNS}|{row[3] for row in _UNITS}|{"ore","minuti","kg","ml","persone","bambini","bambine","uomini","donne","giorni","settimane","mesi","anni"}:
                continue
        if lang=="it" and t in {"un","una"} and i+1<len(tokens) and tokens[i+1] in {"solo","sola"}:
            result["1"]+=1
        elif t[0].isdigit() or t in _NUM_MAP[lang]:
            result[_NUM_MAP[lang].get(t,t.replace(",","."))]+=1
    return result


def _units(text,lang):
    found=_matches(text,_UNIT_WORDS[lang])
    for symbol,unit in (("g","gram"),("l","litre")):
        if re.search(r"(?<!\w)\d+(?:[.,]\d+)?\s*"+symbol+r"(?!\w)",text):
            found.add(unit)
    if lang=="it" and re.search(r"\b(?:un|una|mezz[oa]|1) ora\b",text):
        found.add("hour")
    return found


def draft_mismatch(text,answer,source,target):
    if (source,target) not in {("en","it"),("it","en")}:return None
    a,b=(re.sub(r"(?<=\d)(?=(?:kg|ml|g|l)\b)"," ",unicodedata.normalize("NFC",v).casefold()) for v in (text,answer))
    if bool(re.search(_NEG[source],a))!=bool(re.search(_NEG[target],b)):
        return "Explicit negation mismatch in the local draft."
    strong={"en":r"\bnot\b|n['’]t\b","it":r"\bnon\b"}
    explicit=(len(re.findall(strong[source],a)),len(re.findall(strong[target],b)))
    if max(explicit)>1 and explicit[0]!=explicit[1]:
        return "Repeated explicit negation mismatch in the local draft."
    # Explicit object-pronoun constructions around a small set of ordinary
    # verbs; do not treat every Italian reflexive 'mi' as English 'me'.
    if source=="it" and re.search(r"\bmi (?:puoi|potresti|devi|dovresti|vuoi) (?:aspettare|chiamare|aiutare|dire|ricordare)\b",a) and not re.search(r"\bme\b",b):
        return "Explicit personal-object mismatch in the local draft."
    if source=="en" and re.search(r"\b(?:wait for|call|help|tell|remind) me\b",a) and not re.search(r"\bmi\b|\b(?:aspettarmi|chiamarmi|aiutarmi|dirmi|ricordarmi)\b",b):
        return "Explicit personal-object mismatch in the local draft."
    if _numeric(a,source)!=_numeric(b,target):
        return "Explicit quantity mismatch in the local draft."
    if _units(a,source)!=_units(b,target):
        return "Explicit measurement or time unit mismatch in the local draft."
    if _matches(a,_ANCHORS[source])!=_matches(b,_ANCHORS[target]):
        return "Explicit object, color, role or contextual word-sense mismatch in the local draft."
    return None


def source_notes(text,source,target):
    """Name a small directly recognizable grammatical distinction, not identity."""
    if (source,target)!=("it","en"):return []
    q=italian.normalize(text)
    if re.search(r"\b(?:mi sono (?:svegliata|persa|alzata)|sono (?:stanca|pronta|arrivata)|ero (?:stanca|riposata))\b",q):
        return ["The Italian source uses feminine first-person grammar; ordinary English may not express that marker."]
    if re.search(r"\b(?:mi sono (?:svegliato|perso|alzato)|sono (?:stanco|pronto|arrivato)|ero (?:stanco|riposato))\b",q):
        return ["The Italian source uses masculine first-person grammar; ordinary English may not express that marker."]
    return []
