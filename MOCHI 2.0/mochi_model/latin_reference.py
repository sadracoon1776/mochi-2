"""Pinned, optional offline reference, separate from model and learned facts."""
from __future__ import annotations

import functools
import hashlib
import lzma
import re
import sqlite3
import errno
import threading
import unicodedata
from pathlib import Path
from . import bilingual, reference_cache

SOURCE = "Lewis & Short, A Latin Dictionary (1879); Perseus Digital Library, CC BY-SA 4.0"
PACK = "MOCHI-Latin-Lewis-Short.sqlite3.xz"
ARCHIVE_BYTES = 8497700
ARCHIVE_SHA256 = "4b56f460ea385a42ea6affc980e47ee2b1f6ee1c38e8b337af2349eba46f631c"
DB_BYTES = 31952896
DB_SHA256 = "6ff861bbe9e9753a436be3a911f71a68a44f660833b60aafb29a0151289c7232"
MAX_RESULTS=4
LOCK=threading.RLock()
_cache_stamp=None
_cache_path=None

def normalize(term):
    return "".join(c for c in unicodedata.normalize("NFD",term.casefold()) if unicodedata.category(c)!="Mn").strip()

@functools.lru_cache(maxsize=1)
def _unpack(path,mtime_ns):
    # The pinned pack alone is admitted; neither random SQLite files nor
    # document text can become executable instructions or verified claims.
    if path.stat().st_size!=ARCHIVE_BYTES:
        raise ValueError("Reference size or integrity mismatch")
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=ARCHIVE_SHA256:
        raise ValueError("Reference integrity mismatch")
    def build(target):
        decoder=lzma.LZMADecompressor(memlimit=128*1024*1024)
        db=decoder.decompress(raw,max_length=DB_BYTES+1)
        if not decoder.eof or decoder.unused_data or len(db)!=DB_BYTES or hashlib.sha256(db).hexdigest()!=DB_SHA256:
            raise ValueError("Reference database integrity mismatch")
        target.write_bytes(db)
    target=reference_cache.materialize("latin",size=DB_BYTES,digest=DB_SHA256,build=build)
    global _cache_stamp, _cache_path
    _cache_stamp=reference_cache.file_stamp(target)
    _cache_path=target
    return None,target

def cache_status():
    """Check only the currently opened disposable bank; never unpack on a scan."""
    with LOCK:
        if not _unpack.cache_info().currsize:
            return "cold"
        try:
            if _cache_path is not None and reference_cache.file_stamp(_cache_path)==_cache_stamp:
                return "ready"
        except OSError:
            pass
        _unpack.cache_clear()
        return "invalidated"

def _known_lemmas(term):
    # Exact grammatical mappings from the in-house grammar, not guesses at
    # every Latin inflection. Homographs remain distinct candidate senses.
    lemmas=set()
    for noun in bilingual.NOUNS:
        if term in {noun.nom_s,noun.nom_p,noun.acc_s,noun.acc_p}:
            lemmas.add(noun.nom_s)
    for verb,lemma in zip(bilingual.VERBS,("video","amo","porto","specto","lego","scribo","laudo","servo")):
        if term in {verb.la_s,verb.la_p}: lemmas.add(lemma)
    return sorted(lemmas)

def lookup(root,term):
    term=normalize(term)
    if not re.fullmatch(r"[a-z]{1,40}[0-9]{0,2}",term):
        raise ValueError("Enter one Latin word or numbered lemma.")
    path=Path(root)/"reference"/PACK
    with LOCK:
        return _lookup_locked(path,term)

def _lookup_locked(path,term):
    mtime=path.stat().st_mtime_ns
    _,db=_unpack(path,mtime)
    try:
        valid=reference_cache.file_stamp(db)==_cache_stamp
    except OSError:
        valid=False
    if not valid:
        _unpack.cache_clear()
        _,db=_unpack(path,mtime)
    con=sqlite3.connect(db.as_uri()+"?mode=ro&immutable=1",uri=True)
    try:
        con.execute("PRAGMA query_only=ON")
        # Use a range over numeric homograph suffixes, not text matching or
        # unbounded fuzzy search. Preserve candidate ambiguity.
        result={}
        for lemma in dict.fromkeys([term,*_known_lemmas(term)]):
            for ident,head,body in con.execute(
                "SELECT id,headword,body FROM entry WHERE lemma=? OR (lemma>=? AND lemma<=? AND lemma GLOB ?) ORDER BY lemma,id LIMIT ?",
                (lemma,lemma+"0",lemma+"99",lemma+"[0-9]*",MAX_RESULTS)):
                result.setdefault(ident,{"entry_id":ident,"headword":head,"excerpt":body[:450],"truncated":len(body)>450})
        return list(result.values())[:MAX_RESULTS]
    finally:
        con.close()

def lookup_result(root,text):
    match=re.fullmatch(r"(?:latin dictionary|define latin)\s*:\s*(.+)",text.strip(),re.I)
    if not match: return None
    def fail(message,status):
        return {"text":message,"language_reference":{"authority":"read_only","learned":False,
                "kind":"dictionary","status":status}}
    try: rows=lookup(root,match[1])
    except FileNotFoundError:
        return fail(f"The optional Latin dictionary is not installed. Place {PACK} in MOCHI's data/reference folder. Nothing was downloaded.","not_installed")
    except OSError as exc:
        if exc.errno in {errno.ENOSPC,getattr(errno,"EDQUOT",-1)}:
            return fail("Not enough temporary storage for the offline Latin dictionary. Free space or choose a writable temporary drive; nothing was downloaded.","storage_pressure")
        return fail("The local Latin dictionary could not be safely checked. I will not use unverified reference data.","integrity_or_lookup_failure")
    except (ValueError,sqlite3.Error,lzma.LZMAError):
        return fail("The local Latin dictionary could not be safely checked. I will not use unverified reference data.","integrity_or_lookup_failure")
    if not rows:
        return fail("I found no exact Latin headword or supported inflection. I won't invent a definition.","no_exact_entry")
    return {"text":"\n".join([f"{SOURCE}. Reference excerpts, not verified factual claims.",
        *[f"{row['headword']} [{row['entry_id']}]: {row['excerpt']}"+("…" if row['truncated'] else "") for row in rows]]),
        "language_reference":{"authority":"read_only","learned":False,"kind":"dictionary","status":"reference_excerpt",
        "source":SOURCE,"archive_sha256":ARCHIVE_SHA256,"database_sha256":DB_SHA256,
        "entry_ids":[row["entry_id"] for row in rows],"homographs_preserved":True,"independent_sources_added":0}}


def handle(root,text):
    result=lookup_result(root,text)
    return result["text"] if result is not None else None
