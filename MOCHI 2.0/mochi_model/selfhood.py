"""MOCHI's identity from chat: see it, propose a change, accept it, or go back.

Only what the owner types gets here. A change is a proposal until accepted, every earlier
version is kept, and name, values and boundaries can't be changed from chat at all.
"""
import re

# The only parts chat may change
FIELDS = {"personality": "personality", "style": "communication_style", "role": "role"}
LABELS = {"name": "Name", "role": "Role", "personality": "Personality",
          "communication_style": "Style", "values": "Values", "boundaries": "Boundaries"}
MAX_CHARS = 300

# The deployed tiny checkpoint is bound to its original corpus bytes. Some
# old self-description examples predate today's software and must not be
# treated as current operational facts or fed to an optional provider.
_CURRENT_DETAILS = (
    ({"what language is mochi written in", "what language are you written in",
      "what programming language is mochi written in"},
     "MOCHI uses Python for the local application and HTML, CSS and JavaScript for the interface. "
     "It also uses installed dependencies, including PyTorch for native inference and cryptography "
     "for signed updates. Optional voice and microphone engines are separate."),
    ({"what is not built yet", "what isn't built yet", "what is still missing from mochi"},
     "I can't establish a complete development backlog from my old training text. "
     "Use Help, Brain, Workspace help or Lab help to see the current local features. "
     "Optional engines need setup, and actions requiring review or permission must not run automatically. "
     "Ask about a particular capability and I can check what is available."),
    ({"do you remember me", "do you have memory"},
     "I can retain notes and lessons explicitly saved in this local installation. "
     "I don't assume I remember every past conversation or know things about you that weren't saved. "
     "Ask 'What do you remember?' to inspect saved notes."),
    ({"what are you good at", "what can you do"},
     "I can work with local notes and lessons, vocabulary, unit conversions, explicit reasoning "
     "and reviewed plans. I may make mistakes, and unknown answers need evidence. "
     "Use Help to see available commands and Brain to see the selected model."),
)


def current_details(prompt):
    """Authoritative, narrowly scoped self-description, not a model guess."""
    command = " ".join(prompt.lower().replace("\u2019", "'").split()).rstrip(".?! ")
    return next((answer for questions, answer in _CURRENT_DETAILS if command in questions), None)


def _text(value):
    return "; ".join(map(str, value)) if isinstance(value, list) else str(value)


def notice(application, agent_id):
    """A line to show while an outside edit is waiting for the owner."""
    if application.runtime.set_aside_identity(agent_id) is None:
        return ""
    return "Someone changed who I am outside our chat. I kept the approved version. Type 'identity'."


def _edit_lines(application, agent_id):
    edited = application.runtime.set_aside_identity(agent_id)
    if edited is None:
        return []
    current = application.runtime.get_agent_record(agent_id)["identity"]
    lines = ["", "A change made outside our chat is set aside:"]
    for key in sorted(current.keys() | edited.keys()):
        if current.get(key) != edited.get(key):
            lines.append(f"  {LABELS.get(key, key)}: {' '.join(_text(edited.get(key, '(removed)')).split())}")
    return lines + ["Say 'accept edited identity' if you made it, or 'discard edited identity'."]


def _show(application, agent_id):
    identity = application.runtime.get_agent_record(agent_id)["identity"]
    lines = [f"{label}: {_text(identity[key])}" for key, label in LABELS.items() if identity.get(key)]
    return "\n".join(lines + [
        "To change one: change personality: ...  (or change style: / change role:)",
        "Name, values and boundaries are protected. Earlier versions: identity history",
        *_edit_lines(application, agent_id)])


def _pending(record):
    return [p for p in record.get("identity_proposals", []) if p["status"] == "pending_review"]


def _decide(application, agent_id, proposal, accept, reason):
    application.runtime.review_agent_identity_proposal(
        agent_id, proposal["proposal_id"], accept=accept, review_reason=reason, operator_authorized=True)


def _drop_pending(application, agent_id, reason):
    # One proposal at a time, so accepting an old one can't undo a newer change
    for proposal in _pending(application.runtime.get_agent_record(agent_id)):
        _decide(application, agent_id, proposal, False, reason)


def handle(application, agent_id, prompt):
    """Return a reply if this is an identity command, otherwise None."""
    text = prompt.strip()
    command = " ".join(text.lower().split()).rstrip(".?! ")
    if agent_id == "mochi-local" and (answer := current_details(text)):
        return answer
    runtime = application.runtime
    if command in ("identity", "show identity", "your identity"):
        return _show(application, agent_id)

    change = re.fullmatch(r"change (?:your )?(name|values|boundaries|personality|style|role)\s*:\s*(.+)",
                          text, re.I | re.S)
    if change:
        field, value = change.group(1).lower(), " ".join(change.group(2).split())
        if field not in FIELDS:
            return f"My {field} can't be changed from chat. That protects who I am."
        if len(value) > MAX_CHARS:
            return f"Keep it under {MAX_CHARS} characters, so you can check all of it."
        identity = runtime.get_agent_record(agent_id)["identity"]
        if identity.get(FIELDS[field]) == value:
            return "That's already how it is."
        _drop_pending(application, agent_id, "Replaced by a newer proposal.")
        runtime.propose_agent_identity(agent_id, {**identity, FIELDS[field]: value},
                                       reason="Proposed by the owner in chat.")
        return (f"Proposed, not applied yet.\nNow: {identity.get(FIELDS[field], '(nothing)')}\n"
                f"New: {value}\nSay 'accept identity change' or 'decline identity change'.")

    decide = re.fullmatch(r"(accept|decline) identity change", command)
    if decide:
        record = runtime.get_agent_record(agent_id)
        waiting = _pending(record)
        if not waiting:
            return "No identity change is waiting."
        proposal, current = waiting[-1], record["identity"]
        accept = decide.group(1) == "accept"
        changed = {k for k in current.keys() | proposal["identity"].keys()
                   if current.get(k) != proposal["identity"].get(k)}
        if accept and not changed <= set(FIELDS.values()):
            return "That proposal touches protected parts of who I am, so chat can't accept it."
        _decide(application, agent_id, proposal, accept, "Decided by the owner in chat.")
        return "Changed.\n" + _show(application, agent_id) if accept else "Declined. Nothing changed."

    outside = re.fullmatch(r"(accept|discard) edited identity", command)
    if outside:
        edited = runtime.set_aside_identity(agent_id)
        if edited is None:
            return "No outside change is waiting."
        if outside.group(1) == "accept":
            _drop_pending(application, agent_id, "An outside change was accepted.")
            runtime.update_agent_identity(agent_id, edited, operator_authorized=True,
                                          reason="Owner accepted a change made outside chat.")
        runtime.seal_identity(agent_id, set_aside=None)
        done = "Accepted." if outside.group(1) == "accept" else "Discarded."
        return done + "\n" + _show(application, agent_id)

    if command == "identity history":
        history = runtime.get_agent_record(agent_id)["identity_record"]["identity_history"]
        lines = [f"{h['version']}. {h.get('at', '')[:10]} - " + ", ".join(
            f"{LABELS[k]}: {_text(h['identity'].get(k, '(none)'))}" for k in FIELDS.values())
            for h in history[-10:]]
        return "\n".join(["Identity versions:", *lines, "To go back: restore identity 1"])

    back = re.fullmatch(r"restore identity (\d{1,6})", command)
    if back:
        record = runtime.get_agent_record(agent_id)
        old = next((h["identity"] for h in record["identity_record"]["identity_history"]
                    if h["version"] == int(back.group(1))), None)
        if old is None:
            return "There's no identity version with that number. Type 'identity history'."
        updated = dict(record["identity"])  # protected parts stay as they are now
        for key in FIELDS.values():
            if key in old:
                updated[key] = old[key]
            else:
                updated.pop(key, None)
        if updated == record["identity"]:
            return "That's already how it is."
        _drop_pending(application, agent_id, "An earlier version was restored.")
        runtime.update_agent_identity(agent_id, updated, operator_authorized=True,
                                      reason=f"Owner restored version {back.group(1)} in chat.")
        return "Restored.\n" + _show(application, agent_id)
    return None
