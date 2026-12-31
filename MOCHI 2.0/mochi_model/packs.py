"""Knowledge packs: labelled facts MOCHI can look up and read out.

A pack is a .zip holding manifest.json, knowledge.jsonl and speech_chunks.jsonl.
It is reference data only. Nothing in it changes MOCHI's identity or values, gives
it instructions, or counts as proven: every entry keeps its source and status, and
entries marked for review are never used in answers.
"""
import io
import json
import re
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


def saved(application):
    """Installed packs, oldest first. An unreadable one is skipped."""
    found = []
    for path in sorted(folder(application).glob("*.json"), key=lambda p: p.stat().st_mtime):
        try:
            pack = json.loads(path.read_text(encoding="utf-8"))
            found.append((path, {"id": str(pack["id"]), "title": str(pack["title"]),
                                 "knowledge": list(pack["knowledge"]), "speech": list(pack["speech"]),
                                 "about": dict(pack.get("about", {})),
                                 "retrieval_scope": _scope(pack.get("retrieval_scope", "general")),
                                 "aliases": _aliases(pack.get("aliases", []))}))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def _lines(bundle, name):
    info = bundle.getinfo(name)
    if info.file_size > MAX_FILE_BYTES:
        raise ValueError(f"{name} is too big.")
    rows = [json.loads(line) for line in bundle.read(name).decode("utf-8-sig").splitlines() if line.strip()]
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


def install(application, raw):
    """Check a pack and keep a clean copy of it. Returns what to tell the user."""
    if not raw or len(raw) > MAX_PACK_BYTES:
        raise ValueError("A knowledge pack must be under 5 MB and not empty.")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as bundle:
            info = bundle.getinfo("manifest.json")
            if info.file_size > MAX_FILE_BYTES:
                raise ValueError("manifest.json is too big.")
            manifest = json.loads(bundle.read("manifest.json").decode("utf-8-sig"))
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
            if scope == "named" or any(p["retrieval_scope"] == "named" for _, p in saved(application)):
                proposed = _names({"id": pack_id, "title": title, "aliases": aliases})
                for _, existing in saved(application):
                    if existing["id"] != pack_id and proposed & _names(existing):
                        raise ValueError("Study pack name or alias overlaps an installed pack.")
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
    folder(application).mkdir(parents=True, exist_ok=True)
    target = folder(application) / f"{pack_id}.json"
    before = next((p["about"].get("version", "1") for path, p in saved(application) if path == target), None)
    temporary = target.with_suffix(".tmp")  # so a failed write can't damage the copy you have
    temporary.write_text(json.dumps(
        {"id": pack_id, "title": title, "about": about, "knowledge": knowledge, "speech": speech,
         "retrieval_scope": scope, "aliases": aliases},
        ensure_ascii=False, indent=1), encoding="utf-8")
    temporary.replace(target)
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


def search(application, message, limit=3, agent_id=None, *, session_id=None, selected_pack=None):
    """(pack title, entry) pairs that bear on the message, best first. Never review entries."""
    context = application.session_references(agent_id, session_id) if agent_id else None
    wanted = documents._words(message) - EVERYDAY
    if not wanted:
        if context is not None:
            context.pop("packs", None)
        return []
    scored = []
    for _, pack in saved(application):
        if selected_pack is None and pack["retrieval_scope"] == "named":
            continue
        if selected_pack is not None and pack["id"] != selected_pack:
            continue
        for entry in pack["knowledge"]:
            if entry["review"]:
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
            score = 2 * len(overlap) + len(wanted & documents._words(entry["text"]))
            if score >= 2:  # one passing word is not enough to bring a book into the talk
                scored.append((score, pack["title"], entry))
    scored.sort(key=lambda item: item[0], reverse=True)
    if scored and selected_pack is None and CURE.search(message):
        # A question about curing something gets the author's own "what it did and didn't do" first
        scored = [(0, pack["title"], e) for _, pack in saved(application) for e in pack["knowledge"]
                  if pack["retrieval_scope"] != "named" and e["status"] == "author_account" and not e["review"] and re.search(r"\bcure\b", e["text"])
                  and pack["title"] == scored[0][1]][-1:] + scored
    found = [(title, entry) for _, title, entry in scored[:limit]]
    if context is not None:
        context["packs"] = found
    return found


def _origin(application, title, entry):
    """Where one entry came from, entry details first, then the pack's."""
    pack = next((p for _, p in saved(application) if p["title"] == title), {"about": {}})
    about = {**pack["about"], **entry.get("about", {})}
    lines = [f"- {title} (version {about.get('version', '?')}), {entry['source']}",
             f"  Kind: {LABELS[entry['status']]}"]
    for key, label in (("author", "Author"), ("origin", "Original source"), ("date", "Date"),
                       ("checked_by", "Checked, according to the pack"), ("confidence", "Confidence, per the pack")):
        if about.get(key):
            lines.append(f"  {label}: {about[key]}")
    return "\n".join(lines)


def describe(title, entry):
    return f"[{title}, {entry['source']}; {LABELS[entry['status']]}] {entry['text']}"


def handle(application, agent_id, prompt, *, session_id=None):
    """Return a reply if this is a pack command or a request to hear a pack, otherwise None."""
    command = " ".join(prompt.strip().lower().split()).rstrip(".?! ")
    packs = saved(application)
    context = application.session_references(agent_id, session_id)
    if re.fullmatch(r"(?:is|would) (?:this|that|the|my|the paleozoic|paleozoic) diet (?:healthy|safe)(?: for me)?", command):
        if context is not None:
            context.pop("packs", None)
        return ("I cannot establish whether a diet is healthy or safe from a food list or an author's account alone. "
                "The amounts, the whole dietary pattern, and individual nutritional needs matter. "
                "I can summarize the local pack's contents, but a personalized assessment needs reliable evidence and qualified dietary or medical advice.")
    if command in ("where did that come from", "what is your source", "what's your source",
                   "source for that", "sources for that", "how do you know that"):
        used = context.get("packs") if context is not None else None
        if not used:
            return "I didn't look anything up in a knowledge pack for my last answer."
        return ("These pack entries were looked up for your last question:\n"
                + "\n".join(_origin(application, t, e) for t, e in used)
                + "\nMOCHI has not checked them itself.")
    study = _STUDY.fullmatch(command)
    if study:
        name, query = study.groups()
        matches = [p for _, p in packs if p["retrieval_scope"] == "named" and name.strip() in _names(p)]
        if context is not None:
            context.pop("packs", None)
        if len(matches) != 1:
            return "I couldn't identify one named study pack. Type 'packs' to list installed packs."
        found = search(application, query, limit=1, agent_id=agent_id,
                       session_id=session_id, selected_pack=matches[0]["id"])
        if not found:
            return "I don't have a usable matching reference in that named pack. Try a more specific topic."
        return describe(*found[0])
    found = re.fullmatch(r"pack info (.+)", command)
    if found:
        for number, (_, pack) in enumerate(packs, 1):
            if found.group(1) in (str(number), pack["id"], pack["title"].lower()):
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
    if command in ("packs", "knowledge packs", "show packs"):
        return "\n".join(f"{n}. {p['title']}" for n, (_, p) in enumerate(packs, 1)) \
            or "No knowledge packs yet. Use the Add document button and choose a pack's .zip file."
    found = re.fullmatch(r"remove pack (.+)", command)
    if found:
        for number, (path, pack) in enumerate(packs, 1):
            if found.group(1) in (str(number), pack["id"], pack["title"].lower()):
                path.unlink()
                application.clear_session_references("packs", "pack_narration")
                return f"Removed {pack['title']}."
        return "There's no pack with that name. Type 'packs'."
    found = re.fullmatch(r"(?:pack review|review pack)(?: (.+))?", command)
    if found:
        held = [f"- {e['source']}: {e['text']}" for _, p in packs for e in p["knowledge"]
                if e["review"] and found.group(1) in (None, p["id"], p["title"].lower())]
        return "Held back, never used in answers:\n" + "\n".join(held) if held else "Nothing is held back."
    if command in ("next part", "keep reading", "continue reading"):
        if context is None or "pack_narration" not in context:
            return "No knowledge pack is being read in this conversation. Name the pack to start."
        pack_id, position = context["pack_narration"]
        for _, pack in packs:
            if pack["id"] == pack_id and position + 1 < len(pack["speech"]):
                return _speak(context, pack, position + 1)
        context.pop("pack_narration", None)
        return "That was the last part."
    found = re.fullmatch(r"(?:(?:can|could) you |please )?(?:tell me about|explain|narrate|read me)"
                         r"(?: the| my)? (.+?)", command)
    if found:
        asked = found.group(1)
        plain = lambda name: re.sub(r"^(?:the|my) ", "", name.lower())
        for _, pack in packs:
            if asked in (pack["title"].lower(), pack["id"]):
                return _speak(context, pack, 0)
            if pack["retrieval_scope"] == "named":
                continue  # only its exact title or ID may start narration
            for position, chunk in enumerate(pack["speech"]):
                if asked in [plain(n) for n in [chunk["title"]] + chunk["keywords"]]:
                    return _speak(context, pack, position)
    return None


def _speak(context, pack, position):
    if context is not None:
        context["pack_narration"] = (pack["id"], position)
    more = "\n(Say 'next part' to go on.)" if context is not None and position + 1 < len(pack["speech"]) else ""
    return pack["speech"][position]["text"] + more
