"""Optional read-only display translation. English remains the source.

Only complete, uniquely supported house-authored grammar/phrase pairs are
rendered. Neither a bilingual dictionary nor a Sumerian lexical guide can
translate arbitrary dialogue. The bounded preview uses no provider calls.
An explicit local-model draft may use an already-selected local provider;
it is separate, unverified, read-only and never an implicit routing choice.
"""
import re
from . import bilingual,italian,italian_everyday,translation_provenance,consent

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
 "i would like a coffee","i'm sorry","no problem","i don't know","what time is it",
 "are we all set","happy new year"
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
                      "where is the station","how much does it cost","what time is it","are we all set"}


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


def preview_italian_to_english(text):
    """Explicit input translation; never infer a user's language or chat intent."""
    result={"source_language":"it","target_language":"en","status":"unavailable",
            "translation":None,"limitations":["Bounded Italian phrase and grammar coverage; context can affect idioms."]}
    if not isinstance(text,str) or not 0<len(text.strip())<=200:
        return result
    text=text.strip()
    if consent.sensitive(text) or consent.protected_memory_text(text):
        return result
    # Typed text may contain up to four complete sentences across lines.
    # Verify every part; never emit a partial translation as the whole.
    lines=text.splitlines()
    if not 1<=len(lines)<=4 or any(not line.strip() for line in lines):
        return result
    output=[];count=0
    for line in lines:
        parts=_segments(line.strip())
        if not parts:return result
        count+=len(parts)
        if count>4:return result
        answers=[]
        for part in parts:
            part=part.strip()
            keys=_it_keys(part,"it")
            if len(keys)!=1:return result
            key=next(iter(keys))
            answer=italian.translate(part,"it-en")
            if not answer or _it_keys(answer,"en")!=keys:return result
            question=_question_expected(key)
            if (part.endswith("?") and not question) or (part.endswith((".","!")) and question):return result
            end="?" if question else "!" if part.endswith("!") else "."
            answers.append(("Happy New Year" if key==("phrase","happy new year") else answer.rstrip(".?!"))+end)
        output.append(" ".join(answers))
    return {**result,"status":"meaning_preserved","translation":"\n".join(output)}


def preview_latin_to_english(text):
    """Reverse existing bounded Latin grammar with independent role checking."""
    result={"source_language":"la","target_language":"en","status":"unavailable",
            "translation":None,"limitations":[*_LIMITS["la"],
                "Macron-free Latin only; no inference of vowel quantities or unstated context."]}
    if not isinstance(text,str) or not 0<len(text.strip())<=200:
        return result
    text=text.strip()
    if consent.sensitive(text) or consent.protected_memory_text(text):
        return result
    lines=text.splitlines()
    if not 1<=len(lines)<=4 or any(not line.strip() for line in lines):
        return result
    output=[];count=0
    for line in lines:
        parts=_segments(line.strip())
        if not parts:return result
        count+=len(parts)
        if count>4:return result
        answers=[]
        for part in parts:
            check=translation_provenance.evaluate(part,"la-en")
            if check["status"]!="meaning_preserved":return result
            key=tuple(check["semantic_signature"])
            question=_question_expected(key)
            if (part.endswith("?") and not question) or (part.endswith((".","!")) and question):
                return result
            end="?" if question else "!" if part.endswith("!") else "."
            answers.append(check["translation"].rstrip(".?!")+end)
        output.append(" ".join(answers))
    return {**result,"status":"meaning_preserved","translation":"\n".join(output)}


def preview_sumerian_lexical(text,source,target=None):
    """Return attributed glossary matches separately, never as a translation."""
    if target is None:target="en" if source=="sux" else "sux"
    result={"source_language":source,"target_language":target,
            "status":"unavailable","translation":None,"limitations":list(_LIMITS["sux"])}
    if (not isinstance(text,str) or not 0<len(text.strip())<=100 or
            consent.sensitive(text) or consent.protected_memory_text(text)):
        return result
    from . import sumerian_reference
    state,interpretation=sumerian_reference.interpretation(text,source,target)
    if state=="integrity_failed":
        return {**result,"limitations":[*result["limitations"],"The local glossary failed its integrity check."]}
    if state!="matched":return result
    return {**result,"status":"lexical_reference",
            "lexical_reference":sumerian_reference.render_interpretation(interpretation),
            "lexical_interpretation":interpretation}


def preview_italian_latin(text,source,target):
    """An exact verified English pivot, never a chain of generated drafts."""
    result={"source_language":source,"target_language":target,"status":"unavailable",
            "translation":None,"limitations":[
                "Bounded Italian and Latin grammar only. Both local stages must preserve the explicit meaning.",
                "The English article is an exercise convention; Latin has no definite article."]}
    first=preview_italian_to_english(text) if source=="it" else preview_latin_to_english(text)
    if first["status"]!="meaning_preserved":return result
    target_name="latin" if target=="la" else "italian"
    translated=[]
    for line in first["translation"].splitlines():
        second=preview(line,target_name)
        if second["status"]!="meaning_preserved":return result
        translated.append(second["translation"])
    return {**result,"status":"meaning_preserved","translation":"\n".join(translated),
            "method":"verified_english_pivot"}


def _original_preview(text,code):
    result={"source_language":code,"target_language":code,"status":"unavailable",
            "translation":None,"limitations":[]}
    if (not isinstance(text,str) or not 0<len(text)<=800 or not text.strip()
            or consent.sensitive(text) or consent.protected_memory_text(text)):
        return result
    return {**result,"status":"original","translation":text}


def _complete_italian_readings(text, alternatives):
    """Preserve verified neighbouring sentences around one ambiguous clause.

    Never present a fragment as a translation of the whole message. If more
    than one clause is unresolved, the original ambiguous readings remain
    available without inventing a combined sentence.
    """
    lines=text.strip().splitlines()
    if not 1<=len(lines)<=4:return alternatives
    rendered=[];ambiguous=0;total=0
    for line in lines:
        parts=_segments(line.strip())
        if not parts:return alternatives
        row=[]
        for part in parts:
            total+=1
            if total>4:return alternatives
            choices=italian_everyday.ambiguity(part,"it","en")
            if choices:
                ambiguous+=1
                if ambiguous!=1:return alternatives
                row.append(None)
                continue
            result=preview_italian_to_english(part)
            answer=(result["translation"] if result["status"]=="meaning_preserved"
                    else italian_everyday.translate(part,"it","en"))
            if not answer:return alternatives
            row.append(answer)
        rendered.append(row)
    if ambiguous!=1:return alternatives
    return tuple("\n".join(" ".join(choice if part is None else part for part in line)
                               for line in rendered) for choice in alternatives)


def preview_with_local_model(text, target, application, owner, *, enabled=False, source="en", specialist=False):
    """Keep verified translations first; optionally request an unverified draft.

    This is a separate explicitly enabled display operation, not a fallback in
    ordinary chat or a new kind of source verification.
    """
    target_name=target.casefold() if isinstance(target,str) else None
    if target_name not in TARGETS or source not in tuple(TARGETS.values()) or (enabled and specialist):
        raise ValueError("Choose English, Italian, Latin or Sumerian as source and target.")
    target_code=TARGETS[target_name]
    if source==target_code:
        result=_original_preview(text,source)
    elif "sux" in (source,target_code):
        result=preview_sumerian_lexical(text,source,target_code)
    elif (source,target_code) in {("it","la"),("la","it")}:
        result=preview_italian_latin(text,source,target_code)
    elif source=="it" and target_code=="en":
        result=preview_italian_to_english(text)
    elif source=="la" and target_code=="en":
        result=preview_latin_to_english(text)
    else:
        result=preview(text,target)
    # Additional native grammar is restricted to direct modern-language
    # requests. The existing Latin pivot and Sumerian glossary are unchanged.
    if ((source,target_code) in {("en","it"),("it","en")} and isinstance(text,str)
            and 0<len(text.strip())<=800 and not consent.sensitive(text)
            and not consent.protected_memory_text(text)):
        alternatives=italian_everyday.ambiguity(text,source,target_code)
        if alternatives:
            # A greeting or another verified neighbouring clause must not
            # disappear just because one expression has multiple readings.
            if source=="it":alternatives=_complete_italian_readings(text,alternatives)
            return {**result,"status":"unavailable","translation":None,
                    "reason":"ambiguous_context",
                    "alternatives":list(alternatives),
                    "limitations":["Several conventional readings are possible; choose or provide context. No single translation was selected."]}
        if result["status"]=="unavailable" and len(text.strip())<=200:
            # Verify every complete sentence, never return just the known
            # subset. Existing native phrases still have priority.
            lines=text.strip().splitlines();rendered=[];total=0
            for line in lines:
                parts=_segments(line.strip())
                if not parts or not line.strip():break
                output=[]
                for part in parts:
                    total+=1
                    if total>4:break
                    old=preview(part,"italian") if source=="en" else preview_italian_to_english(part)
                    answer=old["translation"] if old["status"]=="meaning_preserved" else italian_everyday.translate(part,source,target_code)
                    if not answer:break
                    output.append(answer)
                if len(output)!=len(parts):break
                rendered.append(" ".join(output))
            if len(rendered)==len(lines) and rendered:
                return {**result,"status":"meaning_preserved","translation":"\n".join(rendered),
                        "method":"bounded_everyday_grammar",
                        "limitations":["Exact complete local phrase/grammar matches; not general fluency or independent scholarly verification."]}
    if (not (enabled or specialist) or (result["source_language"],result["target_language"]) not in {("en","it"),("it","en")} or result["status"]!="unavailable"
            or not isinstance(text,str) or not 0<len(text.strip())<=800
            or consent.sensitive(text) or consent.protected_memory_text(text)):
        return result
    text=text.strip()
    if source=="it" and re.search(r"\b(?:password|parol[ae] d['’]accesso|chiav[ei] (?:api|privat[ae])|codic[ei] (?:pin|segreti|di recupero)|credenzial[ei])\b",text,re.I):
        return result
    if ("<" in text or ">" in text or any(ord(c)<32 and c not in "\t\n\r" for c in text)):
        return result
    if specialist:
        # Explicit opt-in for the separate offline CPU engine; never
        # substitute Ollama or cloud when it is absent or refuses input.
        from . import italian_mt,brain
        if application is None or owner!="mochi-local" or brain._adapter(application,owner) is None:return result
        answer=italian_mt.translate(text,source,target_code,application.runtime.memory.path.parent)
        if not answer:
            return {**result,"reason":"specialist_unavailable","limitations":[
                "Experimental specialist draft needs the exact locally imported Argos model and tested optional packages, or a shorter complete sentence. No Ollama or cloud fallback."]}
    else:
        from . import brain
        answer=brain.translate_display(application,owner,text,source=result["source_language"],target=result["target_language"])
    if not answer:
        return {**result,"limitations":[*result["limitations"],
            "An installed, explicitly selected local Ollama model is needed for a broader Italian draft."]}
    if (not isinstance(answer,str) or not answer.strip() or len(answer)>800
            or "<" in answer or ">" in answer or consent.sensitive(answer)
            or consent.protected_memory_text(answer) or consent.credential_disclosure(answer)
            or any(ord(c)<32 and c not in "\t\n\r" for c in answer)):
        return {**result,"reason":"draft_mismatch","limitations":[*result["limitations"],"Invalid or protected local draft withheld."]}
    mismatch=italian_everyday.draft_mismatch(text,answer,source,target_code)
    if mismatch:
        return {**result,"reason":"draft_mismatch","limitations":[*result["limitations"],mismatch,
              "Draft withheld; the original remains unchanged. Passing these checks could not prove general equivalence."]}
    source_notes=italian_everyday.source_notes(text,source,target_code)
    return {**result,"status":"unverified_local_model","translation":answer,
            **({"source_notes":source_notes} if source_notes else {}),
            **({"method":"experimental_argos_cpu"} if specialist else {}),
            "limitations":[("Experimental specialist Argos CPU draft, not independently verified." if specialist else
                            "Machine translation from the selected local model, not independently verified."),
                           "Review meaning and grammar before relying on or sharing it; the supplied text remains the source."]}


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
