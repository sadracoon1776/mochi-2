"""Memory commands handled by plain Python, so the small model isn't needed."""
import ast
import difflib
import operator
import re
from datetime import datetime

from mochi.ingestion import SourceScanner

from . import knowledge, local_clock, memory
from mochi import retrieval


def _clean(text):
    return re.sub(r"[^\w ]|_", "", text.lower()).strip()  # letters and digits of any language


OPS = {ast.Add: operator.add, ast.Sub: operator.sub,
       ast.Mult: operator.mul, ast.Div: operator.truediv}


def _calculate(node):
    """Work out + - * / only, so typed text is never run as code."""
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        return OPS[type(node.op)](_calculate(node.left), _calculate(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_calculate(node.operand)
    raise ValueError("not simple maths")


def _tools(command, clock=None):
    if command in ("what time is it", "what is the time", "whats the time"):
        return (clock.local() if clock else datetime.now()).strftime("It is %I:%M %p.")
    if command in ("what is the date", "what is todays date", "whats todays date", "whats the date", "what day is it"):
        return (clock.local() if clock else datetime.now()).strftime("Today is %A, %B %d, %Y.")
    relative = re.fullmatch(r"what (?:day|date) (?:is|was|will be) (yesterday|today|tomorrow|\d{4}-\d{2}-\d{2})",command)
    if relative and clock:
        try: return clock.day(relative[1]).strftime("%A, %B %d, %Y.")
        except ValueError: return "Please give a valid calendar date."
    sum_text = re.sub(r"^(what is|whats|calculate)\s+", "", command)
    for words, sign in (("plus", "+"), ("minus", "-"), ("times", "*"),
                        ("multiplied by", "*"), ("divided by", "/")):
        sum_text = re.sub(rf"(?<=\d)\s*\b{words}\b\s*(?=\d)", f" {sign} ", sum_text)
    if len(sum_text) <= 100 and re.fullmatch(r"[\d\s.+\-*/()x]+", sum_text) and re.search(r"\d\s*[+\-*/x]", sum_text):
        try:
            result = _calculate(ast.parse(sum_text.replace("x", "*").strip(), mode="eval").body)
            return str(round(result, 6))
        except ZeroDivisionError:
            return "I can't divide by zero."
        except (SyntaxError, ValueError, OverflowError):
            return None
    return None


def _stuck_target(rest, titles):
    """Split what follows "blocked 2" into (plan name, reason). Reason None means unclear."""
    rest = rest.strip()
    if rest.startswith(":"):
        return None, rest[1:].strip()
    opening = re.match(r"(?:in|on)\s+", rest, re.I)
    if not opening:
        return None, re.sub(r"^because\s+", "", rest, flags=re.I)
    tail = rest[opening.end():]
    parts = re.split(r"\s*:\s*|\s+because\s+", tail, maxsplit=1, flags=re.I)
    lowered = tail.lower()
    if len(parts) == 2:
        return parts[0], parts[1].strip()
    if any(lowered in title.lower() for title in titles):
        return tail, ""
    for title in sorted(titles, key=len, reverse=True):
        if lowered.startswith(title.lower() + " "):
            return title, tail[len(title):].strip(" ,;-")
    words = {w for title in titles for w in re.findall(r"\w{3,}", title.lower())} - {"the", "and", "for", "my"}
    first = re.findall(r"\w+", lowered)[:2]
    if words.intersection(first):  # looks like part of a plan name run into the reason
        return None, None
    return None, rest


def _plans(application, agent_id, text, command):
    plan = re.match(r"plan:\s*([^=]+?)\s*=\s*(.+)", text, re.I | re.S)
    done = re.fullmatch(r"(?:step )?done (?:step )?(\d+)(?: (?:in|on) (.+))?", command)
    upcoming = re.fullmatch(r"(?:next step|whats next|what's next|what is next|what is the next step)"
                            r"(?: (?:in|on|for) (.+))?", command)
    aside = re.fullmatch(r"(?:drop|pause) plan(?: (.+))?", command)
    resume = re.fullmatch(r"resume plan(?: (.+))?", command)
    stuck = re.fullmatch(r"(?:step )?blocked (\d+)(?:(?=\s*:)|\s+|$)(.*)", text.rstrip(".?! "), re.I | re.S)
    if not (plan or done or stuck or upcoming or aside or resume or command == "show plans"):
        return None
    if plan:
        steps = [step.strip() for step in plan.group(2).split(";") if step.strip()]
        if not plan.group(1).strip():
            return "A plan needs a name: Plan: title = first step; second step"
        if not 1 <= len(steps) <= 50 or len(plan.group(1)) > 200 or any(len(x) > 200 for x in steps):
            return "Use 1 to 50 steps, each under 200 characters, separated by ;"
        application.create_plan(agent_id, plan.group(1), steps)
        return "Plan saved."
    planner = application.runtime.task_planning_access(agent_id, adapter=application._adapters[agent_id])
    everything = planner.list_plans()  # newest first
    open_plans = [p for p in everything if p["status"] not in ("completed", "paused")]
    named = (done and done.group(2)) or (upcoming and upcoming.group(1)) \
        or (aside and aside.group(1)) or (resume and resume.group(1))
    reason = ""
    if stuck:
        picked, reason = _stuck_target(stuck.group(2), [p["title"] for p in open_plans])
        if reason is None:
            return f"I'm not sure which plan you mean, so I changed nothing. Say: blocked {stuck.group(1)} in <plan name>: reason"
        named = picked
    if named:  # "done 1 in garden" picks a plan by part of its title
        pool = [p for p in everything if p["status"] == "paused"] if resume else open_plans
        wanted = named.strip().lower()
        matches = [p for p in pool if p["title"].lower() == wanted] \
            or [p for p in pool if wanted in p["title"].lower()]
        if not matches:
            return f"I found no {'set-aside' if resume else 'unfinished'} plan matching '{named}'."
        if len({p["title"].lower() for p in matches}) > 1:  # same name twice: take the newest
            return "That matches more than one plan: " + ", ".join(p["title"] for p in matches[:5])
        matches = matches[:1]
        if resume:
            everything = matches
        else:
            open_plans = matches
    if resume:
        paused = [p for p in everything if p["status"] == "paused"]
        if not paused:
            return "No plan is set aside."
        planner.set_plan_status(paused[0]["plan_id"], "active")
        return f"Back to {paused[0]['title']}. Say 'show plans' to see it."
    if not open_plans:
        return "You have no unfinished plans."
    if aside:
        planner.set_plan_status(open_plans[0]["plan_id"], "paused")
        return f"I set {open_plans[0]['title']} aside. Say 'resume plan' to bring it back."
    if upcoming:
        current = open_plans[0]
        pending = next((s for s in current["steps"] if s["status"] != "completed"), None)
        if not pending:
            return f"{current['title']} has no steps left."
        title, step = current["title"], pending["title"]
        if pending["status"] == "blocked":
            step += f" (stuck: {pending['note'] or 'no reason given'})"
        return f"Next for {title}: {step}. Say 'done' and its number when it's finished."
    if stuck:
        current, number = open_plans[0], int(stuck.group(1))
        if not 1 <= number <= len(current["steps"]):
            return "That plan has no step with that number."
        reason = reason[:500]
        planner.update_step(current["plan_id"], current["steps"][number - 1]["step_id"], "blocked", note=reason)
        return f"Step {number} of {current['title']} is marked as stuck." + (f" Reason: {reason}" if reason else "")
    if done:
        current, number = open_plans[0], int(done.group(1))
        if not 1 <= number <= len(current["steps"]):
            return "That plan has no step with that number."
        updated = planner.update_step(current["plan_id"], current["steps"][number - 1]["step_id"], "completed")
        finished = " The whole plan is complete!" if updated["status"] == "completed" else ""
        return f"Step {number} of {current['title']} is done.{finished}"
    lines = []
    for item in open_plans[:5]:
        lines.append(item["title"])
        for number, step in enumerate(item["steps"], 1):
            mark = {"completed": "x", "blocked": "!"}.get(step["status"], " ")
            why = f" (stuck: {step['note']})" if step["status"] == "blocked" and step["note"] else ""
            lines.append(f"  [{mark}] {number}. {step['title']}{why}")
    if len(open_plans) > 1:
        lines.append(f"Commands use the top plan. To pick another: done 1 in {open_plans[1]['title']}")
    return "\n".join(lines)


def _web(application, text, command):
    read = re.fullmatch(r"read:\s*(\S+)", text, re.I)
    if read:
        import os
        if os.environ.get("MOCHI_OFFLINE_LOCK") == "1":
            return "Offline lock is active; web reads are disabled."
        try:
            result = SourceScanner(application.knowledge_ledger).scan(read.group(1))
        except ValueError as error:
            return f"I couldn't read that page. {error}"
        if result["duplicate"]:
            return "I already saved that version of the page."
        return (f"Saved {result['characters_extracted']:,} characters for you to review. "
                "Type 'show sources'.")
    find = re.fullmatch(r"find:\s*(.+)", text, re.I)
    if find:
        word = find.group(1).strip().casefold()
        entries = [(n["content"], "your notes") for n in application.runtime.memory.recall_agent(
            "mochi-local", limit=1000, category="note")]
        entries += [(o["content"], o["source_url"]) for o in application.knowledge_ledger.list_observations()]
        hits = []
        for content, source in reversed(entries):  # pages first, newest first
            for line in content.splitlines():
                if word in line.casefold():
                    start = max(0, line.casefold().find(word) - 60)
                    hits.append(f"- {line[start:start + 160].strip()}\n  (from {source})")
        return "\n".join(hits[:5]) if hits else "I found nothing saved about that."
    return knowledge.handle(application, text)


def _plain(text):
    """Make small differences in typing and spelling not matter."""
    text = text.strip().lower().replace("\u2019", "'").rstrip(".?! ")
    text = re.sub(r"\b(what|who|where)'?s\b", r"\1 is", text)
    return text.replace("favourite", "favorite").replace("colour", "color")


def _asked(question):
    """Return (thing, wants_a_name) for a question about "my ...", else None."""
    q = re.sub(r"^(hey |hi )?(mochi,? )?(can you |could you |please )?", "", _plain(question))
    q = re.sub(r"^(do you (know|remember)|tell me)( again)? ", "", q)
    if q in ("who am i", "what am i called", "what do you call me", "my name"):
        return "name", False
    for pattern, wants_name in (
        (r"(?:what|who) is the name of my (.+)", True),
        (r"(?:what|who) is my (.+?)(?:'s name| called| named)", True),
        (r"(?:what|who) my (.+?)(?:'s name is| is called| is named)", True),
        (r"(?:what|who) is my (.+?)s name", True),
        (r"my (.+?)'s name", True),
        (r"(?:what|who|where) (?:is|are) my (.+)", False),
        (r"(?:what|who|where) my (.+?) (?:is|are)", False),
        (r"my (.+)", False),
    ):
        found = re.fullmatch(pattern, q)
        if found:
            return found.group(1), wants_name
    return None


def _from_notes(store, agent_id, question):
    """Answer a question about the user from saved notes. The newest note wins."""
    facts = [item["content"].strip().rstrip(".! ")
             for item in reversed([r for r in retrieval.owned(store, agent_id)
                                   if r.get("category") == "note" and r.get("trust") == "local"])]
    q = _plain(question)
    if re.fullmatch(r"(?:do you know )?where (?:do i live|i live)", q):
        for fact in facts:
            found = re.fullmatch(r"i live (in|at|on|near) (.+)", fact, re.I)
            if found:
                return f"You live {found.group(1).lower()} {found.group(2)}."
        return None
    if re.fullmatch(r"(?:do you know )?what (?:do i like|i like)", q):
        from mochi import consolidation
        likes, dislikes = {}, set()
        for fact in facts:
            signature = consolidation.note_signature(fact)
            if signature[0] == "liking":
                likes.setdefault(signature[1], signature[1])
            elif signature[0] == "not-liking":
                dislikes.add(signature[1])
            elif match := re.fullmatch(r"i (like|love|enjoy|dislike|hate) (.+)", fact, re.I):
                key = consolidation.statement_normalized(match[2])
                if match[1].lower() in {"dislike", "hate"}:
                    dislikes.add(key)
                else:
                    likes.setdefault(key, match[2])
        contested = [likes[k] for k in likes if k in dislikes]
        clear = [likes[k] for k in likes if k not in dislikes]
        lines = ["You like: " + ", ".join(reversed(clear)) + "."] if clear else []
        if contested:
            lines.append("You have conflicting saved preferences about " + ", ".join(contested)
                         + ". Which is current?")
        return "\n".join(lines) or None
    asked = _asked(question)
    if not asked:
        return None
    thing, wants_name = asked
    unnamed = None  # "my dog is Rex" may or may not be giving a name
    for fact in facts:
        if thing.startswith("favorite ") and not fact.casefold().startswith("my fav"):
            slot = memory.slot_value(fact)
            if slot and slot[0] == "my " + thing:
                return f"Your {thing} is {slot[1]}."
        if thing == "name":
            called = re.fullmatch(r"(?:call me|i am called|i'm called) (.+)", fact, re.I)
            if called:
                return f"Your name is {called.group(1)}."
        found = re.fullmatch(r"my (.+?)('s name|s name)? (is|are)( called| named)? (.+)", fact, re.I)
        if not found or _plain(found.group(1)) != thing:
            continue
        named = bool(found.group(2) or found.group(4))
        if wants_name and not named:
            unnamed = unnamed or f"You told me your {thing} {found.group(3).lower()} {found.group(5)}."
            continue
        label = f"{thing}'s name" if named else thing
        return f"Your {label} {found.group(3).lower()} {found.group(5)}."
    return unnamed


def handle(application, agent_id, prompt):
    """Return a reply if the prompt is a memory command, otherwise None."""
    if not isinstance(prompt, str):
        return None
    text = prompt.strip()
    command = text.lower().rstrip(".?! ")
    answer = _tools(command.replace("'", "").replace("\u2019", ""), local_clock.clock_for(application))
    if answer:
        return answer
    if (dated := local_clock.recall_on(application,agent_id,text)) is not None:
        return dated
    store = application.runtime.memory

    def notes():
        return list(reversed(memory.notes(application, agent_id)[-10:]))  # newest first

    save = re.match(r"remember(?: that)?[:,]?\s+(.+)", text, re.I | re.S)
    if save:
        if _clean(save.group(1)) in ("", "that"):
            return "Tell me what to remember: Remember that ..."
        replaced = memory.save(application, agent_id, save.group(1))
        if replaced is None:
            return "I already have that."
        return "Okay, I will remember that." + (f" (Replaced: {'; '.join(replaced)})" if replaced else "")
    reply = memory.handle(application, agent_id, text, command)
    if reply:
        return reply
    if command == "forget that":
        saved = notes()
        if not saved:
            return "I have no notes to forget."
        retrieval.erase(store, saved[0]["memory_id"], agent_id)
        return "I forgot: " + saved[0]["content"]

    reply = _plans(application, agent_id, text, command)
    if reply:
        return reply
    reply = _web(application, text, command)
    if reply:
        return reply
    if command == "help":
        return ("Remember that ...\nWhat do you remember?\nForget that\nForget note 1\nCorrect note 1: ...\nWhat did we talk about?\nSuggestions\nApprove suggestion 1\nReject suggestion 1\nApproved suggestions\nFrom now on, ...\nPreferences\nForget preference 1\nIdentity\nChange personality: ...\nIdentity history\nAuto approve on\nUndo lesson\nForget our conversation\n"
                "Teach: question = answer\nWhat did I teach you?\nForget lesson: question\n"
                "Plan: title = step; step\nShow plans\nDone 1\nNext step\nBlocked 2: reason\nHelp me plan ...\nSave plan\nDrop plan\nResume plan\nRead: https://...\nShow sources\nTrust source 1\nFact from 1 = ...\nFacts\nFind: word\n"
                "What is 12 x 8?\nWhat time is it?\nWhat is the date?\nWhat can you do?\nWhat don't you know?\nStatus\nWhere were we?\nObjective: ... because ...\nObjectives\nSuggestions\nDocuments\nRemove document 1\nPacks\nPack info 1\nWhere did that come from?\nPack review\nRemove pack 1\nTell me about ...\nNext part\nSearch documents: word\nSet up voice\nCollective help")
    lessons = list(reversed([r for r in retrieval.owned(store, agent_id)
                             if r.get("category") == "lesson" and r.get("trust") == "local"]))
    if command == "what did i teach you":
        newest = {}
        for item in lessons:
            newest.setdefault(_clean(item["content"].split(" = ", 1)[0]), item["content"])
        dates = {}
        for item in lessons:
            dates.setdefault(_clean(item["content"].split(" = ", 1)[0]), item.get("created_at", "")[:10])
        return "\n".join(f"- {value} (you taught me, {dates[key]})" for key, value in newest.items()) \
            or "No lessons yet."
    drop = re.match(r"forget lesson:\s*(.+)", text, re.I)
    if drop:
        found = [i for i in lessons if _clean(i["content"].split(" = ", 1)[0]) == _clean(drop.group(1))]
        for item in found:
            retrieval.erase(store, item["memory_id"], agent_id)
        return "I forgot that lesson." if found else "I couldn't find that lesson."

    # Teaching: "Teach: question = answer" works at once, with no retraining
    lesson = re.match(r"teach:\s*([^=]+?)\s*=\s*(.+)", text, re.I | re.S)
    if text.lower().startswith("teach:") and not (lesson and _clean(lesson.group(1)) and lesson.group(2).strip()):
        return "A lesson needs both parts: Teach: question = answer"
    if lesson:
        older = [i for i in lessons if _clean(i["content"].split(" = ", 1)[0]) == _clean(lesson.group(1))]
        from mochi.consolidation import statement_normalized
        if older and statement_normalized(older[0]["content"].partition(" = ")[2]) == statement_normalized(lesson.group(2)):
            return "I already have that lesson."
        new = application.remember(
            agent_id, f"{lesson.group(1)} = {lesson.group(2)}",
            category="lesson", source="chat_command",
        )
        for item in older:  # keep history, but hide previous answers from retrieval
            retrieval.supersede(store, item, new)
        before = older[0]["content"].partition(" = ")[2] if older else ""
        if before and before != lesson.group(2):
            return f"I updated that lesson. Before, the answer was: {before}"
        return "Thanks, I learned that."
    taught = {}
    for item in lessons:
        question, separator, answer = item["content"].partition(" = ")
        if separator and _clean(question):  # skip a half-empty lesson saved by an older version
            taught.setdefault(_clean(question), answer)  # the newest lesson wins
    match = difflib.get_close_matches(_clean(text), list(taught), n=1, cutoff=0.85) if _clean(text) else []
    return taught[match[0]] if match else _from_notes(store, agent_id, text)
