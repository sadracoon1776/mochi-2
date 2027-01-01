"""Chat access to MOCHI's existing objective proposals and lesson suggestions.

An objective is a statement of purpose. It never grants permission to act.
Nothing here reads the model's replies: only what the user types changes anything.
"""
import re
from dataclasses import dataclass

from . import consent

@dataclass(frozen=True)
class ActionDemand:
    """Incomplete imperative: actor and missing semantic roles, no authority."""
    actor: str
    verb: str
    object: str
    missing: tuple[str,...]
    sense: str


# Fixed valency classes. A command becomes actionable only through the
# existing supported handler, never through this advisory parse.
_ACTION_ROLES={
    "read":("source",),"summarize":("source",),"summarise":("source",),
    "review":("source",),"analyze":("source",),"analyse":("source",),
    "translate":("text","language"),"compare":("first","second"),
    "write":("subject",),"draft":("subject",),"open":("target",),
    "run":("object_or_destination",),"move":("object_or_destination",),
    "search":("target","scope"),"find":("target","scope"),
    "study":("topic_or_book",),"book":("reference_or_reservation",),
    "plan":("goal",),"test":("target",),"check":("target",),
    "show":("target",),
}
_ACTION_HEADER=re.compile(r"(?:(?:(?:can|could|would|will) you )?(?:please )?)("
    + "|".join(sorted(_ACTION_ROLES,key=len,reverse=True))
    + r")(?: ([a-z0-9][a-z0-9 '-]{0,100}))?(?: please)?[.!?]?:?",re.I)
_ACTION_REFERENT=re.compile(r"(?:it|this|that|them|these|those|the thing|the stuff)")
_MOVEMENT=re.compile(r"(?:to|towards?|around|behind|beside|across|along|away|outside|inside)(?: (.+))?")
_SOURCE_PART=re.compile(r"(?:(?:a|the|this|that) )?(chapter|section|page)(?: (\d{1,4}))?")
_TRANSLATE_DEST=re.compile(r"(?:this |that |it )?(?:to|into) ([a-z][a-z -]{1,30})")
_COMPARE_INCOMPLETE=re.compile(r"([a-z][a-z0-9 '-]{0,50}) (?:to|with|and)")
_RUN_TEST=re.compile(r"(?:the |some |my )?(?:tests?|checks?|benchmarks?|program|script|command)")
_RUNAROUND=re.compile(r"runaround (?:behind|beside|to|around) [a-z][a-z -]{0,60}[.!?]?",re.I)
_RUNAROUND_CONFLICT=re.compile(r"\b(?:and|or|but|if|unless|not|never)\b",re.I)
_ACTION_CONFLICT=re.compile(r"\b(?:not|never|don't|do not|if|unless|pretend|suppose|then|because|said|told|or|but)\b")
_ACTION_SELECTION=re.compile(r"[a-z0-9-]{1,80}")
# Match Python's Unicode case-insensitive ASCII letter equivalence for
# the closed verb vocabulary only (not payload or source text).
_ACTION_VERB_FOLD=str.maketrans({"İ":"i","ı":"i","ſ":"s","K":"k"})


def action_demand(prompt):
    """Parse only incomplete or physically impossible whole imperatives.

    A supplied object/target remains with its existing route. This parser
    cannot execute anything, infer a user report or grant permission.
    """
    if not isinstance(prompt,str) or not 0<len(prompt.strip())<=150:
        return None
    text=prompt.strip().replace("’","'")
    # Existing bare operator review command is not an incomplete action.
    if text.casefold().rstrip(".!?").strip()=="review":
        return None
    # A contraction inside a word is not a quote. Paired quotation, mixed
    # instructions, punctuation inside the clause or conditional speech
    # are not incomplete commands.
    m=_ACTION_HEADER.fullmatch(text)
    if not m:
        # "runaround" is a real noun as well as a possible typing error.
        # Ask on an explicitly movement-shaped phrase; never silently
        # correct it into an executable command.
        if (text[:10].lower()=="runaround " and _RUNAROUND.fullmatch(text)
                and not _RUNAROUND_CONFLICT.search(text)):
            return ActionDemand("assistant","run","",("intended_sense",),"movement_ambiguous")
        return None
    verb=m[1].translate(_ACTION_VERB_FOLD).casefold();obj=(m[2] or "").strip()
    obj=obj.casefold()
    if obj=="please":
        obj=""
    elif obj.endswith(" please"):
        obj=obj[:-7].strip()
    if obj and _ACTION_CONFLICT.search(obj):
        return None
    if " and " in obj and not (verb=="compare" and _COMPARE_INCOMPLETE.fullmatch(obj)):
        return None
    if not obj or _ACTION_REFERENT.fullmatch(obj):
        return ActionDemand("assistant",verb,obj,_ACTION_ROLES[verb],"missing")
    if verb in {"run","move"}:
        if movement:=_MOVEMENT.fullmatch(obj):
            return ActionDemand("assistant",verb,obj,("destination",) if not movement[1] else (),
                                "physical")
        if verb=="run" and _RUN_TEST.fullmatch(obj):
            return ActionDemand("assistant",verb,obj,("project_or_command",),"software")
    if verb=="read" and (part:=_SOURCE_PART.fullmatch(obj)):
        return ActionDemand("assistant",verb,obj,("book","part") if not part[2] else ("book",),"source_part")
    if verb=="translate" and _TRANSLATE_DEST.fullmatch(obj):
        return ActionDemand("assistant",verb,obj,("text",),"missing")
    if verb=="compare" and _COMPARE_INCOMPLETE.fullmatch(obj):
        return ActionDemand("assistant",verb,obj,("second",),"missing")
    return None


def _action_reply(application,agent_id,session_id,frame):
    """Ask for a missing role without dispatching or inventing a referent."""
    verb=frame.verb
    if frame.sense=="movement_ambiguous":
        return "Did you mean run around? I can't physically move, but I can help describe a scene or clarify what you mean."
    if frame.sense=="physical":
        return ("Where do you mean? I can't physically move, but I can help you think through directions or a scenario."
                if frame.missing else "I can't physically move to a place or run around. If you mean a scene, exercise directions or a computer task, tell me which.")
    if frame.sense=="software":
        return "Which project or test command do you mean? I can help review the steps or results; I haven't run a program."
    if verb in {"run","move"}:
        return "Run what, or where? Do you mean a computer task or physical movement? I can't physically move or launch arbitrary software from chat." if verb=="run" else "Move what, and where? I can't physically move things."
    if verb in {"read","summarize","summarise","review","analyze","analyse"}:
        # No source-bank inspection for a bare verb. Only use existing
        # owner/session selection metadata to clarify a definite reference.
        context=application.session_references(agent_id,session_id) if frame.object else None
        selection=context.get("book_title_selection") if context else None
        if selection and isinstance(selection,(tuple,list)) and len(selection)==2 and _ACTION_SELECTION.fullmatch(str(selection[1])):
            kind,ident=selection
            if kind in {"original","academy"}:
                if frame.sense=="source_part" and "part" not in frame.missing:
                    return f"Do you mean {frame.object} of the local book {ident}? I haven't opened it."
                return f"Do you mean the local book {ident}? Tell me the chapter or page so I don't choose a different source."
        if frame.sense=="source_part":
            if "part" not in frame.missing:
                return f"Which book should I read {frame.object} from?"
            return f"Which book and {frame.object.split()[-1]} should I read?"
        return f"What should I {verb}? Paste the text or name a saved document or book."
    if verb=="translate":
        return "What text should I translate?" if frame.missing==("text",) else "What text should I translate, and into which language?"
    if verb=="compare":
        return "What should I compare it with?" if frame.missing==("second",) else "Which two things should I compare?"
    if verb in {"write","draft"}:
        return f"What would you like me to {verb}, and what is it about?"
    if verb=="open":
        return "What should I open? Name a local reference or explain the task; I haven't opened anything."
    if verb in {"search","find"}:
        return f"What should I {verb}, and where should I look? You can name a local source or give me some text."
    if verb=="study":
        return "What would you like to study? Name a topic or an exact book title."
    if verb=="book":
        return "Do you mean a book to read, or making a reservation? Tell me which; I haven't booked anything."
    if verb=="plan":
        return "What goal would you like to plan for?"
    if verb in {"test","check"}:
        return f"What would you like me to {verb}? Name the specific task, program or result; nothing has run."
    if verb=="show":
        return "What would you like me to show?"
    return None


def action_clarification(application,agent_id,session_id,frame):
    """A lightweight expression layer, never an execution or factual answer."""
    reply=_action_reply(application,agent_id,session_id,frame)
    if not reply or frame.sense!="missing" or frame.object or frame.verb=="book":
        return reply
    from mochi.temporary_state import SERIOUS
    traits=application.temperament.read()["traits"]
    signals=application.temporary_state.read(agent_id)
    if traits["playfulness_and_imagination"]<70 or any(k in signals for k in (*SERIOUS,"frustration","uncertainty","concentration")):
        return reply
    # The selected action role still determines the question. Style only
    # changes phrasing, not scope, capability or authority.
    if frame.verb=="run":
        return "Run? Hehe, where are we going? Or do you mean a computer task? I can't physically move or launch arbitrary software from chat."
    if frame.verb=="read":
        return "Ooh, what are we reading? Paste the text or name a saved document or book."
    return "Ooh, "+reply[0].lower()+reply[1:]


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
