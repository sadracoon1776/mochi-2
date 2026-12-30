"""Read-only session handoff assembled from current owner-scoped records."""
from __future__ import annotations

from typing import Any

from . import retrieval, skills
from .governance import Registry


def handoff(application: Any, owner: str) -> dict:
    """Build a restart-safe snapshot; no step is executed or marked complete."""
    store = application.runtime.memory
    objective = application.runtime.objectives.current(owner)
    records = retrieval.owned(store, owner)
    tasks, recent_events = [], []
    for plan in application.recovery_plans(owner):
        if plan.get("status") == "completed":
            continue
        steps = plan.get("steps", [])
        from .orchestration import DAGTaskOrchestrator
        try:
            next_step = (DAGTaskOrchestrator.next_candidate(plan)
                         if DAGTaskOrchestrator.dependency_controlled(plan)
                         else next((s for s in steps if s.get("status") != "completed"), None))
            schedule_error = False
        except (PermissionError, ValueError, KeyError):
            next_step = None
            schedule_error = True
        blockers = [
            {"step": s.get("title", ""), "reason": s.get("note") or "no reason given"}
            for s in steps if s.get("status") == "blocked"
        ]
        tasks.append({
            "plan_id": plan.get("plan_id"), "objective": plan.get("title"),
            "status": plan.get("status"), "created_at": plan.get("created_at"),
            "updated_at": plan.get("updated_at"),
            "completed": [s.get("title", "") for s in steps if s.get("status") == "completed"],
            "next": ({
                "step_id": next_step.get("step_id"), "title": next_step.get("title"),
                "status": next_step.get("status"), "note": next_step.get("note", ""),
            } if next_step else None),
            "blockers": blockers,
            "dependency_review_required": schedule_error,
            "memories": [r["memory_id"] for r in retrieval.rank(records, plan.get("title", ""))[:3]],
            "skills": [i["data"]["name"] for i in skills.relevant(store, owner, plan.get("title", ""), application=application)],
        })
        for step in steps:
            for event in step.get("outcome_history", [])[-5:]:
                recent_events.append({
                    "plan_id": plan.get("plan_id"), "plan": plan.get("title"),
                    "step": step.get("title"), "kind": "outcome",
                    "from": event.get("from"), "to": event.get("to"),
                    "note": event.get("note", ""), "at": event.get("at"),
                })
            for event in step.get("revision_history", [])[-5:]:
                recent_events.append({
                    "plan_id": plan.get("plan_id"), "plan": plan.get("title"),
                    "step": step.get("title"), "kind": "correction",
                    "before": event.get("before", {}), "after": event.get("after", {}),
                    "at": event.get("at"),
                })

    learning_pending = Registry(store).items(owner, status="proposed")
    objective_pending = [
        item for item in application.runtime.objectives.proposals_for(owner)
        if item.get("status") == "pending_agent_decision"
    ]
    action_pending = [
        item for item in application.runtime.action_proposals.list_for_agent(owner)
        if item.get("status") == "pending_review"
    ]
    approvals = {
        "learning": len(learning_pending), "objectives": len(objective_pending),
        "actions": len(action_pending),
    }
    return {
        "owner": owner,
        "accepted_objective": objective.get("objective") if objective else None,
        "objective_version": objective.get("version") if objective else None,
        "tasks": tasks,
        "recent_events": sorted(recent_events, key=lambda item: item.get("at") or "", reverse=True)[:20],
        "pending_approvals": approvals,
        "waiting_for_you": sum(approvals.values()),
        "recovery_policy": "read_only_confirm_before_resuming",
    }


def summary(application: Any, owner: str) -> str:
    record = handoff(application, owner)
    lines = []
    if record["accepted_objective"]:
        lines.append(f"Objective (v{record['objective_version']}): {record['accepted_objective']}")
    for task in record["tasks"]:
        next_step = task["next"]
        next_text = next_step["title"] if next_step else (
            "Dependency review required" if task.get("dependency_review_required") else
            "Set aside; resume first" if task.get("status") == "paused" else "No pending step")
        if next_step and next_step.get("status") == "blocked":
            next_text += " (blocked; review before continuing)"
        elif next_step and next_step.get("status") == "in_progress":
            next_text += " (in progress)"
        lines.append(f"{task['objective']} ({task['status']}): {len(task['completed'])} done. Next: {next_text}")
        lines += [f"  Blocked: {item['step']}: {item['reason']}" for item in task["blockers"]]
        if task["skills"]:
            lines.append("  Approved skill: " + ", ".join(task["skills"]))
    for kind, count in record["pending_approvals"].items():
        if count:
            lines.append(f"{count} {kind} approval(s) waiting for you.")
    if record["recent_events"]:
        lines.append(f"{len(record['recent_events'])} recent plan outcome/correction event(s) recovered.")
    if record["tasks"]:
        lines.append("Recovery is read-only. I have not carried out, retried, or marked any step complete.")
    return "\n".join(lines) or "There is nothing unfinished to hand over."
