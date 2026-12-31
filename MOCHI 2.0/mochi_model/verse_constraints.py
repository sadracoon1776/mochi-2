"""Read-only, bounded English draft constraint and plan inspection.

No lyrics are stored, generated, completed or quoted; lexical syllable and
end-rhyme diagnostics use alternate pronunciations in the existing CMU data.
A written stress pattern is only a lexical proxy, not performed meter.
"""
from __future__ import annotations
import re
from . import formant, song_structure

_MAX_LINES=24
_KEYS={"lines","syllables","rhyme","lexical-stress"}
_COMMAND=re.compile(r"(check|plan) verse(?:\s*\(([^()]{1,500})\))?\s*:\s*(.*)",re.I|re.S)

def demand(prompt):
    if not isinstance(prompt,str) or not re.match(r"(?:check|plan) verse(?:\s*\(|\s*:)",prompt.strip(),re.I):
        return None
    if len(prompt)>2950:
        return "check",{},"",True
    m=_COMMAND.fullmatch(prompt.strip())
    if not m:return "check",{},"",True
    action,options,body=m.groups()
    result={}
    invalid=False
    for item in options.split(";") if options else ():
        key,sep,val=item.strip().partition("=")
        key=key.strip().lower();val=val.strip()
        if not sep or key not in _KEYS or key in result:
            invalid=True;continue
        if key=="lines" and re.fullmatch(r"(?:[1-9]|1[0-9]|2[0-4])",val):
            result[key]=int(val)
        elif key=="syllables" and re.fullmatch(r"(?:[1-9]|[12][0-9]|3[0-2])(?:,(?:[1-9]|[12][0-9]|3[0-2])){0,23}",val):
            result[key]=tuple(map(int,val.split(",")))
        elif key=="rhyme" and re.fullmatch(r"[A-Za-z]{1,24}",val):
            result[key]=val.upper()
        elif key=="lexical-stress" and re.fullmatch(r"[012]{1,32}",val):
            result[key]=val
        else:invalid=True
    if len(body)>2400:invalid=True
    plans=[]
    if "lines" in result:plans.append(result["lines"])
    if "rhyme" in result:plans.append(len(result["rhyme"]))
    if len(result.get("syllables",()))>1:plans.append(len(result["syllables"]))
    if len(set(plans))>1:invalid=True
    if result.get("lexical-stress") and any(n!=len(result["lexical-stress"]) for n in result.get("syllables",())):invalid=True
    return action.casefold(),result,body,invalid

def _lines(text):
    rows=[line.strip() for line in text.splitlines() if line.strip()]
    if not rows:return None
    labelled=any(line.startswith("[") for line in rows)
    if labelled:
        sections=song_structure.parse_sections(text)
        if not sections:return None
        rows=[line for _,_,lines in sections for line in lines]
    return rows if 1<=len(rows)<=_MAX_LINES else None

def _words(line):
    line=line.casefold().replace("’","'").replace("—","-").replace("–","-")
    if not re.fullmatch(r"[a-z ',.!?:;\-]+",line):return None
    words=re.findall(r"[a-z]+(?:'[a-z]+)?",line)
    return words or None

def _phones(phones):
    return "".join(phone[-1] for phone in phones if phone[-1:].isdigit())

def _rhyme(phones):
    where=[i for i,p in enumerate(phones) if p[-1:] in ("1","2")]
    return tuple(re.sub(r"\d","",p) for p in phones[where[-1]:]) if where else None

def _line_features(row,lookup,need_stress=False):
    if not row:return None,None,None
    rhymes={_rhyme(p) for p in lookup[row[-1]]} if row[-1] in lookup else None
    if rhymes is not None and None in rhymes:rhymes=None
    if any(w not in lookup for w in row):return None,None,rhymes
    counts={0}; stresses={""} if need_stress else None
    for w in row:
        profiles={_phones(p) for p in lookup[w]}
        if not profiles or "" in profiles:return None,None,rhymes
        counts={a+len(b) for a in counts for b in profiles}
        # A bounded set-combination guard. A high ambiguity count is not
        # permission to choose the first pronunciation as a certain answer.
        if stresses is not None:
            if len(stresses)*len(profiles)>256 or max(map(len,stresses))+max(map(len,profiles))>32:stresses=None
            else:stresses={a+b for a in stresses for b in profiles}
    return counts,stresses,rhymes

def _count_status(values,target):
    if values is None:return "indeterminate"
    if target not in values:return "not met"
    return "met" if values=={target} else "pronunciation-dependent"

def _fmt(values):
    return "unknown" if values is None else "/".join(str(x) for x in sorted(values))

def _rhyme_pair(a,b,same):
    if a is None or b is None:return "indeterminate"
    if same:
        if not a&b:return "not met"
        return "met" if len(a)==len(b)==1 else "pronunciation-dependent"
    if not a&b:return "met"
    return "not met" if len(a)==len(b)==1 else "pronunciation-dependent"

def inspect(action,opts,text,invalid):
    if invalid or (action=="plan" and text):
        return "Use Check verse (lines=4; syllables=8; rhyme=ABAB): followed by the draft, or Plan verse (lines=4; rhyme=ABAB): with no draft. Options are optional and must agree. Nothing saved."
    count=opts.get("lines") or (len(opts["rhyme"]) if "rhyme" in opts else None)
    if not count and len(opts.get("syllables",()))>1:count=len(opts["syllables"])
    if action=="plan":
        if not count:return "State the intended line count or rhyme scheme to plan the form. Nothing saved."
        out=[f"Verse form plan: {count} lines."]
        if "rhyme" in opts:
            groups={}
            for i,c in enumerate(opts["rhyme"],1):groups.setdefault(c,[]).append(str(i))
            out.extend(f"- Rhyme {c}: lines {', '.join(v)}." for c,v in groups.items())
        if "syllables" in opts:
            n=opts["syllables"]
            out.append(f"Target syllables: {n[0]} per line." if len(n)==1 else "Target syllables by line: "+", ".join(map(str,n))+".")
        if "lexical-stress" in opts:out.append("Lexical stress target: "+opts["lexical-stress"]+". Actual meter needs human reading or performance.")
        out.append("Choose end words for each required rhyme class first; sketch an image or action for each section, then draft and check the constraints. No verse generated or stored.")
        return "\n".join(out)
    rows=_lines(text)
    if rows is None:return "Provide up to 24 nonempty English verse lines, optionally with explicit song section labels. I will not guess malformed structure. Nothing saved."
    token_rows=[_words(line) for line in rows]
    all_words={w for row in token_rows if row for w in row}
    try:lookup=formant.pronunciation_variants_subset(all_words)
    except (ValueError,OSError):lookup={}
    features=[_line_features(row,lookup,bool(opts.get("lexical-stress"))) for row in token_rows]
    out=[f"Verse check (read-only): {len(rows)} lines."]
    if count:
        out.append(f"Line target {count}: "+("met." if len(rows)==count else "not met; "+("add " if count>len(rows) else "remove ")+str(abs(count-len(rows)))+" line(s)."))
    syllables=opts.get("syllables")
    stress=opts.get("lexical-stress")
    for i,(counts,stresses,rhymes) in enumerate(features):
        line=f"Line {i+1}: {_fmt(counts)} "+("syllable" if counts=={1} else "syllables")
        target=syllables[0] if syllables and len(syllables)==1 else syllables[i] if syllables and i<len(syllables) else None
        if target is not None:
            status=_count_status(counts,target)
            line+=f"; target {target}: {status}"
            if status=="not met":
                line+="; add syllables" if max(counts)<target else "; remove syllables" if min(counts)>target else "; revise wording"
        if stress:
            status="not met" if counts is not None and len(stress) not in counts else _count_status(stresses,stress)
            # Report a single measured profile or a bounded summary; never
            # dump an exponentially growing combination space.
            measured=_fmt(stresses) if stresses is not None and len(stresses)<=3 else "ambiguous"
            line+=f"; lexical stress {measured}; target {stress}: {status}"
            if status=="not met":line+="; adjust word choice or stress placement"
        out.append(line+".")
    unknown=[i+1 for i,(c,s,r) in enumerate(features) if c is None]
    if unknown:out.append("Unknown or unsupported pronunciation on lines "+", ".join(map(str,unknown))+"; do not treat them as failures or passes.")
    rhymes=[f[2] for f in features]
    if all(r is not None and len(r)==1 for r in rhymes):
        classes={}
        for r in rhymes:classes.setdefault(next(iter(r)),chr(65+len(classes)))
        out.append("Measured phonetic end-rhyme classes: "+"".join(classes[next(iter(r))] for r in rhymes)+".")
    else:out.append("End-rhyme classes are ambiguous or unknown for at least one line; no complete scheme asserted.")
    if "rhyme" in opts:
        scheme=opts["rhyme"]
        if len(scheme)!=len(rows):out.append("Rhyme target not met: line count differs from the scheme.")
        else:
            problems=[];ambiguous=[];repeated=[]
            for i in range(len(rows)):
                for j in range(i+1,len(rows)):
                    same=scheme[i]==scheme[j]
                    status=_rhyme_pair(rhymes[i],rhymes[j],same)
                    pair=f"{i+1}/{j+1}"
                    if status=="not met":problems.append(pair)
                    elif status!="met":ambiguous.append(pair)
                    if same and token_rows[i] and token_rows[j] and token_rows[i][-1]==token_rows[j][-1]:repeated.append(pair)
            out.append("Requested rhyme: "+("not met" if problems else "pronunciation-dependent or unknown" if ambiguous else "met in the bundled pronunciations")+".")
            if problems:out.append("Revise end-word sounds at line pairs "+", ".join(problems[:8])+(" (more pairs also differ)." if len(problems)>8 else "."))
            if ambiguous:out.append("Confirm pronunciation at line pairs "+", ".join(ambiguous[:8])+(" (more pairs uncertain)." if len(ambiguous)>8 else "."))
            if repeated:out.append("Same written end word repeats at line pairs "+", ".join(repeated[:8])+"; sound matches alone do not establish independent rhyme.")
    if any(line.lstrip().startswith("[") for line in text.splitlines()):
        info=song_structure.inspect_structure(text)
        if info:out.extend(info.splitlines()[:-1])
    out.append("Uses offline CMU lexical pronunciations; pronunciation variants and dialect may alter results. No claim about performed meter, melody, or literary quality. Nothing saved.")
    return "\n".join(out)
