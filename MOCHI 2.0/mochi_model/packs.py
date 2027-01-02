"""Knowledge packs: labelled facts MOCHI can look up and read out.

A pack is a .zip holding manifest.json, knowledge.jsonl and speech_chunks.jsonl.
It is reference data only. Nothing in it changes MOCHI's identity or values, gives
it instructions, or counts as proven: every entry keeps its source and status, and
entries marked for review are never used in answers.
"""
import functools
import hashlib
import io
import json
import re
import threading
import zipfile
from pathlib import Path

from . import documents

FORMAT = "mochi-knowledge-pack/1"
NAMED_FORMAT = "mochi-knowledge-pack/2"
MAX_PACK_BYTES = 5_000_000
MAX_FILE_BYTES = 2_000_000
MAX_ENTRIES = 2000
LABELS = {
    "author_account": "the author's own experience, not proof",
    "project_statement": "what the author says about the project",
    "unchecked_science": "background science from the pack, not independently checked",
    "author_checked": "the author says this was checked against medical sources; MOCHI has not verified it",
    "recipe_record": "the author's recipe as recorded, not lab tested",
    "safety_note": "a safety note from the pack",
    "hypothesis": "an idea being explored, not established",
    "cited_reference": "the pack says this comes from a published reference; MOCHI has not verified it",
}
ABOUT = ("author", "origin", "date", "checked_by", "confidence")  # optional, per pack or per entry
CONFIDENCE = ("low", "medium", "high")
SCOPES = ("general", "named")
_ALIAS = re.compile(r"[a-z0-9][a-z0-9 -]{0,59}")
_STUDY = re.compile(r"study ([^:]{1,80}):\s*(.{1,300})")

# Exact, shipped reference assets; no directory discovery of arbitrary ZIPs.
# These digests match the public study catalog and existing Paleozoic pack.
# Keep this catalog in executable runtime source so stripped/offline exports
# retain the same verification data. Updating a bundle requires updating its
# digest in the same reviewed release.
BUNDLED_DIR = Path(__file__).resolve().parents[1] / "packs"
BUNDLED_PACKS = {
    "academy-master": ("MOCHI Academy Master Textbook", ("master textbook", "academy master"),
        "1daff9e75152589755fbe2ef3c61cd564cf860bf2dd93ac16e803085acffad0f"),
    "collective-journey-doctrine": ("MOCHI Collective Journey Doctrine", ("journey doctrine", "build journey", "collective lessons"),
        "e041909f4c5ce91d256a2b6ed3801242be57a48947cc5354114210c84d247fd7"),
    "collective-research-supplement": ("MOCHI Collective Research Supplement", ("research supplement", "collective research", "mochi research"),
        "c3052b63bb07129a7f44508b2bc43ae54a82b11621de5cd250b3816b0e7e28e3"),
    "mochi-academy": ("MOCHI Academy", ("academy", "mochi academy"),
        "6e7a8a1a7fdcf03f5757fc6315a6528889dba30af11263b90058d19e15b1f462"),
    "musical-glossary": ("MOCHI Musical Glossary", ("musical glossary", "music glossary", "music terms"),
        "4a98dd19922cce71f4f16f4473bc6258d6ce53d865af5a88f12009fb76bc58ff"),
    "paleozoic-diet": ("Paleozoic Diet", (),
        "01da2e91c96af6ac80f3a8a297b36826e4ac8d5e1ea0dac2a7fcc9b2cd1ae730"),
    "sonic-architecture": ("GodrickMusics Sonic Architecture", ("sonic architecture", "sonic architectural theory", "godrickmusics"),
        "10231add5216d8298d604affc0730c1875c505b6191cf74adc53c48e102b1d36"),
    "star-trek-data": ("Star Trek Data Study Index", ("star trek data", "data study", "commander data"),
        "2a6672fbe31c65bb1e8fedca505c4ee5e0c1d319ef68a6495f4cd2052e5fdff9"),
    "world-home-cooking": ("MOCHI World Home Cooking", ("cultural cookbook", "world cooking", "world home cooking"),
        "c6dfee77066758aad692c134c4d5270c47bd00d703bdc02f313a73f54af9298a"),
    "practical-home-trail": ("MOCHI Practical Home and Trail", ("practical home and trail", "home and wilderness", "housekeeping and hiking"),
        "f8c52c5e56a9baf5381a095c73578375d762432d70a64c9d926ec6a3517386e4"),
    "history-civics": ("MOCHI History, Civics and Classical Philosophy", ("history civics", "history and civics", "classical philosophy"),
        "8a17aedb208bb49c385366032c57245995384dc99add9cf6348eaf42c52b2adf"),
    "universal-musical-language": ("Universal Musical Language", ("universal musical language", "music language", "northern resonance"),
        "ff1c3b14d5fc26569b68e1ccc6a94891a73803324650a6b62f2397caa5a726dd"),
}
_INSTALL_LOCK = threading.RLock()
# Owner shorthand applies only while resolving a book title, not to the underlying pack.
BOOK_TITLE_SHORTHANDS = {"paleozoic-diet": ("paleozoic",)}


class PrivateReference(str):
    """Explicit named/held-reference display, never ordinary model history."""
    def __new__(cls, text, *, display_text=None, source_text=None, presentation=None, book_selection=None):
        item = super().__new__(cls, text)
        item.display_text = display_text
        item.source_text = source_text
        item.presentation = presentation
        item.book_selection = book_selection
        return item



SOURCE_QUESTIONS = frozenset({"where did that come from", "what is your source", "what's your source",
    "source for that", "sources for that", "how do you know that", "what passage is this",
    "what passage was that", "which passage is this"})


def source_request(prompt):
    return " ".join(prompt.strip().casefold().replace("’", "'").split()).rstrip(".?! ") in SOURCE_QUESTIONS


def reference_view(text, kind):
    """Format only trusted local-reference wrapper fields, never model prose.

    The transport keeps the full original text for compatibility; only the
    presentation and spoken reply use the clean text. Meaningful caveats,
    measurements, and uncertainty remain visible.
    """
    if not isinstance(text, str):
        return text
    display, sources = text, []
    if kind == "academy":
        lines = text.splitlines()
        # Strip only wrapper fields the Academy itself generates. A quote in
        # the middle of a book is content, even if it resembles a label.
        if lines and lines[-1].startswith("[Local Academy reference:") and lines[-1].endswith("]"):
            sources.append(lines.pop().strip("[]"))
            display = "\n".join(lines).strip()
        elif lines and lines[0] == "Local Academy lessons (attributed reference, not model generation):":
            out = []
            for line in lines[1:]:
                if line.startswith("[From:") and line.endswith("]"):
                    sources.append(line.strip("[]"))
                else:
                    out.append(line)
            display = "\n".join(out).strip()
        elif len(lines)>3 and lines[2].startswith("Reader page ") and lines[3].startswith("Source: "):
            sources.append(lines.pop(3))
            display = "\n".join(lines).strip()
    elif kind == "dictionary":
        lines = text.splitlines()
        if lines and lines[0].startswith("Local dictionary: "):
            sources.append(lines[0]); lines = lines[1:]
        out = []
        for line in lines:
            if line == "Reference entries, not a model-generated answer.":
                continue
            if line.startswith("Local reference: ") and line.endswith(". No memory was changed."):
                sources.append(line.removesuffix(" No memory was changed.")); continue
            out.append(line)
        display = "\n".join(out).strip()
    elif kind == "kitchen" and text.startswith("Offline conversion (rounded display):\n"):
        # Converter emits trusted fixed bibliography strings. Hide only those,
        # not units, approximation, ingredient density or food safety warnings.
        from . import kitchen
        for citation in {kitchen.NIST, *(row[3] for row in kitchen.FOODS.values())}:
            if citation in display:
                sources.append(citation)
                display = display.replace(" ("+citation+")", "").replace("["+citation+"; ", "[").replace(" ["+citation+"]", "")
    elif kind == "reviewed-proof":
        # Host-rendered provenance is separate from the conclusion, while
        # conflict/uncertainty sentences and the reviewed statements stay.
        for line in text.splitlines():
            if line.startswith("- "):
                match = re.search(r" \[source: [^\[\]\n]+\]$", line)
                if match:
                    sources.append(line)
                    display = display.replace(line, line[:match.start()], 1)
    elif kind == "document-search":
        # documents.handle constructs each result from a sanitized title and
        # a single-line passage. Retain excerpt wording; hide only file labels.
        hits = []
        for block in text.split("\n\n"):
            title, sep, passage = block.partition(": ")
            if not sep or not title or not passage or len(title) > 80:
                return text
            sources.append(title); hits.append(passage)
        display = "Matching passage" + ("s" if len(hits)>1 else "") + ":\n" + "\n\n".join(hits)
    elif kind == "document-fallback":
        lead, sep, passage = text.partition("\n")
        match = re.fullmatch(r"This part of (.+) looks closest:", lead)
        if match and sep and passage:
            sources.append(match[1]); display = "Closest matching passage:\n"+passage
    if sources and display and display != text:
        return PrivateReference(text, display_text=display, source_text="Source reference"+("s" if len(sources)>1 else "")+":\n"+"\n".join(dict.fromkeys(sources)),
                                presentation=getattr(text,"presentation",None),book_selection=getattr(text,"book_selection",None))
    if getattr(text,"presentation",None):
        return PrivateReference(text,presentation=text.presentation,book_selection=getattr(text,"book_selection",None))
    return text


def reference_payload(application, agent_id, session_id, reply):
    """Keep source attribution in the existing owner/session reference state."""
    result = {"text": str(reply), "reference_only": True, "history_retained": False, "private_turn": True}
    if reply.display_text is not None:
        result["display_text"] = reply.display_text
    if reply.presentation is not None:
        result["presentation"] = reply.presentation
    if reply.book_selection is not None:
        context = application.session_references(agent_id, session_id)
        if context is not None:
            if reply.book_selection is False:context.pop("book_reader_selection",None)
            else:context["book_reader_selection"] = reply.book_selection
    if reply.source_text is not None:
        context = application.session_references(agent_id, session_id)
        if context is not None:
            context["viewer_reference_source"] = reply.source_text
            context.pop("packs", None)
    return result


def _bundled_id(name):
    """Only a catalog ID, exact title, or declared alias is accepted."""
    matches = [pack_id for pack_id, (title, aliases, _) in BUNDLED_PACKS.items()
               if name in (pack_id, title.casefold(), *aliases)]
    return matches[0] if len(matches) == 1 else None


def _present_target(application, pack_id):
    path = folder(application) / f"{pack_id}.json"
    return path.exists() or path.is_symlink()


def _mount_disabled(application, pack_id):
    marker = folder(application) / f".{pack_id}.disabled"
    return marker.exists() or marker.is_symlink()


def _mounted_pack(application, pack_id):
    if _present_target(application, pack_id) or _mount_disabled(application, pack_id):
        return None
    return _bundled_pack(pack_id)


def _detach_mount(application, pack_id):
    from mochi.core import atomic_text_write
    folder(application).mkdir(parents=True, exist_ok=True)
    marker = folder(application) / f".{pack_id}.disabled"
    if not _mount_disabled(application, pack_id):
        atomic_text_write(marker, lambda handle: handle.write("disabled\n"))


def bundled_list(application):
    rows = ["Bundled local reference packs (available directly from verified originals):"]
    for pack_id, (title, _, _) in BUNDLED_PACKS.items():
        state = ("local copy present" if _present_target(application, pack_id)
                 else "disabled by owner" if _mount_disabled(application, pack_id)
                 else "direct read; no installed copy" if _mounted_pack(application, pack_id) is not None
                 else "unavailable; verification failed")
        rows.append(f"- {title} ({pack_id}): {state}")
    rows.append("Use Study PACK-ID: topic, or name a book. Enable bundled pack PACK-ID restores a removed mount; install is optional.")
    rows.append("Named packs require an explicit study request. The Paleozoic Diet pack preserves personal author accounts, not medical proof.")
    return "\n".join(rows)


def _read_bundled_bytes(pack_id):
    """Read the exact reviewed original archive; do not install a second copy."""
    _, _, digest = BUNDLED_PACKS[pack_id]
    source = BUNDLED_DIR / f"{pack_id}.zip"
    if source.is_symlink() or not source.is_file():
        raise ValueError("Missing or nonregular bundle.")
    with source.open("rb") as handle:
        raw = handle.read(MAX_PACK_BYTES + 1)
    if not raw or len(raw) > MAX_PACK_BYTES or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Bundled reference did not match the reviewed digest.")
    return raw


def install_bundled(application, name):
    """Install an exact pinned local ZIP only on explicit request."""
    pack_id = _bundled_id(name)
    if pack_id is None:
        return "I couldn't identify a bundled pack. Type 'bundled packs' to list them."
    title, _, digest = BUNDLED_PACKS[pack_id]
    # Even corrupt/custom local copies are owner data. Never replace them via
    # the bundled route (including if their installed metadata is unreadable).
    with _INSTALL_LOCK:
        if _present_target(application, pack_id):
            return f"A local copy of {title} is already present. I did not replace it."
        try:
            reply = install(application, _read_bundled_bytes(pack_id), replace_existing=False)
            marker = folder(application) / f".{pack_id}.disabled"
            if _mount_disabled(application, pack_id):
                marker.unlink()
            return reply
        except (OSError, ValueError):
            return (f"I couldn't verify or install the bundled {title}. Nothing was replaced. "
                    "Use a verified source package, or explicitly add a reviewed ZIP through Add document.")



def folder(application):
    return Path(application.runtime.registry_path).parent / "packs"


def _scope(value):
    if value not in SCOPES:
        raise ValueError("Retrieval scope must be general or named.")
    return value


def _aliases(value):
    if not isinstance(value, list) or len(value) > 8:
        raise ValueError("A pack may declare up to eight short study aliases.")
    found = []
    for item in value:
        if not isinstance(item, str) or not _ALIAS.fullmatch(item):
            raise ValueError("Study aliases must use lowercase letters, numbers, spaces or dashes.")
        if item != " ".join(item.split()) or item in found:
            raise ValueError("Study aliases must be unique and normalized.")
        found.append(item)
    return found


def _names(pack):
    return {pack["id"], pack["title"].casefold(), *pack.get("aliases", [])}


def _unique_object(pairs):
    """An ambiguous JSON object has no authoritative value for any repeated key."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON object key in knowledge pack.")
    return result


def saved(application):
    """Installed packs, oldest first. An unreadable one is skipped."""
    found = []
    candidates = []
    for path in folder(application).glob("*.json"):
        try:
            if not path.is_symlink() and path.is_file():
                candidates.append((path.stat().st_mtime, path))
        except OSError:
            continue
    for _, path in sorted(candidates):
        try:
            pack = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
            found.append((path, {"id": str(pack["id"]), "title": str(pack["title"]),
                                 "knowledge": list(pack["knowledge"]), "speech": list(pack["speech"]),
                                 "about": dict(pack.get("about", {})),
                                 "retrieval_scope": _scope(pack.get("retrieval_scope", "general")),
                                 "aliases": _aliases(pack.get("aliases", []))}))
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            continue
    return found


def _lines(bundle, name):
    info = bundle.getinfo(name)
    if info.file_size > MAX_FILE_BYTES:
        raise ValueError(f"{name} is too big.")
    decoder = json.JSONDecoder(object_pairs_hook=_unique_object)
    rows = [decoder.decode(line) for line in bundle.read(name).decode("utf-8-sig").splitlines() if line.strip()]
    if not 1 <= len(rows) <= MAX_ENTRIES or not all(isinstance(r, dict) for r in rows):
        raise ValueError(f"{name} needs 1 to {MAX_ENTRIES} entries, one per line.")
    return rows


def _text(row, key, limit):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"An entry needs '{key}' of up to {limit} characters.")
    return " ".join(value.split())


def _about(row):
    """Who, from where, when and checked by whom. All optional; nothing here is taken on trust."""
    found = {}
    for key in ABOUT:
        if row.get(key) not in (None, ""):
            found[key] = _text(row, key, 200)
    if found.get("confidence") not in (None, *CONFIDENCE):
        raise ValueError("Confidence must be low, medium or high.")
    return found


def _keys(row):
    value = row.get("keywords", [])
    if not isinstance(value, list) or len(value) > 40 or not all(isinstance(k, str) and len(k) <= 60 for k in value):
        raise ValueError("Keywords must be a short list of words.")
    return value


def _decode_pack(raw):
    """Parse one bounded pack into memory without installing it."""
    if not raw or len(raw) > MAX_PACK_BYTES:
        raise ValueError("A knowledge pack must be under 5 MB and not empty.")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as bundle:
            required = {"manifest.json", "knowledge.jsonl", "speech_chunks.jsonl"}
            seen = set()
            for member in bundle.infolist():
                if member.filename in required:
                    if member.filename in seen:
                        raise ValueError("Duplicate required member in knowledge pack.")
                    seen.add(member.filename)
            info = bundle.getinfo("manifest.json")
            if info.file_size > MAX_FILE_BYTES:
                raise ValueError("manifest.json is too big.")
            manifest = json.loads(bundle.read("manifest.json").decode("utf-8-sig"), object_pairs_hook=_unique_object)
            if not isinstance(manifest, dict) or manifest.get("format") not in (FORMAT, NAMED_FORMAT):
                raise ValueError(f'The manifest format must be "{FORMAT}" or "{NAMED_FORMAT}".')
            pack_id = manifest.get("id")
            if not isinstance(pack_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", pack_id):
                raise ValueError("The pack id must be a short name with letters, digits and dashes.")
            title = _text(manifest, "title", 80)
            version = str(manifest.get("version", 1))[:20]
            scope = _scope(manifest.get("retrieval_scope", "general"))
            if (manifest["format"] == NAMED_FORMAT) != (scope == "named"):
                raise ValueError("Named reference packs require format version 2 and named retrieval scope.")
            aliases = _aliases(manifest.get("aliases", []))
            if aliases and scope != "named":
                raise ValueError("Study aliases are for named reference packs only.")
            about = _about({"author": manifest.get("author"), "origin": manifest.get("source_document"),
                            "date": manifest.get("date"), "checked_by": manifest.get("verification")})
            about["version"] = version
            knowledge = [{"topic": _text(r, "topic", 80), "status": _text(r, "status", 30),
                          "text": _text(r, "text", 2000), "source": _text(r, "source", 120),
                          "about": _about(r),
                          "keywords": _keys(r), "review": r.get("review") is not False and "review" in r}
                         for r in _lines(bundle, "knowledge.jsonl")]
            speech = [{"title": _text(r, "title", 80), "text": _text(r, "text", 1500), "keywords": _keys(r)}
                      for r in _lines(bundle, "speech_chunks.jsonl")]
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError, RecursionError, RuntimeError, NotImplementedError):
        raise ValueError("I couldn't read that as a knowledge pack.")
    if any(k["status"] not in LABELS for k in knowledge):
        raise ValueError("Each entry's status must be one of: " + ", ".join(LABELS))
    return {"id":pack_id,"title":title,"about":about,"knowledge":knowledge,"speech":speech,
            "retrieval_scope":scope,"aliases":aliases}


def _bundled_pack(pack_id):
    """Direct-read verified source; no JSON copy or training admission."""
    if pack_id not in BUNDLED_PACKS:
        return None
    try:
        pack = _decode_pack(_read_bundled_bytes(pack_id))
        if pack["id"] != pack_id or pack["title"] != BUNDLED_PACKS[pack_id][0]:
            return None
        pack["_archive_sha256"] = BUNDLED_PACKS[pack_id][2]
        return pack
    except (OSError, ValueError, TypeError, KeyError):
        return None


def install(application, raw, *, replace_existing=True):
    """Explicitly install reviewed pack data; identical writes are unnecessary."""
    pack = _decode_pack(raw)
    pack_id,title,scope,aliases = (pack[k] for k in ("id","title","retrieval_scope","aliases"))
    knowledge,version = pack["knowledge"],pack["about"]["version"]
    existing_packs = saved(application)
    if scope == "named" or any(p["retrieval_scope"] == "named" for _, p in existing_packs):
        proposed = _names(pack)
        for _, existing in existing_packs:
            if existing["id"] != pack_id and proposed & _names(existing):
                raise ValueError("Study pack name or alias overlaps an installed pack.")
    with _INSTALL_LOCK:
        folder(application).mkdir(parents=True, exist_ok=True)
        target = folder(application) / f"{pack_id}.json"
        if not replace_existing and _present_target(application, pack_id):
            return f"A local copy of {title} is already present. I did not replace it."
        before = next((p["about"].get("version", "1") for path, p in saved(application) if path == target), None)
        serialized = json.dumps(pack, ensure_ascii=False, indent=1)
        if target.is_file() and not target.is_symlink() and target.stat().st_size <= MAX_FILE_BYTES:
            if target.read_text(encoding="utf-8") == serialized:
                return f"The local copy of {title} already matches. Nothing was rewritten."
        from mochi.core import atomic_text_write
        atomic_text_write(target, lambda handle: handle.write(serialized))
        application.clear_session_references("packs", "pack_narration")
    held = sum(k["review"] for k in knowledge)
    action = "I added" if before is None else f"I replaced version {before} with version {version} of"
    return (f"{action} the knowledge pack {title}: {len(knowledge) - held} entries I can use"
            + (f", {held} held back for review" if held else "")
            + (f". Say 'Study {pack_id}: topic' to consult the named pack."
               if scope == "named" else f". Say 'tell me about {title}' to hear about it."))


# Too everyday to mean someone is asking about a book
EVERYDAY = {"cook", "cooking", "food", "eat", "eating", "make", "dinner", "meal", "today", "time"}
CURE = re.compile(r"\b(cure[sd]?|treat(s|ment|ed)?|heal(s|ed|ing)?)\b", re.I)
# A reference author's first-person account is not the current reader's memory.
# Explicit named study still works; this guard only removes automatic retrieval
# for requests about the reader's own past or personal facts.
_PERSONAL_LOOKUP = re.compile(
    r"^(?:(?:what(?:'s| is| was| are| were)|who(?:'s| is| was)|where (?:is|was|are|were|does|did)|when (?:is|was|did))"
    r"\s+(?:(?:the (?:name|date|location|address|number) of)\s+)?my\b|"
    r"(?:what|who|where|when|which)\s+(?:did|was)\s+i\b|"
    r"(?:do you (?:remember|recall|know)|can you (?:remember|recall))\b.{0,100}\b(?:my|i|me)\b)", re.I)



def _definition_phrase(message):
    """For explicit definition demands, preserve the whole multiword span."""
    match = re.fullmatch(r"(?:what does (.+?) mean|what is the meaning of (.+?)|define\s*:\s*(.+?))[?.!]?",
                         message.strip(), re.I)
    if not match:
        return None
    span = next(x for x in match.groups() if x is not None)
    key = _phrase_key(span)
    return key if len(key.split()) >= 2 else None


def _phrase_key(value):
    words = re.findall(r"[a-z0-9]+", value.casefold())
    if words and words[0] in {"a", "an", "the"}:
        words = words[1:]
    return " ".join(words)


def _source_snapshot(pack, entry):
    """A small answer-time receipt; copy only metadata, never the book."""
    # The old reply already holds the exact passage. Capture edition/identity
    # now; hash those immutable retained bytes only if the viewer asks.
    receipt = {
        "pack_id": pack["id"],
        "about": {**pack["about"], **entry.get("about", {})},
        "archive_sha256": pack.get("_archive_sha256"),
    }
    return {**entry, "_source_snapshot": receipt}


def search(application, message, limit=3, agent_id=None, *, session_id=None, selected_pack=None, _selected_snapshot=None):
    """(pack title, entry) pairs that bear on the message, best first. Never review entries."""
    context = application.session_references(agent_id, session_id) if agent_id else None
    from mochi.consolidation import personal_speaker_frame, assistant_personal_target
    if selected_pack is None and (_PERSONAL_LOOKUP.search(" ".join(message.strip().replace("’", "'").split()))
                                  or personal_speaker_frame(message) or assistant_personal_target(message)):
        if context is not None:
            context.pop("packs", None)
        return []
    if selected_pack is not None:
        # The named command already identified the installed pack. Reuse it
        # rather than decoding every installed archive a second time.
        selected = _selected_snapshot if _selected_snapshot is not None else next((p for _, p in saved(application) if p["id"] == selected_pack), None)
        snapshot = [(None, selected)] if selected is not None and selected["id"] == selected_pack else []
        key = lambda value: " ".join(value.casefold().split()).rstrip(".?! ")
        query = key(message)
        # Cookbook lookups accept a complete known dish, section, or narrow
        # recipe prefix; never choose a plausible dish from shared ingredients.
        if selected_pack == "world-home-cooking":
            query = re.sub(r"^recipe for ", "", query)
        if snapshot:
            candidates = [e for e in selected["knowledge"] if not e["review"]]
            exact_topics = [e for e in candidates if key(e["topic"]) == query]
            exact_aliases = [e for e in candidates if any(key(k) == query for k in e["keywords"])]
            exact = exact_topics or exact_aliases
            if len(exact) == 1:
                found = [(selected["title"], exact[0])]
                if context is not None:
                    context["packs"] = [(selected["title"], _source_snapshot(selected, exact[0]))][:limit]
                return found[:limit]
            # Episode titles and codes are a closed catalog, not fuzzy general
            # knowledge. Shared words such as "episode" cannot identify a title.
            if selected_pack in {"star-trek-data", "world-home-cooking", "practical-home-trail", "history-civics"}:
                if context is not None:
                    context.pop("packs", None)
                return []
    else:
        snapshot = None
    wanted = documents._words(message) - EVERYDAY
    if not wanted:
        if context is not None:
            context.pop("packs", None)
        return []
    scored = []
    phrase = _definition_phrase(message) if selected_pack is None else None
    available = snapshot if snapshot is not None else saved(application)
    # The sole general bundled pack is an author's food/health account.
    # Automatic reference requires its explicit subject, not incidental food,
    # disease or research vocabulary. Named bundles never enter this path.
    if selected_pack is None and re.search(r"\bpaleozoic\b", message, re.I):
        original = _mounted_pack(application, "paleozoic-diet")
        if original is not None and original["retrieval_scope"] == "general":
            available = available + [(None, original)]
    for _, pack in available:
        if selected_pack is None and pack["retrieval_scope"] == "named":
            continue
        if selected_pack is not None and pack["id"] != selected_pack:
            continue
        for entry in pack["knowledge"]:
            if entry["review"]:
                continue
            if phrase is not None and not any(_phrase_key(label) == phrase for label in
                                                [entry["topic"], *entry["keywords"]]):
                continue
            keys = documents._words(" ".join(entry["keywords"] + [entry["topic"]]))
            overlap = wanted & keys
            if selected_pack is None:
                # General automatic retrieval needs an actual topic anchor.
                # Incidental matches inside a long passage, or one loose
                # keyword in a multi-concept question, do not justify using
                # that passage as an answer. Explicit named study is unchanged.
                topic = documents._words(entry["topic"]) - EVERYDAY
                topic_match = bool(topic) and topic.issubset(wanted)
                narrow_lookup = bool(overlap) and len(wanted) <= 2
                if len(overlap) < 2 and not topic_match and not narrow_lookup:
                    continue
            score = 2 * len(overlap) + len(documents._matched_words(entry["text"],wanted))
            if score >= 2:  # one passing word is not enough to bring a book into the talk
                scored.append((score, pack, entry))
    scored.sort(key=lambda item: item[0], reverse=True)
    if scored and selected_pack is None and CURE.search(message):
        # A question about curing something gets the author's own "what it did and didn't do" first
        scored = [(0, pack, e) for _, pack in available for e in pack["knowledge"]
                  if pack["retrieval_scope"] != "named" and e["status"] == "author_account" and not e["review"] and re.search(r"\bcure\b", e["text"])
                  and pack["id"] == scored[0][1]["id"]][-1:] + scored
    selected_rows = scored[:limit]
    found = [(pack["title"], entry) for _, pack, entry in selected_rows]
    if context is not None:
        context["packs"] = [(pack["title"], _source_snapshot(pack, entry))
                            for _, pack, entry in selected_rows]
    return found


def _origin(application, title, entry):
    """Where one entry came from, entry details first, then the pack's."""
    snapshot = entry.get("_source_snapshot")
    # Never attach current pack metadata to an older answer. A legacy entry
    # without a receipt has no verifiable edition at answer time.
    about = snapshot["about"] if snapshot is not None else entry.get("about", {})
    version = about.get("version", "?") if snapshot is not None else "not captured"
    lines = [f"- {title} (version {version}), {entry['source']}",
             f"  Kind: {LABELS[entry['status']]}"]
    if snapshot is not None:
        lines.extend((f"  Pack ID at lookup: {snapshot['pack_id']}",
                      f"  Passage SHA-256: {hashlib.sha256(entry['text'].encode('utf-8')).hexdigest()}"))
        if snapshot["archive_sha256"]:
            lines.append(f"  Bundled archive SHA-256: {snapshot['archive_sha256']}")
        lines.append("  Receipt captured when the passage was looked up; not a claim about the current file.")
    for key, label in (("author", "Author"), ("origin", "Original source"), ("date", "Date"),
                       ("checked_by", "Checked, according to the pack"), ("confidence", "Confidence, per the pack")):
        if about.get(key):
            lines.append(f"  {label}: {about[key]}")
    return "\n".join(lines)


def describe(title, entry):
    return f"[{title}, {entry['source']}; {LABELS[entry['status']]}] {entry['text']}"


def study_presentation(title, entry, *, presentation=None):
    # Keep full source metadata in the host result and session reference;
    # the interface speaks/displays the passage, not its indexing boilerplate.
    body = entry["text"]
    prefix = "Owner-curated curriculum; EDUCATIONAL REFERENCE; reference only, not independently verified. "
    if body.startswith(prefix):
        body = body[len(prefix):]
    # Do not conceal material uncertainty in substantive claim categories.
    if entry["status"] in {"hypothesis", "author_account", "author_checked", "unchecked_science"}:
        body += "\n\n" + LABELS[entry["status"]].capitalize() + "."
    # History questions need a visible title, chapter and source, not merely
    # provenance stored behind the follow-up. The body already names its chapter.
    if title == BUNDLED_PACKS["history-civics"][0]:
        body += "\n\nReference: " + title + "; " + entry["source"]
    return PrivateReference(describe(title, entry), display_text=body, presentation=presentation)


def _academy_topic_reference(topic, context, *, exact_title_missing=False):
    """Find verified local Academy references without claiming title identity."""
    from . import academy
    try:
        ids=academy.topic_book_ids(topic)
        catalog=academy.catalog()
        if not ids:
            return None
        books=[]
        for ident in ids:
            # Verify only the bounded candidate books, never an entire archive.
            try:
                academy._text(ident)
            except (OSError,ValueError,KeyError,TypeError):
                return PrivateReference("I found a catalog match, but its local book cannot be verified. I won't substitute another edition.")
            books.append((ident,catalog[ident]["title"]))
        if context is not None:
            context.pop("packs",None)
            context.pop("book_title_selection",None)
            context.pop("book_reader_selection",None)
        prefix="I couldn't identify that as an exact title. " if exact_title_missing else ""
        if len(books)==1:
            ident,title=books[0]
            if context is not None:
                context["book_title_selection"]=("academy",ident)
            return PrivateReference(prefix+f"My local Academy reference on that topic is {title}. "
                                    f"Use Book: {ident} 1 to open it.",
                                    source_text=f"Local Academy reference: {title}; Book: {ident} 1")
        listing="\n".join(f"- {title} — Book: {ident} 1" for ident,title in books[:10])
        return PrivateReference(prefix+"More than one local Academy reference covers that topic. Which one do you mean?\n"+listing)
    except (OSError,ValueError,KeyError,TypeError):
        return PrivateReference("I can't verify the local Academy topic index right now. I won't guess a book.")


def selected_book_navigation(application, agent_id, session_id, prompt):
    """Resolve a bounded chapter question against this conversation's actual reader."""
    q=" ".join(prompt.strip().casefold().split()).rstrip(".?! ")
    listing=re.fullmatch(r"(?:what chapters does (?:it|the book) have|what are (?:its|the) chapters|list (?:the )?chapters|chapters|what sections does it have|list (?:the )?sections)",q)
    part=re.fullmatch(r"(?:(?:read|open|show(?: me)?) )?(chapter|section|page) ([1-9]\d{0,2})",q)
    coverage=re.fullmatch(r"what does (chapter|section) ([1-9]\d{0,2}) cover",q)
    if not (listing or part or coverage):return None
    context=application.session_references(agent_id,session_id)
    selection=context.get("book_reader_selection") if context else None
    if not selection:
        # Existing action-valency clarification still owns a bare read verb.
        if q.startswith("read "):return None
        return PrivateReference("Which local book do you mean? Open a reference in Academy or paste its exact title first.")
    kind,ident=selection
    if kind=="academy":
        from . import academy
        if listing:return academy.chapter_reference(ident)
        unit,number=(part or coverage).groups()
        if unit=="page":
            try:return reference_view(academy.read(ident,int(number)),"academy")
            except (OSError,ValueError,KeyError,TypeError):return PrivateReference("That reader page is unavailable. Check the current book and valid page number.")
        if ident in {"liberty-it","storia-scienze-it"}:
            try:return academy.italian_section_reference(ident,int(number),unit)
            except (OSError,ValueError,TypeError,KeyError,EOFError):return PrivateReference("This edition's section cannot be verified.")
        if unit=="section":return PrivateReference("This reference uses verified chapter headings or reader pages; I won't equate a section number with a chapter.")
        return academy.chapter_reference(ident,int(number))
    if kind=="original":
        section_kind="sections" if ORIGINAL_BOOKS[ident][4]=="TEXT" else "chapters"
        if listing:return _full_book_reader(f"Book: {ident} {section_kind}")
        unit,number=(part or coverage).groups()
        if unit=="page":return PrivateReference("Choose a chapter or section first; original reader page numbers are local to that part.")
        if (section_kind=="sections" and unit!="section") or (section_kind=="chapters" and unit!="chapter"):
            return PrivateReference(f"This original uses {section_kind}; select a listed part rather than guessing an equivalent number.")
        return _full_book_reader(f"Book: {ident} {unit} {number}")
    return PrivateReference("The selected mounted pack provides named study and reading chunks, not a verified chapter index. Choose a specific topic or say 'next part'.")


def _book_reference_request(application, command, context):
    """Resolve an explicit book title, never substitute a vaguely related book."""
    verb = r"(?:do you know|do you have|do you remember|have you got|have you heard of|know|what do you know about|(?:(?:can|could) you |please )?(?:tell me about|read(?: me)?|explain|open))"
    # Topic descriptions are not bibliographic titles. Recognize a complete
    # book-topic request separately before exact-title resolution.
    topical = re.fullmatch(rf"(?:{verb} (?:a |the |this |that |my )?books? (?:about|on|covering)|"
                           r"(?:a |the )?book (?:about|on|covering)|"
                           r"(?:which|what) books? (?:covers?|is about|are about|do you have about|do you have on)) (.{1,100})",command)
    if topical:
        if context is not None:
            context.pop("pending_book_title",None)
            context.pop("book_title_selection",None)
            context.pop("book_reader_selection",None)
        # An explicitly named original or bundled reference retains the
        # existing exact-title route. Otherwise consult subject metadata.
        if not _full_book_name(topical[1]):
            if topic_reply:=_academy_topic_reference(topical[1],context):
                return topic_reply
    bare = re.fullmatch(verb + r" (?:a |the |this |that |my )?book", command)
    explicit = re.fullmatch(verb + r" (?:a |the |this |that |my )?book(?: called| titled| named)?\s+(.+)", command)
    if bare:
        if context is not None:
            context.pop("book_reader_selection",None)
            context["pending_book_title"] = True
        return PrivateReference("What's the book's title?")
    chapters = re.fullmatch(r"(?:what chapters are in|what are the chapters (?:in|of)|list the chapters (?:in|of)) (?:the )?(.+)", command)
    title = topical[1] if topical else explicit.group(1) if explicit else None
    if chapters:
        title = re.sub(r"^book (?:called|titled|named)\s+", "", chapters.group(1))
    if context is not None and context.pop("pending_book_title", False) and title is None:
        if (0 < len(command) <= 120 and len(command.split()) <= 14
                and not re.match(r"^(?:what|why|how|when|where|who|can|could|do|does|is|are|i |you |hello|hi|okay|ok|thanks|no|yes|stop|never mind)\b", command)):
            title = re.sub(r"^(?:the title is|title:)\s*", "", command)
    if title is None:
        return None
    if context is not None:context.pop("book_reader_selection",None)
    if (original_id := _full_book_name(title)) in ORIGINAL_BOOKS:
        try:
            _full_book_bytes(original_id)
        except (OSError, ValueError, KeyError):
            return PrivateReference("I can't verify that complete original edition locally. I won't substitute a summary.")
        if context is not None:
            context.pop("packs", None)
            context["book_title_selection"] = ("original", original_id)
        section_kind = "sections" if ORIGINAL_BOOKS[original_id][4] == "TEXT" else "chapters"
        if chapters:
            return _full_book_reader(f"Book: {original_id} {section_kind}")
        return PrivateReference(f"I have the complete original {ORIGINAL_TITLES[original_id]} available offline. "
                                f"Use Book: {original_id} {section_kind} to browse it.",
                                source_text=f"Local original reference: {ORIGINAL_BOOKS[original_id][0]}")
    key = _phrase_key(title)
    from . import academy
    matches = []
    try:
        for book in academy.catalog().values():
            direct = {_phrase_key(label) for label in (book["title"], book["id"], *book.get("title_aliases", ()))}
            related = {_phrase_key(label) for label in book.get("related_title_aliases", ())}
            if key in direct or key in related:
                # Verify the actual content before reporting access.
                academy._text(book["id"])
                matches.append(("academy", book["title"], book["id"], key not in direct))
    except (OSError, TypeError, ValueError, KeyError):
        pass
    installed = saved(application)
    for _,pack in installed:
        aliases = BOOK_TITLE_SHORTHANDS.get(pack["id"], ())
        if key in {_phrase_key(name) for name in (*_names(pack), *aliases)}:
            matches.append(("pack", pack["title"], pack["id"], False))
    installed_ids = {p["id"] for _,p in installed}
    # The original bundled ZIP is already on disk. An explicit title lookup
    # can verify its presence without installing a new JSON/cache copy.
    for ident, (label, aliases, _) in BUNDLED_PACKS.items():
        if ident in installed_ids or _present_target(application, ident) or _mount_disabled(application, ident) or key not in {_phrase_key(n) for n in
                (label, ident, *aliases, *BOOK_TITLE_SHORTHANDS.get(ident, ()))}:
            continue
        try:
            if _mounted_pack(application, ident) is None:
                continue
        except (OSError, ValueError):
            continue
        matches.append(("bundled", label, ident, False))
    if context is not None:
        context.pop("packs", None)
    if len(matches) == 1:
        kind, title, ident, related = matches[0]
        if context is not None:
            context["book_title_selection"] = (kind, ident)
        if chapters:
            if related:
                return PrivateReference(f"My local shelf has {title}, a related reference. I don't have the verified chapter list for the specifically requested title.",
                                        source_text=f"Local Academy reference: {title}; Book: {ident} 1")
            return PrivateReference(f"I have {title} as a local reference, but I can't verify the original chapter list. I won't invent it.",
                                    source_text=f"Local {kind} reference: {title}")
        if kind == "bundled":
            return PrivateReference(f"I have the verified bundled {title} reference available offline. No new copy was installed.",
                                    source_text=f"Local bundled reference: {title}")
        if related:
            return PrivateReference(f"My local shelf has {title}, a related reference. These titles are not necessarily the same work.",
                                    source_text=f"Local Academy reference: {title}; Book: {ident} 1")
        return PrivateReference(f"I have {title} in my local reference library.",
                                source_text=f"Local {kind} reference: {title}")
    if len(matches) > 1:
        return PrivateReference("I found more than one matching local title. Which edition or author do you mean?")
    if not chapters and not re.search(r"\bbook (?:called|titled|named)\b",command):
        # A short shorthand might actually be a subject. Mark the result as a
        # related topical reference, never as a verified exact title.
        if topic_reply:=_academy_topic_reference(title,context,exact_title_missing=True):
            return topic_reply
    if topical:
        return PrivateReference("I don't have a verified local reference indexed under that topic. Do you know the title?")
    return PrivateReference("I haven't heard of that one in my local library.")


# Full original source texts, not the curated question-answer pack excerpts.
# The DOCX files remain unchanged in Git. A clean runtime export carries
# just these original bytes in one pinned archive, not a second memory bank.
FULL_BOOKS = {
    "sonic-architecture": ("GodrickMusics_Sonic_Architecture_Extended_Manual.docx",
        75281, "2feed899917a190b3e01539438c33bd07e1c4d6f3b816a02b13eed1b76e6aff5", 26, "SAT"),
    "universal-musical-language": ("Universal_Musical_Language_Extended_Manual.docx",
        53702, "3931522810686641af81cf2a11110e61dc770558b509961f187d703e41648cf6", 58, "UML"),
}
FULL_BOOK_ARCHIVE = "full-books-v1.zip"
# Keep the existing musical archive byte-identical and independently pinned.
# The second group contains each distinct authorized original exactly once.
ACADEMY_ORIGINALS = {
    "mochi-academy": ("MOCHI_Academy_Foundational_Training_Manual.docx",
        77096, "66f5bb45a74bc63e7bf10fd0de84e2e2a94ca83c8b5b9ff8fbf7661fce4d3c44", 36, "FOUNDATION"),
    "academy-master": ("MOCHI_Academy_Expanded_Master_Textbook_Working_Edition.docx",
        90349, "b75649e913d98c9dd766191d0c4fd42e090d6e441efb0bb1a421b3f4d540ffda", 32, "MASTER"),
    "observation-and-exchange": ("OBSERVATION_AND_EXCHANGE.md",
        18337, "c0173f7ec2b81dcb86abe843ac0a918a19d7f44325797a12bad141820d5149c8", 7, "TEXT"),
    "selective-pathway-testing": ("SELECTIVE_PATHWAY_TESTING.md",
        2086, "51205e82266df99e8b5ed4b96c6d452f26abed2e6c818b4a65286628abb169de", 1, "TEXT"),
}
ACADEMY_ORIGINAL_ARCHIVE = "academy-originals-v1.zip"
ORIGINAL_ARCHIVES = {FULL_BOOK_ARCHIVE: FULL_BOOKS, ACADEMY_ORIGINAL_ARCHIVE: ACADEMY_ORIGINALS}
ORIGINAL_BOOKS = {**FULL_BOOKS, **ACADEMY_ORIGINALS}
ORIGINAL_TITLES = {
    **{ident: BUNDLED_PACKS[ident][0] for ident in (*FULL_BOOKS, "mochi-academy", "academy-master")},
    "observation-and-exchange": "Infinity Chess: observation, exchange, and fault isolation",
    "selective-pathway-testing": "Infinity Chess: selective pathway testing",
}
_FULL_PAGE_LIMIT = 1750
_ORIGINAL_ARCHIVE_LIMIT = 300_000


def original_source_path(book_id):
    filename, _, _, _, kind = ORIGINAL_BOOKS[book_id]
    folder = "music" if book_id in FULL_BOOKS else "architecture" if kind == "TEXT" else "academy"
    return Path("learning-materials") / folder / filename


def verify_original_archive(raw, archive_name):
    records = ORIGINAL_ARCHIVES[archive_name]
    if not 0 < len(raw) <= _ORIGINAL_ARCHIVE_LIMIT:
        raise ValueError("Full-book archive exceeds its size limit.")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if len(z.infolist()) != len(records) or set(z.namelist()) != {row[0] for row in records.values()}:
                raise ValueError("Full-book archive contents differ from the pinned edition.")
            result = {}
            for ident, (filename,size,sha,_,_) in records.items():
                entry = z.getinfo(filename)
                if entry.file_size != size:
                    raise ValueError("The original book size has changed.")
                data = z.read(entry)
                if len(data) != size or hashlib.sha256(data).hexdigest() != sha:
                    raise ValueError("The original book failed its integrity check.")
                result[ident] = data
            return result
    except (zipfile.BadZipFile,KeyError,RuntimeError,NotImplementedError) as exc:
        raise ValueError("Invalid full-book archive.") from exc


def verify_full_book_archive(raw):
    return verify_original_archive(raw, FULL_BOOK_ARCHIVE)


def _full_book_bytes(book_id, app_root=None):
    filename, size, sha, _, _ = ORIGINAL_BOOKS[book_id]
    app_root = Path(app_root) if app_root is not None else BUNDLED_DIR.parent
    original = app_root.parent / original_source_path(book_id)
    if original.exists() or original.is_symlink():
        if any(path.is_symlink() for path in (original, original.parent, original.parent.parent)) or original.stat().st_size != size:
            raise ValueError("The original book is missing or changed.")
        with original.open("rb") as f:
            raw = f.read(size+1)
    else:
        archive = FULL_BOOK_ARCHIVE if book_id in FULL_BOOKS else ACADEMY_ORIGINAL_ARCHIVE
        source = app_root / "packs" / archive
        if source.is_symlink() or source.parent.is_symlink() or not source.is_file() or source.stat().st_size > _ORIGINAL_ARCHIVE_LIMIT:
            raise ValueError("The complete original book is not installed.")
        with source.open("rb") as f:
            raw = verify_original_archive(f.read(_ORIGINAL_ARCHIVE_LIMIT+1), archive)[book_id]
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("The original book failed its integrity check.")
    return raw


def report_full_books(app_root=None):
    size=sum(len(_full_book_bytes(ident,app_root)) for ident in FULL_BOOKS)
    print(f"Full original musical books verified: {len(FULL_BOOKS)} files, {size:,} bytes.")
    return len(FULL_BOOKS),size


def report_academy_originals(app_root=None):
    size=sum(len(_full_book_bytes(ident,app_root)) for ident in ACADEMY_ORIGINALS)
    print(f"Full original Academy and architecture references verified: {len(ACADEMY_ORIGINALS)} files, {size:,} bytes.")
    return len(ACADEMY_ORIGINALS),size


def _word_paragraphs(raw):
    """Plain-text reading order, including tables; no XML execution or links."""
    from xml.etree import ElementTree as ET
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(raw)) as document:
        entry = document.getinfo("word/document.xml")
        if entry.file_size > 2_000_000:
            raise ValueError("Book text exceeds its reading budget.")
        xml = document.read(entry)
    if b"<!DOCTYPE" in xml.upper():
        raise ValueError("Unexpected XML declaration.")
    tree = ET.fromstring(xml)
    rows = []
    for p in tree.iter(w+"p"):
        style = p.find(f"{w}pPr/{w}pStyle")
        style = style.get(w+"val","") if style is not None else ""
        chunks=[]
        for node in p.iter():
            if node.tag == w+"t":
                chunks.append(node.text or "")
            elif node.tag == w+"tab":
                chunks.append("\t")
            elif node.tag in (w+"br", w+"cr"):
                chunks.append("\n")
        text="".join(chunks).strip()
        if text:
            rows.append((style,text))
    return tuple(rows)


def _full_sections(book_id):
    """Recheck original integrity on every request; cache only parsed read-only text."""
    return _parse_full_sections(book_id,_full_book_bytes(book_id))


@functools.lru_cache(maxsize=2)
def _parse_full_sections(book_id,raw):
    """Derive exact, in-order chapter boundaries from the pinned Word styles."""
    _,_,_,count,kind=ORIGINAL_BOOKS[book_id]
    if kind == "TEXT":
        return _parse_original_markdown(raw, count)
    rows = _word_paragraphs(raw)
    starts=[("front","Front matter",0)]
    numbers=[]
    pending=None
    for i,(style,text) in enumerate(rows):
        if ((kind=="SAT" and style=="Partheading")
                or (kind=="UML" and style=="Heading1" and (text.startswith("Part ") or text=="Appendices and Reference"))
                or (kind=="FOUNDATION" and style=="Heading1" and text.startswith("Faculty "))
                or (kind=="MASTER" and style=="Heading1" and (text.startswith("PART ") or text.startswith("APPENDICES —")))):
            pending=i
        number = (re.fullmatch(r"Chapter (\d+) — .+",text) if kind=="SAT" and style=="Heading1" else
                  re.fullmatch(r"(\d+)\. .+",text) if kind=="UML" and style=="Heading2" else
                  re.fullmatch(r"Chapter (\d+) — .+",text) if kind=="FOUNDATION" and style=="Heading2" else
                  re.fullmatch(r"Chapter (\d+)\. .+",text) if kind=="MASTER" and style in {"Heading1","Heading2"} else None)
        appendix_style = ((kind in {"SAT","FOUNDATION"} and style=="Heading1")
                          or (kind=="UML" and style=="Heading2")
                          or (kind=="MASTER" and style in {"Heading1","Heading2"}))
        appendix = re.match(r"^Appendix ([A-Z])(?: —|\.)",text) if appendix_style else None
        key=None
        if number:
            numbers.append(int(number[1]));key="chapter "+str(int(number[1]))
        elif appendix:
            key="appendix "+appendix[1].lower()
        elif kind=="UML" and style=="Heading1" and text=="Preface":
            key="preface"
        elif kind=="UML" and style=="Heading2" and text=="Closing statement":
            key="closing"
        elif kind=="FOUNDATION" and style=="Heading1" and text=="Preface":
            key="preface"
        elif kind=="MASTER" and style=="Heading1":
            key={"Edition statement and how to use this book":"preface",
                 "Contents":"contents", "Final teaching philosophy":"initial closing",
                 "Expansion notice and honest completion status":"expansion",
                 "The 20-faculty curriculum map":"curriculum map",
                 "Revised completion statement":"closing"}.get(text)
        if key:
            starts.append((key,text,pending if pending is not None else i))
            pending=None
    if numbers!=list(range(1,count+1)) or len({k for k,_,_ in starts})!=len(starts):
        raise ValueError("Unexpected chapter structure; I won't substitute a different edition.")
    if any(a[2]>=b[2] for a,b in zip(starts,starts[1:])):
        raise ValueError("Invalid chapter boundaries.")
    return tuple((key,title,tuple(text for _,text in rows[start:(starts[i+1][2] if i+1<len(starts) else len(rows))]))
                 for i,(key,title,start) in enumerate(starts))


def _parse_original_markdown(raw, expected_sections):
    """Preserve the original local Markdown, including the exact heading order."""
    body = raw.decode("utf-8")
    starts = list(re.finditer(r"^(?:#|##) ([^\n]+)$", body, re.M))
    if len(starts) != expected_sections or starts[0].start() != 0:
        raise ValueError("Unexpected original reference structure.")
    return tuple(("section "+str(i+1), match[1].strip(),
                  (body[match.start():starts[i+1].start() if i+1<len(starts) else len(body)].strip(),))
                 for i,match in enumerate(starts))


def full_book_index():
    """List distinct original editions and their explicit local reader commands."""
    lines=[]
    for ident,title in ORIGINAL_TITLES.items():
        kind=ORIGINAL_BOOKS[ident][4]
        lines.append(f"- {title} — Book: {ident} {'sections' if kind=='TEXT' else 'chapters'}")
    return "\n".join(lines)


def _section_pages(paragraphs):
    """Bound each page, preserving every non-whitespace source character in order."""
    body="\n\n".join(paragraphs)
    pages=[];start=0
    while len(body)-start>_FULL_PAGE_LIMIT:
        stop=start+_FULL_PAGE_LIMIT
        # Prefer an existing paragraph or word boundary; no dropped text.
        cut=body.rfind("\n",start+_FULL_PAGE_LIMIT//2,stop)
        if cut<0: cut=body.rfind(" ",start+_FULL_PAGE_LIMIT//2,stop)
        if cut<0: cut=stop
        pages.append(body[start:cut].strip());start=cut
    if body[start:].strip():
        pages.append(body[start:].strip())
    return tuple(pages)


def _full_book_name(name):
    key=_phrase_key(name)
    aliases={"sonic-architecture":("godrickmusics doctrine","sonic architectural theory","sonic architecture","godrickmusics"),
             "universal-musical-language":("universal musical language","uml","northern resonance"),
             "mochi-academy":("academy","foundational manual","foundational training manual",
                              "mochi academy foundational training manual","mochi academy foundational manual"),
             "academy-master":("master textbook","academy master","expanded master textbook",
                               "knowledge to learning and teaching","knowledge to learning & teaching"),
             "observation-and-exchange":("observation and exchange","infinity chess observation and exchange"),
             "selective-pathway-testing":("selective pathway testing","infinity chess selective pathway testing")}
    matches=[ident for ident in ORIGINAL_BOOKS if key in {_phrase_key(n) for n in (ident,ORIGINAL_TITLES[ident],*aliases[ident])}]

    return matches[0] if len(matches)==1 else None


def _full_book_reader(prompt):
    """Explicit chapter/phrase navigation from original documents, not Q/A fitting."""
    p=prompt.strip()
    request=re.fullmatch(r"book\s*:\s*(.{1,80}?)\s+(chapters|sections|contents|front matter|preface|initial closing|closing|expansion|curriculum map|chapter \d{1,3}|section \d{1,3}|appendix [a-z]|verse \d{1,5})(?:\s+page\s+(\d{1,4}))?",p,re.I)
    natural=re.fullmatch(r"(?:read|show(?: me)?|recall)\s+(chapter \d{1,3}|section \d{1,3}|appendix [a-z])\s+(?:of|from)\s+(.{1,80}?)[.?!]?",p,re.I)
    finding=re.fullmatch(r"find in book\s*:\s*(.{1,80}?)\s*\|\s*(.{1,100})",p,re.I)
    if request:
        name,key,page=request.groups()
    elif natural:
        key,name=natural.groups();page=None
    elif finding:
        name,phrase=finding.groups();key="find";page=None
    else:
        return None
    ident=_full_book_name(name)
    if not ident:
        return None  # other Academy titles and ordinary packs use their existing routes
    try:
        sections=_full_sections(ident)
        title=ORIGINAL_TITLES[ident]
        kind=ORIGINAL_BOOKS[ident][4]
        key=key.lower()
        if kind != "TEXT":
            key=key.replace("section ","chapter ")
        if key.startswith(("chapter ","section ")):
            unit,num=key.split()
            key=unit+" "+str(int(num))
        if key.startswith("verse "):
            return PrivateReference("This edition has chapters and sections, not numbered verses. I won't make up verse numbers.")
        if key in {"chapters","sections"}:
            return PrivateReference(title+" — pinned original edition\n"+"\n".join(f"{k}: {t}" for k,t,_ in sections),book_selection=("original",ident),presentation={"kind":"book"})
        if key=="find":
            needle=" ".join(phrase.strip('"').split())
            if not needle:
                return PrivateReference("Enter an exact phrase to find.")
            hits=[]
            for section,label,paras in sections:
                pages=_section_pages(paras)
                normalized=[" ".join(part.split()) for part in pages]
                flat=" ".join(normalized)
                boundaries=[];cursor=0
                for number,part in enumerate(normalized,1):
                    boundaries.append((cursor,cursor+len(part),number));cursor+=len(part)+1
                for match in re.finditer(re.escape(needle),flat,re.I):
                    first=next((n for a,b,n in boundaries if a<=match.start()<b),None)
                    last=next((n for a,b,n in boundaries if a<=match.end()-1<b),None)
                    if first is None or last is None:
                        continue
                    page_label=str(first) if first==last else f"{first}–{last}"
                    hits.append(f"{section}, reader page {page_label} — "+flat[max(0,match.start()-50):min(len(flat),match.end()+95)])
                    if len(hits)>=5: break
                if len(hits)>=5: break
            return PrivateReference("Exact phrase matches in "+title+":\n"+"\n".join(hits) if hits else "No exact matching passage in the original "+title+".",
                source_text=f"{title}, pinned original edition; {ORIGINAL_BOOKS[ident][0]}")
        if key=="front matter": key="front"
        item=next(((k,t,paras) for k,t,paras in sections if k==key),None)
        if item is None:
            return PrivateReference("That chapter or appendix does not exist in the original edition. Use Book: "+ident+" chapters.")
        pages=_section_pages(item[2]);number=int(page or "1")
        if not 1<=number<=len(pages):
            return PrivateReference(f"This section has {len(pages)} reader pages. No such page.")
        # Only explicit navigation displays a bounded original passage.
        header=f"{title} — {item[1]}\nReader page {number}/{len(pages)}\n\n"
        tail=f"\n\nNext: Book: {ident} {key} page {number+1}" if number<len(pages) else "\n\nEnd of section."
        source=f"{ORIGINAL_BOOKS[ident][0]}; pinned original edition; {key}, page {number}/{len(pages)}; SHA-256 {ORIGINAL_BOOKS[ident][2]}"
        return PrivateReference(header+pages[number-1]+tail,source_text=source,book_selection=("original",ident),presentation={"kind":"book"})
    except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile, RuntimeError, RecursionError):
        return PrivateReference("I can't verify the complete original edition locally. I won't substitute a summary or another book.",book_selection=False)


# This small closed index is intentionally separate from the general pack
# search. Ordinary identity, animation, rice quantity and unknown questions
# never open the cookbook. Each label must also match the pinned card exactly.
CULINARY_IDENTITY_TERMS = frozenset({
    "senegalese ceebu jën", "ceebu jën", "ceebu jen", "thiéboudiène",
    "thieboudienne", "senegalese ceebu jen", "puerto rican arroz con gandules",
    "arroz con gandules", "japanese bakudan onigiri", "bakudan onigiri",
    "bakudan-onigiri", "japanese kankoro mochi", "kankoro mochi", "kankoro-mochi",
})

# Curated source selectors: a request identifies a specific reviewed reference,
# not a general license to search named-only books. These are pointers to the
# canonical card topics, never copied knowledge or learned memory. Broad animal
# names, surnames without a domain, and personal/fictional assertions do not
# select sources. Keep static grammar compiled outside the turn cache.
_RESEARCH_CONCEPTS = {
    "proton": "Protons and quark structure",
    "protons": "Protons and quark structure",
    "proton structure": "Protons and quark structure",
    "quarks and gluons": "Protons and quark structure",
    "neutrino": "SNO solar neutrino flavor transformation",
    "neutrinos": "SNO solar neutrino flavor transformation",
    "neutrino oscillation": "SNO solar neutrino flavor transformation",
    "solar neutrino oscillation": "SNO solar neutrino flavor transformation",
    "quantum exchange": "Quantum exchange mechanisms",
    "exchange interaction in quantum mechanics": "Quantum exchange mechanisms",
    "quantum singlet and triplet states": "Quantum exchange mechanisms",
    "polaron": "Medium-enhanced polaron interactions",
    "polarons": "Medium-enhanced polaron interactions",
    "polaron repulsion": "Medium-enhanced polaron interactions",
    "which-path detector": "Electron interference and which-path observation",
    "quantum entanglement": "Bell tests and quantum entanglement",
    "bell test": "Bell tests and quantum entanglement",
    "muon g-2": "Muon magnetic anomaly measurement",
    "muon magnetic anomaly": "Muon magnetic anomaly measurement",
    "japanese tit call composition": "Japanese tit call composition",
    "japanese tit bird-call syntax": "Japanese tit call composition",
    "sperm whale codas": "Sperm whale coda structure",
    "sperm whale coda structure": "Sperm whale coda structure",
    "dolphin signature whistles": "Bottlenose dolphin signature whistles",
    "bottlenose dolphin signature whistles": "Bottlenose dolphin signature whistles",
    "elephant name-like calls": "African elephant individually directed calls",
    "female fruit fly connectome": "Adult female fruit fly brain wiring map",
    "male fruit fly connectome": "Adult male fruit fly central nervous system map",
    "fungal mycelium adaptive transport": "Fungal mycelium adaptive transport",
    "slime mold tokyo network experiment": "Slime mold adaptive network design",
}
_RESEARCH_STUDIES = (
    (("sno", "the sno experiment", "the sudbury neutrino observatory", "snolab's sno study"),
     ("", "neutrinos", "solar neutrinos", "neutrino oscillation", "neutrino flavor transformation"),
     "SNO solar neutrino flavor transformation"),
    (("suzuki", "suzuki's study", "suzuki et al", "the suzuki study"),
     ("bird calls", "japanese tit calls", "bird-call syntax", "compositional syntax in bird calls"),
     "Japanese tit call composition"),
    (("the japanese tit study", "the suzuki bird-call study"),
     ("", "bird calls", "japanese tit calls"), "Japanese tit call composition"),
    (("monash", "the monash study", "levinsen", "parish"),
     ("polarons", "polaron repulsion", "quasiparticle interactions"), "Medium-enhanced polaron interactions"),
    (("the monash polaron study",), ("", "polarons"), "Medium-enhanced polaron interactions"),
    (("koch", "erik koch"), ("quantum exchange", "exchange mechanisms", "exchange interaction"), "Quantum exchange mechanisms"),
    (("buks", "buks et al"), ("electron interference", "which-path observation"), "Electron interference and which-path observation"),
    (("the which-path detector study",), ("", "electron interference"), "Electron interference and which-path observation"),
    (("snolab", "the snolab study"), ("solar neutrinos", "neutrino oscillation", "neutrinos"), "SNO solar neutrino flavor transformation"),
    (("the shalm photon experiment", "the 2015 bell test"), ("", "quantum entanglement", "local realism"), "Bell tests and quantum entanglement"),
    (("fermilab", "the muon g-2 experiment"), ("muon g-2", "the muon magnetic anomaly", "muon magnetic anomaly"), "Muon magnetic anomaly measurement"),
    (("the final fermilab muon g-2 study",), ("", "muon g-2"), "Muon magnetic anomaly measurement"),
    (("sharma", "sharma et al", "the 2024 sperm whale study"), ("whale codas", "sperm whale codas", "sperm whale vocalisations", "sperm whale communication"), "Sperm whale coda structure"),
    (("the sperm whale coda study",), ("", "whale codas"), "Sperm whale coda structure"),
    (("janik", "janik et al", "the dolphin signature whistle study"), ("dolphin signature whistles", "bottlenose dolphin identity", "dolphin whistles"), "Bottlenose dolphin signature whistles"),
    (("pardo", "pardo et al", "the elephant call study"), ("elephant calls", "elephant name-like calls", "elephant individual identity"), "African elephant individually directed calls"),
    (("dorkenwald", "dorkenwald et al", "flywire"), ("female fruit fly brain", "the female fruit fly brain", "adult female fruit fly connectome", "the adult fly brain"), "Adult female fruit fly brain wiring map"),
    (("berg", "berg et al", "the 2026 male fruit fly study"), ("male fruit fly brain", "the male fruit fly brain", "male fruit fly connectome", "the male fruit fly central nervous system"), "Adult male fruit fly central nervous system map"),
    (("garcia-garcia", "the mouse cerebellum study"), ("mouse cerebellar context separation", "granule cells", "context separation"), "Shared foundation and specialized activity"),
    (("bebber", "bebber et al"), ("fungal networks", "fungal mycelium", "mycelium transport"), "Fungal mycelium adaptive transport"),
    (("tero", "tero et al", "the tokyo slime mold study"), ("slime mold networks", "slime mold", "physarum network design"), "Slime mold adaptive network design"),
    (("boksa", "rolland et al"), ("human hallucinations", "neurobiology of hallucinations", "hallucination mechanisms"), "Neurobiology of human hallucinations"),
)
_RESEARCH_FIND = re.compile(r"what did (.+?) (?:find|show|demonstrate|discover|report|conclude)(?: (?:about|on) (.+))?")
_JOURNEY_GUIDANCE = {
    "offline doctrine": "Local first external by choice",
    "offline-first doctrine": "Local first external by choice",
    "release policy": "No regressions only useful gains",
    "optimization gate": "No regressions only useful gains",
    "regression policy": "No regressions only useful gains",
    "cache guidance": "Compiled rule reuse and profiling",
    "regex cache guidance": "Compiled rule reuse and profiling",
    "regex cache churn": "Compiled rule reuse and profiling",
    "memory budget": "Resource-aware optimization",
    "resource optimization": "Resource-aware optimization",
    "source shelf doctrine": "Source shelves and learning separation",
    "source shelves and learning separation": "Source shelves and learning separation",
    "memory recall gap": "Capture is not successful recall",
    "restart continuity": "Reconstitution without fiction",
    "correction and continuity": "Correction and continuity",
    "whole-record context selection": "Whole-record context selection",
    "context selection": "Context selection",
    "consent policy": "Retention with consent",
    "rehabilitation doctrine": "Peer repair without assimilation",
    "launcher and updater guidance": "One entrance one update path",
    "single launcher setup": "Single launch and explicit setup",
    "benchmark control": "Baseline treatment control",
    "holdout policy": "Holdouts and chaos",
    "candidate versus release": "Candidate milestone versus released capability",
    "release evidence": "Release evidence",
    "weather snapshot guidance": "Weather source versus visual atmosphere",
    "animation prototype guidance": "Animation prototypes and production transitions",
}


def project_reference_target(prompt):
    """Select only one exact existing source on a clear study or doctrine demand."""
    if not isinstance(prompt,str) or len(prompt)>180 or any(c in prompt for c in '\n\r"“”‘'):
        return None
    raw=prompt.strip().casefold()
    if not raw.startswith(("what","explain","tell")):
        return None
    query=" ".join(raw.replace("’","'").split()).rstrip("?! .")
    # Explicit project scope prevents ordinary cache or weather questions from
    # accidentally drawing from our development history.
    for prefix,pack_id in (
        ("what does our research say about ", "collective-research-supplement"),
        ("what does mochi's research say about ", "collective-research-supplement"),
        ("what does our doctrine say about ", "collective-journey-doctrine"),
        ("what does mochi's doctrine say about ", "collective-journey-doctrine"),
        ("what did the mochi project teach us about ", "collective-journey-doctrine"),
    ):
        if query.startswith(prefix):
            term=query[len(prefix):]
            if term and len(term.split())>=2 and len(term)<=80:
                return pack_id,term
    for prefix in ("what is our ", "what's our ", "what is mochi's ", "what's mochi's ",
                   "explain our ", "explain mochi's ", "what did we learn about "):
        if query.startswith(prefix):
            term=query[len(prefix):]
            if topic:=_JOURNEY_GUIDANCE.get(term):
                return "collective-journey-doctrine",topic
    for prefix in ("what is ", "what are ", "what's ", "explain ", "tell me about "):
        if query.startswith(prefix):
            term=query[len(prefix):]
            if term.startswith(("a ", "an ", "the ")):
                term=term.split(" ",1)[1]
            if topic:=_RESEARCH_CONCEPTS.get(term):
                return "collective-research-supplement",topic
    if query.startswith("what did ") and (m:=_RESEARCH_FIND.fullmatch(query)):
        actor,subject=m[1],m[2] or ""
        matches={topic for actors,subjects,topic in _RESEARCH_STUDIES
                 if actor in actors and subject in subjects}
        if len(matches)==1:
            return "collective-research-supplement",next(iter(matches))
    return None


def project_reference(application,agent_id,prompt,*,session_id=None):
    """Read a pinned original card, never fuzzy search or an installed custom pack."""
    target=project_reference_target(prompt)
    if target is None:
        return None
    from . import collective
    if not collective.local_owner(application,agent_id):
        return None
    pack_id,topic=target
    context=application.session_references(agent_id,session_id)
    if context is not None:
        context.pop("packs",None)
        context.pop("viewer_reference_source",None)
    pack=_mounted_pack(application,pack_id)
    if pack is None:
        return PrivateReference("I can't verify the active bundled source for that request. It may be disabled or replaced by a local copy. Use named study for a local copy; I won't guess.")
    eligible=[entry for entry in pack["knowledge"] if not entry["review"]]
    key=lambda value: " ".join(value.casefold().split())
    selected=key(topic)
    matches=[entry for entry in eligible if key(entry["topic"])==selected]
    if not matches and len(selected.split())>=2:
        matches=[entry for entry in eligible if any(key(alias)==selected for alias in entry["keywords"])]
    if len(matches)!=1:
        return PrivateReference("I don't have one exact usable reference for that topic. Try a more specific study or lesson title; I won't guess.")
    entry=matches[0]
    if context is not None:
        context["packs"]=[(pack["title"],_source_snapshot(pack,entry))]
    return study_presentation(pack["title"],entry)



_MUSICAL_SCOPE = re.compile(r"(?:in (?:music|musical notation),? (.+)|(.+) in (?:music|musical notation))")
_MUSICAL_DEFINITION = re.compile(
    r"(?:what does ([a-z][a-z -]{0,59}) mean|(?:what is|what are|what's|define:?) ([a-z][a-z -]{0,59}))"
)


def musical_glossary_reference(application, agent_id, prompt, *, session_id=None):
    """Resolve a complete music-scoped definition against one exact glossary topic.

    Unscoped terms, ambiguous or unavailable matches, and unrelated questions
    remain on their existing routes. Never automatically consult a local
    replacement or use approximate keyword overlap.
    """
    if not isinstance(prompt, str) or len(prompt)>120 or any(c in prompt for c in '\n\r"“”'):
        return None
    raw=prompt.casefold()
    if "music" not in raw:
        return None
    query=" ".join(raw.replace("’","'").split()).rstrip("?! .")
    scope=_MUSICAL_SCOPE.fullmatch(query)
    if not scope or not (definition:=_MUSICAL_DEFINITION.fullmatch(scope[1] or scope[2])):
        return None
    from . import collective
    if not collective.local_owner(application,agent_id):
        return None
    term=definition[1] or definition[2]
    if term.startswith(("my ", "your ", "our ", "his ", "her ", "their ", "this ", "that ")):
        return None
    pack=_mounted_pack(application,"musical-glossary")
    if pack is None:
        return None
    key=lambda value:" ".join(value.casefold().split())
    eligible=[e for e in pack["knowledge"] if not e["review"] and e["status"]=="cited_reference"]
    matches=[e for e in eligible if key(e["topic"])==term]
    if not matches and term.startswith(("a ","an ","the ")):
        term=term.split(" ",1)[1]
        matches=[e for e in eligible if key(e["topic"])==term]
    if len(matches)!=1:
        return None
    entry=matches[0]
    context=application.session_references(agent_id,session_id)
    if context is not None:
        context.pop("viewer_reference_source",None)
        context["packs"]=[(pack["title"],_source_snapshot(pack,entry))]
    return study_presentation(pack["title"],entry)


def cookbook_identity(application, agent_id, prompt, *, session_id=None):
    """Read a uniquely named culinary identity only on an explicit definition."""
    if not isinstance(prompt, str) or len(prompt)>120 or "\n" in prompt:
        return None
    query=" ".join(prompt.strip().casefold().split()).rstrip("?! .")
    target=None
    for prefix in ("what is ", "what's ", "define: ", "define ", "tell me about "):
        if query.startswith(prefix):
            target=query[len(prefix):]
            break
    if target not in CULINARY_IDENTITY_TERMS:
        return None
    pack=_mounted_pack(application,"world-home-cooking")
    if pack is None:
        return None
    key=lambda value:" ".join(value.casefold().split())
    matches=[entry for entry in pack["knowledge"] if not entry["review"]
             and entry["status"]=="cited_reference"
             and target in {key(entry["topic"]),*(key(x) for x in entry["keywords"])}]
    if len(matches)!=1:
        return None
    entry=matches[0]
    context=application.session_references(agent_id,session_id)
    if context is not None:
        context["packs"]=[(pack["title"],_source_snapshot(pack,entry))]
    return study_presentation(pack["title"],entry)


# Explicit complete everyday questions only; no general keyword retrieval.
_PRACTICAL_QUESTIONS = {
    "how to make a campfire": ("practical-home-trail", "Campfire safety"),
    "how do i make a campfire": ("practical-home-trail", "Campfire safety"),
    "how do i build a campfire": ("practical-home-trail", "Campfire safety"),
    "how do i put out a campfire": ("practical-home-trail", "Campfire safety"),
    "how do i clean my house": ("practical-home-trail", "Top-to-bottom housecleaning checklist"),
    "how to clean my house": ("practical-home-trail", "Top-to-bottom housecleaning checklist"),
    "how do i clean my house top to bottom": ("practical-home-trail", "Top-to-bottom housecleaning checklist"),
    "how do i clean my house from top to bottom": ("practical-home-trail", "Top-to-bottom housecleaning checklist"),
    "how to clean a house top to bottom": ("practical-home-trail", "Top-to-bottom housecleaning checklist"),
    "how do i pitch an a-frame tent with sticks": ("practical-home-trail", "Medieval-inspired A-frame shelter"),
    "how to build an a-frame shelter": ("practical-home-trail", "Medieval-inspired A-frame shelter"),
    "how do i use a stove": ("world-home-cooking", "Stovetop safety for beginners"),
    "how to use a stove": ("world-home-cooking", "Stovetop safety for beginners"),
    "how do i put out a grease fire": ("world-home-cooking", "Stovetop safety for beginners"),
    "how do i cook an egg on the stove": ("world-home-cooking", "Stovetop fried eggs"),
    "how do i cook eggs on the stove": ("world-home-cooking", "Stovetop scrambled eggs"),
}

def practical_direct(application, agent_id, prompt, *, session_id=None):
    if not isinstance(prompt, str) or len(prompt)>120 or "\n" in prompt:
        return None
    target = _PRACTICAL_QUESTIONS.get(" ".join(prompt.strip().casefold().split()).rstrip("?! ."))
    if target is None:
        return None
    pack = _mounted_pack(application, target[0])
    if pack is None:
        return PrivateReference("I can't verify that local practical reference right now. I won't guess at safety instructions.")
    matches = [e for e in pack["knowledge"] if not e["review"] and e["topic"] == target[1]
               and e["status"] in {"cited_reference", "recipe_record"}]
    if len(matches) != 1:
        return PrivateReference("I can't verify one matching local practical reference. I won't guess at safety instructions.")
    entry=matches[0]
    context=application.session_references(agent_id,session_id)
    if context is not None:
        context["packs"]=[(pack["title"],_source_snapshot(pack,entry))]
    return study_presentation(pack["title"],entry, presentation={"kind": "recipe" if entry["status"] == "recipe_record" else "reference"})


def history_civics_direct(application, agent_id, prompt, *, session_id=None):
    """Only complete exact reviewed questions can read the pinned original."""
    from . import collective, history_civics_routes
    if not collective.local_owner(application, agent_id):
        return None
    if not isinstance(prompt, str) or len(prompt) > 160 or "\n" in prompt or "\r" in prompt:
        return None
    query = " ".join(prompt.casefold().replace("’", "'").split()).rstrip("?! .")
    ident = history_civics_routes.QUESTIONS.get(query)
    if ident is None:
        return None
    context = application.session_references(agent_id, session_id)
    if context is not None:
        context.pop("packs", None)
        context.pop("viewer_reference_source", None)
    pack = _mounted_pack(application, "history-civics")
    if pack is None:
        return PrivateReference("The verified local history and civics reference is unavailable or disabled. Check Academy; I won't guess.")
    matches = [entry for entry in pack["knowledge"] if not entry["review"] and
               entry["status"] == "cited_reference" and ident in entry["keywords"]]
    if len(matches) != 1:
        return PrivateReference("I couldn't verify one matching local history and civics passage. I won't guess.")
    entry = matches[0]
    if context is not None:
        context["packs"] = [(pack["title"], _source_snapshot(pack, entry))]
    return study_presentation(pack["title"], entry, presentation={"kind": "reference"})


def cookbook_recipe(application, agent_id, dish, *, session_id=None):
    """An explicit culinary request for a uniquely named bundled recipe.

    Ordinary chat never searches this pack, and an owner-installed/custom
    replacement is only available through explicit named study. The fresh
    verified original requires no local install or persistent writes.
    """
    pack = _mounted_pack(application, "world-home-cooking")
    if pack is None:
        return None
    key = lambda value: " ".join(value.casefold().split()).rstrip(".?! ")
    target = key(dish)
    matches = [entry for entry in pack["knowledge"]
               if not entry["review"] and entry["status"] == "recipe_record"
               and target in {key(entry["topic"]), *(key(x) for x in entry["keywords"])}]
    if len(matches) != 1:
        if " in category " not in target:
            return None
        subject, category = target.rsplit(" in category ", 1)
        if not subject or not category:
            return None
        alternatives = [e for e in pack["knowledge"] if not e["review"]
                        and e["status"] == "cited_reference"
                        and key(e["topic"]) == "category " + category]
        if len(alternatives) != 1:
            return None
        entry = alternatives[0]
        context = application.session_references(agent_id, session_id)
        if context is not None:
            context["packs"] = [(pack["title"], _source_snapshot(pack, entry))]
        return PrivateReference(
            "I don't have an exact verified local match for that dish in this category. "
            + entry["text"] + " These are alternatives, not the requested recipe.",
            source_text=entry["source"], presentation={"kind": "reference"})
    context = application.session_references(agent_id, session_id)
    if context is not None:
        context["packs"] = [(pack["title"], _source_snapshot(pack, matches[0]))]
    return study_presentation(pack["title"], matches[0], presentation={"kind": "recipe"})


def handle(application, agent_id, prompt, *, session_id=None):
    """Return a reply if this is a pack command or a request to hear a pack, otherwise None."""
    command = " ".join(prompt.strip().lower().split()).rstrip(".?! ")
    context = application.session_references(agent_id, session_id)
    # Exact explicit recall of a published mounted title uses the existing
    # reader; arbitrary recall terms retain personal-memory behavior.
    if 2<=len(command.split()) and len(command)<=240:
        key = re.sub(r"^recall:\s*","",command)
        originals = [ident for ident, title in ORIGINAL_TITLES.items()
                     if key in (ident, title.casefold())]
        bundled = [ident for ident, (title, _, _) in BUNDLED_PACKS.items()
                   if key in (ident, title.casefold()) and ident not in originals]
        if len(originals) + len(bundled) == 1:
            if originals:
                ident = originals[0]
                section_kind = "sections" if ORIGINAL_BOOKS[ident][4] == "TEXT" else "chapters"
                return _full_book_reader(f"Book: {ident} {section_kind}")
            ident = bundled[0]
            if _present_target(application, ident):
                copies = [pack for _, pack in saved(application) if pack["id"] == ident]
                original = copies[0] if len(copies) == 1 else None
            else:
                original = _mounted_pack(application, ident)
            if original is None or not original["speech"]:
                return PrivateReference("The selected reference pack is unavailable or disabled. Open Academy to check it; I won't guess.",book_selection=False)
            if context is not None:context["book_reader_selection"]=("pack",ident)
            return _speak(context, original, 0)
        if len(originals) + len(bundled) > 1:
            return PrivateReference("More than one reference matches. Select its exact ID in Academy.",book_selection=False)
    if (book_reply := _book_reference_request(application, command, context)) is not None:
        return book_reply
    if agent_id == "mochi-local" and command in ("bundled packs", "show bundled packs"):
        return bundled_list(application)
    if enable := re.fullmatch(r"enable bundled pack ([^:]{1,80})", command):
        from . import collective
        if not collective.local_owner(application, agent_id):
            return "Changing local packs requires authorized local owner access."
        ident = _bundled_id(enable[1])
        if ident is None or _bundled_pack(ident) is None or _present_target(application, ident):
            return "I couldn't enable a verified original without overriding a local copy."
        with _INSTALL_LOCK:
            marker = folder(application) / f".{ident}.disabled"
            if _mount_disabled(application, ident):
                marker.unlink()
                application.clear_session_references("packs", "pack_narration", "viewer_reference_source", "book_title_selection", "book_reader_selection")
        return f"{BUNDLED_PACKS[ident][0]} is available directly from its verified original. No copy installed."
    if bundled := re.fullmatch(r"install bundled pack ([^:]{1,80})", command):
        from . import collective
        if not collective.local_owner(application, agent_id):
            return "Changing local packs requires authorized local owner access."
        return install_bundled(application, bundled[1])
    if re.fullmatch(r"(?:is|would) (?:this|that|the|my|the paleozoic|paleozoic) diet (?:healthy|safe)(?: for me)?", command):
        if context is not None:
            context.pop("packs", None)
        return ("I cannot establish whether a diet is healthy or safe from a food list or an author's account alone. "
                "The amounts, the whole dietary pattern, and individual nutritional needs matter. "
                "I can summarize the local pack's contents, but a personalized assessment needs reliable evidence and qualified dietary or medical advice.")
    if source_request(command):
        other = context.get("viewer_reference_source") if context is not None else None
        if other:
            return PrivateReference(other)
        used = context.get("packs") if context is not None else None
        if not used:
            return "I didn't look anything up in a knowledge pack for my last answer."
        return PrivateReference("These pack entries were looked up for your last question:\n"
                + "\n".join(_origin(application, t, e) for t, e in used)
                + "\nMOCHI has not checked them itself.")
    study = _STUDY.fullmatch(command)
    # Ordinary conversation need not deserialize every installed book before
    # the real routing decision. Keep exactly the existing pack grammar.
    listing = command in ("packs", "knowledge packs", "show packs")
    scoped_next = re.fullmatch(r"next part of ([a-z0-9-]{1,80})", command)
    continuing = command in ("next part", "keep reading", "continue reading") or scoped_next is not None
    # The Academy's selection is not necessarily this session's active
    # narration. Never advance a different reference, implicitly open a new
    # one, or reset a reader merely because a different item is selected.
    if scoped_next and (context is None or "pack_narration" not in context
                        or context["pack_narration"][0] != scoped_next[1]):
        return PrivateReference("The selected pack is not being read in this conversation. Open selected first.")
    info = re.fullmatch(r"pack info (.+)", command)
    removal = re.fullmatch(r"remove pack (.+)", command)
    reviewing = re.fullmatch(r"(?:pack review|review pack)(?: (.+))?", command)
    narration = re.fullmatch(r"(?:(?:can|could) you |please )?(?:tell me about|explain|narrate|read me)"
                             r"(?: the| my)? (.+?)", command)
    if not any((study, listing, continuing, info, removal, reviewing, narration)):
        return None
    packs = saved(application)
    if study:
        name, query = study.groups()
        matches = [p for _, p in packs if name.strip() in _names(p)]
        if context is not None:
            context.pop("packs", None)
        if not matches and (pack_id := _bundled_id(name.strip())) and not _present_target(application, pack_id):
            pack = _mounted_pack(application, pack_id)
            if pack is not None:
                matches = [pack]
        if len(matches) != 1:
            return "I couldn't identify one available study pack. Type 'packs' to list local references."
        found = search(application, query, limit=1, agent_id=agent_id,
                       session_id=session_id, selected_pack=matches[0]["id"], _selected_snapshot=matches[0])
        if not found:
            message = "I don't have a usable matching reference in that named pack. Try a more specific topic."
            if matches[0]["id"] == "world-home-cooking":
                return PrivateReference(message + " Choose an exact dish, section, or its listed alias.")
            return message
        return study_presentation(*found[0])
    if found := info:
        query=found.group(1)
        candidates=[(number,pack) for number,(_,pack) in enumerate(packs,1)]
        ident=_bundled_id(query)
        if ident and not any(p["id"]==ident for _,p in candidates) and not _present_target(application,ident):
            original=_mounted_pack(application, ident)
            if original is not None:
                candidates.append((None,original))
        for number, pack in candidates:
            if query in (str(number), pack["id"], pack["title"].lower()) or (ident and pack["id"]==ident):
                about = pack["about"]
                kinds = {}
                for entry in pack["knowledge"]:
                    kinds[entry["status"]] = kinds.get(entry["status"], 0) + 1
                return "\n".join(
                    [pack["title"]] + [f"{k.replace('_', ' ').capitalize()}: {v}" for k, v in about.items()]
                    + [f"{count} entries: {LABELS[kind]}" for kind, count in kinds.items()]
                    + [f"Held for review: {sum(e['review'] for e in pack['knowledge'])}",
                       f"Retrieval scope: {pack['retrieval_scope']}"])
        return "There's no pack with that name. Type 'packs'."
    if listing:
        ids={p["id"] for _,p in packs}
        lines=[f"- {p['title']} (installed reference)" for _,p in packs]
        lines += [f"- {title} (bundled original; direct study)" for ident,(title,_,_) in BUNDLED_PACKS.items()
                  if ident not in ids and _mounted_pack(application, ident) is not None]
        return "\n".join(lines) if lines else "No local knowledge packs."
    if found := removal:
        from . import collective
        if not collective.local_owner(application, agent_id):
            return "Changing local packs requires authorized local owner access."
        for number, (path, pack) in enumerate(packs, 1):
            if found.group(1) in (str(number), pack["id"], pack["title"].lower()):
                if pack["id"] in BUNDLED_PACKS:
                    _detach_mount(application, pack["id"])
                path.unlink()
                application.clear_session_references("packs", "pack_narration", "viewer_reference_source", "book_title_selection", "book_reader_selection")
                return f"Removed {pack['title']}."
        if (ident := _bundled_id(found.group(1))) and _mounted_pack(application, ident) is not None:
            _detach_mount(application, ident)
            application.clear_session_references("packs", "pack_narration", "viewer_reference_source", "book_title_selection", "book_reader_selection")
            return f"Removed {BUNDLED_PACKS[ident][0]} from active references; original retained."
        return "There's no pack with that name. Type 'packs'."
    if found := reviewing:
        requested=found.group(1)
        ident=_bundled_id(requested) if requested else None
        candidates=[p for _,p in packs]
        installed_ids={p["id"] for p in candidates}
        for bundled_id in BUNDLED_PACKS:
            if (requested is None or ident==bundled_id) and bundled_id not in installed_ids and not _present_target(application,bundled_id):
                original=_mounted_pack(application, bundled_id)
                if original is not None:
                    candidates.append(original)
        selected=[p for p in candidates if requested is None or requested in _names(p) or p["id"]==ident]
        if not selected:
            return "I couldn't identify a verified local pack with that name."
        held=[f"- {p['title']}, {entry['source']}: {entry['text']}" for p in selected for entry in p["knowledge"] if entry["review"]]
        if not held:
            return PrivateReference("Nothing is held back for review in the selected pack(s).")
        limit=15
        extra=f"\nShowing {limit} of {len(held)} held entries; choose one pack to narrow the review." if len(held)>limit else ""
        return PrivateReference(f"Held back, never used in answers ({len(held)}):\n" + "\n".join(held[:limit])+extra)
    if continuing:
        if context is None or "pack_narration" not in context:
            return "No knowledge pack is being read in this conversation. Name the pack to start."
        pack_id, position = context["pack_narration"]
        for _, pack in packs:
            if pack["id"] == pack_id and position + 1 < len(pack["speech"]):
                return _speak(context, pack, position + 1)
        if pack_id in BUNDLED_PACKS and not _present_target(application,pack_id):
            original=_mounted_pack(application, pack_id)
            if original is not None and position+1<len(original["speech"]):
                return _speak(context,original,position+1)
        context.pop("pack_narration", None)
        return "That was the last part."
    if found := narration:
        asked = found.group(1)
        plain = lambda name: re.sub(r"^(?:the|my) ", "", name.lower())
        ident = _bundled_id(asked)
        if ident and not any(p["id"] == ident for _,p in packs) and not _present_target(application,ident):
            original = _mounted_pack(application, ident)
            if original is not None:
                return _speak(context,original,0)
        for _, pack in packs:
            if asked in (pack["title"].lower(), pack["id"]):
                return _speak(context, pack, 0)
            if pack["retrieval_scope"] == "named":
                continue  # only its exact title or ID may start narration
            for position, chunk in enumerate(pack["speech"]):
                if asked in [plain(n) for n in [chunk["title"]] + chunk["keywords"]]:
                    return _speak(context, pack, position)
        if ident:
            return PrivateReference("The selected local reference is unavailable or disabled. Open Academy to check it; I won't guess.",book_selection=False)
    return None


def _speak(context, pack, position):
    if context is not None:
        context["pack_narration"] = (pack["id"], position)
        context["book_reader_selection"] = ("pack",pack["id"])
    more = "\n(Say 'next part' to go on.)" if context is not None and position + 1 < len(pack["speech"]) else ""
    text = pack["speech"][position]["text"] + more
    return PrivateReference(text) if pack["retrieval_scope"] == "named" else text
