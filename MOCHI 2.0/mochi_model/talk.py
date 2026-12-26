"""Everyday conversation and small games, in plain Python.

Order: safety, a game in progress, then MOCHI's own model, then small talk.
So anything MOCHI was trained to say still wins over the replies here.
To add your own replies, add a line to CHAT: (pattern, [replies]).
"""
import json
import random
import re
from datetime import datetime
from pathlib import Path

from . import collective, notes

UNKNOWN = "I don't know that yet."
STATE = {"game": None, "answer": None, "tries": 0, "last": None}

SAFETY = (r"\b(kill(ing)? myself|suicid\w*|want to die|wanna die|end my life|hurt(ing)? myself|"
          r"self.?harm\w*|don'?t want to (be here|be alive|live))\b")
SAFETY_REPLY = ("I'm really glad you told me, and I want you to be safe. I'm only a small program, "
                "so please talk to a person now. In Canada or the US, call or text 9-8-8. "
                "If you are in immediate danger, call 911. Is there someone who can be with you?")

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
    (r"good (morning|afternoon|evening)( mochi)?", ["Good {part}{name}! How is it going?"]),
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
    return re.sub(r"\s+", " ", text).strip()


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
                "guess the number, rock paper scissors, flip a coin, roll a die. Type help for memory commands.")
    if re.fullmatch(r"(tell me )?(a )?joke|make me laugh", q):
        STATE["last"] = "joke"
        return random.choice(JOKES)
    if re.fullmatch(r"(tell me )?(a |a fun )?(fun )?fact", q):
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


def _small_talk(application, agent_id, text, q):
    store = application.runtime.memory
    named = re.fullmatch(r"(?:my name is|call me) ([a-zA-Z][a-zA-Z' -]{0,30})[.!]*", text.strip(), re.I)
    if named:
        name = named.group(1).strip()
        application.remember(agent_id, f"my name is {name}", category="note", source="chat_command")
        return f"Nice to meet you, {name}. I'll remember your name."
    known = notes._from_notes(store, agent_id, "what is my name")
    name = ", " + known[len("Your name is "):-1] if known else ""
    hour = datetime.now().hour
    part = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
    for pattern, replies in CHAT:
        if re.fullmatch(pattern, q):
            return random.choice(replies).format(name=name, part=part)
    return None


def _missed(application, text=None):
    """Keep a short list of questions MOCHI couldn't answer."""
    path = Path(application.runtime.registry_path).parent / "unknown.json"
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            items = []
    except (OSError, ValueError):
        items = []
    if text and text not in items:
        items = (items + [text])[-50:]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(items, indent=2), encoding="utf-8")
    return items


def chat(application, agent_id, prompt, session_id=None):
    """Answer a message that wasn't a memory command."""
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 8000:
        return application.chat(agent_id, prompt, session_id=session_id)
    text, q = prompt.strip(), _plain(prompt)

    def say(reply):
        return {"text": reply, "session_id": session_id}

    if re.search(SAFETY, text.lower().replace("\u2019", "'")):
        STATE["game"] = None
        return say(SAFETY_REPLY)
    reply = collective.handle(application, text) or _game(q) or _start(q)
    if reply:
        return say(reply)
    if q in ("what dont you know", "what do you not know", "what did you miss"):
        missed = _missed(application)
        return say("I couldn't answer these:\n" + "\n".join(f"- {m}" for m in missed[-10:])
                   + "\nTeach me with: Teach: question = answer" if missed else "Nothing so far.")
    result = application.chat(agent_id, prompt, session_id=session_id)
    if result.get("text") != UNKNOWN:
        return result
    reply = collective.learned(application, text) or _small_talk(application, agent_id, text, q)
    if not reply:
        if len(text) <= 200:
            _missed(application, text)
        reply = f"{UNKNOWN} You can teach me:\nTeach: {text[:100].rstrip('?. ')} = your answer"
    return {**result, "text": reply}
