"""Chat access to MOCHI's existing objective proposals and lesson suggestions.

An objective is a statement of purpose. It never grants permission to act.
Nothing here reads the model's replies: only what the user types changes anything.
"""
import re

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


def suggestions(application, agent_id):
    """Lessons the model suggested. They are untrusted and never used."""
    store = application.runtime.approved_lesson_store
    if store is None:
        return []
    return [item for item in store.list(status="pending_review") if item.get("proposed_by") == agent_id]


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
    if command in ("suggestions", "lesson suggestions", "show suggestions"):
        found = suggestions(application, agent_id)
        if not found:
            return "I have no lesson suggestions."
        lines = [f"- {' '.join(item['lesson'].split())[:300]}" for item in found[-5:]]
        return (f"Lessons the model suggested ({len(found)} waiting). I don't use these.\n" + "\n".join(lines)
                + "\nIf one is right, teach it in your own words: Teach: question = answer")
    return None
