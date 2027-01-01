"""Optional, bounded, house-authored English/Italian language practice.

Only explicitly invoked commands enter this path. It is not full Italian
fluency, an alternate personality, a new model, or automatic memory capture.
The grammar uses definite articles and explicit third-person present-tense
agreement; standard modern Italian with accents retained.
"""
from __future__ import annotations
import re, unicodedata
from dataclasses import dataclass

@dataclass(frozen=True)
class Noun:
    en_s: str
    en_p: str
    it_s: str  # includes the proper definite article
    it_p: str
    kind: str
    def en(self,plural):return "the "+(self.en_p if plural else self.en_s)
    def it(self,plural):return self.it_p if plural else self.it_s

NOUNS=(
    Noun("girl","girls","la ragazza","le ragazze","person"),
    Noun("boy","boys","il ragazzo","i ragazzi","person"),
    Noun("farmer","farmers","l'agricoltore","gli agricoltori","person"),
    Noun("sailor","sailors","il marinaio","i marinai","person"),
    Noun("poet","poets","il poeta","i poeti","person"),
    Noun("queen","queens","la regina","le regine","person"),
    Noun("friend","friends","l'amico","gli amici","person"),
    Noun("teacher","teachers","l'insegnante","gli insegnanti","person"),
    Noun("servant","servants","il servitore","i servitori","person"),
    Noun("student","students","lo studente","gli studenti","person"),
    Noun("woman","women","la donna","le donne","person"),
    Noun("man","men","l'uomo","gli uomini","person"),
    Noun("book","books","il libro","i libri","text"),
    Noun("letter","letters","la lettera","le lettere","text"),
    Noun("story","stories","la storia","le storie","text"),
    Noun("word","words","la parola","le parole","text"),
    Noun("rose","roses","la rosa","le rose","object"),
    Noun("gift","gifts","il regalo","i regali","object"),
    Noun("star","stars","la stella","le stelle","scene"),
    Noun("gate","gates","il cancello","i cancelli","place"),
    Noun("window","windows","la finestra","le finestre","place"),
    Noun("road","roads","la strada","le strade","place"),
    Noun("forest","forests","la foresta","le foreste","place"),
    Noun("temple","temples","il tempio","i templi","place"),
    Noun("apple","apples","la mela","le mele","food"),
    Noun("bread roll","bread rolls","il panino","i panini","food"),
    Noun("coffee","coffees","il caffè","i caffè","food"),
    Noun("animal","animals","l'animale","gli animali","scene"),
    Noun("bird","birds","l'uccello","gli uccelli","scene"),
)
@dataclass(frozen=True)
class Verb:
    en_s: str
    en_p: str
    it_s: str
    it_p: str
    objects:frozenset
    def en(self,p):return self.en_p if p else self.en_s
    def it(self,p):return self.it_p if p else self.it_s

_ALL=frozenset({"person","text","object","scene","place","food"})
VERBS=(
    Verb("sees","see","vede","vedono",_ALL),
    Verb("loves","love","ama","amano",_ALL),
    Verb("carries","carry","porta","portano",frozenset({"text","object","food"})),
    Verb("watches","watch","guarda","guardano",frozenset({"person","scene","place"})),
    Verb("reads","read","legge","leggono",frozenset({"text"})),
    Verb("writes","write","scrive","scrivono",frozenset({"text"})),
    Verb("praises","praise","loda","lodano",frozenset({"person"})),
    Verb("protects","protect","protegge","proteggono",frozenset({"person","place","object","scene"})),
    Verb("eats","eat","mangia","mangiano",frozenset({"food"})),
    Verb("buys","buy","compra","comprano",frozenset({"text","object","food"})),
    Verb("visits","visit","visita","visitano",frozenset({"person","place"})),
)
# Original conventional everyday phrase pairs; informal register unless noted.
PHRASES=(
 ("hello","ciao"),("good morning","buongiorno"),("good evening","buonasera"),
 ("good night","buonanotte"),("goodbye","arrivederci"),("see you soon","a presto"),
 ("thank you","grazie"),("thank you very much","grazie mille"),("you're welcome","prego"),
 ("please","per favore"),("yes","sì"),("no","no"),("excuse me","scusa"),
 ("how are you?","come stai?"),("i am well","sto bene"),("i don't understand","non capisco"),
 ("can you help me?","puoi aiutarmi?"),("speak more slowly, please","parla più lentamente, per favore"),
 ("what does this mean?","che cosa significa?"),("where is the station?","dov'è la stazione?"),
 ("how much does it cost?","quanto costa?"),("i'm learning italian","sto imparando l'italiano"),
 ("i speak english","parlo inglese"),("i speak italian","parlo italiano"),
 ("nice to meet you","piacere di conoscerti"),("i would like a coffee","vorrei un caffè"),
 ("i'm sorry","mi dispiace"),("no problem","nessun problema"),
 ("i don't know","non lo so"),("are you ready?","sei pronto?"),
 ("i am ready","sono pronto"),("what time is it?","che ore sono?"),
 ("are we all set?","ci siamo?"),("happy new year","buon anno"),
)

def normalize(s):
    return " ".join(unicodedata.normalize("NFC",s).casefold().replace("’","'").strip().rstrip(".?!").split())

def _render(s):
    return s[:1].upper()+s[1:]+("" if s.endswith(("?","!",".")) else ".")

def authored_pairs():
    for subject in NOUNS:
        if subject.kind!="person":continue
        for sp in (False,True):
            for verb in VERBS:
                for obj in NOUNS:
                    if obj.kind not in verb.objects or obj==subject:continue
                    for op in (False,True):
                        yield (subject.en_s,verb.en_p,obj.en_s),f"{subject.en(sp)} {verb.en(sp)} {obj.en(op)}",f"{subject.it(sp)} {verb.it(sp)} {obj.it(op)}"

def translate(text,direction):
    if not isinstance(text,str) or not 0<len(text)<=200 or "\n" in text or direction not in {"en-it","it-en"}:return None
    q=normalize(text)
    results=set()
    for en,it in PHRASES:
        source,target=(en,it) if direction=="en-it" else (it,en)
        if q==normalize(source):results.add(target)
    if results:return _render(next(iter(results))) if len(results)==1 else None
    # Parse subject, third-person verb and object from complete phrases. No
    # word bank/model invocation or arbitrary missing-token guessing.
    for subj in NOUNS:
        if subj.kind!="person":continue
        for sp in (False,True):
            start=(subj.en(sp) if direction=="en-it" else subj.it(sp))+" "
            if not q.startswith(start):continue
            rest=q[len(start):]
            for verb in VERBS:
                v=(verb.en(sp) if direction=="en-it" else verb.it(sp))+" "
                if not rest.startswith(v):continue
                objtext=rest[len(v):]
                for obj in NOUNS:
                    if obj.kind not in verb.objects or obj==subj:continue
                    for op in (False,True):
                        source=obj.en(op) if direction=="en-it" else obj.it(op)
                        if objtext==source:
                            results.add(f"{subj.it(sp)} {verb.it(sp)} {obj.it(op)}" if direction=="en-it" else f"{subj.en(sp)} {verb.en(sp)} {obj.en(op)}")
    return _render(next(iter(results))) if len(results)==1 else None

