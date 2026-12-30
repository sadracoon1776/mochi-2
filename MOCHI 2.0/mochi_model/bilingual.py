"""House-authored basic English/Classical Latin parallel grammar.

This is a bounded teaching/translation route, not general Latin or English
fluency. No outside corpus or model weights. Latin has no definite article;
the English render uses 'the' for a repeatable exercise convention.
"""
from __future__ import annotations
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Noun:
    singular: str
    plural: str
    nom_s: str
    nom_p: str
    acc_s: str
    acc_p: str
    kind: str

    def en(self, plural):
        return self.plural if plural else self.singular

    def la(self, plural, accusative=False):
        if accusative:
            return self.acc_p if plural else self.acc_s
        return self.nom_p if plural else self.nom_s


NOUNS=(
    Noun("girl","girls","puella","puellae","puellam","puellas","person"),
    Noun("boy","boys","puer","pueri","puerum","pueros","person"),
    Noun("farmer","farmers","agricola","agricolae","agricolam","agricolas","person"),
    Noun("sailor","sailors","nauta","nautae","nautam","nautas","person"),
    Noun("poet","poets","poeta","poetae","poetam","poetas","person"),
    Noun("queen","queens","regina","reginae","reginam","reginas","person"),
    Noun("friend","friends","amicus","amici","amicum","amicos","person"),
    Noun("teacher","teachers","magister","magistri","magistrum","magistros","person"),
    Noun("servant","servants","servus","servi","servum","servos","person"),
    Noun("master","masters","dominus","domini","dominum","dominos","person"),
    Noun("book","books","liber","libri","librum","libros","text"),
    Noun("letter","letters","epistula","epistulae","epistulam","epistulas","text"),
    Noun("story","stories","fabula","fabulae","fabulam","fabulas","text"),
    Noun("word","words","verbum","verba","verbum","verba","text"),
    Noun("rose","roses","rosa","rosae","rosam","rosas","object"),
    Noun("gift","gifts","donum","dona","donum","dona","object"),
    Noun("star","stars","stella","stellae","stellam","stellas","scene"),
    Noun("gate","gates","porta","portae","portam","portas","place"),
    Noun("window","windows","fenestra","fenestrae","fenestram","fenestras","place"),
    Noun("road","roads","via","viae","viam","vias","place"),
    Noun("forest","forests","silva","silvae","silvam","silvas","place"),
    Noun("temple","temples","templum","templa","templum","templa","place"),
)


@dataclass(frozen=True)
class Verb:
    singular: str
    plural: str
    la_s: str
    la_p: str
    objects: frozenset

    def en(self, plural):
        return self.plural if plural else self.singular

    def la(self, plural):
        return self.la_p if plural else self.la_s


VERBS=(
    Verb("sees","see","videt","vident",frozenset({"person","text","object","scene","place"})),
    Verb("loves","love","amat","amant",frozenset({"person","text","object","scene","place"})),
    Verb("carries","carry","portat","portant",frozenset({"text","object"})),
    Verb("watches","watch","spectat","spectant",frozenset({"person","scene","place"})),
    Verb("reads","read","legit","legunt",frozenset({"text"})),
    Verb("writes","write","scribit","scribunt",frozenset({"text"})),
    Verb("praises","praise","laudat","laudant",frozenset({"person"})),
    Verb("protects","protect","servat","servant",frozenset({"person","place","object"})),
)
PHRASES={"hello":"salve","thank you":"gratias ago","farewell":"vale",
         "how are you":"quid agis","i am well":"bene me habeo"}


def normalize(text):
    # Macron-free spelling is the exercise convention; do not pretend it
    # supplies vowel quantities or every legitimate Latin word order.
    return " ".join(text.strip().casefold().rstrip(".?!").split())


def authored_pairs():
    """Generate original controlled sentences from the explicit morphology.

    All singular/plural agreement comes from the subject, never the object.
    Each paired English/Latin sentence and semantic key stays in one split.
    """
    for subject in NOUNS:
        if subject.kind!="person":
            continue
        for sp in (False,True):
            for verb in VERBS:
                for obj in NOUNS:
                    if obj.kind not in verb.objects or obj==subject:
                        continue
                    for op in (False,True):
                        en=f"the {subject.en(sp)} {verb.en(sp)} the {obj.en(op)}"
                        la=f"{subject.la(sp)} {obj.la(op,True)} {verb.la(sp)}"
                        # Split all number variants of one subject/verb/object
                        # combination together, avoiding disguised leakage.
                        yield (subject.singular,verb.plural,obj.singular),en,la


def translate(text,direction):
    if not isinstance(text,str) or not 0<len(text)<=200 or direction not in {"en-la","la-en"}:
        return None
    query=normalize(text)
    phrases=PHRASES if direction=="en-la" else {v:k for k,v in PHRASES.items()}
    if query in phrases:
        return phrases[query].capitalize()+"."
    # Explicit finite grammar; a relevant-looking unknown token cannot be
    # inferred. If two parses disagree, abstain rather than guess.
    result=set()
    for _,en,la in authored_pairs():
        if direction=="en-la" and query==en:
            result.add(la)
        elif direction=="la-en":
            words=la.split()
            if query==la or query==" ".join((words[0],words[2],words[1])):
                result.add(en)
    if len(result)!=1:
        return None
    return next(iter(result)).capitalize()+"."


def handle(text):
    if not isinstance(text,str):
        return None
    q=text.strip()
    if q.casefold().rstrip(".?!") in {"latin help","bilingual help"}:
        return ("In-house English/Latin practice handles simple present-tense subject–verb–object sentences, "
                "singular/plural agreement, and a few greetings. Try Translate to Latin: The girl reads the book. "
                "or Translate to English: Puella librum legit. Unsupported grammar is withheld; this is not fluency.")
    match=re.fullmatch(r"translate to (latin|english)\s*:\s*(.+)",q,re.I|re.S)
    if not match:
        return None
    direction="en-la" if match[1].casefold()=="latin" else "la-en"
    answer=translate(match[2],direction)
    return (answer+" [Bounded in-house grammar; English uses the definite article by exercise convention.]" if answer
            else "I don't have a verified translation for that wording in my bounded English/Latin grammar. I won't invent one.")
