"""Handoff built from live records each time, so it can't go stale or revive deleted ones."""
from __future__ import annotations

from typing import Any

from . import retrieval, skills
from .governance import Registry


def handoff(application: Any, owner: str) -> dict:
    store = application.runtime.memory
    objective = application.runtime.objectives.current(owner)
    records = retrieval.owned(store, owner)
    tasks = []
    for plan in application.list_plans(owner):
        if plan["status"] == "completed":
            continue
        steps = plan["steps"]
        tasks.append({
            "objective": plan["title"], "status": plan["status"],
            "completed": [s["title"] for s in steps if s["status"] == "completed"],
            "next": next((s["title"] for s in steps if s["status"] != "completed"), None),
            "blockers": [f"{s['title']}: {s['note'] or 'no reason given'}" for s in steps if s["status"] == "blocked"],
            "memories": [r["memory_id"] for r in retrieval.rank(records, plan["title"])[:3]],
            "skills": [i["data"]["name"] for i in skills.relevant(store, owner, plan["title"])],
        })
    return {"accepted_objective": objective["objective"] if objective else None, "tasks": tasks,
            "waiting_for_you": len(Registry(store).items(owner, status="proposed"))}


def summary(application: Any, owner: str) -> str:
    record = handoff(application, owner)
    lines = []
    if record["accepted_objective"]:
        lines.append(f"Objective: {record['accepted_objective']}")
    for task in record["tasks"]:
        lines.append(f"{task['objective']} ({task['status']}): {len(task['completed'])} done. Next: {task['next']}")
        lines += [f"  Blocked: {b}" for b in task["blockers"]]
        if task["skills"]:
            lines.append("  Approved skill: " + ", ".join(task["skills"]))
    if record["waiting_for_you"]:
        lines.append(f"{record['waiting_for_you']} item(s) waiting for you: say 'review'.")
    if record["tasks"]:
        lines.append("I haven't carried out or checked any step. Confirm where things stand before continuing.")
    return "\n".join(lines) or "There is nothing unfinished to hand over."
