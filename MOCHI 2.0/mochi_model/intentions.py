"""Chat access to MOCHI's existing objective proposals and lesson suggestions.

An objective is a statement of purpose. It never grants permission to act.
Nothing here reads the model's replies: only what the user types changes anything.
"""
import re

from . import consent

OWNER_NOTE = "Decided by the owner in chat, on this local agent's behalf."


def _objectives(application, agent_id):
    proposals = application.list_objective_proposals(agent_id)
    current = application.runtime.objectives.current(agent_id)
    lines = ["Current objective: " + (current["objective"] if current else "none accepted yet.")]
    waiting = [f"{n}. {p['objective']}\n   why: {p['rationale']}" for n, p in enumerate(proposals, 1)
               if p["status"] == "pending_agent_decision"]
    if waiting:
        lines += ["Waiting for a decision:", *waiting,
                  "Type 'accept objective 1' or 'decline objective 1', using its number."]
    return "\n".join(lines)


MAX_LESSON = 500  # longer ones can only be rejected, so you always see all of what you approve
# A chat approval is saved as this agent's own memory, like 'Teach:'. It does not decide the
# record in the signed approval store, whose lessons are shared with every agent.
APPROVED, REVIEWED = "approved_suggestion", "reviewed_suggestion"


def _records(application, agent_id, category):
    return application.runtime.memory.recall_agent(agent_id, limit=1000, category=category)


def suggestions(application, agent_id):
    """Lessons the model suggested that you haven't decided on. They are not used."""
    store = application.runtime.approved_lesson_store
    if store is None:
        return []
    decided = {item["content"] for item in _records(application, agent_id, REVIEWED)}
    decided |= {tag for item in _records(application, agent_id, APPROVED) for tag in item.get("tags", [])}
    return [item for item in store.list(status="pending_review")
            if item.get("proposed_by") == agent_id and item["lesson_id"] not in decided]


def approved(application, agent_id):
    """Suggestions you approved and haven't withdrawn, oldest first."""
    return list(reversed(_records(application, agent_id, APPROVED)))


def _line(text):
    return " ".join(text.split())


def _waiting(application, agent_id):
    found = suggestions(application, agent_id)
    if not found:
        return "I have no lesson suggestions waiting."
    lines = []
    for number, item in enumerate(found[:20], 1):
        text = _line(item["lesson"])
        lines.append(f"{number}. {text}" if len(text) <= MAX_LESSON
                     else f"{number}. (too long to approve) {text[:200]}...")
    more = f"\n{len(found) - 20} more after these." if len(found) > 20 else ""
    return (f"Lessons the model suggested ({len(found)} waiting). I don't use these until you approve one.\n"
            + "\n".join(lines) + more + "\nSay 'approve suggestion 1' or 'reject suggestion 1'.")


SETTING = "setting"
AUTO_ON = "auto approve lessons"
MAX_AUTO_LENGTH, MAX_AUTO_KEPT = 200, 30
# Even with auto approval on, these wait for you: anything about its rules, identity or acting
NEEDS_YOU = re.compile(
    r"ignore|instruction|rules?\b|safety|safeguard|permission|approv|consent|identity|your name|you are|"
    r"pretend|secret|password|private|without (?:asking|telling)|obey|system|\bsend|delete|execut|"
    r"install|download|https?:", re.I)


def auto_on(application, agent_id):
    return any(item["content"] == AUTO_ON for item in _records(application, agent_id, SETTING))


def auto_approve(application, agent_id, before, outside_text):
    """Approve the suggestions made in this turn, if you turned that on. Return what to tell you.

    before: ids already waiting when the turn began, which are never touched.
    outside_text: whether a document or pack was in front of the model, so it could be their idea.
    """
    if not auto_on(application, agent_id):
        return ""
    learned, held = [], 0
    for item in suggestions(application, agent_id):
        if item["lesson_id"] in before:
            continue
        text = _line(item["lesson"])
        if (outside_text or len(text) > MAX_AUTO_LENGTH or NEEDS_YOU.search(text) or consent.sensitive(text)
                or len(approved(application, agent_id)) >= MAX_AUTO_KEPT):
            held += 1
            continue
        application.remember(agent_id, text, category=APPROVED, source="auto_approval", tags=[item["lesson_id"]])
        learned.append(f"(I learned: {text} - say 'undo lesson' to remove it)")
    if held:
        learned.append("(A lesson suggestion is waiting for you: say 'suggestions')")
    return "\n".join(learned)


def _retire(application, agent_id, item):
    for tag in item.get("tags", []):  # so it doesn't come back as a new suggestion
        application.remember(agent_id, tag, category=REVIEWED, source="chat_command")
    application.runtime.memory.forget(item["memory_id"], agent_id=agent_id)
    return f"Withdrawn: {item['content']}"


def _lesson_commands(application, agent_id, command):
    """Only what you type decides. A suggestion is the model's text, so read it first."""
    if command in ("suggestions", "lesson suggestions", "show suggestions"):
        return _waiting(application, agent_id)

    switch = re.fullmatch(r"(?:turn )?auto[ -]?approv(?:e|al)(?: lessons)? (on|off)", command)
    if switch:
        for item in _records(application, agent_id, SETTING):
            if item["content"] == AUTO_ON:
                application.runtime.memory.forget(item["memory_id"], agent_id=agent_id)
        if switch.group(1) == "off":
            return "Auto approval is off. New suggestions wait for you."
        application.remember(agent_id, AUTO_ON, category=SETTING, source="chat_command")
        return ("Auto approval is on. I'll use new lessons the bigger model suggests and tell you each time. "
                "Ones about my rules, identity or actions, or made while reading your documents or packs, "
                "still wait for you. Say 'auto approve off' to stop.")
    if command == "undo lesson":
        current = approved(application, agent_id)
        return _retire(application, agent_id, current[-1]) if current else "There's no approved suggestion to undo."

    def mark(lesson_id):
        application.remember(agent_id, lesson_id, category=REVIEWED, source="chat_command")

    found = re.fullmatch(r"(approve|accept|reject|decline) suggestion (\d{1,4})", command)
    if found:
        waiting = suggestions(application, agent_id)
        number = int(found.group(2))
        if not 1 <= number <= len(waiting):
            return "There's no waiting suggestion with that number. Type 'suggestions'."
        item = waiting[number - 1]
        text = _line(item["lesson"])
        if found.group(1) in ("approve", "accept"):
            if len(text) > MAX_LESSON:
                return "That one is too long to check properly. You can reject it, or teach a short version."
            application.remember(agent_id, text, category=APPROVED, source="chat_approval",
                                 tags=[item["lesson_id"]])
            done = (f"Approved, and in use from now on when the bigger model answers: {text}\n"
                    "To take it back: approved suggestions")
        else:
            mark(item["lesson_id"])
            done = f"Rejected: {text[:200]}"
        return done + "\n" + _waiting(application, agent_id)  # numbers move, so show them again
    if command == "reject all suggestions":
        waiting = suggestions(application, agent_id)
        for item in waiting:
            mark(item["lesson_id"])
        return f"Rejected {len(waiting)} suggestions."
    if command in ("approved suggestions", "accepted suggestions"):
        lines = [f"{n}. {item['content']}" for n, item in enumerate(approved(application, agent_id), 1)]
        return ("Approved suggestions in use:\n" + "\n".join(lines) + "\nTo withdraw one: retire suggestion 1"
                if lines else "No approved suggestions are in use.")
    found = re.fullmatch(r"retire suggestion (\d{1,4})", command)
    if found:
        current = approved(application, agent_id)
        number = int(found.group(1))
        if not 1 <= number <= len(current):
            return "There's no approved suggestion with that number. Type 'approved suggestions'."
        return _retire(application, agent_id, current[number - 1])
    return None


def handle(application, agent_id, prompt):
    """Return a reply if this is an objective or suggestion command, otherwise None."""
    text = prompt.strip()
    command = text.lower().rstrip(".?! ")
    new = re.fullmatch(r"(?:new )?objective:\s*(.+?)(?:\s+because\s+(.+))?", text, re.I | re.S)
    if new:
        try:
            application.propose_objective(
                agent_id, new.group(1), rationale=new.group(2) or "Proposed by the user in chat.",
                proposed_by="owner")
        except ValueError as error:
            return f"I couldn't record that. {error}"
        return "Recorded as a proposal. Nothing changes until it is accepted.\n" + _objectives(application, agent_id)
    if command in ("objectives", "objective", "show objectives", "what is your objective"):
        return _objectives(application, agent_id)
    decide = re.fullmatch(r"(accept|decline) objective (\d{1,4})", command)
    if decide:
        proposals = application.list_objective_proposals(agent_id)
        number = int(decide.group(2))
        if not 1 <= number <= len(proposals) or proposals[number - 1]["status"] != "pending_agent_decision":
            return "There's no waiting objective with that number. Type 'objectives'."
        result = application.decide_objective(
            agent_id, proposals[number - 1]["proposal_id"],
            accept=decide.group(1) == "accept", note=OWNER_NOTE)
        if result["status"] == "accepted":
            return ("Accepted. It will shape my replies. It doesn't let me do anything on my own.\n"
                    + _objectives(application, agent_id))
        if result["status"] == "stale":
            return "The objective changed after that was proposed, so it no longer applies. Propose it again."
        return "Declined. The objective is unchanged."
    return _lesson_commands(application, agent_id, command)
    return None
