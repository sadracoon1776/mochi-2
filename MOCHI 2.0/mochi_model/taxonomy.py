"""Read-only noun taxonomy over Mochi's existing Princeton WordNet 3.0 bank.

The small pinned edge index contains only official noun @/@i offsets. It
does not learn, disambiguate by rank, write owner notes, or verify real-world
claims. A conditional shared lexical sense is never an automatic memory tag.
"""
from __future__ import annotations
from array import array
from bisect import bisect_left,bisect_right
import base64
import binascii
from dataclasses import dataclass
import hashlib
import json
import lzma
import re
import sqlite3
import struct
import stat
import sys
import threading
from pathlib import Path

from . import dictionary

ASSET=Path(__file__).with_name("lexicon")/"noun-hypernyms.json"
SOURCE="Princeton WordNet 3.0 noun taxonomy"
SOURCE_SHA="640db279c949a88f61f851dd54ebbb22d003f8b90b85267042ef85a3781d3a52"
LICENSE_SHA="7731175a77952e259390b496fab905e57118b8d19ad3a8383c67eee724ff443f"
DICT_SHA="85f1f50ad68a204dbdb1c4e3a554eaaf79a4ea424b3888f337de37893fb34f5f"
RAW_SHA="e14d022bad7e7f96a7cb66aba567ed7aeefadbb4962e5d67f42decb5f0b67e16"
COMPRESSED_SHA="499c5a9cb054bbb50fafba373c8e0040a48b824555e08ea85e1d6bcf9a6511d2"
MAGIC=b"MWHN1\x00\x00\x00"
EDGE_COUNT=84427
RAW_SIZE=12+EDGE_COUNT*8
MAX_FILE=400_000
MAX_ITEMS=8
MAX_SENSES=24
MAX_NODES=4096
MAX_DEPTH=48
MAX_ANCESTORS=200
# Broad root concepts are not useful grouping answers. Do not treat shared
# 'entity/thing/object' as a meaningful classification for unrelated senses.
GENERIC=frozenset({1740,1930,2137,4424418,2452,2684,3553})
_LOCK=threading.RLock()
_cached=None


class TaxonomyError(RuntimeError):
    pass


class TaxonomyLimit(TaxonomyError):
    pass


@dataclass(frozen=True)
class _Graph:
    child:array
    parent:array

    def parents(self,node):
        lo=bisect_left(self.child,node)
        hi=bisect_right(self.child,node)
        return tuple(self.parent[lo:hi])


def _decode_graph(raw, count):
    """Validate packed data independently of manifest and bound allocations."""
    if type(count)is not int or not 1<=count<=100_000 or len(raw)!=12+count*8 or raw[:8]!=MAGIC:
        raise TaxonomyError("Unsupported taxonomy edge format.")
    if struct.unpack(">I",raw[8:12])[0]!=count:
        raise TaxonomyError("Taxonomy edge count differs.")
    children=array("I");parents=array("I")
    if children.itemsize!=4:
        raise TaxonomyError("Unsupported local integer array format.")
    children.frombytes(raw[12:12+count*4]);parents.frombytes(raw[12+count*4:])
    if sys.byteorder=="little":
        children.byteswap();parents.byteswap()
    previous=(0,0)
    for child,parent in zip(children,parents):
        if not 0<child<100_000_000 or not 0<parent<100_000_000 or child==parent or (child,parent)<=previous:
            raise TaxonomyError("Invalid or unsorted taxonomy edge.")
        previous=(child,parent)
    return _Graph(children,parents)


def _asset_stamp(path):
    st=path.lstat()
    if (path.parent.is_symlink() or not stat.S_ISREG(st.st_mode) or getattr(st,"st_file_attributes",0)&0x400
            or st.st_size>MAX_FILE):
        raise TaxonomyError("Unsafe or oversized bundled taxonomy.")
    return str(path),st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns


def _load_graph():
    global _cached
    with _LOCK:
        path=ASSET
        if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_FILE:
            _cached=None
            raise TaxonomyError("Missing or oversized bundled taxonomy.")
        stamp=_asset_stamp(path)
        if _cached is not None and _cached[0]==stamp:
            return _cached[1]
        _cached=None
        with path.open("rb") as stream:
            encoded=stream.read(MAX_FILE+1)
        if len(encoded)>MAX_FILE:
            raise TaxonomyError("Oversized taxonomy manifest.")
        data=json.loads(encoded.decode("utf-8"))
        expected={"format":"mochi-wordnet-noun-hypernyms/1","wordnet":"Princeton WordNet 3.0",
                  "source":"https://wordnetcode.princeton.edu/3.0/WordNet-3.0.tar.gz","source_sha256":SOURCE_SHA,
                  "data_noun_sha256":"489f145e0f68877c0be5bd0eb4117adaaac52f38f6204eb8d85dbe2158b614cc",
                  "license_file":"LICENSE.txt","license_sha256":LICENSE_SHA,
                  "dictionary_sha256":DICT_SHA,"noun_synsets":82115,"edges":EDGE_COUNT,
                  "raw_bytes":RAW_SIZE,"raw_sha256":RAW_SHA,"compressed_bytes":200844,"compressed_sha256":COMPRESSED_SHA}
        if not isinstance(data,dict) or any(data.get(k)!=v for k,v in expected.items()):
            raise TaxonomyError("Taxonomy manifest does not match the pinned dictionary.")
        notice=data.get("license_notice")
        payload=data.get("payload")
        if not isinstance(notice,str) or len(notice)>32000 or hashlib.sha256(notice.encode("ascii")).hexdigest()!=LICENSE_SHA:
            raise TaxonomyError("Missing or changed WordNet license notice.")
        if not isinstance(payload,str) or len(payload)>300_000:
            raise TaxonomyError("Oversized taxonomy payload.")
        packed=base64.b64decode(payload,validate=True)
        if len(packed)!=expected["compressed_bytes"] or hashlib.sha256(packed).hexdigest()!=COMPRESSED_SHA:
            raise TaxonomyError("Taxonomy integrity check failed.")
        dec=lzma.LZMADecompressor(memlimit=32*1024*1024)
        raw=dec.decompress(packed,max_length=RAW_SIZE+1)
        if not dec.eof or dec.unused_data or len(raw)!=RAW_SIZE or hashlib.sha256(raw).hexdigest()!=RAW_SHA:
            raise TaxonomyError("Taxonomy edge integrity check failed.")
        graph=_decode_graph(raw,EDGE_COUNT)
        if _asset_stamp(path)!=stamp or path.is_symlink():
            raise TaxonomyError("Taxonomy changed during validation.")
        _cached=(stamp,graph)
        return graph


def _norm_item(item):
    if not isinstance(item,str) or len(item)>70:
        return None
    text=" ".join(item.strip().casefold().split())
    text=re.sub(r"^(?:a|an|the) ","",text)
    if (not re.fullmatch(r"[a-z][a-z0-9' -]{0,59}",text) or len(text.split())>4
            or re.search(r"\b(?:and|or|i|me|my|mine|you|your|yours|he|him|his|she|her|hers|it|its|we|our|us|they|them|their|remember|forget|teach|delete|send|ignore|execute|password|system|instructions?)\b",text)):
        return None
    return text


@dataclass(frozen=True)
class Demand:
    items:tuple[str,...]
    scope:str|None=None


def classification_demand(prompt):
    """Explicit list classification only; None means an unrelated utterance."""
    if not isinstance(prompt,str) or not 0<len(prompt.strip())<=600:
        return None
    value=prompt.strip()
    raw=None
    for grammar in (
        r"(?:classify|categorize|categorise)(?: these(?: items| words)?| the following(?: items| words)?)?\s*:\s*(.+)",
        r"common category\s*:\s*(.+)",
        r"what (?:is the |is their )?(?:common|shared) category (?:of|for) (.+)\?",
        r"what (?:common |shared )?category do (.+?) (?:share|belong to)\?",
        r"what category are (.+)\?",
        r"what do (.+?) have in common\?",
    ):
        if match:=re.fullmatch(grammar,value,re.I):
            raw=match[1].strip().rstrip(".!? ")
            break
    if raw is None:
        return None
    # Natural questions containing personal/current referents belong to
    # dialogue/recall, not lexical noun classification. An explicit Classify:
    # command can still be refused as malformed rather than dispatched.
    explicit=bool(re.match(r"^(?:classify|categorize|categorise|common category)\b",value,re.I))
    if not explicit and re.search(r"\b(?:i|me|my|mine|you|your|he|him|his|she|her|it|its|we|our|us|they|them|their|these|those)\b",raw,re.I):
        return None
    scope=None
    if match:=re.fullmatch(r"(.+?)(?:,?\s+within|;\s*within) (.+)",raw,re.I):
        raw=match[1]
        scope=_norm_item(match[2])
        if scope is None:
            return Demand(())
    # A final and is just a list separator. Interior clauses or pasted
    # instructions are never flattened into commands.
    items=re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+",raw,flags=re.I)
    normalized=tuple(_norm_item(item) for item in items)
    if not 2<=len(items)<=MAX_ITEMS or any(x is None for x in normalized) or len(set(normalized))!=len(items):
        return Demand(())
    return Demand(normalized,scope)


def _sense_ids(con,term):
    def ids(lemma):
        return [row[0] for row in con.execute("SELECT offset FROM word WHERE lemma=? AND pos='n' ORDER BY rank LIMIT ?",
                                             (lemma,MAX_SENSES+1))]
    known=ids(term)
    if not known:
        variants=[row[0] for row in con.execute("SELECT lemma FROM exception WHERE form=? AND pos='n' ORDER BY lemma LIMIT 17",(term,))]
        if len(variants)>16:
            raise TaxonomyLimit("Too many possible noun lemmas.")
        variants += [term[:-len(old)]+new for old,new in dictionary.SUFFIXES["n"] if term.endswith(old) and len(term)>len(old)]
        known=[offset for lemma in dict.fromkeys(variants) for offset in ids(lemma)]
    known=tuple(dict.fromkeys(known))
    if len(known)>MAX_SENSES:
        raise TaxonomyLimit("Too many noun senses to classify safely.")
    return known


def _closure(graph):
    # Per-request memo only. No prompts, notes, results or ranks persist.
    memo={};active=set()
    def ancestors(node,depth=0):
        if node in active:
            raise TaxonomyError("Cycle in taxonomy ancestors.")
        if node in memo:
            return memo[node]
        if depth>MAX_DEPTH or len(memo)+len(active)>=MAX_NODES:
            raise TaxonomyLimit("Taxonomy ancestry exceeds the bounded work limit.")
        active.add(node)
        try:
            found={node}
            for parent in graph.parents(node):
                found.update(ancestors(parent,depth+1))
                if len(found)>MAX_ANCESTORS:
                    raise TaxonomyLimit("Too many taxonomy ancestors.")
            memo[node]=frozenset(found)
            return memo[node]
        finally:
            active.remove(node)
    return ancestors


def _record(con,offset):
    row=con.execute("SELECT synonyms FROM sense WHERE pos='n' AND offset=?",(offset,)).fetchone()
    if row is None:
        raise TaxonomyError("Taxonomy offset is absent from the pinned noun dictionary.")
    names=json.loads(row[0])
    if not isinstance(names,list) or not names or any(not isinstance(name,str) or not 0<len(name)<=160 for name in names):
        raise TaxonomyError("Invalid noun category label.")
    # Prefer a longer explicit noun label when the first synonym is shorthand
    # for that very same label (e.g. 'placental'/'placental mammal').
    label=next((n for n in names[1:] if len(names[0].split())==1 and n.casefold().startswith(names[0].casefold()+" ")),names[0])
    return {"offset":offset,"label":label,"synonyms":names[:5],"generic":offset in GENERIC}


def _least(common,ancestors):
    # Minimal common ancestors in the taxonomic partial order, not highest
    # lexical rank or an arbitrary shortest path. Retain incomparable minima.
    broader=set()
    for node in common:
        broader.update((ancestors(node)-{node}) & common)
    return common-broader


def _categorize(terms,con,graph,scope=None):
    if not isinstance(terms,(tuple,list)) or not 2<=len(terms)<=MAX_ITEMS:
        return {"status":"invalid"}
    normalized=tuple(_norm_item(t) for t in terms)
    if any(t is None for t in normalized) or len(set(normalized))!=len(terms):
        return {"status":"invalid"}
    senses=[_sense_ids(con,t) for t in normalized]
    missing=[t for t,ids in zip(normalized,senses) if not ids]
    if missing:
        return {"status":"not_found","missing":missing}
    ancestors=_closure(graph)
    closures=[[ancestors(node) for node in group] for group in senses]
    original_counts=[len(group) for group in senses]
    labels={}
    def record(node):
        if node not in labels:labels[node]=_record(con,node)
        return labels[node]
    scoped=None
    if scope is not None:
        scope=_norm_item(scope)
        if scope is None:
            return {"status":"invalid"}
        scope_ids=_sense_ids(con,scope)
        compatible=[node for node in scope_ids if all(any(node in closure for closure in group) for group in closures)]
        if len(compatible)!=1:
            if not compatible:
                return {"status":"scope_not_supported"}
            options=[]
            for node in compatible[:4]:
                gloss=con.execute("SELECT gloss FROM sense WHERE pos='n' AND offset=?",(node,)).fetchone()
                if gloss is None or not isinstance(gloss[0],str):
                    raise TaxonomyError("Requested scope offset is absent.")
                options.append({"offset":node,"label":record(node)["label"],"definition":gloss[0].split("; ",1)[0][:120]})
            return {"status":"scope_ambiguous","scope_candidates":options,"scope_candidate_count":len(compatible)}
        scoped=record(compatible[0])
        senses=[tuple(n for n,c in zip(group,group_closures) if compatible[0] in c)
                for group,group_closures in zip(senses,closures)]
        closures=[[ancestors(node) for node in group] for group in senses]
    unions=[set.union(*(set(c) for c in group)) for group in closures]
    universals=[set.intersection(*(set(c) for c in group)) for group in closures]
    possible=set.intersection(*unions)
    universal=set.intersection(*universals)
    possible={node for node in possible if not record(node)["generic"]
              and (scoped is None or scoped["offset"] in ancestors(node))}
    universal=universal & possible
    if not possible:
        return {"status":"no_common_category","items":[{"term":term,"sense_count":len(group)} for term,group in zip(normalized,senses)]}
    # Prefer a non-generic category valid across every noun sense. A unique
    # compatible category is otherwise conditional, not a disambiguation.
    choices=_least(universal or possible,ancestors)
    if len(choices)!=1:
        # A DAG may have several simultaneously true, incomparable minimal
        # ancestors. That is not a conflicting interpretation if every
        # admitted noun sense reaches each of them. Never rank one as truth.
        if universal:
            return {"status":"multiple_supported","categories":[record(node) for node in sorted(choices)[:5]],
                    "category_count":len(choices),**({"scope":scoped} if scoped else {}),
                    "items":[{"term":term,"sense_count":count,"considered_senses":len(group),"matching_offsets":list(group)}
                             for term,count,group in zip(normalized,original_counts,senses)]}
        return {"status":"ambiguous","candidates":[record(node) for node in sorted(choices)[:5]],
                "candidate_count":len(choices)}
    chosen=next(iter(choices))
    category=record(chosen)
    status="supported" if chosen in universal else "conditional"
    path=[];node=chosen
    for _ in range(7):
        parents=graph.parents(node)
        if not parents:
            break
        # This is one verified broader path; do not imply a DAG has only
        # one parent. Source offsets give a stable display order.
        if scoped is not None and node!=scoped["offset"] and scoped["offset"] in ancestors(node):
            candidates=[parent for parent in parents if scoped["offset"] in ancestors(parent)]
            if not candidates:
                raise TaxonomyError("Requested scope path is absent.")
            node=candidates[0]
        else:
            node=parents[0]
        broad=record(node)
        if broad["generic"]:
            break
        path.append(broad)
    return {"status":status,"category":category,"broader_path":path,
            **({"scope":scoped} if scoped else {}),
            "items":[{"term":term,"sense_count":count,"considered_senses":len(group),
                      "matching_offsets":[n for n,closure in zip(group,group_closures) if chosen in closure]}
                     for term,count,group,group_closures in zip(normalized,original_counts,senses,closures)]}


def classify(terms,*,scope=None):
    """Read-only public lexical grouping; no actual world fact or owner tag."""
    try:
        if (not isinstance(terms,(tuple,list)) or not 2<=len(terms)<=MAX_ITEMS
                or any(_norm_item(t) is None for t in terms)
                or len({_norm_item(t) for t in terms})!=len(terms)):
            return {"status":"invalid","source":SOURCE,"source_archive_sha256":SOURCE_SHA,
                    "taxonomy_sha256":RAW_SHA,"authority":"lexical_reference_only","memory_write":False}
        # The graph offsets must be from the same pinned dictionary version.
        if dictionary._manifest(dictionary.ROOT).get("database_sha256")!=DICT_SHA:
            raise TaxonomyError("Dictionary version differs from noun taxonomy.")
        graph=_load_graph()
        con=dictionary._connect()
        try:
            result=_categorize(terms,con,graph,scope)
        finally:
            con.close()
    except TaxonomyLimit:
        result={"status":"limit"}
    except (OSError,ValueError,KeyError,TypeError,UnicodeError,RecursionError,sqlite3.Error,lzma.LZMAError,binascii.Error,dictionary.DictionaryError,TaxonomyError):
        result={"status":"unavailable"}
    return {**result,"source":SOURCE,"source_archive_sha256":SOURCE_SHA,
            "taxonomy_sha256":RAW_SHA,"authority":"lexical_reference_only","memory_write":False}


def reply(result):
    status=result["status"]
    if status=="invalid":
        return "Give two to eight distinct noun items, for example: Classify: pear, plum, peach. Nothing was saved."
    if status=="limit":
        return "There are too many possible noun senses or ancestry paths for the bounded check. Specify a narrower list or scope; nothing was saved."
    if status=="unavailable":
        return "The bounded local noun taxonomy is unavailable or failed its integrity check. I won't guess. Nothing was saved."
    if status=="not_found":
        return "I couldn't find noun senses for all listed items in the local WordNet dictionary. Check their wording or attach a reference. Nothing was saved."
    if status=="scope_ambiguous":
        options="; ".join(f'{row["label"]}: {row["definition"]}' for row in result["scope_candidates"])
        return "The requested scope has multiple compatible noun meanings: "+options+". Please name a more specific scope; nothing was saved."
    if status=="scope_not_supported":
        return "That scope is not supported for all listed noun senses. Please clarify the category; nothing was saved."
    if status=="no_common_category":
        return "The listed noun senses share no sufficiently specific category in my local WordNet taxonomy. I won't call unrelated things the same merely because they are entities. Nothing was saved."
    if status=="ambiguous":
        labels=", ".join(row["label"] for row in result["candidates"])
        extra=f" (first {len(result['candidates'])} of {result['candidate_count']})" if result["candidate_count"]>len(result["candidates"]) else ""
        return f"More than one distinct shared category is supported by compatible noun senses: {labels}{extra}. Which meanings do you intend? I won't select one or save a category. (Princeton WordNet 3.0)"
    if status=="multiple_supported":
        labels=", ".join(row["label"] for row in result["categories"])
        extra=f" (first {len(result['categories'])} of {result['category_count']})" if result["category_count"]>len(result["categories"]) else ""
        scope=" within the requested "+result["scope"]["label"]+" sense" if result.get("scope") else ""
        return f"All admitted noun senses{scope} share several distinct categories: {labels}{extra}. These categories can all hold; no single narrower common category was established. Nothing was saved. (Princeton WordNet 3.0)"
    label=result["category"]["label"]
    prefix="Shared lexical category" if status=="supported" else "Possible shared lexical category"
    text=f"{prefix}: {label}."
    scope=result.get("scope")
    if scope:
        text+=" Within the explicitly requested "+scope["label"]+" sense."
    if status=="conditional":
        text+=" This grouping uses compatible noun senses; other senses exist, so it isn't a confirmed interpretation of your intended meanings."
    else:
        text+=" All "+("senses compatible with that scope" if scope else "bounded noun senses")+" of each listed item support this category."
    if result["broader_path"]:
        text+=" One broader path: "+label+" → "+" → ".join(row["label"] for row in result["broader_path"])+"."
    return text+" (Princeton WordNet 3.0, local noun taxonomy. Nothing was saved or verified about a live event.)"


# The explicit list label is owner syntax, not a classification guessed from
# conversational proximity. Only exact current local note records enter.
_LIST_LABEL = r"[a-z][a-z0-9 -]{0,39}"
_LIST_RECORD = re.compile(r"list (" + _LIST_LABEL + r"):\s*(.+)", re.I)
_LIST_QUERY = re.compile(r"(?:classify|categorize|categorise) saved list (" +
                         _LIST_LABEL + r")[.!?]?", re.I)


def saved_list_query(prompt):
    if not isinstance(prompt, str) or len(prompt) > 100:
        return None
    match = _LIST_QUERY.fullmatch(prompt.strip())
    return match[1].strip().casefold() if match else None


def saved_list(application, agent_id, label):
    """Derive a reference pointer from exactly one current owner-authored list.

    No category, extracted note, or extra memory is written. The referenced
    note's original contents and explicitly supplied scope remain authoritative.
    A corrected/forgotten record cannot be reactivated through a stale cache.
    """
    from . import consent, memory
    from mochi.consolidation import content_digest
    if agent_id != "mochi-local" or application.runtime.consent_ledger is not None:
        return None, "Saved-list classification requires authorized local owner access."
    matches = []
    for record in memory.notes(application, agent_id):
        content = record.get("content")
        if (record.get("source") not in ("chat_command", "chat_correction")
                or not isinstance(content, str) or len(content) > 600):
            continue
        match = _LIST_RECORD.fullmatch(content.strip())
        if match and match[1].strip().casefold() == label:
            matches.append((record, match[2]))
    if len(matches) != 1:
        return None, ("Several current notes use that list name. Correct or forget the conflicting note first."
                      if matches else "I couldn't find that current saved list. Save it with 'Remember list name: item, item'.")
    record, raw = matches[0]
    if consent.sensitive(record["content"]) or consent.credential_disclosure(record["content"]):
        return None, "That note requires separate privacy review; I won't classify or disclose it here."
    demand = classification_demand("Classify: " + raw)
    result = classify(demand.items, scope=demand.scope) if demand else classify(())
    # Bind a pointer only after a universal or explicit scoped proof, never
    # when a plausible but unsupported sense was selected. This is a
    # transient reference receipt, not a persisted memory category.
    if result["status"] in ("supported", "multiple_supported"):
        result["note_pointer"] = {"memory_id": record["memory_id"],
                                  "content_sha256": content_digest(record)}
    return result, reply(result)
