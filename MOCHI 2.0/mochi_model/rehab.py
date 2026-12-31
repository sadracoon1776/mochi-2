"""Rehabilitation from chat: a case file for an agent that wants help.

MOCHI only keeps the written record. It never contacts, runs or changes an agent.
A case is never a verdict, and there is no "rejected" outcome.
"""
import json
import re

from mochi.rehabilitation import RehabilitationManager

from . import collective

HELP = ("Rehabilitation commands:\n"
        "Open case Name: what's wrong\nCases\nCase 1\nNote 1: something you saw\nStart 1\n"
        "Step 1: one small repair to try\nCheck 1\nReport 1")
PRINCIPLES = [
    "Understand what the agent is meant to do before changing anything.",
    "Keep a copy of the original.",
    "Change one small thing at a time and test it.",
    "Keep its personality, values and boundaries.",
]


def _manager(application):
    return RehabilitationManager(application.runtime.rehabilitation_path)


def _visitor(application, name):
    return collective.matching_visitor(application,name)


def open_case(application, name, problems, *, source):
    """Open (or add to) the visitor's case. Returns its number."""
    record = _visitor(application, name)
    manager = _manager(application)
    cases = manager.list_cases()
    case = next((c for c in cases if c["agent_id"] == record["agent_id"]), None)
    if case is None:
        case = manager.open_case(record["agent_id"], source=source,
                                 identity_snapshot=record.get("identity", {}))
        cases.append(case)
    for problem in problems:
        manager.observe(case["case_id"], problem.strip(), source=source)
    return next(n for n, c in enumerate(cases, 1) if c["case_id"] == case["case_id"])


def _steps(case):
    return [a["payload"]["description"] for a in case.get("artifacts", [])
            if a.get("artifact_type") == "repair_step"]


def _describe(application, number, case):
    lines = [f"Case {number}: {collective._name(application, case['agent_id'])} ({case['state']})",
             "Reported (unverified):"]
    lines += [f"- {item['content'][:200]}" for item in case["observations"][-10:]] or ["- nothing yet"]
    if case["risk_signals"]:
        lines.append("Please look closely (a word match, not a verdict): " + ", ".join(case["risk_signals"]))
    steps = _steps(case)
    if steps:
        lines.append("Repair steps to try:")
        lines += [f"{n}. {step}" for n, step in enumerate(steps, 1)]
    return "\n".join(lines)


def _write_report(application, number, case):
    text = _describe(application, number, case) + "\n\nHow we work:\n" + "\n".join(f"- {p}" for p in PRINCIPLES)
    folder = collective._data(application) / "outbox"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"case_{number}_report.txt"
    path.write_text(text + "\n", encoding="utf-8")
    return path


def owner_command(prompt):
    text=prompt.strip()
    command=text.lower().rstrip(".?! ")
    return command=="cases" or bool(
        re.fullmatch(rf"open case (?:for )?({collective.NAME}?)\s*:\s*(.+)",text,re.I|re.S)
        or re.fullmatch(r"(case|start|check|report) (\d{1,3})",command)
        or re.fullmatch(r"(note|step) (\d{1,3})\s*:\s*(.+)",text,re.I|re.S))


def handle(application, prompt, *, agent_id=None):
    """Return a reply if this is a rehabilitation command, otherwise None."""
    text = prompt.strip()
    command = text.lower().rstrip(".?! ")
    if command in ("rehab", "rehab help"):
        return HELP
    if owner_command(prompt) and not collective.local_owner(application,agent_id):
        return "Rehabilitation records require authorized local owner access."

    opening = re.fullmatch(rf"open case (?:for )?({collective.NAME}?)\s*:\s*(.+)", text, re.I | re.S)
    if opening:
        name = opening.group(1).strip()
        try:
            record=_visitor(application,name)
        except ValueError as error:
            return f"I didn't open a case. {error}"
        if not record:
            return f"I haven't met {name}. First type: Welcome {name}: what they are for"
        number = open_case(application, name, [opening.group(2)], source="owner")
        return f"Case {number} is open for {name}. Type 'case {number}' to see it, then 'start {number}'."

    if command == "cases":
        lines = [f"{n}. {collective._name(application, c['agent_id'])} ({c['state']})"
                 for n, c in enumerate(_manager(application).list_cases(), 1)]
        return "\n".join(lines) or "No cases yet."

    match = re.fullmatch(r"(case|start|check|report) (\d{1,3})", command)
    added = re.fullmatch(r"(note|step) (\d{1,3})\s*:\s*(.+)", text, re.I | re.S)
    if not (match or added):
        return None
    verb = (match or added).group(1).lower()
    number = int((match or added).group(2))
    manager = _manager(application)
    cases = manager.list_cases()
    if not 1 <= number <= len(cases):
        return "There's no case with that number. Type 'cases'."
    case = cases[number - 1]
    case_id = case["case_id"]

    if verb == "case":
        return _describe(application, number, case)
    if verb == "note":
        manager.observe(case_id, added.group(3).strip(), source="owner")
        return f"Added to case {number}."
    if verb == "start":
        if case["state"] == "rehabilitation":
            return "That case is already in rehabilitation."
        try:
            manager.transition(case_id, "rehabilitation", operator_authorized=True, evidence="Started from chat.")
        except ValueError as error:
            return f"I can't start it. {error}"
        return "Started. Some gentle ground rules:\n" + "\n".join(f"- {p}" for p in PRINCIPLES)
    if verb == "step":
        if case["state"] != "rehabilitation":
            return f"Type 'start {number}' first."
        manager.record_artifact(case_id, "repair_step", {"description": added.group(3).strip()[:2000]},
                                operator_authorized=True)
        return f"Step added to case {number}."
    if verb == "check":
        current = collective._visitors(application).get(case["agent_id"], {}).get("identity", {})
        result = manager.compare_identity_snapshot(case_id, current)
        if result["unchanged"]:
            return "Their recorded name and purpose are unchanged since the case opened."
        return "Changed since the case opened: " + ", ".join(c["field"] for c in result["changed_fields"])
    path = _write_report(application, number, case)
    return f"Report written. You can send it to them:\n{path}"
