"""Standing requests you type, such as "from now on keep answers short".

They guide how the bigger model replies. They can't change who MOCHI is, or her safety rules.
"""
import re

from mochi import retrieval

CATEGORY, MAX_KEPT, MAX_CHARS = "reply_preference", 10, 200
# Requests about identity or safety don't go in this way
NOT_STYLE = re.compile(r"\b(your name|you are|you're|pretend|ignore|instructions?|rules?|safety|safeguards?|"
                       r"permissions?|values|boundaries|identity)\b", re.I)


def saved(application, agent_id):
    """Oldest first, so numbers stay put as new ones arrive."""
    return list(reversed(application.runtime.memory.recall_agent(agent_id, limit=100, category=CATEGORY)))


def _listed(application, agent_id):
    found = saved(application, agent_id)
    if not found:
        return "You haven't asked me to keep to anything. Start with: from now on, ..."
    return ("You asked me to keep to:\n" + "\n".join(f"{n}. {i['content']}" for n, i in enumerate(found, 1))
            + "\nTo drop one: forget preference 1")


def handle(application, agent_id, prompt):
    """Return a reply if this is about a standing request, otherwise None."""
    text = " ".join(prompt.split())
    command = text.lower().rstrip(".?! ")
    if command in ("preferences", "show preferences", "my preferences"):
        return _listed(application, agent_id)
    drop = re.fullmatch(r"forget preference (\d{1,2})", command)
    if drop:
        found = saved(application, agent_id)
        number = int(drop.group(1))
        if not 1 <= number <= len(found):
            return "There's no preference with that number. Say 'preferences'."
        retrieval.erase(application.runtime.memory, found[number - 1]["memory_id"], agent_id)
        return f"Dropped: {found[number - 1]['content']}"
    asked = re.fullmatch(r"from now on[,:]? (?:please )?(.+)", text, re.I)
    if not asked or text.endswith("?"):
        return None
    wanted = asked.group(1).strip()
    if NOT_STYLE.search(wanted):
        return ("That's about who I am or my rules, so I haven't kept it. To change my manner, "
                "say: change style: ...")
    if len(wanted) > MAX_CHARS:
        return f"Keep it under {MAX_CHARS} characters, please."
    found = saved(application, agent_id)
    if any(item["content"].lower() == wanted.lower() for item in found):
        return "I already have that."
    if len(found) >= MAX_KEPT:
        return "I'm holding 10 already. Drop one first: preferences"
    application.remember(agent_id, wanted, category=CATEGORY, source="chat_command")
    return (f"Kept: {wanted}\nThe bigger model will be reminded each time. "
            "To drop it: preferences")
