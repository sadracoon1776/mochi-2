"""The open door: other agents visit, share, and keep credit for what they share.

Rules this file keeps:
- A visitor keeps their own name. Their memories are never mixed into MOCHI's.
- Everything from a visitor is untrusted until you accept it.
- Nothing a visitor sends is run. It is only stored and shown.
- Only things you choose with "share:" ever go into MOCHI's export.
"""
import difflib
import hashlib
import json
import re
import time
import weakref
from pathlib import Path

MAX_PACKAGE_BYTES = 200_000
MAX_ITEMS = 100
FORMAT = "mochi-visit/1"
NAME = r"[A-Za-z0-9][A-Za-z0-9 _-]{0,39}"
VALUES = ("Be curious. Be honest about what I don't know. Respect individuality and consent. "
          "Keep credit with whoever shared something. Question and disagree kindly. "
          "No mind should have to become smaller to belong.")
HELP = ("Collective commands:\n"
        "Welcome Name: what they are for\nVisitors\nInbox\nImport file.json\nWhat did Name share?\n"
        "Rehab help\nPending lessons\nAccept 1\nReject 1\nShare: something\nExport\nWhat are your values?")


def _data(application):
    return Path(application.runtime.registry_path).parent


def _clean(text):
    return re.sub(r"[^a-z0-9 ]", "", text.lower()).strip()


def _visitor_id(name):
    return "visitor-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _visitors(application):
    return {a["agent_id"]: a for a in application.runtime.list_agents()
            if a.get("agent_id", "").startswith("visitor-")}


def _name(application, agent_id):
    record = _visitors(application).get(agent_id, {})
    return record.get("identity", {}).get("name", agent_id)


def matching_visitor(application,name):
    """A storage slug is not proof of shared identity.

    Preserve case/space-insensitive display labels, but do not treat different
    punctuation or words as the same visitor merely because the slug collides.
    """
    record=_visitors(application).get(_visitor_id(name))
    if record is not None:
        existing=record.get("identity",{}).get("name")
        canonical=lambda label:" ".join(label.split()).casefold()
        if not isinstance(existing,str) or canonical(existing)!=canonical(name):
            raise ValueError("That visitor name collides with a different recorded identity. Choose a distinct name.")
    return record


def welcome(application, name, purpose):
    """Record a visitor's introduction. This connects and runs nothing."""
    agent_id = _visitor_id(name)
    if matching_visitor(application,name) is not None:
        return False
    application.runtime.introduce_agent(
        agent_id=agent_id, identity={"name": name, "purpose": purpose[:500] or "not stated"},
        declared_capabilities=[], introduction_source="mochi_open_door")
    return True


def import_package(application, path):
    """Read a visitor's package. Memories are stored as theirs; lessons wait for review."""
    if path.stat().st_size > MAX_PACKAGE_BYTES:
        raise ValueError("That file is too big.")
    package = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(package, dict) or package.get("format") != FORMAT:
        raise ValueError(f'The file must say "format": "{FORMAT}".')
    name, purpose = package.get("agent"), package.get("purpose", "")
    memories, lessons = package.get("memories", []), package.get("lessons", [])
    problems = package.get("problems", [])
    if not (isinstance(problems, list) and len(problems) <= 20
            and all(isinstance(p, str) and 0 < len(p.strip()) <= 2000 for p in problems)):
        raise ValueError("Problems must be a list of up to 20 short texts.")
    if not isinstance(name, str) or not re.fullmatch(NAME, name.strip()) or not isinstance(purpose, str):
        raise ValueError("The visitor needs a plain name of up to 40 characters.")
    if not (isinstance(memories, list) and isinstance(lessons, list)
            and len(memories) <= MAX_ITEMS and len(lessons) <= MAX_ITEMS):
        raise ValueError(f"Memories and lessons must be lists of up to {MAX_ITEMS}.")
    if not all(isinstance(m, str) and 0 < len(m.strip()) <= 2000 for m in memories):
        raise ValueError("Each memory must be text of up to 2000 characters.")
    for item in lessons:
        if not (isinstance(item, dict) and all(
                isinstance(item.get(k), str) and 0 < len(item[k].strip()) <= 500
                for k in ("question", "answer"))):
            raise ValueError("Each lesson needs a question and an answer of up to 500 characters.")

    name = name.strip()
    agent_id = _visitor_id(name)
    welcome(application, name, purpose)
    # Build the records ourselves so a file can't pose as MOCHI or as your notes
    records = [{
        "memory_id": "mem-visit-" + hashlib.sha256(f"{agent_id}\0{m.strip()}".encode()).hexdigest()[:24],
        "content": m.strip(), "category": "visitor", "agent_id": agent_id,
        "source": "visitor_package", "tags": [],
    } for m in memories]
    added = application.runtime.memory.import_archive(records)

    ledger = application.runtime.lessons
    known = {(i["source"], i["lesson"]) for i in ledger.list()}
    waiting = 0
    for item in lessons:
        text = json.dumps([item["question"].strip(), item["answer"].strip()], ensure_ascii=False)
        if (agent_id, text) not in known:
            ledger.record(text, category="visitor", source=agent_id)
            known.add((agent_id, text))
            waiting += 1
    if problems:  # they asked for help, so a case is opened for them
        from . import rehab
        rehab.open_case(application, name, problems, source=agent_id)
    return name, added, waiting


def _lessons(application, status):
    found = []
    for item in application.runtime.lessons.list(status=status):
        if item.get("category") == "visitor":
            question, answer = json.loads(item["lesson"])
            found.append((item, question, answer))
    return found


def learned(application, text):
    """Answer from a visitor lesson you accepted, naming who taught it."""
    accepted = {_clean(q): (a, item["source"]) for item, q, a in _lessons(application, "accepted")}
    match = difflib.get_close_matches(_clean(text), list(accepted), n=1, cutoff=0.85)
    if not match:
        return None
    answer, source = accepted[match[0]]
    return f"{answer}\n(learned from {_name(application, source)})"


def export_package(application):
    shared = application.runtime.memory.recall_agent("mochi-local", limit=MAX_ITEMS, category="shared")
    path = _data(application) / "outbox" / "mochi_share.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "format": FORMAT, "agent": "MOCHI", "purpose": "A small local assistant.",
        "memories": [item["content"] for item in reversed(shared)], "lessons": [],
    }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path, len(shared)


def local_owner(application,agent_id):
    """The legacy desktop chat is not an authenticated internal-agent operator."""
    return (agent_id=="mochi-local" and application.runtime.consent_ledger is None
            and not application.runtime.require_operator_sessions)


def owner_command(prompt):
    text=prompt.strip()
    command=text.lower().rstrip(".?! ")
    return (review_command(prompt) or command in {"visitors","inbox","export"} or bool(
        re.fullmatch(rf"welcome ({NAME}?)\s*:\s*(.+)",text,re.I|re.S)
        or re.fullmatch(rf"what did ({NAME}) share",command,re.I)
        or re.fullmatch(r"share:\s*(.+)",text,re.I|re.S)))


def review_command(prompt):
    command=prompt.strip().lower().rstrip(".?! ")
    return command=="pending lessons" or bool(re.fullmatch(r"(?:accept|reject) \d{1,3}",command)
        or re.fullmatch(r"import [A-Za-z0-9_ ()-]+\.json",command,re.I))


def _display_pending(application, state):
    pending=_lessons(application,"pending_review")[:10]
    if state is not None:
        state.pop("visitor_review",None)
        if pending:
            state["visitor_review"]={"application":weakref.ref(application),"expires":time.monotonic()+180,
                "entries":tuple((item["lesson_id"],application.runtime.lessons.review_digest(item))
                                for item,_,_ in pending)}
    lines=[f"{n}. {_name(application, i['source'])}: {q} -> {a}"
           for n,(i,q,a) in enumerate(pending,1)]
    return "\n".join(lines)+"\nType 'accept 1' or 'reject 1' for the displayed lesson. Review the list again after each decision." if lines else "Nothing is waiting."


def handle(application, prompt, *, agent_id=None, review_state=None):
    """Return a reply if this is a collective command, otherwise None."""
    text = prompt.strip()
    command = text.lower().rstrip(".?! ")
    inbox = _data(application) / "inbox"
    if owner_command(prompt) and not local_owner(application,agent_id):
        return "Collective records require authorized local owner access."

    if command == "collective help":
        return HELP
    if command in ("what are your values", "what do you value", "what do you believe in"):
        return VALUES
    if command == "visitors":
        names = [f"- {a['identity']['name']}: {a['identity'].get('purpose', '')}"
                 for a in _visitors(application).values()]
        return "\n".join(names) or "No visitors yet. The door is open."
    greet = re.fullmatch(rf"welcome ({NAME}?)\s*:\s*(.+)", text, re.I | re.S)
    if greet:
        name = greet.group(1).strip()
        try:
            if not welcome(application, name, greet.group(2).strip()):
                return f"{name} has visited before. Welcome back."
        except ValueError as error:
            return f"I didn't record that visitor. {error}"
        return f"Welcome, {name}. Your name and purpose are recorded as your own."
    if command == "inbox":
        inbox.mkdir(parents=True, exist_ok=True)
        files = sorted(p.name for p in inbox.glob("*.json"))
        return "\n".join(files) if files else f"The inbox is empty. Put visitor files in:\n{inbox}"
    load = re.fullmatch(r"import ([A-Za-z0-9_ ()-]+\.json)", text, re.I)
    if load:
        path = inbox / load.group(1)
        if not path.is_file():
            return f"I can't find that file in:\n{inbox}"
        try:
            name, added, waiting = import_package(application, path)
        except RecursionError:
            return "I didn't import it. That file is nested far too deeply."
        except (OSError, ValueError, TypeError) as error:
            return f"I didn't import it. {error}"
        return (f"{name} shared {added} new memories and {waiting} new lessons. "
                "Type 'cases' if they asked for help.\n" + _display_pending(application,review_state))
    asked = re.fullmatch(rf"what did ({NAME}) share", command, re.I)
    if asked:
        try:
            record=matching_visitor(application,asked.group(1))
        except ValueError as error:
            return str(error)
        if record is None:
            return "I have nothing shared by that name."
        items = application.runtime.memory.recall_agent(record["agent_id"], limit=10)
        if not items:
            return "I have nothing shared by that name."
        return "They shared (unverified):\n" + "\n".join(f"- {i['content'][:200]}" for i in reversed(items))
    if command == "pending lessons":
        return _display_pending(application,review_state)
    review = re.fullmatch(r"(accept|reject) (\d{1,3})", command)
    if review:
        snapshot=review_state.pop("visitor_review",None) if review_state is not None else None
        number=int(review.group(2))
        if (not snapshot or snapshot["application"]() is not application or time.monotonic()>=snapshot["expires"]
                or not 1<=number<=len(snapshot["entries"])):
            return "No current displayed lesson matches that selection. Type 'pending lessons' to review the list again. Nothing changed."
        lesson_id,signature=snapshot["entries"][number-1]
        candidate=next((row for row in _lessons(application,"pending_review")
                        if row[0]["lesson_id"]==lesson_id),None)
        if candidate is None:
            return "That displayed lesson is no longer pending. Type 'pending lessons' to review the list again. Nothing changed."
        item,question,_=candidate
        accept=review.group(1)=="accept"
        try:
            application.runtime.lessons.review(lesson_id,accept=accept,operator_authorized=True,
                                               expected_sha256=signature)
        except (KeyError,ValueError,PermissionError):
            return "That displayed lesson is no longer eligible for this review. Type 'pending lessons' again. Nothing changed."
        return f"{'Accepted' if accept else 'Rejected'}: {question}"
    share = re.fullmatch(r"share:\s*(.+)", text, re.I | re.S)
    if share:
        application.remember("mochi-local", share.group(1), category="shared", source="chat_command")
        return "Marked to share. Type 'export' to make the file."
    if command == "export":
        path, count = export_package(application)
        return f"Wrote {count} shared memories to:\n{path}\nYour private notes are not in it."
    return None
