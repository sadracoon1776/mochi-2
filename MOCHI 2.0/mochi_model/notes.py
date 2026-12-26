"""Memory commands handled by plain Python, so the small model isn't needed."""
import ast
import difflib
import operator
import re
from datetime import datetime

from mochi.ingestion import SourceScanner


def _clean(text):
    return re.sub(r"[^a-z0-9 ]", "", text.lower()).strip()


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


def _tools(command):
    if command in ("what time is it", "what is the time", "whats the time"):
        return datetime.now().strftime("It is %I:%M %p.")
    if command in ("what is the date", "what is todays date", "whats todays date", "whats the date", "what day is it"):
        return datetime.now().strftime("Today is %A, %B %d, %Y.")
    sum_text = re.sub(r"^(what is|whats|calculate)\s+", "", command)
    if len(sum_text) <= 100 and re.fullmatch(r"[\d\s.+\-*/()x]+", sum_text) and re.search(r"\d\s*[+\-*/x]", sum_text):
        try:
            result = _calculate(ast.parse(sum_text.replace("x", "*").strip(), mode="eval").body)
            return str(round(result, 6))
        except ZeroDivisionError:
            return "I can't divide by zero."
        except (SyntaxError, ValueError, OverflowError):
            return None
    return None


def _plans(application, agent_id, text, command):
    plan = re.match(r"plan:\s*([^=]+?)\s*=\s*(.+)", text, re.I | re.S)
    done = re.fullmatch(r"done (\d+)", command)
    if not (plan or done or command == "show plans"):
        return None
    if plan:
        steps = [step.strip() for step in plan.group(2).split(";") if step.strip()]
        if not 1 <= len(steps) <= 50 or len(plan.group(1)) > 200 or any(len(x) > 200 for x in steps):
            return "Use 1 to 50 steps, each under 200 characters, separated by ;"
        application.create_plan(agent_id, plan.group(1), steps)
        return "Plan saved."
    planner = application.runtime.task_planning_access(agent_id, adapter=application._adapters[agent_id])
    open_plans = [p for p in planner.list_plans() if p["status"] != "completed"]  # newest first
    if not open_plans:
        return "You have no unfinished plans."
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
            mark = "x" if step["status"] == "completed" else " "
            lines.append(f"  [{mark}] {number}. {step['title']}")
    return "\n".join(lines)


def _web(application, text, command):
    read = re.fullmatch(r"read:\s*(\S+)", text, re.I)
    if read:
        try:
            result = SourceScanner(application.knowledge_ledger).scan(read.group(1))
        except ValueError as error:
            return f"I couldn't read that page. {error}"
        if result["duplicate"]:
            return "I already saved that version of the page."
        return f"Saved {result['characters_extracted']:,} characters for you to review."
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
    if command == "show sources":
        saved = application.knowledge_ledger.list_observations()
        return "\n".join(f"- {item['source_url']}" for item in saved[-10:]) or "No pages saved yet."
    return None


def handle(application, agent_id, prompt):
    """Return a reply if the prompt is a memory command, otherwise None."""
    if not isinstance(prompt, str):
        return None
    text = prompt.strip()
    command = text.lower().rstrip(".?! ")
    answer = _tools(command.replace("'", "").replace("\u2019", ""))
    if answer:
        return answer
    store = application.runtime.memory

    def notes():
        return store.recall_agent(agent_id, limit=10, category="note")  # newest first

    save = re.match(r"remember(?: that)?[:,]?\s+(.+)", text, re.I | re.S)
    if save:
        application.remember(agent_id, save.group(1), category="note", source="chat_command")
        return "Okay, I will remember that."
    if command == "what do you remember":
        saved = [f"- {item['content']}" for item in reversed(notes())]
        return "You asked me to remember:\n" + "\n".join(saved) if saved else "I have no notes yet."
    if command == "forget that":
        saved = notes()
        if not saved:
            return "I have no notes to forget."
        store.forget(saved[0]["memory_id"], agent_id=agent_id)
        return "I forgot: " + saved[0]["content"]

    reply = _plans(application, agent_id, text, command)
    if reply:
        return reply
    reply = _web(application, text, command)
    if reply:
        return reply
    if command == "help":
        return ("Remember that ...\nWhat do you remember?\nForget that\n"
                "Teach: question = answer\nWhat did I teach you?\nForget lesson: question\n"
                "Plan: title = step; step\nShow plans\nDone 1\nRead: https://...\nShow sources\nFind: word\n"
                "What is 12 x 8?\nWhat time is it?\nWhat is the date?")
    lessons = store.recall_agent(agent_id, limit=1000, category="lesson")
    if command == "what did i teach you":
        newest = {}
        for item in lessons:
            newest.setdefault(_clean(item["content"].split(" = ", 1)[0]), item["content"])
        return "\n".join(f"- {value}" for value in newest.values()) or "No lessons yet."
    drop = re.match(r"forget lesson:\s*(.+)", text, re.I)
    if drop:
        found = [i for i in lessons if _clean(i["content"].split(" = ", 1)[0]) == _clean(drop.group(1))]
        for item in found:
            store.forget(item["memory_id"], agent_id=agent_id)
        return "I forgot that lesson." if found else "I couldn't find that lesson."

    # Teaching: "Teach: question = answer" works at once, with no retraining
    lesson = re.match(r"teach:\s*([^=]+?)\s*=\s*(.+)", text, re.I | re.S)
    if lesson:
        application.remember(agent_id, f"{lesson.group(1)} = {lesson.group(2)}",
                             category="lesson", source="chat_command")
        return "Thanks, I learned that."
    taught = {}
    for item in store.recall_agent(agent_id, limit=1000, category="lesson"):
        question, answer = item["content"].split(" = ", 1)
        taught.setdefault(_clean(question), answer)  # the newest lesson wins
    match = difflib.get_close_matches(_clean(text), list(taught), n=1, cutoff=0.85)
    return taught[match[0]] if match else None
