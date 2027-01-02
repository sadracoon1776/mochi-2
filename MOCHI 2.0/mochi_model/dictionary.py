"""MOCHI's bundled, offline English lexical reference (Princeton WordNet 3.0).

No external API, dependency download, or model inference is involved. The data
are unpacked lazily into a fixed private temporary bank and queried read-only.
Dictionary lookups are reference knowledge, not neural generation.
"""
from __future__ import annotations

import argparse
import errno
import functools
import hashlib
import json
import lzma
import re
import sqlite3
import shutil
import tempfile
import threading
from pathlib import Path

# Preserve the existing direct CLI as well as package imports.
if __package__ in (None, ""):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mochi import retrieval
from mochi_model import reference_cache

ROOT = Path(__file__).with_name("lexicon")
MAX_DB = 64 * 1024 * 1024
MAX_COMPRESSED = 16 * 1024 * 1024
MAX_SENSES = 8
_CONTEXT_SENSE_LIMIT = 32
SOURCE = "Princeton WordNet 3.0"
# A historical lexical gloss is not independent evidence about current facts.
REFERENCE_LIMIT = ("Dictionary entries describe word usage in this older edition; factual details may be dated. "
                   "They are not current fact verification.")
POS = {"n": "noun", "v": "verb", "a": "adjective", "r": "adverb"}
SUFFIXES = {
    "n": (("s", ""), ("ses", "s"), ("xes", "x"), ("zes", "z"),
          ("ches", "ch"), ("shes", "sh"), ("men", "man"), ("ies", "y")),
    "v": (("s", ""), ("ies", "y"), ("es", "e"), ("es", ""), ("ed", "e"),
          ("ed", ""), ("ing", "e"), ("ing", "")),
    "a": (("er", ""), ("est", ""), ("er", "e"), ("est", "e")),
    "r": (),
}
LOCK = threading.RLock()
BALANCE_INTERVAL = 16
SPACE_RESERVE = 64 * 1024
# Only the private, rebuildable dictionary copy is eligible for invalidation.
_cache_stamp = None
_balance_turns = 0
_balance_checks = 0
_pressure = False
_last_balance = {"cache": "unchecked", "pressure": "unchecked", "checks": 0}



class DictionaryError(RuntimeError):
    pass


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _manifest(root=ROOT):
    path = root / "manifest.json"
    if path.stat().st_size > 32_000:
        raise DictionaryError("Dictionary manifest exceeds the size limit.")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (manifest.get("format") != "mochi-wordnet-sqlite/1"
            or manifest.get("version") != SOURCE
            or not 0 < manifest.get("compressed_bytes", 0) <= MAX_COMPRESSED
            or not 0 < manifest.get("database_bytes", 0) <= MAX_DB
            or not isinstance(manifest.get("chunks"), list)
            or not 1 <= len(manifest["chunks"]) <= 40):
        raise DictionaryError("Unsupported dictionary manifest.")
    return manifest


def _verified_compressed(root):
    """Verify original chunks and licence, whether or not a cache exists."""
    manifest = _manifest(root)
    license_file = root / "LICENSE.txt"
    if license_file.stat().st_size > 32_000 or _sha(license_file.read_bytes()) != manifest["license_sha256"]:
        raise DictionaryError("Dictionary license is missing or modified.")
    compressed = bytearray()
    for index, chunk in enumerate(manifest["chunks"]):
        name = f"wordnet-{index:02d}.xzpart"
        if chunk.get("file") != name or not 0 < chunk.get("bytes", 0) <= 480_000:
            raise DictionaryError("Invalid dictionary chunk.")
        path = root / name
        if path.stat().st_size != chunk["bytes"]:
            raise DictionaryError("Dictionary chunk is missing or truncated.")
        data = path.read_bytes()
        if _sha(data) != chunk["sha256"]:
            raise DictionaryError("Dictionary chunk integrity check failed.")
        compressed.extend(data)
        if len(compressed) > MAX_COMPRESSED:
            raise DictionaryError("Compressed dictionary exceeds limit.")
    if len(compressed) != manifest["compressed_bytes"] or _sha(compressed) != manifest["compressed_sha256"]:
        raise DictionaryError("Compressed dictionary integrity check failed.")
    return manifest, compressed


def _write_verified_stage(manifest, compressed, destination):
    reference_cache.write_lzma_sqlite_stage(compressed, size=manifest["database_bytes"],
        digest=manifest["database_sha256"], destination=destination, error=DictionaryError)
    return manifest


def unpack(root, destination, *, _verified_stage=None):
    """Integrity-check the shipped asset before opening its database.

    Ordinary callers retain the verify-before-write behavior. Only the
    cache's private leased stage uses its already verified immutable input.
    """
    if _verified_stage is not None:
        manifest, compressed = _verified_stage
        return _write_verified_stage(manifest, compressed, destination)
    manifest, compressed = _verified_compressed(root)
    decoder = lzma.LZMADecompressor(memlimit=128 * 1024 * 1024)
    raw = decoder.decompress(compressed, max_length=manifest["database_bytes"] + 1)
    if (not decoder.eof or decoder.unused_data or len(raw) != manifest["database_bytes"]
            or _sha(raw) != manifest["database_sha256"]):
        raise DictionaryError("Dictionary database integrity check failed.")
    if not raw.startswith(b"SQLite format 3\x00"):
        raise DictionaryError("Unsupported dictionary database.")
    destination.write_bytes(raw)
    return manifest


def _stamp(path):
    return reference_cache.file_stamp(path)

def _space_error():
    return DictionaryError("Not enough temporary storage for the offline dictionary. "
                           "Free space or choose a writable temporary drive; nothing was downloaded.")


def _available():
    return shutil.disk_usage(tempfile.gettempdir()).free


@functools.lru_cache(maxsize=1)
def _database():
    global _cache_stamp
    manifest, compressed = _verified_compressed(ROOT)
    try:
        path = reference_cache.materialize("english", size=manifest["database_bytes"],
            digest=manifest["database_sha256"], build=lambda target: unpack(ROOT, target, _verified_stage=(manifest, compressed)),
            available=_available)
    except OSError as exc:
        if exc.errno in {errno.ENOSPC, getattr(errno, "EDQUOT", -1)}:
            raise _space_error() from exc
        raise
    _cache_stamp = _stamp(path)
    # The fixed disposable copy is reused after a process restart.
    return None, path


def _validate_cached():
    if not _database.cache_info().currsize:
        return "cold"
    _, path = _database()
    try:
        if _stamp(path) == _cache_stamp and not path.is_symlink():
            return "ready"
    except OSError:
        pass
    _database.cache_clear()
    return "invalidated"


def balance_snapshot(*, inspect_cache=True):
    """A bounded resource check; no durable storage or dialogue is inspected."""
    global _pressure, _balance_checks, _last_balance
    with LOCK:
        cache = _validate_cached() if inspect_cache else "unchecked"
        from . import latin_reference
        latin_cache = latin_reference.cache_status() if inspect_cache else "unchecked"
        _balance_checks += 1
        try:
            available = _available()
            required = _manifest()["database_bytes"] + SPACE_RESERVE
        except (OSError, ValueError, TypeError, KeyError, DictionaryError):
            _last_balance = {"cache": cache, "latin_cache": latin_cache, "pressure": "unknown", "checks": _balance_checks}
            return dict(_last_balance)
        # Separate entry/recovery thresholds avoid repeated state changes.
        if available < required:
            _pressure = True
        elif available >= 2 * required:
            _pressure = False
        _last_balance = {"cache": cache, "latin_cache": latin_cache, "pressure": "low" if _pressure else "normal",
                         "checks": _balance_checks}
        return dict(_last_balance)


def last_balance():
    """Read only the last process-local observations; no new filesystem work."""
    with LOCK:
        return dict(_last_balance)


def tick_balance():
    global _balance_turns
    with LOCK:
        _balance_turns = (_balance_turns + 1) % BALANCE_INTERVAL
        if _balance_turns == 0:
            return balance_snapshot()
    return None


def _connect():
    with LOCK:
        _validate_cached()
        _, path = _database()
    connection = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    connection.execute("PRAGMA query_only=ON")
    return connection


def normalize(term):
    if not isinstance(term, str) or len(term) > 100 or any(c in term for c in "\n\r\x00"):
        raise ValueError("Enter a single English word or short phrase.")
    term = " ".join(term.casefold().replace("_", " ").split())
    if not term or not re.fullmatch(r"[\w .'-]+", term) or not any(c.isalnum() for c in term):
        raise ValueError("Enter a single English word or short phrase.")
    return term


def lookup(term, *, limit=MAX_SENSES):
    if type(limit) is not int or not 1 <= limit <= MAX_SENSES:
        raise ValueError("Invalid dictionary result limit.")
    term = normalize(term)
    with LOCK:
        return _lookup_locked(term, limit)


def _lookup_locked(term, limit):
    results = []
    try:
        con = _connect()
        try:
            def get(lemma, pos=None):
                sql = ("SELECT w.lemma,w.pos,w.rank,s.gloss,s.synonyms,w.offset "
                       "FROM word w JOIN sense s ON w.pos=s.pos AND w.offset=s.offset WHERE w.lemma=?")
                args = (lemma,)
                if pos:
                    sql += " AND w.pos=?"
                    args += (pos,)
                return con.execute(sql + " ORDER BY w.rank,w.pos LIMIT ?", (*args, limit)).fetchall()

            results = get(term)
            if not results:
                # Exceptions first; then bounded WordNet morphological rules.
                variants = con.execute("SELECT pos,lemma FROM exception WHERE form=? ORDER BY pos,lemma LIMIT 16", (term,)).fetchall()
                for pos, suffixes in SUFFIXES.items():
                    for old, new in suffixes:
                        if term.endswith(old) and len(term) > len(old):
                            variants.append((pos, term[:-len(old)] + new))
                for pos, variant in dict.fromkeys(variants):
                    results.extend(get(variant, pos))
                    if len(results) >= limit:
                        break
            dedup = {}
            for lemma, pos, rank, gloss, synonyms, offset in results:
                dedup.setdefault((pos, offset), {"lemma": lemma, "part_of_speech": POS[pos],
                    "sense_rank": rank, "definition": gloss, "synonyms": json.loads(synonyms)})
            return list(dedup.values())[:limit]
        finally:
            con.close()
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, lzma.LZMAError) as exc:
        if isinstance(exc, OSError) and exc.errno in {errno.ENOSPC, getattr(errno, "EDQUOT", -1)}:
            raise _space_error() from exc
        raise DictionaryError("Bundled dictionary is unavailable. Repair or update MOCHI; nothing was downloaded.") from exc


def contextual_senses(term: str, sentence: str, *, include_candidates=False) -> dict:
    """Rank the bundled senses by supplied context, without silently choosing.

    Definitions/synonyms are stronger cues than usage examples. This bounded
    lexical check is an aid, not trained word-sense disambiguation or a memory
    equivalence decision. Ties and weak evidence remain unresolved.
    """
    term = normalize(term)
    if not isinstance(sentence, str) or not sentence.strip() or len(sentence) > 500:
        raise ValueError("Enter a context sentence of up to 500 characters.")
    senses = lookup(term)
    generic = {"he", "she", "they", "him", "her", "thing"}
    context = retrieval.words(sentence) - retrieval.words(term) - generic
    ranked = []
    for row in senses:
        definition, _, examples = row["definition"].partition('; "')
        # A sense's own spelling is not a discriminating clue.
        lexical = retrieval.words(definition + " " + " ".join(row["synonyms"])) - retrieval.words(term)
        usage = retrieval.words(examples) - retrieval.words(term) - lexical
        primary, secondary = lexical & context, usage & context
        score = 3 * len(primary) + len(secondary)
        ranked.append((score, tuple(sorted(primary | secondary)), row))
    ranked.sort(key=lambda item: -item[0])
    plausible = ranked[:3]
    if not plausible:
        return {"status": "not_found", "senses": []}
    # Require a strong clue and a meaningful margin over the next sense.
    top = plausible[0][0]
    resolved = (top >= 3 or (top >= 2 and len(plausible[0][1]) >= 2)) and (
        len(plausible) == 1 or top - plausible[1][0] >= 2)
    result={"status":"likely" if resolved else "uncertain",
            "senses":[{"score":score,"cues":cues,**row} for score,cues,row in plausible]}
    # The expanded inventory is an optional proposal input, never a native
    # confidence score. Keep the established native output byte-for-byte
    # identical and do not read extra records unless assistance is selected
    # and the native answer is unresolved.
    if include_candidates and not resolved:
        with LOCK:
            candidates=_lookup_locked(term,_CONTEXT_SENSE_LIMIT+1)
        if len(candidates)<=_CONTEXT_SENSE_LIMIT:
            result["candidates"]=candidates
    return result


# Natural lexical intent is a full speech act, not keyword overlap.
# Target and lexical operation are separately captured. No generic
# "what is X", pronoun resolution, instruction inside quotes or world query.
_LEX_WORD = r"[A-Za-z][A-Za-z'-]{0,39}"
_LEX_PHRASE = _LEX_WORD + r"(?: " + _LEX_WORD + r"){0,3}"
# Pair quote characters, not arbitrary strip punctuation; apostrophes
# inside the term are preserved. An explicit lexical scope can be quoted
# without turning a generic factual question into a dictionary request.
_LEX_TARGET = (r"(?:the (?:word|phrase|term) )?(?P<term>(?:"
               + "|".join(re.escape(left)+_LEX_PHRASE+re.escape(right)
                           for left,right in (('"','"'),("“","”"),("'","'"),("‘","’")))
               + "|" + _LEX_PHRASE + r"))")
_LEX_POLITE = r"(?:(?:(?:can|could|would|will) you )?(?:please )?)"
_LEX_REQUEST = r"(?:give me|tell me|show me|provide|list|find)"
_LEX_DEFINITION = r"(?:the |a )?(?:definition|meaning)"
_LEX_SYNONYMS = r"(?:some |the |a )?(?:synonyms?|other words|alternative words|similar words)"
_LEX_RULES = tuple((kind, re.compile(_LEX_POLITE + structure + r"(?: please)?[?.!]?", re.I))
    for kind, structure in (
        ("define", r"(?:define|give (?:me )?the definition of) " + _LEX_TARGET),
        ("define", r"what does " + _LEX_TARGET + r" mean"),
        ("define", r"(?:what is|what's|what’s) the (?:meaning|definition) of " + _LEX_TARGET),
        ("define", _LEX_REQUEST + r" " + _LEX_DEFINITION + r" (?:of|for) " + _LEX_TARGET),
        ("define", r"(?:what is|what's|what’s) meant by " + _LEX_TARGET),
        ("define", r"what (?:do|did) you mean by " + _LEX_TARGET),
        ("define", r"(?:" + _LEX_REQUEST + r"|explain) what you mean by " + _LEX_TARGET),
        ("define", r"(?:meaning|definition) of " + _LEX_TARGET),
        ("synonyms", r"(?:(?:" + _LEX_REQUEST + r"|what are|what is|what's|what’s) )?" + _LEX_SYNONYMS + r" (?:of|for|to) " + _LEX_TARGET),
        ("synonyms", r"(?:(?:" + _LEX_REQUEST + r"|what are|what is|what's|what’s) )?(?:some |a )?(?:words|word) (?:with the same meaning as|that (?:mean|means) the same as) " + _LEX_TARGET),
        ("synonyms", r"what (?:words|word) (?:mean|means) the same as " + _LEX_TARGET),
        ("synonyms", r"(?:what is|what's|what’s|give me|tell me|provide) another word for " + _LEX_TARGET),
    ))


def lexical_intent(prompt):
    """Return operation and exact term for a bounded ordinary dictionary ask."""
    if not isinstance(prompt, str) or len(prompt) > 220:
        return None
    for kind, pattern in _LEX_RULES:
        m = pattern.fullmatch(prompt.strip())
        if m:
            term = m["term"]
            if (term[0],term[-1]) in {('"','"'),("'","'"),("“","”"),("‘","’")}:
                term=term[1:-1]
            if len(term) > 100 or term.split()[0].casefold() in {
                "i", "you", "he", "she", "it", "we", "they", "this", "that", "these", "those",
                "here", "there", "my", "your", "our", "his", "her", "their", "a", "an", "the",
            }:
                return None
            return kind, term
    return None


_SENSE_REQUEST=re.compile(r"(?:sense|meaning)\s*:\s*([^|]{1,100})\s*\|\s*(.{1,500})",re.I)


def context_request(prompt):
    return _SENSE_REQUEST.fullmatch(prompt.strip()) if isinstance(prompt,str) else None


def handle(prompt, *, application=None, owner=None):
    if not isinstance(prompt, str):
        return None
    sense = context_request(prompt)
    if sense:
        term, sentence = sense.groups()
        try:
            # The optional model only receives this explicit sense command,
            # not past conversation or memory. No provider is probed on a
            # likely local answer, or when local assistance isn't selected.
            from . import brain
            assist=application is not None and brain.local_sense_assistance_selected(application,owner)
            result = contextual_senses(term,sentence,include_candidates=assist)
        except (ValueError, DictionaryError) as exc:
            return str(exc)
        if not result["senses"]:
            return f"I found no entry for {term.strip()!r} in my offline English dictionary."
        rows = result["senses"]
        if result["status"] == "likely":
            lead = "Likely sense from the surrounding words (not certain):"
            rows = rows[:1]
        else:
            lead = "The surrounding words do not identify one clear sense. Possible meanings:"
        lines = [lead]
        for row in rows:
            definition = row["definition"].split('; "', 1)[0]
            cues = ", ".join(row["cues"])
            lines.append(f"- {row['lemma']} ({row['part_of_speech']}): {definition}" +
                         (f" [context clues: {cues}]" if cues else ""))
        if assist and result["status"]=="uncertain":
            candidates=result.get("candidates",[])
            suggestion=brain.suggest_dictionary_sense(application,owner,normalize(term),sentence.strip(),candidates)
            if suggestion is not None:
                row=candidates[suggestion]
                lines.append("Local Ollama suggestion (not verified): "
                    +f"{row['lemma']} ({row['part_of_speech']}): "+row["definition"].split('; "',1)[0])
        return "\n".join(lines) + f"\nLocal reference: {SOURCE}. {REFERENCE_LIMIT} No memory was changed."
    if re.match(r"(?:sense|meaning)\s*:", prompt.strip(), re.I):
        return "Use Sense: word | context sentence (up to 500 characters)."
    if prompt.strip().casefold() in {"dictionary", "dictionary status"}:
        try:
            counts = _manifest()["counts"]
            return (f"Offline English dictionary: {SOURCE}. {counts['unique_lemmas']:,} words/phrases, "
                    f"{counts['senses']:,} concepts. Try Define: curious, Synonyms: curious, or Sense: bank | river currents. "
                    "This is a local reference, not a learned model answer. " + REFERENCE_LIMIT)
        except (OSError, ValueError, TypeError, KeyError, DictionaryError):
            return "Bundled dictionary is missing or damaged. No network request was made."
    implicit = False
    match = re.fullmatch(r"(define|dictionary|synonyms)\s*:\s*(.+)", prompt.strip(), re.I)
    if not match:
        # Ordinary dictionary phrasing without commandeering other chat actions.
        match = re.fullmatch(r"(define|synonyms (?:for|of))\s+([\w'-]{1,80})[?.!]?", prompt.strip(), re.I)
        if not match:
            natural = lexical_intent(prompt)
            if natural is None:
                return None
            kind, term = natural
            implicit = True
        else:
            kind, term = match.groups()
    else:
        kind, term = match.groups()
    term = term.strip()
    if len(term)>=2 and (term[0],term[-1]) in {('"','"'),("'","'"),("“","”"),("‘","’")} and re.fullmatch(_LEX_PHRASE,term[1:-1]):
        term=term[1:-1]  # paired literal lexical target, not arbitrary punctuation stripping
    try:
        rows = lookup(term)
    except (ValueError, DictionaryError) as exc:
        return str(exc)
    if not rows:
        # An ordinary question about a new name or invented word must
        # continue to the existing learning/unknown route. An explicit
        # lookup still explains that this dictionary has no entry.
        if implicit:
            return None
        return f"I found no entry for {term!r} in my offline English dictionary. I won't invent one."
    lines = [f"Local dictionary: {SOURCE} — {term}", REFERENCE_LIMIT]
    for row in rows:
        synonyms = ", ".join(w for w in row["synonyms"] if w.casefold() != normalize(row["lemma"]))
        line = f"- {row['lemma']} ({row['part_of_speech']}): {row['definition']}"
        if synonyms:
            line += f" | Related synonyms: {synonyms}"
        lines.append(line)
    return "\n".join(lines) + "\nReference entries, not a model-generated answer."


def export_terms(terms, output):
    """Export only an explicit owner-curated term list as source-attributed Q/A."""
    if terms.stat().st_size > 100_000 or output.exists() or output.with_suffix(".LICENSE.txt").exists():
        raise ValueError("Use a bounded term list and a new output path.")
    words = list(dict.fromkeys(normalize(line) for line in terms.read_text(encoding="utf-8").splitlines() if line.strip()))
    if not 1 <= len(words) <= 1000:
        raise ValueError("Provide 1–1,000 explicit vocabulary terms.")
    entries, missing, too_long = [], [], []
    for term in words:
        rows = lookup(term, limit=2)
        if not rows:
            missing.append(term)
            continue
        for row in rows:
            # Retain definition only, excluding optional usage quotations.
            definition = row["definition"].split('; "', 1)[0].strip()
            if len(definition) > 500:
                too_long.append(term)
                continue
            entries.append(f"[Source: {SOURCE}]\nQ: Define {term} ({row['part_of_speech']}, sense {row['sense_rank']}).\nA: {definition}")
    if not entries:
        raise ValueError("No dictionary terms were found.")
    output.parent.mkdir(parents=True, exist_ok=True)
    # Keep attribution and full license with redistributed derived material.
    with output.with_suffix(".LICENSE.txt").open("xb") as license_file:
        license_file.write((ROOT / "LICENSE.txt").read_bytes())
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write("\n\n".join(entries) + "\n")
    return {"records": len(entries), "missing": missing, "overlong_definitions_skipped": too_long, "source": SOURCE}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--define")
    group.add_argument("--terms", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.terms:
        if not args.output:
            parser.error("--terms requires --output")
        print(json.dumps(export_terms(args.terms, args.output), indent=2))
    else:
        print(handle("Define: " + args.define))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
