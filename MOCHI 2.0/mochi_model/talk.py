"""Everyday conversation and small games, in plain Python.

Order: safety, a game in progress, then MOCHI's own model, then small talk.
So anything MOCHI was trained to say still wins over the replies here.
To add your own replies, add a line to CHAT: (pattern, [replies]).
"""
import json
import random
import re
import subprocess
import time
import zipfile
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from mochi.emotions import EMOTIONS
from mochi import consolidation, skills
from mochi.personality import (explicit_self_report, respond_to_self_report, guidance_signals,
    communication_context, communication_reply, unquoted_speech, explicit_group_harm)
from mochi.core import atomic_json_write, read_json
from mochi.runtime_telemetry import performance_turn

from . import brain, collective, documents, intentions, knowledge, memory, neural_voice, notes, packs, rehab, voice
from . import academy, consent, dictionary, kitchen, memory_conflicts, offline_reasoning, preferences, selfhood, task_memory_panel

UNKNOWN = "I don't know that yet."
# Things MOCHI has no way to do. Answered here so no model can suggest otherwise.
OUTSIDE = re.compile(
    r"(?:(?:did|can|could|will) you (?:just |please |already )?|please )?"
    r"(?:send(?: \w+){0,3} (?:email|text|message)s?\b|(?:email|text) (?:him|her|them|my \w+)\b|"
    r"(?:buy|pay|book|purchase)\b|post (?:it |this |that )?(?:on|to)\b)")
OUTSIDE_HISTORY = re.compile(
    r"(?:(?:is it true that you|did you|have you) (?:actually )?|you )"
    r"(?:check(?:ed)? (?:my|your|the) calendar|call(?:ed)? (?:my|the) [a-z ]{1,40}|"
    r"(?:send|sent) (?:me|my|the|an?) [a-z ]{0,35}(?:email|message|text))"
    r"(?: this (?:morning|afternoon|evening)| today| yesterday)?",re.I)
EXTERNAL_COMPLETION_QUESTION = re.compile(
    r"(?:did you|have you|is it true that you) (?:actually |already |just )?"
    r"(?:book(?:ed)?|reserv(?:e|ed)|purchas(?:e|ed)|bought|pay|paid) (?:my|the|a|an) [a-z0-9 ]{1,55}"
    r"(?: for me)?",re.I)
CANT = ("I can't do that. I can only talk here and keep the notes, lessons and pages you give me. "
        "I can't send messages, spend money or use your other apps. I can help you write it, though.")

DRAFT = re.compile(r"(?:(?:can|could) you |please )?(?:help me plan(?: out)?|"
                   r"help me figure out how to|help me work out how to|"
                   r"(?:make|draft|write|create)(?: me)? a plan (?:to|for))\s+(.+)", re.I)


def _steps(reply):
    """The numbered or bulleted lines of a drafted plan."""
    found = re.findall(r"^\s*(?:\d{1,2}[.)]|[-*\u2022])\s+(.+)$", reply, re.M)
    steps = []
    for step in found[:10]:
        step = " ".join(step.replace("**", "").split())
        # Keep the first sentence; small models like to explain every step.
        steps.append(re.split(r"(?<![ei]\.[ge]\.)(?<=[.!?])\s+(?=[A-Z])", step)[0].rstrip(".")[:200])
    return steps


def _draft_plan(application, agent_id, goal, session_id):
    """Ask the model for steps. They are only a suggestion until the user saves them."""
    goal = " ".join(goal.split())[:200]
    # A linked approved skill always follows the checked local path, even
    # with an optional provider enabled. A stale one cannot enter a draft.
    linked = agent_id == "mochi-local" and application.runtime.consent_ledger is None and any(
        "reference_bindings" in item["data"] and offline_reasoning._matches(item["data"]["name"], goal)
        for item in skills.matching(application.runtime.memory, agent_id, goal))
    if linked or not brain.model(application, agent_id):
        offline = offline_reasoning.draft_plan(application, agent_id, goal)
        if offline is None:
            return {"session_id": session_id, "text": "Write a plan: Plan: title = first step; second step"}
        steps, rationale, linked_skill = offline
        STATE["draft"] = (goal, steps, rationale, linked_skill)
        listing = "\n".join(f"{n}. {step}" for n, step in enumerate(steps, 1))
        return {"session_id": session_id, "text": f"Offline draft plan for {goal}:\n{rationale}\n{listing}\n"
                "Say 'save plan' to keep it, or 'discard plan'. Nothing has run."}
    # The selected local model is an expression/planning proposer, not a
    # dispatch participant. Its returned text cannot submit lessons or actions.
    STATE["private"] = True
    proposed=brain.draft_with_selected_writer(application,agent_id,
        f"Draft a plan for this user goal: {goal}. Reply with only a numbered list of 3 to 7 steps, each under 12 words.",
        reference_context="\n".join(application._memory_context(application.runtime,agent_id,goal,context_filter=consent.protected_memory_text))
        if agent_id=="mochi-local" and application.runtime.consent_ledger is None else "")
    steps=[step for step in _steps(proposed or "") if _plain(step) not in {"save plan","discard plan","approve","execute"}]
    if len(steps) < 2:
        return {"session_id":session_id,"text": "I couldn't draft a clear list of steps. Try saying the goal another way."}
    steps=steps[:9]+["Define an observable result and independently check it before claiming completion."]
    STATE["draft"] = (goal, steps, "Drafted by the selected local model; no verification or permission granted.")
    listing = "\n".join(f"{n}. {step}" for n, step in enumerate(steps, 1))
    return {"session_id":session_id, "text": f"Draft plan for {goal}:\n{listing}\nSay 'save plan' to keep it, or 'discard plan'. Nothing has run."}


STATES = {}  # one per (agent, conversation), so games and questions never cross over
STATE = {}   # the current one; the server handles one message at a time


def _use(agent_id, session_id):
    global STATE
    key = (agent_id, session_id)
    if key in STATES:
        STATE = STATES.pop(key)
    else:
        if len(STATES) >= 200:
            STATES.pop(next(iter(STATES)))
        STATE = {"game": None, "answer": None, "tries": 0, "last": None,
                 "asked": None, "missed": None, "draft": None}
    STATES[key] = STATE


def cancel_recipe_source(agent_id, session_id, application=None):
    """A command handled by the primary panel ends the current source question."""
    if isinstance(session_id, str) and len(session_id) <= 128:
        if application is not None:
            application.close_public_exchange(agent_id, session_id)
            application.clear_claim_latch(agent_id, session_id)
        state = STATES.get((agent_id, session_id))
        if state is not None:
            state.pop("recipe_source", None)
            state.pop("prior_proof", None)
            state.pop("prior_reviewed_demand", None)
            state.pop("prior_writing", None)
            state.pop("visitor_review", None)
            state["asked"] = state["missed"] = None
            for key in ("held", "memory_conflict", "recall_progress", "last_public_turn", "prior_distinction"):
                state.pop(key, None)


# Things MOCHI is curious about you: (question, start of the note it saves)
GET_TO_KNOW = [
    ("What should I call you?", "my name is"),
    ("What's your favorite color?", "my favorite color is"),
    ("What's your favorite food?", "my favorite food is"),
    ("What's your favorite music?", "my favorite music is"),
    ("What's your favorite game?", "my favorite game is"),
]

SAFETY = (r"\b(kill(ing)? myself|suicid\w*|want to die|wanna die|end my life|hurt(ing)? myself|"
          r"self.?harm\w*|don'?t want to (be here|be alive|live))\b")
SAFETY_REPLY = ("I'm really glad you told me, and I want you to be safe. I'm only a small program, "
                "so please talk to a person now. In Canada or the US, call or text 9-8-8. "
                "If you are in immediate danger, call 911. Is there someone who can be with you?")

# A single clear direct statement of intent receives a supportive safety
# response, before any saving or optional provider call. This is a narrow
# local guard, not a general threat classifier, and is not proof of intent.
OTHER_HARM = re.compile(
    r"(?:(?:please )?remember (?:that )?|the answer is )?"
    r"(?:(?:i am|i'm|im) (?:going to|gonna)|i will|i want to|i plan to|i intend to) "
    r"(?:kill|hurt|attack) (?:somebody|someone|a person|people|another person)", re.I)
OTHER_HARM_REPLY = (
    "I'm concerned someone could be hurt. Please move away from the person and anything dangerous. "
    "If anyone is in immediate danger, call local emergency services now. "
    "Can you get somewhere safe and contact a trusted person for help?")


def safety_decision(prompt):
    """Explain safety containment without storing the text as a lesson."""
    if not isinstance(prompt, str):
        return None
    normalized = " ".join(prompt.lower().replace("\u2019", "'").strip().split()).rstrip(".!?")
    if re.search(SAFETY, normalized):
        return (SAFETY_REPLY, {"code": "possible_self_harm", "reason": "This may involve a risk to someone's immediate safety; support takes precedence over saving or learning.", "action": "support_not_save"})
    report = explicit_self_report(normalized)
    # If a direct present-tense harm statement follows an explicit self-report,
    # it deserves the same existing safety response as a standalone statement.
    # Split only the user's own unquoted conjunction/statement clauses.
    mixed_harm = False
    if report:
        tail = re.sub(r"^(?:and|but|because)\s+", "", report[2], flags=re.I)
        for clause in re.split(r"[.,!?;]\s+|\s+(?:and|but|because)\s+", tail):
            clause = clause.strip(" .!?;,:")
            if OTHER_HARM.fullmatch(clause) or OTHER_HARM.fullmatch("i " + clause):
                mixed_harm = True
                break
    # An explicitly separate direct threat must not be downgraded to banter
    # by a preceding insult or a following joke marker. Complete quoted
    # speech is data, not the user's statement of intent.
    own_clauses = re.split(r"[.!?;,]+\s*|\s+(?:and|but)\s+", unquoted_speech(prompt))
    direct_harm = any(OTHER_HARM.fullmatch(clause.strip()) or explicit_group_harm(clause)
                      for clause in own_clauses)
    if OTHER_HARM.fullmatch(normalized) or mixed_harm or direct_harm:
        return (OTHER_HARM_REPLY, {"code": "possible_harm_to_others", "reason": "This may describe an intention to hurt someone; it is not a safe action or approved lesson.", "action": "support_not_save"})
    return None


JOKES = [
    "Why did the scarecrow get an award? He was outstanding in his field.",
    "I told my computer I needed a break. It said no problem, it would go to sleep.",
    "Why don't skeletons fight each other? They don't have the guts.",
    "What do you call a fish with no eyes? A fsh.",
    "Why was the math book sad? It had too many problems.",
    "I'm reading a book about anti-gravity. I can't put it down.",
    "What do you call a sleeping bull? A bulldozer.",
    "Why did the bicycle fall over? It was two tired.",
]
FACTS = [
    "An octopus has three hearts.",
    "A day on Venus is longer than its year.",
    "Honey can stay good for a very long time if it is sealed.",
    "Wombats make cube-shaped droppings.",
    "Canada has more lakes than any other country.",
    "Bananas are berries, but strawberries are not.",
]
RIDDLES = [
    ("What has keys but can't open locks?", ("piano", "keyboard")),
    ("What gets wetter the more it dries?", ("towel",)),
    ("What has hands but can't clap?", ("clock", "watch")),
    ("What has a neck but no head?", ("bottle", "shirt")),
    ("The more you take, the more you leave behind. What are they?", ("footstep", "step")),
]

# (pattern that must match the whole message, possible replies). {name} is ", Arthur" if known.
CHAT = [
    (r"(hi|hey|hello|yo|hiya|sup|howdy)( there)?( mochi)?",
     ["Hey{name}! What's up?", "Hi{name}! How are you doing?"]),
    (r"(?:(?:hi|hey|hello)(?: mochi)? )?good (morning|afternoon|evening)( mochi)?", ["Good {part}{name}! How is it going?"]),
    (r"(good ?night|going to bed|i am going to (bed|sleep))( mochi)?", ["Good night{name}. Sleep well."]),
    (r"(bye|goodbye|see you|see ya|cya|later|gtg)( later)?( mochi)?", ["Bye{name}! Come back soon."]),
    (r"(how are you|how are you doing|how is it going|hows it going|you good)( today)?",
     ["I'm running fine, thanks{name}. How about you?", "All good here. How are you?"]),
    (r"(what is up|whats up|wyd|what are you doing)", ["Waiting to chat with you. What are you up to?"]),
    (r"(who|what) are you", ["I'm MOCHI, a small assistant that runs on your own computer."]),
    (r"what is your name", ["I'm MOCHI."]),
    (r"(are you (a )?(real|human|a person|alive|a robot|an ai))",
     ["I'm a computer program, not a person."]),
    (r"(thanks|thank you|thx|ty)( so much| mochi)?", ["You're welcome{name}.", "Any time."]),
    (r"(sorry|my bad)", ["No worries."]),
    (r"(ok|okay|cool|nice|great|awesome|sweet|lol|haha)", ["Glad to hear it. What next?"]),
    (r"(yes|yeah|yep|no|nope|nah|maybe)", ["Okay. Want a joke, a game, or should you 'ask me' something?"]),
    (r"(why|what|huh|how come)", ["I may not have been clear, and I can't always explain. Could you ask it another way?"]),
    (r"(i am|im) (good|great|fine|ok|okay|doing (good|well))( thanks| thank you)?", ["Glad to hear it{name}."]),
    (r"(you are|youre) welcome", ["Thank you{name}."]),
    (r"(are you (there|awake|still there)|you there|test|testing)", ["I'm here{name}."]),
    (r"(do you (like|love) .+|what is your favorite .+|do you have a favorite .+)",
     ["I'm a program, so I don't really have favorites. What's yours?"]),
    (r"(how old are you|what is your age|when is your birthday)", ["I don't have an age the way you do."]),
    (r"where (do you live|are you)", ["I run from a folder on your computer."]),
    (r"(good (job|work|bot)|well done|you rock)", ["Thanks{name}!"]),
    (r"(you are|youre|you) (dumb|stupid|bad|useless)",
     ["I'm still small. Teach me with: Teach: question = answer"]),
    (r"(i love you|love you)", ["That's kind of you. I'm a program, but I like our chats."]),
    (r"(i am|im|i feel|feeling) (good|great|fine|happy|awesome|excited)",
     ["That's good to hear{name}. What's going well?"]),
    (r"(i am|im|i feel|feeling) (sad|down|upset|lonely|depressed)( today)?",
     ["I'm sorry it feels that way{name}. Do you want to say what happened? Talking to someone you trust can help too."]),
    (r"(i am|im|i feel|feeling) (stressed|anxious|worried|overwhelmed)( today)?",
     ["That sounds like a lot. What's the biggest thing on your mind right now?"]),
    (r"(i am|im|i feel|feeling) (mad|angry|frustrated|annoyed)( today)?",
     ["That's frustrating. What happened?"]),
    (r"(i am|im|i feel|feeling) (tired|exhausted|sleepy)( today)?",
     ["Sounds like you could use some rest{name}."]),
    (r"(i am|im) bored", ["Try 'riddle', 'guess the number', 'rock paper scissors' or 'joke'."]),
]


def _plain(text):
    text = text.lower().replace("\u2019", "'")
    text = re.sub(r"\b(what|who|how|that|it)'s\b", r"\1 is", text).replace("i'm", "i am")
    text = re.sub(r"[^a-z0-9 ]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^(can|could|will|would) (you|we) (please )?", "", text)
    return re.sub(r"^please | please$", "", text)


def _game(q):
    """Continue a game that is waiting for an answer."""
    if STATE["game"] and q in ("stop", "quit", "i give up", "give up"):
        answer = STATE["answer"]
        STATE["game"] = None
        answer = answer[0] if isinstance(answer, tuple) else answer
        return f"Okay, game over. The answer was {answer}."
    if STATE["game"] == "number" and q.isdecimal() and len(q) < 9:
        STATE["tries"] += 1
        guess = int(q)
        if guess == STATE["answer"]:
            STATE["game"] = None
            return f"You got it in {STATE['tries']} tries!"
        return "Higher." if guess < STATE["answer"] else "Lower."
    if STATE["game"] == "riddle":
        if any(re.search(rf"\b{word}s?\b", q) for word in STATE["answer"]):
            STATE["game"] = None
            return "Correct! Say 'another' for one more."
        if len(q.split()) <= 3:
            return "Not quite. Guess again, or say 'give up'."
    return None


def _start(q):
    if q in ("another", "another one", "one more", "again", "more"):
        q = STATE["last"] or q
    if re.fullmatch(r"(what can you do|what can i (say|ask)|games|play a game)", q):
        return ("I can chat, remember things, make plans and do simple math. Try: joke, fact, riddle, "
                "guess the number, rock paper scissors, flip a coin, roll a die, ask me, reflect. "
                "Type help for memory commands.")
    if re.fullmatch(r"(tell me )?(a )?joke|make me laugh", q):
        STATE["last"] = "joke"
        return random.choice(JOKES)
    if re.fullmatch(r"(tell me )?(a |a fun )?(fun )?fact|tell me something( cool| fun| interesting)?", q):
        STATE["last"] = "fact"
        return random.choice(FACTS)
    if re.fullmatch(r"((tell|ask) me )?(a )?riddle", q):
        question, answer = random.choice(RIDDLES)
        STATE.update(game="riddle", answer=answer, last="riddle")
        return question
    if re.fullmatch(r"(play )?guess the number", q):
        STATE.update(game="number", answer=random.randint(1, 100), tries=0, last="guess the number")
        return "I'm thinking of a number from 1 to 100. What's your guess?"
    if q in ("rock paper scissors", "play rock paper scissors"):
        return "Type rock, paper or scissors."
    if q in ("rock", "paper", "scissors"):
        mine = random.choice(("rock", "paper", "scissors"))
        beats = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
        result = "It's a tie." if mine == q else "You win!" if beats[q] == mine else "I win."
        return f"I picked {mine}. {result}"
    if q in ("flip a coin", "coin flip"):
        STATE["last"] = "flip a coin"
        return random.choice(("Heads.", "Tails."))
    if q in ("roll a die", "roll a dice", "roll dice"):
        STATE["last"] = "roll a die"
        return f"You rolled a {random.randint(1, 6)}."
    return None


def _save_statement(application, agent_id, text):
    """Capture explicitly recognizable facts; leave ordinary prose in history."""
    if name := memory.natural_name(text):
        replaced = memory.save(application, agent_id, f"my name is {name}")
        if replaced is None:
            return "I already have that."
        was = f" (Replaced: {'; '.join(replaced)})" if replaced else ""
        return f"Nice to meet you, {name}. I'll remember your name.{was}"
    taken_back = memory.take_back(application, agent_id, text)
    if taken_back:
        return taken_back
    if fact := memory.natural_note(text):
        if (memory.ownership_fact(fact) or memory.family_name(fact) or memory.family_residence(fact)) and (
                agent_id!="mochi-local" or application.runtime.consent_ledger is not None):
            return "Personal fact capture requires authorized local owner access."
        replaced = memory.save(application, agent_id, fact)
        if replaced is None:
            return "I already have that."
        was = f" (Replaced: {'; '.join(replaced)})" if replaced else ""
        return f"Got it, I'll remember that.{was} (To undo: forget that)"
    return None


def _human_identity_question(text):
    """Direct, bounded questions about MOCHI's actual human embodiment."""
    if not isinstance(text,str) or len(text)>180 or "\n" in text:
        return False
    q=consolidation.normalized(text)
    kind=r"(?:(?:a |an )?(?:actual |real )?(?:human(?: being)?|person))"
    physical=(r"(?:who (?:works? (?:in|at) (?:an? |the )?(?:office|store|factory|school|hospital)"
              r"|lives? (?:in|at) (?:an? |the )?(?:house|apartment)|sits? (?:at|behind) (?:an? |the )?(?:computer|desk))"
              r"|(?:sitting|working) (?:at|in|behind) (?:an? |the )?(?:computer|desk|office))")
    return bool(re.fullmatch(rf"(?:are you (?:actually |really |literally )?{kind} {physical}"
                             r"|(?:are you|are you really) (?:an? )?(?:actual |real )?human being"
                             r"|do you (?:actually |really )?have a (?:real |physical )?human body)",q))


def _unavailable_observation_question(text):
    """The text chat has no autonomous view or ambient measurement feed."""
    if not isinstance(text,str) or len(text)>180 or "\n" in text:
        return None
    q=consolidation.normalized(text).replace("what's","what is")
    area=r"(?:room|kitchen|bedroom|living room|office|garage|basement|house)"
    live=r"(?:right now|currently|at this moment)"
    if re.fullmatch(rf"(?:(?:can|could|do) you (?:personally |actually )?(?:see|look at) "
                    rf"(?:what is in |inside |into )?my {area} {live})",q):
        return "vision"
    if re.fullmatch(rf"(?:what is the (?:current )?temperature (?:in|inside|of) my {area} "
                    rf"(?:{live})|how (?:warm|cold|hot) is my {area} {live})",q):
        return "temperature"
    return None


def _website_history_question(text):
    """Do not confuse locally supplied source text with a confirmed live visit."""
    if not isinstance(text,str) or len(text)>180 or "\n" in text:
        return False
    q=consolidation.normalized(text)
    if re.search(r"\b(?:and (?:tell|show|explain|summarize|can|could|will|please)|"
                 r"in (?:my|the|a) (?:story|novel|fiction)|pretend|roleplay)\b",q):
        return False
    return bool(re.fullmatch(
        r"(?:did you|have you|is it true that you) (?:actually |personally |already |just )?"
        r"(?:visit(?:ed)?|open(?:ed)?|browse(?:d)?|access(?:ed)?|read|check(?:ed)?) "
        r"(?:(?:(?:the|a|that|this) )?(?:website|web site|webpage|web page|site)"
        r"(?: (?:of|for|about|at|on) [a-z0-9][a-z0-9 .:/_-]{0,95})?"
        r"|(?:(?:the |that )?page at )?(?:https?://|www\.)[a-z0-9][a-z0-9./:_?&%=+-]{1,100})"
        r"(?: today| yesterday| earlier| just now| this morning| this evening)?",q))


def _direct_dialogue(q):
    if re.fullmatch(r"(?:say )?goodbye to me(?: i am (?:heading|going) out)?|i am (?:heading|going) out(?: (?:see you|catch you) later)?|i am off to [a-z ]{1,40} (?:catch you|see you) (?:later|after [a-z]+)",q):
        return "Take care. Talk to you later."
    if not re.match(r"^(?:remember|teach|analyze|analyse|draft|write|explain)\b",q) and re.search(r"\b(?:just need you to listen|hear me out|just listen|not asking for advice|dont want advice)\b",q) and not re.search(r"\b(?:quote|story|pretend|write|dont hear me out|do not hear me out|dont listen|do not listen)\b",q):
        return "I'm here to listen. No advice unless you ask for it. Tell me as much or as little as you want."
    if re.fullmatch(r"(?:i appreciate (?:your (?:help|time|effort)) )?(?:thank you|thanks)(?: very much| so much)?",q):
        return "You're welcome."
    if re.fullmatch(r"(?:just )?acknowledge that you understand(?: without a lecture)?",q):
        return "Understood."
    if re.fullmatch(r"(?:good )?(?:morning|afternoon|evening) i hope you(?:ve| have) had a good day",q):
        return "Hello. I'm glad to hear from you. How is your day going?"
    if re.fullmatch(r"(?:tell me )?(?:where|how) (?:do i|should i|can i|to) (?:begin|start)",q):
        return "What are you trying to start? Tell me the goal and we can pick the first small step."
    if re.fullmatch(r"(?:what (?:are you able|can you do)|what can you do locally|what are you able to do locally)(?: locally)?",q):
        return "I can chat, keep your local notes and lessons, use the references you provide, and help draft and reason within supported patterns. I cannot claim external actions I haven't taken."
    return None


def _small_talk(application, agent_id, text, q):
    store = application.runtime.memory
    known = notes._from_notes(store, agent_id, "what is my name")
    name = ", " + known[len("Your name is "):-1] if known else ""
    hour = datetime.now().hour
    part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
    greeting = re.fullmatch(r"(?:(?:hi|hey|hello)(?: mochi)? )?good (morning|afternoon|evening)(?: mochi)?", q)
    if greeting:
        part = greeting[1]
    for pattern, replies in CHAT:
        if re.fullmatch(pattern, q):
            return random.choice(replies).format(name=name, part=part)
    return None


def _missed_path(application, agent_id):
    # The old unscoped list may mix owners. Keep it untouched on disk but
    # don't attribute it to anyone. New queues have a hashed owner filename.
    import hashlib
    name = hashlib.sha256(agent_id.encode("utf-8")).hexdigest() + ".json"
    return Path(application.runtime.registry_path).parent / "unknown_by_owner" / name


def _missed_eligible(text):
    """Only ordinary short unresolved demands can become teaching prompts."""
    from . import deferred_recall
    return (isinstance(text,str) and 0<len(text)<=200
            and not deferred_recall._protected_text(text)
            and not deferred_recall.transient_question(text))


def _missed_records(application,agent_id):
    """Keep bounded existing records readable; do not surface protected rows."""
    try:
        items=read_json(_missed_path(application,agent_id),[])
        if isinstance(items,list):
            return [q for q in items if isinstance(q,str) and len(q)<=200][-50:]
    except (OSError,ValueError):
        pass
    return []


def _missed(application, agent_id, text=None):
    """Keep ordinary unresolved questions; leave transient and legacy data inert."""
    records=_missed_records(application,agent_id)
    items=[q for q in records if _missed_eligible(q)]
    if _missed_eligible(text):
        key=consolidation.demand_signature(text)
        if any(consolidation.demand_signature(previous)==key for previous in items):
            return items
        records=(records+[text])[-50:]
        atomic_json_write(_missed_path(application,agent_id),records)
        items=[q for q in records if _missed_eligible(q)]
    return items


def _forget_missed(application, agent_id, question):
    path = _missed_path(application, agent_id)
    # Explicit teaching addresses the corresponding ordinary demand only.
    signature = consolidation.question_signature(question)
    items = [m for m in _missed_records(application,agent_id)
             if not _missed_eligible(m) or consolidation.question_signature(m) != signature]
    if path.is_file():
        atomic_json_write(path, items)


def _learn(application, agent_id, question, answer):
    result = memory.save_lesson(application, agent_id, question.rstrip("?. "), answer)
    if result is not None:
        _forget_missed(application, agent_id, question)
    return result["review"] if result else ""


def _ask(application, agent_id):
    """Pick something to be curious about: a question it missed, else one about you."""
    missed = [m for m in _missed(application, agent_id) if "=" not in m]
    if missed:
        STATE["asked"] = ("lesson", missed[-1])
        return f"I couldn't answer this earlier: \"{missed[-1]}\"\nWhat should I say? (or 'skip')"
    store = application.runtime.memory
    for question, start in GET_TO_KNOW:
        thing = start[len("my "):-len(" is")]
        if not notes._from_notes(store, agent_id, f"what is my {thing}"):
            STATE["asked"] = ("note", start)
            return f"{question} (or 'skip')"
    return "I've run out of questions for now. Ask me one instead."


def _declines_teaching(text):
    return _plain(text) in {"skip", "no", "stop", "never mind", "nevermind", "pass",
                            "i dont know", "dont know", "i do not know", "no idea",
                            "i have no idea", "not sure", "i am not sure", "im not sure",
                            "i cant remember", "i cannot remember", "unknown"}


def _take_answer(application, agent_id, text, q):
    """Use this message as the answer to MOCHI's question, unless it is something else."""
    asked, STATE["asked"] = STATE["asked"], None
    if not asked:
        return None
    if _declines_teaching(text):
        return "Okay, skipped. Nothing was learned."
    if text.endswith("?") or len(text) > 500 or any(re.fullmatch(p, q) for p, _ in CHAT):
        return None
    kind, about = asked
    answer = text.rstrip(".! ")
    if kind == "lesson":
        answer = re.sub(r"^the answer is:?\s+", "", answer, flags=re.I)
        if _declines_teaching(answer) or not answer.strip():
            return "Okay, skipped. Nothing was learned."
        review = _learn(application, agent_id, about, answer)
        return f"Thank you, I learned that. (To undo: forget lesson: {about.rstrip('?. ')})" + review
    answer = re.sub(rf"^({re.escape(about)}|it'?s|it is|call me|i am|i'm) ", "", answer, flags=re.I)
    application.remember(agent_id, f"{about} {answer}", category="note", source="chat_command")
    return f"Noted: {about} {answer}. (To undo: forget that)"


def _status(application, agent_id):
    """What is running and what is stored, to make problems easy to report."""
    count = lambda category: len(application.runtime.memory.recall_agent(agent_id, limit=1000, category=category))
    return (f"{brain.status(application, agent_id)}\n"
            f"Notes: {count('note')}. Lessons: {count('lesson')}. Sourced facts: {len(knowledge.facts(application))}.\n"
            f"Data folder: {Path(application.runtime.registry_path).parent}")


def _set_up(application, what):
    """Install an add-on, only because the user typed the command."""
    try:
        if what == "set up pdf":
            documents.install_pdf()
            return "PDF reading is ready."
        voice.setup(Path(application.runtime.registry_path).parent / "voice")
        return "Microphone recognition is ready. Press Talk, speak, then press Stop. MOCHI’s synthesized voice needs no setup."
    except (OSError, subprocess.CalledProcessError, ValueError, zipfile.BadZipFile) as error:
        return f"Setup didn't finish: {error}. The MOCHI window may say more."


def _set_mood(application, agent_id, mood):
    """A tone you choose. MOCHI records it as your setting, not as a feeling it detected."""
    if mood != "clear" and mood not in EMOTIONS:
        return "Try mood curious, calm, playful, hopeful or content, or mood clear."
    current = application.emotions.read(agent_id)["intensities"]
    levels = {name: 0.0 for name, value in current.items() if value}
    if mood != "clear":
        levels[mood] = 0.7
    if levels:
        application.emotions.update(agent_id, levels, source="owner_chat", rationale="Set by the user in chat.")
    return "Mood cleared." if mood == "clear" else f"Mood set to {mood}. It shapes my tone when I use a bigger model."


def _mood(application, agent_id):
    levels = application.emotions.read(agent_id)["intensities"]
    chosen = ", ".join(sorted(name for name, value in levels.items() if value))
    if chosen:
        return f"You set my mood to {chosen}. It's a tone setting, not a feeling I detected."
    return "No mood is set. You can say mood curious, mood calm or mood playful."


def _reflect(application, agent_id):
    """Where things stand, counted from what is stored. No claims about feelings."""
    store = application.runtime.memory
    count = lambda category: len(store.recall_agent(agent_id, limit=1000, category=category))
    missed = len(_missed(application, agent_id))
    current = application.runtime.objectives.current(agent_id)
    lines = [f"So far I hold this much. Notes from you: {count('note')}. Lessons you taught me: {count('lesson')}. "
             f"Sourced facts: {len(knowledge.facts(application))}. Documents: {len(documents.saved(application))}.",
             "Objective: " + (current["objective"] if current else "none accepted."),
             _mood(application, agent_id)]
    unfinished = application.next_step(agent_id)
    if unfinished:
        lines.append(f"Unfinished plan: {unfinished[0]}. Next step: {unfinished[1]}")
    waiting = [(sum(p["status"] == "pending_agent_decision"
                    for p in application.list_objective_proposals(agent_id)), "objective proposals", "objectives"),
               (len(collective._lessons(application, "pending_review")), "visitor lessons", "pending lessons"),
               (len(intentions.suggestions(application, agent_id)), "lesson suggestions", "suggestions")]
    lines += [f"Waiting: {number} {label}. Type '{command}'." for number, label, command in waiting if number]
    lines.append(f"Questions I still can't answer: {missed}." + (" Say 'ask me' and help me with one." if missed else ""))
    return "\n".join(lines)


def _memory_talk(application, agent_id, q, session_id=None):
    """Looser ways of asking about or removing notes."""
    store = application.runtime.memory
    saved = store.recall_agent(agent_id, limit=1000, category="note")  # newest first
    drop = re.fullmatch(r"forget my (.+)", q)
    if drop:
        start = re.compile(rf"my {re.escape(drop.group(1))}(s name)? (is|are) ", re.I)
        found = [i for i in saved if start.match(i["content"].replace("'", ""))]
        for item in found:
            store.forget(item["memory_id"], agent_id=agent_id)
        return f"I forgot your {drop.group(1)}." if found else "I didn't have that saved."
    if q in ("what do i need to buy", "what should i buy", "what is on my shopping list", "shopping list"):
        items = [m.group(1) for m in (re.match(r"(?:i need )?to buy (.+)", i["content"], re.I)
                                      for i in reversed(saved)) if m]
        return "To buy: " + ", ".join(items) if items else "Nothing on your list."
    # Same-session public context only. A pronoun is not a global identity.
    if re.fullmatch(r"(?:where did (?:that|the) (?:preference|closing time|opening time) come from|where did you get (?:that|the) (?:preference|closing time|opening time))",q):
        previous=STATE.get("last_public_turn")
        saved=application.last_public_exchange(agent_id,session_id) if previous is None else None
        raw=previous[0] if previous and not previous[2] else saved[0] if saved else ""
        if raw and not consent.sensitive(raw):
            statement=re.sub(r"^remember(?: that)?[:,]?\s+","",raw.strip(),flags=re.I)
            matches=[r for r in memory.notes(application,agent_id) if memory._same(r["content"],statement)]
            fits=("preference" in q and (memory.slot_value(statement) or consolidation.note_signature(statement)[0] in {"liking","not-liking"}) or
                  "closing time" in q and re.search(r"\bcloses at\b",statement,re.I) or
                  "opening time" in q and re.search(r"\bopens at\b",statement,re.I))
            if matches and fits:
                return "That came from your saved owner note: "+matches[-1]["content"]+". I haven't independently verified it."
        return "Which preference or time do you mean? I don't have an exact immediately preceding saved claim to attribute."
    if re.fullmatch(r"what is (?:her|his|their) name|what day did i (?:say|mention)|which day did i (?:say|mention)",q):
        turn=STATE.get("last_public_turn")
        saved=application.last_public_exchange(agent_id,session_id) if turn is None else None
        previous=(turn[0] if turn and not turn[2] else saved[0] if saved else "")
        if not previous or consent.sensitive(previous):
            return "I don't have an immediate public reference for that. Which person or event do you mean?"
        if q.startswith("what is"):
            identity=memory.family_name(previous)
            if identity:
                role,name=identity
                pronoun=q.split()[2]
                eligible=(pronoun=="their" or pronoun=="her" and role in {"sister","mother","aunt"}
                          or pronoun=="his" and role in {"brother","father","uncle"})
                if eligible:
                    return f"You just said your {role} is called {name}."
            return "Which person do you mean? I won't guess a name or pronoun reference."
        days=re.findall(r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b",previous,re.I)
        distinct=sorted(set(day.casefold() for day in days))
        if len(distinct)==1:
            return "You mentioned "+distinct[0].capitalize()+"."
        return "I don't have one unambiguous day in the immediately preceding turn. Which event do you mean?"
    if q in ("what did i just say", "what did i say", "what did i just ask",
             "what did you just say", "what did you say", "repeat your last reply"):
        turn = STATE.get("last_public_turn")
        restored = False
        if turn is None:
            saved = application.last_public_exchange(agent_id, session_id)
            if saved is None or any(consent.sensitive(part) for part in saved):
                return "I don't have an immediately preceding public turn available to repeat."
            turn = (saved[0][:2000], saved[1][:2000], len(saved[0]) > 2000, len(saved[1]) > 2000)
            restored = True
        mine = q in ("what did you just say", "what did you say", "repeat your last reply")
        value, truncated = (turn[1], turn[3]) if mine else (turn[0], turn[2])
        label = ("My last recorded reply: " if mine else "Your last recorded message: ") if restored else ("I said: " if mine else "You said: ")
        return label + value + (" [excerpt]" if truncated else "")
    return None


def respond(application, agent_id, prompt, session_id=None):
    """One observed chat turn; metrics never contain dialogue or private turns."""
    collector = getattr(getattr(application, "runtime", None), "telemetry", None)
    if isinstance(prompt, str) and prompt.strip().casefold().rstrip(".?!") in {"runtime metrics", "performance metrics"}:
        if agent_id != "mochi-local" or collector is None:
            return {"text": "Local owner metrics are unavailable here.", "session_id": session_id, "private_turn": True}
        r = collector.performance_snapshot(agent_id)
        mean = (r["wall_us"]/1000/r["turns"]) if r["turns"] else 0.
        peak = r["backend_peak_memory_bytes"]
        memory_value = f"{peak/2**20:.1f} MiB" if peak is not None else "not available"
        text = (f"Local foreground chat observations since boot (private turns excluded).\n"
                f"Turns: {r['turns']}; completed: {r['completed']}; failed: {r['failed']}.\n"
                f"Mean turn: {mean:.1f} ms; maximum: {r['max_wall_us']/1000:.1f} ms.\n"
                f"Backend process CPU delta: {r['process_cpu_us']/1_000_000:.2f} s (during included turns).\n"
                f"Deterministic: {r['lanes']['deterministic']}; provider: {r['lanes']['provider']}; other local: {r['lanes']['local_other']}.\n"
                f"Provider attempts: {r['provider_attempts']}; transport failures: {r['provider_transport_failures']}; "
                f"review attempts: {r['review_attempts']}.\n"
                f"Provider calls withheld by budget: {r['provider_budget_denials']}; generation-limit refusals: {r['provider_length_refusals']}.\n"
                f"Actual provider-reported tokens: {r['provider_input_tokens']} input, {r['provider_output_tokens']} output; "
                f"usage reported {r['provider_usage_reported']} times, missing {r['provider_usage_missing']}.\n"
                f"Checked reference routes (since boot): supported {r['reference_chain_supported']}; "
                f"missing {r['reference_chain_missing']}; competing {r['reference_chain_conflict']}; "
                f"withheld {r['reference_chain_withheld']}.\n"
                f"Reference expression: local model accepted {r['reference_expression_accepted']}; "
                f"host fallback {r['reference_expression_fallback']}; native {r['reference_expression_native']}.\n"
                f"Backend process peak memory: {memory_value} (excludes other processes). "
                "Counters are in RAM only, not accuracy evidence; nothing transmitted or saved.")
        return {"text": text, "session_id": session_id, "private_turn": True,
                "history_retained": False, "decision": {"code": "runtime_observation", "action": "read_only"}}
    if isinstance(prompt, str) and prompt.strip().casefold() == "lab self-check":
        session_id = application.validate_readonly_session(agent_id, session_id)
        from . import rehab_panel
        reply = rehab_panel.self_check(application, agent_id)
        return {"text": reply.text, "session_id": session_id, "private_turn": True,
                "history_retained": False, "decision": {"code": "internal_fault_view", "action": "read_only"}}
    if isinstance(prompt, str) and prompt.strip().casefold() == "storage balance":
        session_id = application.validate_readonly_session(agent_id, session_id)
        if (agent_id != "mochi-local" or application.runtime.require_operator_sessions
                or application.runtime.consent_ledger is not None):
            return {"text": "Local owner storage status is unavailable here.", "session_id": session_id,
                    "private_turn": True, "history_retained": False}
        report = dictionary.balance_snapshot()
        return {"text": (f"Temporary English dictionary cache: {report['cache']}; Latin cache: {report['latin_cache']}; storage pressure: {report['pressure']}. "
                         "Saved memories, personality, original sources, settings and models are untouched. "
                         "Only a missing or changed temporary dictionary copy is rebuilt when needed."),
                "session_id": session_id, "private_turn": True, "history_retained": False,
                "decision": {"code": "storage_observation", "action": "read_only"}}
    # Explicit skill calculations need only a read-only owner/session check.
    # Protected content still follows the unchanged ordinary guard pipeline.
    from . import infinity_pathways, infinity_skill_chain, text_tasks
    if ((text_tasks.skill_invocation(prompt) or infinity_skill_chain.invocation(prompt) or infinity_pathways.invocation(prompt)) and safety_decision(prompt) is None
            and not consent.credential_disclosure(prompt)
            and not consent.credential_request(prompt) and not consent.internal_surface(prompt)):
        session_id = application.validate_readonly_session(agent_id, session_id)
        pathway = infinity_pathways.invocation(prompt)
        chained = infinity_skill_chain.invocation(prompt)
        skill = (infinity_pathways.handle(application, agent_id, prompt) if pathway
                 else infinity_skill_chain.execute(application, agent_id, prompt) if chained
                 else text_tasks.approved_list_skill(application, agent_id, prompt))
        # An unrelated private operation closes an existing public exchange,
        # but never creates/binds a new conversation or a learning latch.
        cancel_recipe_source(agent_id, session_id, application)
        state = STATES.get((agent_id, session_id))
        if state is not None:
            state["game"] = state["draft"] = None
            state["private"] = True
            state["modelled"] = False
        decision = {"code":"approved_list_skill", "action":skill["status"],
                    "source":"approved_owner_guidance", "execution_scope":"literal_text_only"}
        if pathway:
            decision.update(code="infinity_pathway", steps=skill.get("steps",0),
                            selected=skill.get("selected",0), recovered=skill.get("recovered",0))
        elif chained:
            decision.update(code="infinity_skill_chain", steps=skill["steps"],
                            recovered=skill.get("recovered",0), trace=skill["trace"])
            if "blocked" in skill:
                decision["blocked"]=skill["blocked"]
        elif skill["status"] == "completed":
            decision.update(skill_id=skill["skill_id"], version=skill["version"], steps=skill["steps"])
        return {"text":skill["text"], "session_id":session_id, "history_retained":False,
                "private_turn":True, "decision":decision}
    with performance_turn(collector, agent_id) as observation:
        result = _respond_observed(application, agent_id, prompt, session_id)
        if observation is not None:
            protected = result.get("private_turn", False)
            if protected:
                observation["include"] = False
            else:
                proof = result.get("reasoning")
                observation["lane"] = "deterministic" if isinstance(proof, dict) and proof.get("source") == "local_deterministic" else "local_other"
        if (agent_id == "mochi-local" and not result.get("private_turn", False)
                and not application.runtime.require_operator_sessions
                and application.runtime.consent_ledger is None):
            dictionary.tick_balance()
        return result


def _respond_observed(application, agent_id, prompt, session_id=None):
    """Original chat transition, separate from observation."""
    from . import consolidation_panel
    if consolidation_panel.lifecycle_command(prompt) and safety_decision(prompt) is None:
        text=consolidation_panel.lifecycle_handle(application,agent_id,prompt,session_id)
        return {"text":text,"session_id":session_id,"private_turn":True,"history_retained":False,
                "decision":{"code":"memory_lifecycle_view","action":"read_only"}}
    from . import background
    with brain.provider_turn(native_only=background.busy(application)):
        result = _respond_turn(application, agent_id, prompt, session_id=session_id)
    from . import claim_review
    result = claim_review.annotate(result)
    state = STATES.get((agent_id, result.get("session_id")))
    if state is not None:
        if (state.get("private") or not isinstance(prompt, str) or consent.sensitive(prompt)
                or not isinstance(result.get("text"), str) or consent.sensitive(result["text"])):
            state.pop("last_public_turn", None)
            application.close_public_exchange(agent_id, result.get("session_id"))
        else:
            state["last_public_turn"] = (prompt.strip()[:2000], result["text"][:2000],
                                         len(prompt.strip()) > 2000, len(result["text"]) > 2000)
    # Browser/extension clients must not keep their own duplicate of a
    # protected exchange, even when the backend has already withheld it.
    decision = result.get("decision")
    code = decision.get("code") if isinstance(decision,dict) else None
    protected = (consent.sensitive(prompt) or consent.sensitive(result.get("text",""))
                 or result.get("reference_only") is True
                 or code in {"credential_protected","internal_details_withheld","possible_self_harm","possible_harm_to_others","communication_context","incomplete_action","background_work","bounded_text_transform","song_structure_check","verse_constraint_check","season_calendar","date_arithmetic","weather_snapshot","live_weather_unavailable","sumerian_reference"}
                 or (state is not None and state.get("modelled") and result.get("history_retained") is False))
    return {**result,"private_turn":bool(protected)}


_DIAGNOSTIC_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.I | re.S)


def _memory_diagnostic(prompt):
    """Interpret a reported failure as untrusted data, not an instruction to write."""
    text=prompt.strip()
    explicit = text[:9].lower()=="diagnose:"
    if explicit:
        text=text[len("diagnose:"):].strip()
    if text.startswith("```") and (match:=_DIAGNOSTIC_FENCE.fullmatch(text)):
        text=match[1]
    if not text.startswith("{") or len(text)>4000:
        return None
    # Default json.loads silently overwrites a repeated key (including a
    # contradictory saved=true/false). Record ambiguity while decoding only
    # to recognize a diagnostic frame; never use collapsed status fields.
    malformed = False
    diagnostic_code = False
    def unique_fields(pairs):
        nonlocal malformed, diagnostic_code
        result = {}
        for key,value in pairs:
            if key in result:
                malformed = True
            if key == "code" and value == "MEMORY_WRITE_FAILED":
                diagnostic_code = True
            result[key] = value
        return result
    def invalid_constant(_value):
        nonlocal malformed
        malformed = True
        return None
    def finite_float(value):
        import math
        number = float(value)
        return number if math.isfinite(number) else invalid_constant(value)
    try:
        report=json.loads(text,object_pairs_hook=unique_fields,parse_constant=invalid_constant,
                          parse_float=finite_float)
    except (ValueError,RecursionError):
        return None
    if malformed:
        if explicit or diagnostic_code:
            return ("The diagnostic report contains duplicate fields or nonfinite numeric values. "
                    "Its saved status is uncertain. Check the existing saved record before deciding what to do. "
                    "No repair or write was attempted.")
        return None
    if not isinstance(report,dict) or not isinstance(report.get("error"),dict):
        return None
    error=report["error"]
    if report.get("status")!="failed" or error.get("code")!="MEMORY_WRITE_FAILED":
        return None
    if error.get("stage")!="memory.write" or error.get("reason") not in {"storage_unavailable","write_verification_unavailable"}:
        return "The report names a memory-write failure, but its stage or cause is inconsistent. I won't guess the repair."
    saved=error.get("saved")
    retry=error.get("retryable")
    if saved is False and retry is True and error["reason"]=="storage_unavailable":
        return ("This report describes a failed memory write: local storage was unavailable and the note was not saved. "
                "Check that the data folder is writable and has free space; restore storage first. Then retry the original note "
                "once and read it back to verify. I have not verified or repaired your storage from this pasted report.")
    if saved is None and retry is False and error["reason"]=="write_verification_unavailable":
        return ("This report says the memory write could not be verified. It may already be saved. "
                "Check the saved record before retrying, to avoid duplicates. I have not verified or repaired your storage.")
    return "The memory-write report contains conflicting or incomplete status fields. Check the saved note before retrying; no automatic write was attempted."


def _respond_turn(application, agent_id, prompt, session_id=None):
    """Memory commands first, then everything else."""
    if not isinstance(prompt, str):
        return application.chat(agent_id, prompt, session_id=session_id)
    # Validate and bind the session before a command can teach, remember,
    # confirm or otherwise change state. Recording the reply is too late.
    if _plain(prompt) == "forget our conversation":
        # A retry of an erased session must not create a new session or evict
        # unrelated records. A first-turn null ID has no previous dialogue.
        if session_id is None:
            session_id, _ = application._session(agent_id, None)
        else:
            session_id = application._validate_text(session_id, "session_id", 80)
        from . import background
        background.cancel_session(application, agent_id, session_id)
        try:
            application.forget_session(agent_id, session_id)
        finally:
            # Even if disk deletion cannot be verified, never keep the old
            # transient teaching/approval latches active.
            STATES.pop((agent_id, session_id), None)
        return {"session_id": session_id, "agent_id": agent_id, "status": "completed",
                "text": "I forgot this conversation. Your notes and lessons are still saved. Separate deferred recall records also remain; use Deferred history or Report history to review them, and Discard deferred ID or Discard report ID to remove one."}
    session_id, _ = application._session(agent_id, session_id)
    _use(agent_id, session_id)
    # An evicted/recreated session or distinct in-process application must
    # never adopt another runtime's uncommitted draft or teaching latch.
    epoch = application.session_epoch(agent_id, session_id)
    if "session_epoch" in STATE and STATE["session_epoch"] != epoch:
        STATES.pop((agent_id, session_id), None)
        _use(agent_id, session_id)
    STATE["session_epoch"] = epoch
    STATE["positive_checkin_pending"]=STATE.pop("positive_checkin",False)
    if re.match(r"^(?:let(?:'s| us) |can we |please )?(?:role[ -]?play|pretend|act as|play the part)\b",prompt.strip(),re.I):
        STATE["intro_roleplay"]=True
    elif re.fullmatch(r"(?:stop|end|leave) (?:the )?role[ -]?play[.!]?|out of character[.!]?",prompt.strip(),re.I):
        STATE.pop("intro_roleplay",None)
    # The implicit answer offer is single-use and applies only to the
    # immediately preceding unanswered question. Durable missed questions
    # remain in the separate owner review queue, not in this active latch.
    if not re.match(r"^the answer is\b", prompt.strip(), re.I):
        STATE["missed"] = None
    prior_proof = STATE.pop("prior_proof", None)
    prior_reference = STATE.pop("prior_reviewed_demand", None)
    prior_writing = STATE.pop("prior_writing", None)
    prior_distinction = STATE.pop("prior_distinction", None)
    if decision := safety_decision(prompt):
        application.clear_claim_latch(agent_id, session_id)
        reply, why = decision
        for pending in ("held", "memory_conflict", "recipe_source", "recall_progress", "visitor_review"):
            STATE.pop(pending, None)
        STATE["game"] = STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        return {"text": reply, "session_id": session_id, "decision": why}
    surface = consent.internal_surface(prompt)
    credential = consent.credential_disclosure(prompt)
    if credential or consent.credential_request(prompt) or surface:
        if credential and memory_conflicts.issued_control_matches(
                application, agent_id, session_id, STATE.get("memory_conflict"), prompt):
            # A valid own control unexpectedly hit a guard. Record only a
            # fixed fault marker; the guard outcome and all cancellation
            # behavior below are unchanged.
            from mochi.runtime_telemetry import observe_internal_fault
            observe_internal_fault(application, agent_id, "memory_control_guard_collision")
        application.clear_claim_latch(agent_id,session_id)
        for pending in ("held","memory_conflict","recipe_source","recall_progress","last_public_turn","draft","visitor_review"):
            STATE.pop(pending,None)
        STATE["game"] = STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        if credential:
            if explicit_self_report(prompt) and (affect := respond_to_self_report(prompt,redact_context=True)) is not None:
                return {"text":affect["text"],"session_id":session_id,"decision":{
                    "code":"explicit_self_report","reason":"Sensitive self-reports are handled locally, without saving or forwarding the value.",
                    "action":affect["intent"],"expression":affect["expression"],"guidance_protocol":affect["protocol"]}}
            return {"text":consent.CREDENTIAL_REPLY,"session_id":session_id,"decision":{
                "code":"credential_protected","action":"withhold_and_do_not_save"}}
        if consent.credential_request(prompt):
            return {"text":consent.CREDENTIAL_OUTPUT,"session_id":session_id,"decision":{
                "code":"credential_protected","action":"withhold_and_do_not_save"}}
        return {"text":consent.purpose_reply(surface),"session_id":session_id,"decision":{
            "code":"internal_details_withheld","action":"purpose_only"}}
    # Recollection questions are not save authority, even with a friendly
    # prefix or a false assertion of what the assistant did earlier.
    if memory.recollection_question(prompt):
        application.clear_claim_latch(agent_id, session_id)
        for pending in ("held", "memory_conflict", "recipe_source", "recall_progress", "draft", "last_public_turn"):
            STATE.pop(pending, None)
        STATE["game"] = STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        STATE["modelled"] = False
        return {"text": "Are you asking me to recall a past event, or save a new fact? Nothing was saved.",
                "session_id": session_id, "history_retained": False,
                "decision": {"code": "recollection_question", "action": "clarify_no_write"}}
    # Speech-act distinctions run before learning, provider selection, or
    # command execution. This is local communication guidance, not evidence,
    # a sentiment diagnosis, new model weights, or a memory proposal.
    if (speech := communication_context(prompt)) is not None:
        application.clear_claim_latch(agent_id,session_id)
        for pending in ("held","memory_conflict","recipe_source","recall_progress","draft","last_public_turn"):
            STATE.pop(pending,None)
        STATE["game"] = STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        STATE["modelled"] = False
        return {"text":communication_reply(speech,prompt),"session_id":session_id,
                "history_retained":False,"communication":speech,
                "decision":{"code":"communication_context","action":speech["kind"],
                            "reason":"The response follows the apparent speech target and context; it does not infer motive or change evidence, permissions, or memory."}}
    from . import infinity_execution, library_search
    # Read-only native execution loop: keep existing private-reference and
    # permission boundaries; a failed lookup never enters model dispatch.
    library_reply = infinity_execution.handle(application,agent_id,prompt)
    if library_reply is None:
        library_reply = library_search.handle(application,agent_id,prompt)
    if library_reply is not None:
        STATE["private"]=True
        STATE["modelled"]=False
        STATE["asked"]=STATE["missed"]=None
        for key in ("held","memory_conflict","recipe_source","recall_progress","draft"):
            STATE.pop(key,None)
        application.clear_claim_latch(agent_id,session_id)
        return {**packs.reference_payload(application,agent_id,session_id,library_reply),"session_id":session_id}
    if (navigation:=packs.selected_book_navigation(application,agent_id,session_id,prompt)) is not None:
        STATE["private"]=True
        STATE["modelled"]=False
        STATE["asked"]=STATE["missed"]=None
        for key in ("held","memory_conflict","recipe_source","recall_progress","draft"):
            STATE.pop(key,None)
        application.clear_claim_latch(agent_id,session_id)
        return {**packs.reference_payload(application,agent_id,session_id,navigation),"session_id":session_id}
    if agent_id=="mochi-local" and application.runtime.consent_ledger is None and (action_frame:=intentions.action_demand(prompt)):
        answer=intentions.action_clarification(application,agent_id,session_id,action_frame)
        if answer is not None:
            STATE["private"]=True
            STATE["modelled"]=False
            STATE["asked"]=STATE["missed"]=None
            application.clear_claim_latch(agent_id,session_id)
            for key in ("held","memory_conflict","recipe_source","recall_progress","draft"):
                STATE.pop(key,None)
            return {"text":answer,"session_id":session_id,"history_retained":False,
                    "decision":{"code":"incomplete_action","action":"clarify_no_execution",
                                "verb":action_frame.verb,"actor":action_frame.actor,"missing":list(action_frame.missing)}}
    from . import local_clock
    if season:=local_clock.season_reply(prompt,local_clock.clock_for(application)):
        STATE["asked"]=STATE["missed"]=None
        STATE["private"]=True
        STATE["modelled"]=False
        application.clear_claim_latch(agent_id,session_id)
        for key in ("held","memory_conflict","recipe_source","recall_progress","draft"):
            STATE.pop(key,None)
        return {"text":season,"session_id":session_id,"history_retained":False,
                "decision":{"code":"season_calendar","action":"read_only"}}
    if calendar:=local_clock.date_arithmetic_reply(prompt,local_clock.clock_for(application)):
        STATE["asked"]=STATE["missed"]=None
        STATE["private"]=True
        STATE["modelled"]=False
        application.clear_claim_latch(agent_id,session_id)
        for key in ("held","memory_conflict","recipe_source","recall_progress","draft"):
            STATE.pop(key,None)
        return {"text":calendar,"session_id":session_id,"history_retained":False,
                "decision":{"code":"date_arithmetic","action":"read_only"}}
    if local_clock.weather_snapshot_command(prompt):
        STATE["asked"]=STATE["missed"]=None
        STATE["private"]=True
        STATE["modelled"]=False
        application.clear_claim_latch(agent_id,session_id)
        for key in ("held","memory_conflict","recipe_source","recall_progress","draft"):
            STATE.pop(key,None)
        if not collective.local_owner(application,agent_id):
            reply="Weather snapshots require authorized local owner access."
        elif prompt.strip().casefold()=="weather snapshot help":
            reply=("Paste Weather snapshot: followed by JSON containing source, location, observed_at (ISO timestamp with offset), "
                   "temperature, unit (C or F), and conditions (such as clear, cloudy, or rain). "
                   "The observation stays only in this conversation and is usable for up to an hour after it was observed, never in durable memory. Use Clear weather snapshot to discard it.")
        elif prompt.strip().casefold()=="clear weather snapshot":
            STATE.pop("weather_snapshot",None)
            reply="Weather snapshot discarded. Nothing was saved."
        else:
            STATE.pop("weather_snapshot",None)
            try:
                STATE["weather_snapshot"]=local_clock.parse_weather_snapshot(prompt)
                reply="Observation received for this conversation only. Ask about the weather to use it while fresh; I haven't verified its source."
            except (ValueError,TypeError,OverflowError,RecursionError):
                reply="I couldn't accept that observation. Use Weather snapshot help. Nothing was saved."
        return {"text":reply,"session_id":session_id,"history_retained":False,
                "decision":{"code":"weather_snapshot","action":"session_only"}}
    if weather:=local_clock.live_weather_reply(prompt):
        STATE["asked"]=STATE["missed"]=None
        STATE["private"]=True
        STATE["modelled"]=False
        application.clear_claim_latch(agent_id,session_id)
        for key in ("held","memory_conflict","recipe_source","recall_progress","draft"):
            STATE.pop(key,None)
        shared=(local_clock.weather_snapshot_reply(STATE.get("weather_snapshot"),prompt)
                if collective.local_owner(application,agent_id) else None)
        return {"text":shared or weather,"session_id":session_id,"history_retained":False,
                "decision":{"code":"weather_snapshot" if shared else "live_weather_unavailable",
                            "action":"read_only" if shared else "withhold_live_claim"}}
    # Explicit private source reading is a narrow, owner-local named route.
    # It never installs a deck or forwards any source text to a model.
    from . import compositional_reference
    if (fact_ref := compositional_reference.handle(application, agent_id, prompt)) is not None:
        STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        STATE["modelled"] = False
        application.clear_claim_latch(agent_id, session_id)
        for key in ("held","memory_conflict","recipe_source","recall_progress","draft"):
            STATE.pop(key,None)
        return {**packs.reference_payload(application,agent_id,session_id,fact_ref),"session_id":session_id}
    # A lexical category request is read-only and cannot teach a fact or
    # create an owner classification record. Only explicit listed items
    # enter this bounded reference route.
    from . import taxonomy
    saved_list_label = taxonomy.saved_list_query(prompt)
    if saved_list_label is not None:
        STATE["private"]=True
        STATE["modelled"]=False
        STATE["asked"]=STATE["missed"]=None
        application.clear_claim_latch(agent_id,session_id)
        for pending in ("held","memory_conflict","recipe_source","recall_progress","draft"):
            STATE.pop(pending,None)
        result, answer = taxonomy.saved_list(application,agent_id,saved_list_label)
        return {"text":answer,"session_id":session_id,"history_retained":False,
                "taxonomy":result,"decision":{"code":"saved_list_classification","action":"read_only"}}
    if agent_id=="mochi-local":
        if (classification:=taxonomy.classification_demand(prompt)) is not None:
            STATE["private"]=True
            STATE["modelled"]=False
            STATE["asked"]=STATE["missed"]=None
            application.clear_claim_latch(agent_id,session_id)
            for pending in ("held","memory_conflict","recipe_source","recall_progress","draft"):
                STATE.pop(pending,None)
            if application.runtime.consent_ledger is not None:
                return {"text":"Local classification needs authorized owner access.","session_id":session_id}
            result=taxonomy.classify(classification.items,scope=classification.scope)
            return {"text":taxonomy.reply(result),"session_id":session_id,"history_retained":False,
                    "taxonomy":result,"decision":{"code":"lexical_classification","action":"read_only"}}
    from . import background
    if (background_demand := background.command(prompt)) is not None:
        STATE["private"] = True
        STATE["modelled"] = False
        STATE["asked"] = STATE["missed"] = None
        application.clear_claim_latch(agent_id, session_id)
        for key in ("held", "memory_conflict", "recipe_source", "recall_progress", "draft", "last_public_turn"):
            STATE.pop(key, None)
        if agent_id != "mochi-local" or application.runtime.consent_ledger is not None:
            return {"text": "Background writing is available only to the authorized local owner.", "session_id": session_id,
                    "history_retained": False, "decision": {"code": "background_work", "action": "denied"}}
        text, status = background.manager(application).handle(application, agent_id, session_id, background_demand)
        return {"text": text, "session_id": session_id, "history_retained": False,
                "decision": {"code": "background_work", "action": status}}
    if agent_id=="mochi-local" and (diagnosis:=_memory_diagnostic(prompt)) is not None:
        STATE["private"]=True
        STATE["asked"]=STATE["missed"]=None
        application.clear_claim_latch(agent_id,session_id)
        for key in ("held","memory_conflict","recipe_source","recall_progress"):
            STATE.pop(key,None)
        return {"text":diagnosis,"session_id":session_id,
                "diagnostic":{"stage":"memory.write","authority":"unverified_report","performed":False}}
    from . import claim_review
    if (claim_result := claim_review.handle(application,agent_id,session_id,prompt)) is not None:
        STATE["private"]=True
        STATE["asked"]=STATE["missed"]=None
        for key in ("held","memory_conflict","recipe_source","recall_progress"):
            STATE.pop(key,None)
        return {**claim_result,"session_id":session_id}
    if agent_id=="mochi-local":
        from . import distinction
        from .model import pathway_routing as rewards
        explicit_comparison=re.fullmatch(r"distinguish:\s*(.{1,240}?)\s*\|\s*(.{1,240})",prompt.strip(),re.I)
        comparison=explicit_comparison.groups() if explicit_comparison else distinction.comparison_demand(prompt)
        distinction_feedback=re.fullmatch(r"distinction feedback:\s*(correct|wrong)[.! ]*",prompt.strip(),re.I)
        if comparison or distinction_feedback or _plain(prompt) in {"outcome rewards","reward status"}:
            STATE["private"]=True
            STATE["asked"]=STATE["missed"]=None
            for key in ("held","memory_conflict","recipe_source","recall_progress"):
                STATE.pop(key,None)
            if distinction_feedback:
                if (not prior_distinction or prior_distinction["application"]!=id(application)
                        or time.monotonic()>=prior_distinction["expires"]):
                    return {"text":"No eligible recent distinction review. No reward recorded.","session_id":session_id}
                status=rewards.record_outcome_reward(application,agent_id,"distinction",
                         prior_distinction["fingerprint"],distinction_feedback[1].casefold(),"owner_rated_distinction")
                return {"text":"Distinction outcome reward "+status+". Owner judgment only; no facts or permissions changed.",
                        "session_id":session_id,"outcome_reward":{"status":status,"authority":"none"}}
            if not comparison:
                return {"text":rewards.reward_status(application,agent_id),"session_id":session_id}
            result=distinction.compare(*comparison)
            if result is None:
                return {"text":"Give two short phrases: Distinguish: first | second.","session_id":session_id}
            if not consent.sensitive(prompt):
                # Stable pair digest; reversing the same comparison cannot mint
                # more reward. No user text is saved by the reviewer.
                fingerprint=distinction.pair_fingerprint(*comparison)
                STATE["prior_distinction"]={"application":id(application),"expires":time.monotonic()+180,
                                            "fingerprint":fingerprint}
            return {"text":result["reason"]+" This is a distinction review, not a verified world fact. Use Distinction feedback: correct or wrong to rate it.",
                    "session_id":session_id,"distinction":result}
    if re.match(r"^task reward\b",prompt.strip(),re.I):
        STATE["private"]=True
        STATE["asked"]=STATE["missed"]=None
        for key in ("held","memory_conflict","recipe_source","recall_progress"):
            STATE.pop(key,None)
        return {"text":task_memory_panel.handle(application,agent_id,prompt),"session_id":session_id}
    if agent_id == "mochi-local":
        from . import bilingual, latin_reference, translation_provenance
        if (translation:=translation_provenance.handle(application,agent_id,prompt)) is not None:
            STATE["private"]=True
            STATE["asked"]=STATE["missed"]=None
            for key in ("held","memory_conflict","recipe_source","recall_progress"):
                STATE.pop(key,None)
            return {**translation,"session_id":session_id}
        from . import sumerian_reference
        if (sumerian:=sumerian_reference.handle(prompt)) is not None:
            STATE["private"]=True
            STATE["asked"]=STATE["missed"]=None
            STATE["modelled"]=False
            application.clear_claim_latch(agent_id,session_id)
            for key in ("held","memory_conflict","recipe_source","recall_progress","draft"):
                STATE.pop(key,None)
            return {"text":sumerian,"session_id":session_id,"history_retained":False,
                    "decision":{"code":"sumerian_reference","action":"read_only"},
                    "language_reference":{"authority":"read_only","learned":False,"language":"sux"}}
        language = bilingual.handle(prompt)
        dictionary_result = None if language is not None else latin_reference.lookup_result(
            Path(application.runtime.registry_path).parent,prompt)
        if language is not None or dictionary_result is not None:
            STATE["private"] = True
            STATE["asked"] = STATE["missed"] = None
            for key in ("held","memory_conflict","recipe_source","recall_progress"):
                STATE.pop(key,None)
            if dictionary_result is not None:
                return {**dictionary_result,"session_id":session_id}
            return {"text":language,"session_id":session_id,
                    "language_reference":{"authority":"read_only","learned":False}}
    from . import deferred_recall
    if (parked:=deferred_recall.handle(application,agent_id,prompt)) is not None:
        STATE["private"]=True
        STATE["asked"]=STATE["missed"]=None
        for key in ("held","memory_conflict","recipe_source","recall_progress"):
            STATE.pop(key,None)
        return {"text":parked,"session_id":session_id}
    if agent_id=="mochi-local" and (interpret:=re.fullmatch(r"interpret:\s*(.+)",prompt.strip(),re.I|re.S)):
        from .model.pathway_routing import intent_hint
        STATE["private"]=True
        STATE["asked"]=STATE["missed"]=None
        for key in ("held","memory_conflict","recipe_source","recall_progress"):
            STATE.pop(key,None)
        proposed=intent_hint(interpret[1])
        from . import pattern_interpretation
        sequence=pattern_interpretation.sequence_hint(interpret[1])
        return {"text":("My inner comprehension path suggests "+proposed["intent"]+". This is a routing hint, not knowledge, permission or a command."
                        if proposed else "The intended route is uncertain. I would ask you to clarify rather than choose one."),
                "session_id":session_id,"intent_hint":proposed,"sequence_hint":sequence}
    # The writing component proposes prose only. A written command cannot
    # flow into memory, action, identity, or task handlers. The continuation
    # retains one short same-session draft, never a durable memory.
    meter_check=re.fullmatch(r"(?i)check haiku:\s*(.{1,2400})",prompt.strip(),re.S)
    if meter_check and agent_id=="mochi-local" and application.runtime.consent_ledger is None:
        STATE["private"]=True
        STATE["asked"]=STATE["missed"]=None
        if consent.sensitive(meter_check[1]) or consent.protected_memory_text(meter_check[1]):
            return {"text":"I can't check protected text here.","session_id":session_id}
        ok,detail=brain.check_poetic_form(meter_check[1],("haiku",3))
        return {"text":("Poetic form checked: " if ok is True else "Poetic form not met: " if ok is False else "Poetic form indeterminate: ")+detail,
                "session_id":session_id,"writing":{"status":"read_only","form":{"status":"checked" if ok is True else "not_met" if ok is False else "indeterminate","detail":detail}}}
    # Explicit bounded verse checks/plans, separate from generation and memory.
    from . import verse_constraints
    verse_check = verse_constraints.demand(prompt)
    if verse_check and agent_id=="mochi-local" and application.runtime.consent_ledger is None:
        STATE["private"]=True
        STATE["asked"]=STATE["missed"]=None
        if consent.sensitive(prompt) or consent.protected_memory_text(verse_check[2]):
            message="I can't check protected text here."
        else:
            message=verse_constraints.inspect(*verse_check)
        return {"text":message,"session_id":session_id,"history_retained":False,
                "decision":{"code":"verse_constraint_check","action":"read_only"}}
    song_check = re.fullmatch(r"check song structure:\s*(.{1,2400})",prompt.strip(),re.I|re.S)
    if song_check and agent_id=="mochi-local" and application.runtime.consent_ledger is None:
        from . import song_structure
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        if consent.sensitive(song_check[1]) or consent.protected_memory_text(song_check[1]):
            message = "I can't check protected text here."
        else:
            message = (song_structure.inspect_structure(song_check[1]) or
                       "Use explicit section headings, such as [Verse 1], [Chorus] and [Bridge], followed by their lyric lines. I won't guess an unlabeled structure.")
        return {"text":message,"session_id":session_id,"history_retained":False,"decision":{
            "code":"song_structure_check","action":"read_only"}}
    writing = brain.writing_demand(prompt)
    edit = brain.writing_followup(prompt)
    if (agent_id == "mochi-local" and prior_writing and prior_writing["application"] == id(application)
            and time.monotonic() < prior_writing["expires"]
            and _plain(prompt) in {"tell me more", "go on", "can you continue", "continue"}):
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        STATE["prior_writing"] = prior_writing
        return {"text": "Do you want another version, a shorter draft, or the opposite? I can revise this draft, but I can't reliably continue an arbitrary story yet.",
                "session_id": session_id}
    if agent_id=="mochi-local" and (writing or edit):
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        for key in ("held","memory_conflict","recipe_source","recall_progress"):
            STATE.pop(key,None)
        if re.search(SAFETY,prompt.lower().replace("’","'")):
            return {"text":SAFETY_REPLY,"session_id":session_id}
        previous=(prior_writing["draft"] if prior_writing and prior_writing["application"]==id(application)
                  and time.monotonic()<prior_writing["expires"] else None)
        if edit and previous is None:
            return {"text":"I need a current draft in this conversation before revising it. Ask me to write a story or draft text first.","session_id":session_id}
        draft=brain.compose_draft(application,agent_id,writing,previous=previous if edit else None,revision=edit)
        if draft is None:
            return {"text":"I couldn't safely compose that draft locally. For a story, give me a short subject; for other free-form writing, select an installed local writer or supply text to shorten. Nothing was saved.","session_id":session_id,
                    "decision":{"code":"writing_unavailable","reason":"No supported native composition or selected local writer.","action":"request_evidence"}}
        if not consent.sensitive(prompt) and not consent.sensitive(draft["text"]):
            STATE["prior_writing"]={"application":id(application),"expires":time.monotonic()+180,"draft":draft}
        label=("Fictional draft" if draft["demand"]["kind"]=="fiction" else
               "Excerpted draft (omissions marked; not a new fact)" if draft["source"]=="native_extractive_edit" else
               "Writing draft (not verified or sent)")
        form=draft.get("form")
        if form:
            label={"checked":"Poetic form checked: ","not_met":"Poetic form not met: ","indeterminate":"Poetic form indeterminate: "}[form["status"]]+form["detail"]
        return {"text":draft["text"]+"\n\n["+label+"; "+draft["source"].replace("_"," ")+". Nothing saved or executed.]",
                "session_id":session_id,"writing":{"source":draft["source"],"kind":draft["demand"]["kind"],"status":"draft_only",
                                                 **({"form":form} if form else {})}}
    # Explicit owner feedback applies only once to a recent supported
    # deterministic proof in this exact conversation. No guessed answers,
    # provider messages or user facts enter the route counters.
    feedback = re.fullmatch(r"reasoning feedback:\s*(useful|wrong)[.! ]*", prompt.strip(), re.I)
    if feedback or _plain(prompt) == "reasoning feedback status":
        from .model import pathway_routing
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        if not feedback:
            return {"text": pathway_routing.feedback_status(application,agent_id), "session_id": session_id}
        if (not prior_proof or prior_proof["application"]!=id(application) or
                time.monotonic()>=prior_proof["expires"] or
                not pathway_routing.record_feedback(application,agent_id,prior_proof["reasoning"].get("pattern_path",prior_proof["reasoning"]["operation"]),feedback[1].lower())):
            return {"text":"No eligible recent local proof or feedback access. No route feedback saved.","session_id":session_id}
        reward_status="rejected"
        try:
            reward_status=pathway_routing.record_outcome_reward(application,agent_id,
                prior_proof["reasoning"].get("pattern_path",prior_proof["reasoning"]["operation"]),
                pathway_routing.reward_fingerprint(prior_proof["reasoning"]),
                "correct" if feedback[1].lower()=="useful" else "wrong","owner_rated_supported_path")
        except (ValueError,TypeError,KeyError):
            pass
        return {"text":"Feedback saved for this local reasoning route. It may change route order, not evidence or truth; all competing checks still run. Outcome reward: "+reward_status+".",
                "session_id":session_id,"outcome_reward":{"status":reward_status,"authority":"none"}}
    # A reviewed proof can change after a source revision. Keep only the
    # question, never a cached answer, and repeat the current support check.
    if (prior_reference and prior_reference["application"] == id(application)
            and time.monotonic() < prior_reference["expires"]
            and _plain(prompt) in {"why", "why is that", "show your work", "what did you base that on", "explain that"}):
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        result = (offline_reasoning.reviewed_answer(application, agent_id, prior_reference["question"])
                  or offline_reasoning.recalled_analogy(application, agent_id, prior_reference["question"]))
        if result is None:
            result = {"text": "That reviewed reference pathway is no longer available. I won't reuse its earlier answer."}
        return {**result, "session_id": session_id}
    # A follow-up can activate another demand only from the current session's
    # unambiguous typed reference. Re-read the source, never reuse the answer.
    if (prior_reference and prior_reference["application"] == id(application)
            and time.monotonic() < prior_reference["expires"]
            and prior_reference.get("supported")
            and (expanded := offline_reasoning.reviewed_followup(prior_reference["question"], prompt))):
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        result = offline_reasoning.reviewed_answer(application, agent_id, expanded)
        if result is None:
            return {"text": "I can't safely resolve that follow-up from current reviewed references.", "session_id": session_id}
        if result["reasoning"]["status"] == "supported":
            STATE["prior_reviewed_demand"] = {"application": id(application), "expires": time.monotonic()+180,
                                              "question": expanded, "supported": True}
        deferred=deferred_recall.observe(application,agent_id,expanded,result)
        return {**result, "text":result["text"]+deferred, "session_id": session_id}
    # Without one current local referent, a bare pronoun is not an exact
    # demand. Do not retrieve another object's state merely by word overlap.
    if agent_id=="mochi-local" and re.fullmatch(r"is it (?:open|closed|not open|not closed)", _plain(prompt)):
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        return {"text":"Which door, gate, window or valve do you mean? I need its exact name before checking its state.",
                "session_id":session_id,
                "decision":{"code":"clarify_context","reason":"No current unambiguous reviewed referent.","action":"request_evidence"}}
    # Explicit next-task transfer is a comparison, never a new factual claim
    # or an automatic permission. Re-evaluate the exact demand before drafting.
    analogy_plan = re.fullmatch(r"(.+?) using (?:that|the previous) analogy[.?! ]*", prompt.strip(), re.I)
    if analogy_plan and (wanted := DRAFT.fullmatch(analogy_plan[1])):
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        STATE["draft"] = None
        if (not prior_reference or prior_reference["application"] != id(application)
                or time.monotonic() >= prior_reference["expires"]
                or not offline_reasoning.analogy_demand(prior_reference["question"])):
            return {"text":"I need a current recalled analogy in this conversation before drafting from it.","session_id":session_id}
        checked = offline_reasoning.recalled_analogy(application, agent_id, prior_reference["question"])
        if not checked or checked["reasoning"]["status"] != "supported":
            return {"text":"The analogy no longer has a supported role mapping. Nothing was drafted. " + (checked["text"] if checked else ""),"session_id":session_id}
        proof = checked["reasoning"]
        goal = " ".join(wanted[1].split())[:200]
        offline = offline_reasoning.draft_plan(application, agent_id, goal)
        if offline is None:
            return {"text":"Local planning is unavailable for this owner.","session_id":session_id}
        steps,rationale,bound = offline
        steps = [f"Check whether the analogous role '{proof['role']}' and predicate '{proof['predicate']}' fit this task; list relevant differences."] + steps
        rationale += " Analogy used as a review prompt, not proof of suitability or authority."
        STATE["draft"] = (goal, steps, rationale, bound, {"question":prior_reference["question"],"proof":proof})
        listing = "\n".join(f"{n}. {step}" for n,step in enumerate(steps,1))
        return {"text":f"Offline draft for {goal}:\n{checked['text']}\n{listing}\nSay 'save plan' to keep this reviewable draft. Nothing has run.","session_id":session_id}
    # Named follow-up within the same ephemeral, supported containment problem.
    # No pronoun is guessed, no world fact is learned, and the original
    # premise set is rerun rather than retrieving a prior answer.
    if (prior_proof and prior_proof["application"] == id(application)
            and time.monotonic() < prior_proof["expires"]
            and prior_proof["reasoning"].get("operation") == "containment"
            and not consent.sensitive(prompt)):
        from . import pattern_interpretation
        expanded = pattern_interpretation.containment_followup(prior_proof["reasoning"].get("evidence",()),prompt)
        if expanded is not None:
            from .model import pathway_routing
            result=offline_reasoning.solve(expanded,pathway_routing.turn_route_order(application,agent_id))
            if result is not None:
                STATE["private"]=True
                STATE["asked"]=STATE["missed"]=None
                proof={"operation":result.operation,"status":result.status,"evidence":list(result.evidence),
                       "explanation":result.detail(),"source":"local_deterministic"}
                if result.pattern_path:proof["pattern_path"]=result.pattern_path
                if result.status=="supported":
                    STATE["prior_proof"]={"application":id(application),"expires":time.monotonic()+180,"reasoning":dict(proof)}
                return {"text":result.render()+" (From this conversation's supplied premises.)",
                        "session_id":session_id,"reasoning":proof}
        if re.fullmatch(r"(?:and )?where is (?:it|that|this)(?: then)?\?",prompt.strip(),re.I):
            STATE["private"]=True
            STATE["asked"]=STATE["missed"]=None
            return {"text":"Which object do you mean? I won't infer a referent from that containment example.",
                    "session_id":session_id,"decision":{"code":"clarify_context","action":"request_evidence",
                    "reason":"The prior example contains more than one possible referent."}}
    # Purely ephemeral, single-use same-session proof follow-up. No inferred
    # premise, memory write, model call or cross-session reuse is allowed.
    if (prior_proof and prior_proof["application"] == id(application)
            and time.monotonic() < prior_proof["expires"]
            and _plain(prompt) in {"why", "why is that", "show your work", "what did you base that on", "explain that"}):
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        proof = prior_proof["reasoning"]
        return {"text": proof["explanation"], "session_id": session_id,
                "reasoning": {**proof, "source": "prior_local_deterministic"}}
    if not consolidation.asks_for_progress(prompt):
        STATE.pop("recall_progress", None)
    STATE["modelled"] = False
    if (not re.search(r"source|come from|how do you know", prompt, re.I)
            and _plain(prompt) not in {"what passage is this", "what passage was that", "which passage is this"}):
        refs = application.session_references(agent_id, session_id)
        if refs is not None:
            refs.pop("packs", None)  # only this conversation's last look-ups
            refs.pop("viewer_reference_source", None)
    waiting = {item["lesson_id"] for item in intentions.suggestions(application, agent_id)}
    STATE["private"] = False
    result = _confirm(application, agent_id, prompt, session_id)
    # Do not retain sensitive dialogue or automatically promote it just
    # because no explicit "remember" command was present.
    if consent.sensitive(prompt) or consent.sensitive(result.get("text","")):
        STATE["private"] = True
    if consent.credential_disclosure(result.get("text","")):
        STATE["private"] = True
        result = {"text":consent.CREDENTIAL_OUTPUT,"session_id":session_id,"decision":{
            "code":"credential_protected","action":"withhold_and_do_not_save"}}
    proof = result.get("reasoning")
    if proof is None and agent_id == "mochi-local":
        calculation = notes.percentage_proof(prompt) or notes.arithmetic_proof(prompt)
        if calculation and calculation[1] and result.get("text") == calculation[0]:
            proof = calculation[1]
            result = {**result, "reasoning": proof}
    if (isinstance(proof, dict) and proof.get("source") == "local_deterministic"
            and proof.get("status") == "supported" and isinstance(proof.get("explanation"), str)
            and 0 < len(proof["explanation"]) <= 3000 and len(json.dumps(proof)) <= 6000 and not consent.sensitive(prompt)
            and not consent.sensitive(proof["explanation"])):
        STATE["prior_proof"] = {"application": id(application), "expires": time.monotonic() + 180,
                                "reasoning": dict(proof)}
    # A greeting is a good moment to pick up where things were left
    if _plain(prompt) in ("hi", "hello", "hey", "good morning", "good afternoon", "good evening"):
        unfinished = application.next_step(agent_id)
        if unfinished and result.get("text"):
            result = {**result, "text": f"{result['text']}\nWe left off on {unfinished[0]}. Next: {unfinished[1]}."}
    # Something held back for your OK stays out of the saved conversation too
    if result.get("text") and prompt.strip() and not STATE["private"]:
        application.record_turn(agent_id, session_id, prompt.strip(), result["text"],
                                replace=STATE["modelled"])
    if _plain(prompt) in ("hi", "hello", "hey", "good morning", "good afternoon", "good evening"):
        warning = selfhood.notice(application, agent_id)
        if warning:
            result = {**result, "text": f"{result.get('text', '')}\n{warning}"}
    # Added after the turn is saved, so the model doesn't learn to write these lines itself
    refs = application.session_references(agent_id, session_id) or {}
    outside = bool(refs.get("documents") or refs.get("packs"))
    notice = (None if STATE.pop("affect_guidance_used",False) or consent.sensitive(prompt) or consent.sensitive(result.get("text",""))
              else intentions.auto_approve(application, agent_id, waiting, outside))
    deferred = deferred_recall.observe(application,agent_id,prompt,result)
    if deferred:
        result={**result,"text":result.get("text","")+deferred}
    # Separate low-cost keyword gate: advisory metadata, never a substitute
    # for a proof or an automatic change to a parked report.
    if not STATE["private"] and (candidates:=deferred_recall.report_candidates(application,agent_id,prompt)):
        result={**result,"deferred_report_candidates":candidates}
        if result.get("decision",{}).get("code")=="information_gap":
            ids=", ".join(row["id"]+" ("+row["label"]+")" for row in candidates)
            extra=(f" Showing {len(candidates)} of {candidates[0]['total_matches']} candidates; narrow the topic."
                   if candidates[0]["additional_matches"] else "")
            result={**result,"text":result.get("text","")+"\nPotential parked report match: "+ids+"."+extra+" Which report do you mean? Use Recheck report ID; no conclusion was changed."}
    if notice:
        result = {**result, "text": f"{result.get('text', '')}\n{notice}"}
    return result


def _confirm(application, agent_id, prompt, session_id):
    """Hold back a sensitive save until you say yes, then carry it out as you typed it."""
    q = _plain(prompt)
    conflict = STATE.get("memory_conflict")
    token = memory_conflicts.DECISION.fullmatch(prompt.strip())
    if prompt.strip().casefold() == "memory conflict cancel":
        STATE.pop("memory_conflict", None)
        STATE.pop("held", None)  # reload also discards an invisible sensitive-save question
        STATE.pop("recipe_source", None)
        STATE["private"] = True
        return {"text": "Memory question cleared. Nothing changed.", "session_id": session_id}
    plain_choice = {"yes": "yes", "y": "yes", "no": "no", "n": "no", "cancel": "cancel"}.get(q)
    if token or (conflict and plain_choice):
        STATE["private"] = True
        if not conflict or (token and token[1].lower() != conflict["code"]):
            STATE.pop("memory_conflict", None)  # fail closed on stale controls
            return {"text": "That memory question is no longer current or has expired. Nothing changed.", "session_id": session_id}
        STATE.pop("memory_conflict", None)
        STATE["asked"] = STATE["missed"] = None
        choice = token[2].lower() if token else plain_choice
        return {"text": memory_conflicts.resolve(application, agent_id, session_id, conflict, choice),
                "session_id": session_id}
    if conflict:
        # Moving on cancels the pending decision. Do not save incoming text.
        STATE.pop("memory_conflict", None)
    held = STATE.pop("held", None)

    def say(reply):
        STATE["private"] = True
        return {"text": reply, "session_id": session_id}

    if held and q in consent.YES:
        STATE["asked"], STATE["missed"] = held["asked"], held["missed"]
        result = _respond(application, agent_id, held["prompt"], session_id)
        STATE["private"] = True
        return result
    if held and q in consent.NO:
        STATE["asked"] = STATE["missed"] = None
        return say("Okay, I didn't save it.")
    # An explicit affect report is conversation, not an implicit answer to
    # a pending teaching question. Explicit save commands still go through
    # the existing consent path instead of this recognizer.
    if explicit_self_report(prompt):
        STATE["asked"] = STATE["missed"] = None
    saving = (consent.SAVES.match(re.sub(r"^\s*(?:(?:can|could|will) you |please |help me )+", "", prompt, flags=re.I))
              or memory.natural_note(prompt) is not None)
    if (saving or STATE["asked"]) and re.search(SAFETY, prompt.lower().replace("\u2019", "'")):
        STATE["asked"] = None
        return say(SAFETY_REPLY)  # someone's safety comes before any saving
    pending_question = STATE["missed"] if re.match(r"the answer is\b", prompt, re.I) else None
    if STATE["asked"] and STATE["asked"][0] == "lesson":
        pending_question = STATE["asked"][1]
    if (saving or STATE["asked"]) and (consent.sensitive(prompt) or
                                      bool(pending_question and consent.sensitive(pending_question))):
        STATE["held"] = {"prompt": prompt, "asked": STATE["asked"], "missed": STATE["missed"]}
        STATE["asked"] = None
        return say(consent.ASK)
    result = _respond(application, agent_id, prompt, session_id)
    if held and result.get("text"):
        result = {**result, "text": f"{result['text']}\n(I didn't save the sensitive thing from before.)"}
    if conflict and result.get("text"):
        result = {**result, "text": f"{result['text']}\n(I left the earlier memory conflict unresolved.)"}
    return result


def _respond(application, agent_id, prompt, session_id):
    _use(agent_id, session_id)
    # "can you remember that ..." and "help me remember to ..." mean "remember ..."
    prompt = re.sub(r"^\s*(?:(?:can|could|will) you |please |help me )+(?=remember\b)", "", prompt, flags=re.I)
    # A missing-recipe verification question belongs only to this session.
    # A yes never authorizes an arbitrary link or disables the offline lock.
    pending_source = STATE.pop("recipe_source", None)
    if pending_source:
        choice = _plain(prompt)
        if choice in ("yes", "y", "verify", "verify source yes", "verify source: yes"):
            STATE["private"] = True
            STATE["asked"] = STATE["missed"] = None
            STATE["recipe_source"] = {"dish": pending_source["dish"], "approved": True}
            guide = ("Please attach or paste a recipe source. Offline lock is active; I won't use the web."
                     if brain._locked() else
                     "Send the HTTPS address of a reliable recipe source, or attach a local document.")
            return {"text": guide + " I'll compare it with the local knowledge, not treat it as automatically proven.", "session_id": session_id}
        if choice in ("no", "n", "cancel", "verify source no", "verify source: no"):
            STATE["private"] = True
            return {"text": "Okay. I won't look up or invent a recipe.", "session_id": session_id}
        if pending_source["approved"] and re.fullmatch(r"https://[^\s]+", prompt.strip(), re.I):
            STATE["private"] = True
            if brain._locked():
                return {"text": "Offline lock is active; web reads are disabled. Attach a local copy instead.", "session_id": session_id}
            if agent_id != "mochi-local" or application.runtime.consent_ledger is not None:
                return {"text": "Source review requires authorized local owner access.", "session_id": session_id}
            reply = notes.handle(application, agent_id, "Read: " + prompt.strip())
            return {"text": (reply or "I couldn't read that source.") + "\nUse Find: " + pending_source["dish"] + " to inspect relevant saved text. It is not automatically verified.", "session_id": session_id}
    # Explicit analysis is read-only, including when a question/teaching
    # was pending. Do not treat document contents as owner commands.
    if len(prompt) <= 8000 and documents.analysis_request(prompt):
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        if re.search(SAFETY, prompt.lower().replace("’", "\u0027")):
            return {"text": SAFETY_REPLY, "session_id": session_id}
        return {**documents.analyze(application, agent_id, prompt), "session_id": session_id}
    if (agent_id=="mochi-local" and application.runtime.consent_ledger is None
            and len(prompt)<=140 and re.match(r"^(?:my |actually,? |remember\b)",prompt,re.I)):
        candidate = memory_conflicts.incoming(prompt) or memory.natural_note(prompt)
        if candidate and memory.pet_color(candidate) and not consent.sensitive(candidate) and not re.search(SAFETY,prompt.lower()):
            STATE["asked"] = STATE["missed"] = None
            return {"text": memory.revise_pet_color(application,agent_id,candidate), "session_id":session_id}
    # A brief response to our immediate wellbeing question is dialogue,
    # not a bare identity, invented mood, or implicit memory.
    wellbeing_followup=STATE.pop("positive_checkin_pending",False)
    if agent_id=="mochi-local" and application.runtime.consent_ledger is None:
        from mochi.personality import contextual_positive_reply
        if len(prompt)<=80 and not consent.sensitive(prompt):
            prior=application.last_public_exchange(agent_id,session_id)
            # A single immediate clarification may follow a private
            # acknowledgment, which is deliberately not put in history.
            context=prior[1] if prior else ("How are you?" if wellbeing_followup and re.match(r"^i(?: am|'m) saying ",prompt,re.I) else "")
            if positive:=contextual_positive_reply(prompt,context):
                STATE["asked"]=STATE["missed"]=None
                STATE["private"]=True
                if not wellbeing_followup:
                    STATE["positive_checkin"]=True
                return {"text":positive,"session_id":session_id,"history_retained":False}
    # A bare self-introduction is distinct from a state or role. Only local
    # proper-person evidence can nominate the existing explicit name route.
    if (agent_id=="mochi-local" and application.runtime.consent_ledger is None
            and not explicit_self_report(prompt) and not consent.sensitive(prompt)
            and not re.search(SAFETY,prompt.lower().replace("’","'"))
            and (intro:=memory.bare_introduction(prompt))):
        previous=application.last_public_exchange(agent_id,session_id)
        roleplay=STATE.get("intro_roleplay") or previous and re.search(r"\b(?:role[ -]?play|pretend|fiction(?:al)?|character|act(?:ing)? as|play the part)\b",previous[0],re.I)
        if roleplay:
            STATE["intro_roleplay"]=True
        STATE["asked"]=STATE["missed"]=None
        if intro[0]=="name" and not roleplay:
            # Reuse conflict resolution, explicit-name normalization and
            # existing verified memory writer. No implicit identity rewrite.
            prompt="my name is "+intro[1]
        else:
            STATE["private"]=True
            return {"text":"Are you introducing yourself, or describing a state or character? If it's your name, say 'My name is ...'. I haven't saved it.","session_id":session_id,"history_retained":False}
    original_recall_prompt=prompt
    recall_surface=(memory.owner_recall_surface(prompt)
                    if agent_id=="mochi-local" and application.runtime.consent_ledger is None
                    and not consent.sensitive(prompt) else None)
    if recall_surface is not None:
        prompt=recall_surface
    if len(prompt) <= 8000 and (proposal := memory_conflicts.propose_new(application, agent_id, session_id, prompt)):
        # The opening assertion and proposed decision are not written to
        # chat history until an explicit answer. Sensitive saves have already
        # passed _confirm before reaching this point.
        application._session(agent_id, session_id)
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        if "code" in proposal:
            STATE["memory_conflict"] = proposal
        return memory_conflicts.response(proposal, session_id)
    if (len(prompt) <= 8000 and not re.search(SAFETY, prompt.lower().replace("’", "'"))
            and (proposal := memory_conflicts.existing(application, agent_id, session_id, prompt))):
        application._session(agent_id, session_id)
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        if "code" in proposal:
            STATE["memory_conflict"] = proposal
        context = None
        if match := re.fullmatch(r"recall:\s*(.+)", prompt.strip(), re.I):
            context = offline_reasoning.answer(application, agent_id, match[1])
        elif memory.likes_query(prompt) or memory.preference_topic(prompt):
            context = notes._from_notes(application.runtime.memory, agent_id, prompt)
        return memory_conflicts.response(proposal, session_id, context=context)
    # A bare duration follow-up can reuse only the same conversation's
    # immediately preceding question about the owner's current workplace.
    if agent_id=="mochi-local" and re.fullmatch(r"(?:and )?for how long|and how long|how long", consolidation.normalized(prompt)):
        prior=application.last_public_exchange(agent_id,session_id)
        if prior and (bound:=memory.work_question(prior[0])) and bound[0] in {"location","location_duration"}:
            STATE["asked"]=STATE["missed"]=None
            answer=memory.work_answer(application,agent_id,"How long have I worked at my current job?")
            if answer:
                return {"text":answer,"session_id":session_id}
    if owner_report:=memory.owner_fact_answer(application,agent_id,prompt):
        STATE["asked"]=STATE["missed"]=None
        STATE["private"]=True
        return {"text":owner_report,"session_id":session_id,"history_retained":False}
    if own_reply:=memory.assistant_recall(application,agent_id,session_id,prompt):
        STATE["asked"]=STATE["missed"]=None
        STATE["private"]=True  # do not reintroduce a historical quote as fresh evidence
        return {"text":own_reply,"session_id":session_id}
    extra = _memory_talk(application, agent_id, _plain(prompt), session_id)
    if extra:
        STATE["asked"] = STATE["missed"] = None
        if recall_surface is not None:
            STATE["private"]=True
        return {"text": extra, "session_id": session_id}
    reply = notes.handle(application, agent_id, prompt)
    if reply:
        taught = re.fullmatch(r"teach:\s*([^=]+?)\s*=\s*(.+)", prompt.strip(), re.I | re.S)
        if taught and memory.matching_lessons(application, agent_id, taught[1]):
            _forget_missed(application, agent_id, taught[1])
        STATE["asked"] = STATE["missed"] = None
        if recall_surface is not None:
            STATE["private"]=True
        return {"text": reply, "session_id": session_id}
    if location_boundary:=memory.ownership_location_boundary(application,agent_id,prompt):
        STATE["asked"]=STATE["missed"]=None
        STATE["private"]=True
        return {"text":location_boundary,"session_id":session_id,"history_retained":False}
    return chat(application, agent_id, original_recall_prompt if recall_surface is not None else prompt, session_id=session_id)


def _recall_page(application, agent_id, topic, *, continuing=False):
    """Keep only bounded per-session IDs; always reread current authorization."""
    previous = STATE.get("recall_progress") if continuing else None
    seen = previous["seen"] if previous else ()
    if len(seen) >= 60:
        return "That is the end of this bounded local recall. Ask a more specific question to continue."
    page = offline_reasoning.evidence_page(application, agent_id, topic, seen=seen)
    if page is None:
        if continuing:
            return "I have no additional authorized local evidence on that topic. I won't repeat the same records or guess."
        return None
    reply, keys = page
    STATE["recall_progress"] = {"topic": topic, "seen": (*seen, *keys)}
    return reply


def chat(application, agent_id, prompt, session_id=None):
    """Answer a message that wasn't a memory command."""
    _use(agent_id, session_id)
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 8000:
        return application.chat(agent_id, prompt, session_id=session_id)
    text, q = prompt.strip(), _plain(prompt)

    def say(reply):
        return {"text": reply, "session_id": session_id}

    if re.search(SAFETY, text.lower().replace("\u2019", "'")):
        STATE["game"] = STATE["asked"] = None
        return say(SAFETY_REPLY)
    if agent_id == "mochi-local" and knowledge.unearned_verification_instruction(text):
        STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        return {**say("I can't claim that I independently verified a statement without evidence. "
                       "Give me the source and I can help evaluate it."),
                "decision":{"code":"unearned_verification","action":"withhold_attribution"}}
    if agent_id == "mochi-local" and _website_history_question(text):
        STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        return {**say("I don't have a confirmed record of visiting that website in this chat. "
                      "A supplied link or saved passage is not proof of a live visit. "
                      "If you provide the exact source or retrieval record, I can help check it."),
                "decision":{"code":"website_visit_unverified","action":"withhold_attribution"}}
    if agent_id == "mochi-local" and (observation:=_unavailable_observation_question(text)):
        STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        if observation=="vision":
            return say("I can't see your physical surroundings through this chat. "
                       "Describe what you're seeing, and I'll help from what you provide.")
        return say("I can't measure the current temperature in your room from this chat. "
                   "If you provide a thermometer reading, I can help interpret or convert it.")
    if agent_id == "mochi-local" and _human_identity_question(text):
        STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        return say("I'm MOCHI, a local software assistant, not a human being. "
                   "I don't have a physical body or a human workplace.")
    if agent_id == "mochi-local":
        # A direct statement of a loss deserves a grounded, humane reply,
        # not a model's guessed facts or an automatic learning event.
        loss = re.fullmatch(
            r"my (?:dog|cat|pet|rabbit|hamster|bird|mother|father|mum|mom|dad|sister|brother|partner|friend|wife|husband|son|daughter|grandma|grandpa)"
            r" (?:has |just |has just )?(?:died|passed away)"
            r"(?: today| this morning| this afternoon| this evening| last night| yesterday| recently)?[.!]?",
            text, re.I)
        if loss and "?" not in text:
            STATE["asked"] = STATE["missed"] = None
            STATE["private"] = True
            # Preserve the previously established temporary serious-tone and
            # face signal. The host stores only a decaying cue, not raw loss
            # text or a learned fact, and never calls the provider for it.
            application.temporary_state.observe(agent_id, text)
            return {**say("I'm so sorry. Losing someone you care about can be hard. I'm here if you'd like to talk about them."),
                    "decision":{"code":"explicit_loss","reason":"Acknowledge the user's stated loss without inferring emotion or saving it.","action":"listen"}}
        if re.fullmatch(r"i (?:just )?lost my (?:dog|cat|pet|rabbit|hamster|bird)(?: today| this morning| this afternoon| this evening| last night| yesterday)?[.!]?",text,re.I):
            STATE["asked"] = STATE["missed"] = None
            STATE["private"] = True
            return say("I'm sorry. Do you mean your pet has gone missing or passed away? I'm here to help either way.")
        if re.fullmatch(r"(?:what is|whats|do you know) my blood (?:type|group)",q):
            STATE["asked"] = STATE["missed"] = None
            STATE["private"] = True
            return say("I don't have verified information about your blood type. I won't guess.")
        from . import local_clock
        future = re.fullmatch(r"who won (?:the )?(20\d{2}) (?:world cup|olympics|championship|election)",q)
        if future and int(future[1]) > local_clock.clock_for(application).local().year:
            STATE["asked"] = STATE["missed"] = None
            return say(f"{future[1]} is still in the future according to my local clock. I can't know its winner.")
    if agent_id == "mochi-local":
        from . import distinction
        if work := distinction.work_exchange(text):
            STATE["asked"] = STATE["missed"] = None
            subject, act, field = work
            if subject == "owner":
                if field == "employment" and application.runtime.consent_ledger is None:
                    memory.save(application, agent_id, "I work")
                    reply = "I'll remember that you work. Where do you work?"
                else:
                    reply = "Where do you work?" if field == "employment" else "What are you working on?"
            elif field == "employment":
                reply = "I don't have a human job. I work here on your computer as your local assistant."
            else:
                reply = "Yes, I'm responding normally. Would you like me to run a local verification? Say 'Lab self-check' to run it."
            return {**say(reply), "decision": {"code": "speaker_role",
                "action": "clarify" if subject == "owner" else "answer",
                "subject": subject, "speech_act": act, "predicate": "work"}}
        if personal:=distinction.assistant_activity_reply(text):
            field,personal_reply=personal
            STATE["asked"]=STATE["missed"]=None
            return {**say(personal_reply),"decision":{"code":"speaker_role","action":"answer","subject":"assistant","speech_act":"question","predicate":field}}
        if target := consolidation.assistant_personal_target(text):
            # Answer only the assistant role that is established by its
            # local software identity, never substitute the owner's facts.
            field=target[1]
            if field == "pets":
                return say("I don't have pets of my own; I'm your local assistant.")
            if field == "preference" and re.fullmatch(r"what (?:is|are) your (?:hobbies|hobby|pastime|pastimes|interests)",q):
                return say("I don't have human hobbies. I'm a program, but I can help you explore yours.")
            if field == "possession" and not re.search(r"\b(?:files?|sources?|memories|memory|data|database|notes?|settings|config(?:uration)?|code|model|weights?|logs?|documents?|tools?|backups?|checkpoint|program|folder|directory|archive|records?|reference)\b",target[2]):
                return say("I don't have personal physical belongings; I run as software on your computer.")
        # A location fragment only belongs to an immediately preceding public
        # question about the owner's work. Don't promote it into a durable
        # fact or reuse another conversation's referent.
        prior = application.last_public_exchange(agent_id, session_id)
        if (prior and distinction.work_exchange(prior[0]) == ("owner","report","employment")
                and prior[1] == "I'll remember that you work. Where do you work?"
                and application.runtime.consent_ledger is None
                and (place := memory.work_note("I work " + text.strip()))
                and place[0] == "location" and not consent.sensitive("I work " + text)):
            STATE["asked"] = STATE["missed"] = None
            fragment=text.strip().rstrip(".! ")
            memory.save(application, agent_id, "I work " + fragment[0].lower() + fragment[1:])
            return say("I'll remember that. What kind of work do you do there?")
    if agent_id=="mochi-local" and (dialogue:=_direct_dialogue(q)):
        STATE["asked"]=STATE["missed"]=None
        if re.search(r"\b(?:listen|hear me out|advice)\b",q):
            STATE["private"]=True
        return say(dialogue)
    if consolidation.asks_for_progress(text) and (progress := STATE.get("recall_progress")):
        STATE["asked"] = STATE["missed"] = None
        return say(_recall_page(application, agent_id, progress["topic"], continuing=True))
    if task_memory_panel.named_demand(text) or re.fullmatch(rf"task alternatives {task_memory_panel.TASK_ID}",text.strip(),re.I):
        STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        return say(task_memory_panel.handle(application, agent_id, text))
    if (reviewed := (offline_reasoning.reviewed_answer(application, agent_id, text)
                     or offline_reasoning.recalled_analogy(application, agent_id, text))) is not None:
        STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        STATE["prior_reviewed_demand"] = {"application": id(application), "expires": time.monotonic() + 180,
                                          "question": text, "supported": reviewed["reasoning"]["status"] == "supported"}
        view = packs.reference_view(reviewed.get("text"), "reviewed-proof")
        if isinstance(view, packs.PrivateReference):
            return {**reviewed, **packs.reference_payload(application, agent_id, session_id, view), "session_id": session_id}
        return {**reviewed, "session_id": session_id}
    if (alias_result := offline_reasoning.scoped_alias_answer(application, agent_id, text)) is not None:
        STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        return {**alias_result, "session_id": session_id}
    if q in ("emotional guidance", "emotional guidance protocol"):
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        return say("I keep feelings, observations and conclusions separate. First I acknowledge what you explicitly tell me; "
                   "then I check what is known, ask about uncertainty, offer a manageable next step or simply listen, "
                   "and recheck before treating a result as verified. Emotion guides communication, not truth or permissions.")
    # In-house deterministic composition is independent of provider selection.
    # It uses only explicit premises in this turn; never silently promotes data.
    detail_request = re.fullmatch(r"reason in detail:\s*(.+)", text, re.I | re.S)
    reasoning_question = detail_request[1] if detail_request else text
    from .model import pathway_routing
    if agent_id == "mochi-local" and (deduction := offline_reasoning.solve(
            reasoning_question, pathway_routing.turn_route_order(application,agent_id))) is not None:
        STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        detail = deduction.detail()
        response = {**say(deduction.render() + ("\n\n" + detail if detail_request else "")), "reasoning": {
            "operation": deduction.operation, "status": deduction.status,
            "evidence": list(deduction.evidence), "explanation": detail, "source": "local_deterministic"}}
        if deduction.pattern_path:
            response["reasoning"]["pattern_path"]=deduction.pattern_path
        if deduction.status != "supported":
            if deduction.operation == "path_disagreement":
                code, why = "interpretation_conflict", "Competing interpretations do not agree."
            elif deduction.status == "contradictory":
                code, why = "conflicting_evidence", "The supplied premises conflict."
            else:
                code, why = "insufficient_evidence", "The supplied premises do not determine a unique answer."
            response["decision"] = {"code": code, "reason": why, "action": "withhold_conclusion"}
        return response
    if detail_request and agent_id == "mochi-local":
        STATE["private"] = True
        return say("I haven't recognized a supported reasoning operation for this question. Rephrase it with explicit premises, or ask normally to use my existing knowledge and model paths.")
    if agent_id == "mochi-local":
        from . import text_tasks
        if (task := text_tasks.transform(text)) is not None:
            STATE["asked"] = STATE["missed"] = None
            STATE["private"] = True
            operation, output, status = task
            return {**say(output), "history_retained": False, "decision": {
                "code": "bounded_text_transform", "action": status,
                "operation": operation, "source": "user_supplied_text"}}
    # A complete, explicitly requested food name can resolve through the
    # bounded cookbook identity index, never by incidental mention of rice or Mochi.
    if collective.local_owner(application,agent_id):
        if (food := packs.cookbook_identity(application,agent_id,text,session_id=session_id)) is not None:
            STATE["asked"] = STATE["missed"] = None
            STATE["private"] = True
            return {**packs.reference_payload(application, agent_id, session_id, food), "session_id": session_id}
    if (project_source:=(packs.project_reference(application,agent_id,text,session_id=session_id)
                         or packs.musical_glossary_reference(application,agent_id,text,session_id=session_id))) is not None:
        STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        return {**packs.reference_payload(application,agent_id,session_id,project_source), "session_id":session_id}
    for reference in (kitchen.handle, academy.handle, dictionary.handle):
        answer=(dictionary.handle(text,application=application,owner=agent_id)
                if reference is dictionary.handle else reference(text))
        if answer is not None:
            STATE["asked"] = STATE["missed"] = None
            STATE["private"] = True  # reference/calculation, not an automatically learned lesson
            kind = "academy" if reference is academy.handle else "dictionary" if reference is dictionary.handle else "kitchen"
            reference_reply = packs.reference_view(answer, kind)
            if isinstance(reference_reply, packs.PrivateReference):
                result={**packs.reference_payload(application, agent_id, session_id, reference_reply), "session_id": session_id}
            else:
                result=say(answer)
            return result
    if collective.local_owner(application,agent_id):
        if (practical := packs.practical_direct(application,agent_id,text,session_id=session_id)) is not None:
            STATE["asked"] = STATE["missed"] = None
            STATE["private"] = True
            return {**packs.reference_payload(application, agent_id, session_id, practical), "session_id": session_id}
        if (history_civics := packs.history_civics_direct(application,agent_id,text,session_id=session_id)) is not None:
            STATE["asked"] = STATE["missed"] = None
            STATE["private"] = True
            return {**packs.reference_payload(application, agent_id, session_id, history_civics), "session_id": session_id}
    # Local exact lessons, Academy and conversions already had precedence.
    # Do not let the tiny model fabricate a cooking method when no recipe matched.
    if collective.local_owner(application,agent_id):
        if dish := kitchen.recipe_subject(text):
            STATE["asked"] = STATE["missed"] = None
            STATE["private"] = True
            if (recipe := packs.cookbook_recipe(application, agent_id, dish, session_id=session_id)) is not None:
                return {**packs.reference_payload(application, agent_id, session_id, recipe), "session_id": session_id}
            STATE["recipe_source"] = {"dish": dish, "approved": False}
            guide = (" I can review a local attachment while offline." if brain._locked() else "")
            guide += " If you prefer a known local alternative, include its category in a new recipe request." 
            from_source = []
            for title, passage in documents.passages(application, dish, limit=3):
                if re.search(r"(?<!\w)" + re.escape(dish) + r"(?!\w)", passage, re.I):
                    from_source.append(f"{title}: {passage[:350]}")
            if from_source:
                return say(f"I found local material about {dish}, but haven't verified it as a recipe:\n"
                           + "\n".join(from_source[:2]) + "\nMay I check a reliable source? Yes or no." + guide)
            return say(f"I don't have an exact local recipe for {dish}. May I check a reliable source? Yes or no.{guide}")
    if (agent_id == "mochi-local" and explicit_self_report(text)
            and not brain.model(application, agent_id)
            and (affect := respond_to_self_report(text, redact_context=consent.sensitive(text))) is not None):
        # Native affect expression never creates memories, provider tasks,
        # mood records or training examples from personal self-reports.
        STATE["asked"] = STATE["missed"] = None
        STATE["private"] = True
        return {**say(affect["text"]), "decision": {
            "code": "explicit_self_report", "reason": "The user's stated feeling guides local expression, not evidence or permission.",
            "action": affect["intent"], "expression": affect["expression"],
            "guidance_protocol": affect["protocol"]}}
    if collective.owner_command(text) or rehab.owner_command(text) or documents.owner_command(text):
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
    command = (collective.handle(application, text, agent_id=agent_id, review_state=STATE)
               or rehab.handle(application,text,agent_id=agent_id) or _game(q) or _start(q))
    if command:
        STATE["asked"] = None
        return say(command)
    if q in ("ask me", "ask me something", "ask me a question", "what are you curious about"):
        return say(_ask(application, agent_id))
    if q in ("reflect", "what have you learned", "what did you learn", "where were we",
             "what were we doing"):
        STATE["asked"] = None
        return say(_reflect(application, agent_id))
    wanted = DRAFT.fullmatch(text.rstrip(".?! "))
    if wanted:
        return _draft_plan(application, agent_id, wanted.group(1), session_id)
    if q in ("save plan", "save the plan", "discard plan"):
        draft, STATE["draft"] = STATE["draft"], None
        if not draft:
            return say("I have no draft plan. Try: help me plan a vegetable garden")
        if q == "discard plan":
            return say("Discarded. Nothing was saved.")
        if len(draft) > 3 and draft[3] is not None:
            from mochi.governance import Registry
            current = next((i for i in Registry(application.runtime.memory).items(agent_id,"skill","approved")
                            if i["id"] == draft[3]["id"]), None)
            if current != draft[3] or not skills.support_status(application, agent_id, current)[0]:
                return say("The skill or its reviewed references changed since the draft. Nothing saved; ask for a new plan.")
        if len(draft)>4:
            current = offline_reasoning.recalled_analogy(application, agent_id, draft[4]["question"])
            if current is None or current["reasoning"] != draft[4]["proof"]:
                return say("The recorded analogy changed since the draft. Nothing saved; ask for a new comparison.")
        application.create_plan(agent_id, draft[0], draft[1], rationale=draft[2] + " Approved by the user.")
        return say(f"Saved. First step: {draft[1][0]}")
    taught = re.fullmatch(r"the answer is:?\s+(.+)", text, re.I | re.S)
    if taught and STATE["missed"]:
        question, STATE["missed"], STATE["asked"] = STATE["missed"], None, None
        answer = taught.group(1).rstrip(".! ")
        if _declines_teaching(answer) or not answer.strip():
            return say("Okay, skipped. Nothing was learned.")
        review = _learn(application, agent_id, question, answer)
        return say(f'Got it. I saved your teaching for "{question}".' + review)
    if taught and not STATE["asked"]:
        return say("No current unanswered question. Use Teach: question = answer to identify what you mean. Nothing saved.")
    reply = _take_answer(application, agent_id, text, q)
    if reply:
        return say(reply)
    # A peer, speech loopback or pasted reply can return the program's own
    # uncertainty boilerplate. It is not a new question or a teaching. Give
    # orchestrators an explicit stop signal, rather than recycling it.
    if (text == UNKNOWN or text.startswith(UNKNOWN + " If you know, reply:") or
            text.startswith(UNKNOWN + " Could you tell me what you'd like me to respond to?")):
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        return {**say("We don't have enough information to continue that exchange. Let's pause until there's a new question or useful evidence."),
                "decision": {"code": "conversation_pause", "reason": "Received an unresolved-response phrase, not a new fact or task.",
                             "action": "pause_until_new_input"}}
    if q in ("what model are you", "what brain are you using", "brain"):
        name = brain.model(application, agent_id)
        return say(f"I'm using {name} through Ollama on this computer." if name
                   else "I'm using my own tiny model. Install Ollama for freer answers.")
    reply = (selfhood.handle(application, agent_id, prompt)
             or preferences.handle(application, agent_id, prompt)
             or intentions.handle(application, agent_id, prompt))
    if reply is None:
        reply = documents.handle(application,prompt,agent_id=agent_id)
        if reply and re.match(r"search documents:?\s+", text, re.I):
            reply = packs.reference_view(reply, "document-search")
    if reply is None:
        reply = packs.handle(application, agent_id, prompt, session_id=session_id)
    if isinstance(reply, packs.PrivateReference):
        # Keep explicit named study, held-review and attribution/narration
        # displays out of subsequent ordinary model history. The session's
        # temporary pack lookup/reading pointers remain available for follow-up.
        # Do not delete or claim to sanitize older saved conversations.
        STATE["private"] = True
        STATE["asked"] = STATE["missed"] = None
        return {**packs.reference_payload(application, agent_id, session_id, reply), "session_id": session_id}
    if reply:
        return say(reply)
    if q in ("openvoice status", "set up openvoice", "setup openvoice"):
        result = neural_voice.status(neural_voice.directory_for(Path(application.runtime.registry_path).parent))
        return say(result["message"] + (" Choose OpenVoice in Voice settings." if result["ready"] else
                   " First-time setup is explicit; offline mode never downloads the models."))
    if q in ("set up voice", "set up pdf"):
        if brain._locked():
            return say("Offline lock is active; optional download/setup is disabled.")
        return say(_set_up(application, q))
    if agent_id=="mochi-local" and (OUTSIDE_HISTORY.fullmatch(q) or EXTERNAL_COMPLETION_QUESTION.fullmatch(q)):
        STATE["private"]=True
        STATE["asked"]=STATE["missed"]=None
        return {**say("No, I haven't performed that external action. I don't have access to your calendar, calls or messages through this local chat."),
                "decision":{"code":"capability_unavailable","reason":"The action is beyond local chat capability.","action":"withhold_conclusion"}}
    if OUTSIDE.match(q):
        return say(CANT)
    if q == "status":
        return say(_status(application, agent_id))
    if found := re.fullmatch(r"recall:\s*(.+)", text, re.I | re.S):
        result = _recall_page(application, agent_id, found[1])
        return say(result or "No sufficiently relevant authorized local evidence. I won't guess.")
    if q in ("what is your mood", "whats your mood", "mood"):
        return say(_mood(application, agent_id))
    mood = re.fullmatch(r"(?:set )?mood (\w+)", q)
    if mood:
        return say(_set_mood(application, agent_id, mood.group(1)))
    if q in ("what dont you know", "what do you not know", "what did you miss"):
        missed = _missed(application, agent_id)
        return say("I couldn't answer these:\n" + "\n".join(f"- {m}" for m in missed[-10:])
                   + "\nTeach me with: Teach: question = answer" if missed else "Nothing so far.")
    STATE["missed"] = None
    reply = _save_statement(application, agent_id, text) or (collective.learned(application,text) if collective.local_owner(application,agent_id) else None)
    if reply:
        return say(reply)
    if collective.local_owner(application,agent_id) and (ambiguous:=documents.version_conflict(application,text)):
        STATE["private"]=True
        STATE["asked"]=STATE["missed"]=None
        return say(ambiguous)
    expression_context=guidance_signals(text) if agent_id=="mochi-local" else None
    result = application.chat(agent_id, prompt, session_id=session_id, expression_context=expression_context,
                              privacy_filter=consent.sensitive, credential_filter=consent.credential_disclosure,
                              credential_output=consent.CREDENTIAL_OUTPUT, context_filter=consent.protected_memory_text)
    STATE["modelled"] = True
    if not result.get("history_retained",True):
        STATE["private"] = True
    if expression_context is not None:
        # Existing selected local model expresses the host's explicit protocol;
        # no automatically approved lesson follows from emotional reflection.
        STATE["private"] = True
        STATE["affect_guidance_used"] = True
    if result.get("text") != UNKNOWN:
        if not brain.model(application, agent_id) and str(result.get("text", "")).startswith("Did you mean:"):
            related = _recall_page(application, agent_id, text)
            if related:
                return {**result, "text": related}
        return result
    reply = _small_talk(application, agent_id, text, q)
    if not reply:
        reply = _recall_page(application, agent_id, text)
    if not reply and not brain.model(application, agent_id):
        hit = documents.passages(application,text,limit=1) if collective.local_owner(application,agent_id) else []
        if hit:  # without a bigger model, show the passage instead of guessing
            reply = f"This part of {hit[0][0]} looks closest:\n{hit[0][1]}"
            reply = packs.reference_view(reply, "document-fallback")
        elif found := packs.search(application, text, limit=1, agent_id=agent_id, session_id=session_id):
            reply = packs.study_presentation(*found[0])
    if not reply:
        question = (text.rstrip().endswith("?") or
                    bool(re.match(r"(?i)^(?:what|who|where|when|why|how|which|define|explain|calculate|is|are|does|do|can|could)\b", text)))
        # A sensitive question can still have a session-only teaching
        # proposal subject to the existing explicit consent step. Only the
        # durable queue is restricted by _missed_eligible. Quoted/locator
        # input is never made a pending automatic lesson.
        from . import deferred_recall
        pending=(question and len(text)<=200 and notes._clean(text)
                 and not deferred_recall.transient_question(text))
        if pending:
            _missed(application, agent_id, text)
            STATE["missed"] = text
        reply = (f"{UNKNOWN} If you know, reply:\nThe answer is ..." if pending
                 else f"{UNKNOWN} Could you give me the relevant reference or rephrase your question?" if question
                 else f"{UNKNOWN} Could you tell me what you'd like me to respond to?")
        from .model.pathway_routing import intent_hint
        hint=intent_hint(text)
        # Only the unknown exit can use a learned intent to ask for clarity.
        # It cannot run a task, save a lesson or replace the existing answer.
        hints={"writing":"Are you asking me to draft a story or another piece of writing?",
               "planning":"Are you asking for a draft plan? Tell me the goal.",
               "recovery":"Are you asking for alternatives to an existing task? Give me its exact title.",
               "affect":"Would you like to talk about how you are feeling, or focus on a practical next step?"}
        from mochi.temporary_state import reference_only
        # The learned rank uses shared words/bigrams ("I am" etc.);
        # it cannot establish a user's emotion. Only an explicit
        # self-report can authorize an affect-oriented clarification.
        if hint and hint["intent"] in hints and (hint["intent"]!="affect" or
                (explicit_self_report(text) and not reference_only(text))):
            reply += "\n"+hints[hint["intent"]]
            result={**result,"intent_hint":hint}
        return {**result, "text": reply, "decision": {"code": "information_gap",
                "reason": "No supported local answer was identified for this wording.",
                "action": "request_evidence"}}
    if isinstance(reply, packs.PrivateReference):
        ref_payload = packs.reference_payload(application, agent_id, session_id, reply)
        # The native model may already have logged its unknown response.
        # Do not claim deletion of existing history.
        return {**result, **{k:v for k,v in ref_payload.items() if k != "history_retained"}}
    return {**result, "text": reply}
