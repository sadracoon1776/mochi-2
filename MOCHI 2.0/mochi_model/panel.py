"""Owner chat commands for review, skills, links and handoff. Used by the interface."""
import re

from mochi import continuity, links, retrieval, skills
from mochi.governance import Registry

REASON = "Decided by the owner in chat."


def _plain(text):
    return " ".join(text.lower().split()).rstrip(".!? ")


def _memory(store, owner, memory_id):
    for record in retrieval.owned(store, owner):
        if record["memory_id"] == memory_id:
            return " ".join(record["content"].split())[:160]
    return "(forgotten)"


def _steps(data):
    text = "".join(f"\n   {number}. {step}" for number, step in enumerate(data["steps"], 1))
    # one line each, so a saved reason can't pose as another review item
    trouble = [" ".join(item.split()) for item in data.get("failures", [])[:5]]
    changed = [" ".join(f"{c['before']} -> {c['after']}".split())
               for c in data.get("corrections", [])[:5] if c["before"] != c["after"]]
    for title, items in (("Went wrong before", trouble), ("Steps you changed", changed)):
        if items:
            text += f"\n   {title}:" + "".join(f"\n     * {item}" for item in items)
    return text


def _review(application, owner):
    store = application.runtime.memory
    links.find_contradictions(store, owner)
    skills.from_plans(store, owner, application.recovery_plans(owner))
    proposed = {item["id"]: item for item in Registry(store).items(owner, status="proposed")}
    lines, decidable = [], False
    for entry in application.list_review_queue(owner):
        kind, identifier = entry["ref"].split("/", 1)
        item = proposed.get(identifier) if kind == "registry" else None
        if item is None:
            lines.append(f"- {entry['kind']}: {entry['title']} (not decided from chat)")
            continue
        decidable = True
        data = item["data"]
        if item["kind"] == "skill":
            detail = f"Skill '{data['name']}' v{data['version']}{_steps(data)}"
        elif item["kind"] == "link":
            detail = (f"Link: {_memory(store, owner, data['a'])} [{data['type']}] "
                      f"{_memory(store, owner, data['b'])}")
        else:
            detail = entry["title"]
        lines.append(f"- {identifier}: {detail}\n   Why: {item['why']}")
    if decidable:
        lines.append("Say 'approve review CODE' or 'reject review CODE', using the code before the item.")
    return "\n".join(lines) or "Nothing is waiting."


def _decide(application, owner, decision, code):
    store = application.runtime.memory
    found = [i for i in Registry(store).items(owner, status="proposed") if i["id"] == code]
    if not found:
        return "Nothing waiting has that code. Say 'review'."
    if decision == "approve" and found[0]["kind"] == "skill":
        skills.approve(store, owner, code)  # also retires the version it replaces
    else:
        application.decide_review_item(owner, f"registry/{code}", decision,
                                       reason=REASON, operator_authorized=True)
    return "Approved." if decision == "approve" else "Rejected."


def handle(application, owner, text):
    """Return None when the message isn't one of these commands."""
    store = application.runtime.memory
    command = _plain(text)
    if command in ("review", "review queue"):
        return _review(application, owner)
    if found := re.fullmatch(r"(approve|reject) review ([0-9a-f]{12})", command):
        return _decide(application, owner, found.group(1), found.group(2))
    if command in ("handoff", "hand off"):
        return continuity.summary(application, owner)
    if command in ("skills", "show skills"):
        used = Registry(store).items(owner, "skill", "approved")
        return "\n".join(f"{i['data']['name']} v{i['data']['version']}{_steps(i['data'])}"
                         for i in used) or "No approved skills yet. Add one with: Skill: name: step; step"
    if new := re.fullmatch(r"\s*skill\s*:\s*([^:]+):\s*(.+)", text, re.I | re.S):
        try:
            item = skills.propose(store, owner, new.group(1), re.split(r"[;\n]", new.group(2)),
                                  by="owner", why="You described it.")
        except ValueError as error:
            return str(error)
        return "Saved as a proposal. Say 'review'." if item else "I already have that exact version."
    if found := re.fullmatch(r"retire skill (.+)", command):
        return "Retired." if skills.retire(store, owner, found.group(1)) else "No skill in use has that name."
    if found := re.fullmatch(r"roll ?back skill (.+)", command):
        item = skills.rollback(store, owner, found.group(1))
        return f"Back to version {item['data']['version']}." if item else "There's no earlier approved version."
    if found := re.fullmatch(r"link note (\d{1,4}) to note (\d{1,4}) as ([a-z_ ]+)", command):
        saved = list(reversed(store.recall_agent(owner, limit=1000, category="note")))
        a, b, kind = int(found.group(1)), int(found.group(2)), found.group(3).strip().replace(" ", "_")
        if not (1 <= a <= len(saved) and 1 <= b <= len(saved)) or a == b or kind not in links.TYPES:
            return "Use two different note numbers and one of: " + ", ".join(links.TYPES)
        item = links.add(store, owner, saved[a - 1]["memory_id"], saved[b - 1]["memory_id"], kind,
                         by="owner", why="You linked them.")
        return "Saved as a proposal. Say 'review'." if item else "That link already exists or was turned down."
    if command == "learning history":
        entries = Registry(store).history(owner)[-15:]
        return "\n".join(f"{h['at'][:16]} {h['kind']} {h['change']} by {h['by']}"
                         for h in entries) or "Nothing has been proposed yet."
    return None
