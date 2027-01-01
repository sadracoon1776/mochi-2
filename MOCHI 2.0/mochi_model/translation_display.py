"""Optional read-only display translation. English remains the source.

Only complete, uniquely supported house-authored grammar/phrase pairs are
rendered. Neither a bilingual dictionary nor a Sumerian lexical guide can
translate arbitrary dialogue. The bounded preview uses no provider calls.
An explicit local-model draft may use an already-selected local provider;
it is separate, unverified, read-only and never an implicit routing choice.
"""
import re
from . import bilingual,italian,translation_provenance,consent

TARGETS={"latin":"la","italian":"it","sumerian":"sux","english":"en"}
_LIMITS={
 "la":["Bounded house grammar only, not fluency or independent scholarly verification.",
       "Latin has no definite article; the English article is an exercise convention."],
 "it":["Bounded house-authored present-tense grammar and selected everyday phrases only.",
       "No general Italian translation or independent scholarly verification."],
 "sux":["The local Sumerian glossary is lexical reference only; contextual chat translation is unavailable."],
 "en":[]}
# Gender-dependent templates in the held prototype must not infer the gender
# of a person whose English role does not specify it.
_KNOWN_GENDER={"girl","boy","queen","woman","man"}
_PHRASES={
 "hello","good morning","good evening","good night","goodbye","see you soon",
 "thank you","thank you very much","you're welcome","please","yes","no",
 "how are you","i am well","i don't understand","can you help me",
 "what does this mean","where is the station","how much does it cost",
 "i'm learning italian","i speak english","i speak italian",
 "i would like a coffee","i'm sorry","no problem","i don't know","what time is it"
}


def _it_keys(text,language):
    """Full independent role/number parser using the existing finite lexicon."""
    q=italian.normalize(text)
    keys=set()
    for en,it in italian.PHRASES:
        if italian.normalize(en) in _PHRASES and q==italian.normalize(en if language=="en" else it):
            keys.add(("phrase",italian.normalize(en)))
    for s in italian.NOUNS:
        if s.en_s not in _KNOWN_GENDER:continue
        for sp in (False,True):
            subject=(s.en(sp) if language=="en" else s.it(sp))+" "
            if not q.startswith(subject):continue
            remainder=q[len(subject):]
            for v in italian.VERBS:
                form=(v.en(sp) if language=="en" else v.it(sp))+" "
                if not remainder.startswith(form):continue
                noun=remainder[len(form):]
                for o in italian.NOUNS:
                    if o==s or o.kind not in v.objects or (o.kind=="person" and o.en_s not in _KNOWN_GENDER):continue
                    for op in (False,True):
                        if noun==(o.en(op) if language=="en" else o.it(op)):
                            keys.add(("sentence",s.en_s,sp,v.en_p,o.en_s,op))
    return keys


def _question_expected(key):
    if key[0]!="phrase":return False
    return key[1] in {"how are you","can you help me","what does this mean",
                      "where is the station","how much does it cost","what time is it"}


# Independently authored, reusable dialogue clauses. Empty target means
# unavailable. No full response templates and no arbitrary slot inference.
# These conventional renderings are not a general grammar or external proof.
_DIALOGUE=(
    ("i am mochi","Sono MOCHI","MOCHI sum",False),
    ("my name is mochi","Mi chiamo MOCHI","Mihi nomen est MOCHI",False),
    ("it is good to see you","È un piacere vederti","Gaudeo te videre",False),
    ("what would you like to talk about","Di che cosa vorresti parlare",None,True),
    ("how are you doing","Come stai", "Quid agis",True),
    ("what else is going well today","Cos'altro sta andando bene oggi",None,True),
    ("that's nice to hear","Mi fa piacere sentirlo",None,False),
    ("i enjoyed talking with you","Mi ha fatto piacere parlare con te","Mihi placuit tecum colloqui",False),
    ("no worries","Non preoccuparti",None,False),
    ("rest well","Riposa bene",None,False),
    ("come back when you like","Torna quando vuoi",None,False),
    ("i am not human","Non sono un essere umano","Homo non sum",False),
    ("i am a small program called mochi","Sono un piccolo programma chiamato MOCHI",None,False),
    ("i don't have an age the way you do","Non ho un'età nello stesso senso in cui ce l'hai tu",None,False),
    ("goodbye","Arrivederci","Vale",False),
    ("good night","Buonanotte",None,False),
    ("good morning","Buongiorno",None,False),
    ("good evening","Buonasera",None,False),
)


def _fixed_clause(text,code):
    key=italian.normalize(text)
    matches=[row for row in _DIALOGUE if row[0]==key]
    if len(matches)!=1:
        # Two independently known, non-interrogative clauses joined by
        # explicit comma-and. No arbitrary clause decomposition or inference.
        joint=text.split(", and ")
        if len(joint)!=2:return None
        a=_fixed_clause(joint[0]+".",code);b=_fixed_clause(joint[1],code)
        if not a or not b or a.endswith("?") or b.endswith("?"):return None
        join=" e " if code=="it" else " et "
        return a.rstrip(".")+join+b[:1].lower()+b[1:]
    _,it,la,question=matches[0]
    answer=it if code=="it" else la
    if not answer:return None
    if (text.endswith("?") and not question) or (question and text.endswith((".","!"))):
        return None
    return answer+("?" if question else "!" if text.endswith("!") else ".")


def _segments(text):
    # Full bounded sentence boundaries only. No periods in the middle of
    # words, ellipses, quoted speech or missing final fragment after a period.
    if not re.search(r"[.!?]",text[:-1]):return (text,)
    parts=tuple(re.split(r"(?<=[.!?]) +",text))
    if not 2<=len(parts)<=4 or any(not p or re.search(r"[.!?]",p[:-1]) for p in parts):
        return None
    if any(not p.endswith((".","?","!")) for p in parts[:-1]):return None
    return parts


def preview(text,target,*,italian_proposer=None,latin_proposer=None):
    """Structured projection, never writes. No translation means retain English."""
    if not isinstance(target,str) or target.casefold() not in TARGETS:
        raise ValueError("Choose English, Italian, Latin or Sumerian.")
    code=TARGETS[target.casefold()]
    result={"source_language":"en","target_language":code,"status":"unavailable",
            "translation":None,"limitations":list(_LIMITS[code])}
    if not isinstance(text,str) or not 0<len(text.strip())<=200:
        return result
    # Do not turn markup, multiline chat, compound messages, uncertain
    # punctuation or private material into an apparently equivalent output.
    text=text.strip()
    if consent.sensitive(text) or consent.protected_memory_text(text):
        return result
    if code=="en":
        return {**result,"status":"original","translation":text}
    if code=="sux" or "\n" in text or "\r" in text:return result
    parts=_segments(text)
    if not parts:return result
    outputs=[]
    for part in parts:
        # An injected proposer must never bypass the semantic verifier.
        answer=None if italian_proposer or latin_proposer else _fixed_clause(part,code)
        if answer is None:
            answer=_preview_sentence(part,code,italian_proposer,latin_proposer)
        if answer is None:return result
        outputs.append(answer)
    return {**result,"status":"meaning_preserved","translation":" ".join(outputs)}


def preview_with_local_model(text, target, application, owner, *, enabled=False):
    """Keep verified translations first; optionally request an unverified draft.

    This is a separate explicitly enabled display operation, not a fallback in
    ordinary chat or a new kind of source verification.
    """
    result=preview(text,target)
    if (not enabled or result["target_language"]!="it" or result["status"]!="unavailable"
            or not isinstance(text,str) or not 0<len(text.strip())<=800
            or consent.sensitive(text) or consent.protected_memory_text(text)):
        return result
    text=text.strip()
    if ("<" in text or ">" in text or any(ord(c)<32 and c not in "\t\n\r" for c in text)):
        return result
    from . import brain
    answer=brain.translate_display(application,owner,text)
    if not answer:
        return {**result,"limitations":[*result["limitations"],
            "An installed, explicitly selected local Ollama model is needed for a broader Italian draft."]}
    return {**result,"status":"unverified_local_model","translation":answer,
            "limitations":["Machine translation from the selected local model, not independently verified.",
                           "Review meaning and grammar before relying on or sharing it; English remains the source."]}


def _preview_sentence(text,code,italian_proposer,latin_proposer):
    if code=="la":
        check=translation_provenance.evaluate(text,"en-la",proposer=latin_proposer)
        if check["status"]!="meaning_preserved":return None
        key=tuple(check["semantic_signature"]);answer=check["translation"]
    else:
        keys=_it_keys(text,"en")
        if len(keys)!=1:return None
        key=next(iter(keys))
        answer=(italian_proposer or italian.translate)(text,"en-it")
        if not answer or _it_keys(answer,"it")!=keys:return None
    question=_question_expected(key)
    if (text.endswith("?") and not question) or (text.endswith(".") and question):
        return None
    if question and text.endswith("!"):return None
    # Preserve punctuation on verified text without turning an assertion
    # into a question. The approved phrase defines its grammatical modality.
    end="?" if question else "!" if text.endswith("!") else "."
    rendered=answer.rstrip(".?!")+end
    return rendered
