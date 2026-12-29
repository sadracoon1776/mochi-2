"""Reusable procedures: proposed from experience, used only after you approve them.

A skill is guidance. It holds no permissions and nothing here runs a step.
"""
from __future__ import annotations

from typing import Any

from . import retrieval
from .governance import Registry


def _key(name: str) -> str:
    return " ".join(name.casefold().split())


def versions(store: Any, owner: str, name: str) -> list[dict]:
    return [i for i in Registry(store).items(owner, "skill") if _key(i["data"]["name"]) == _key(name)]


def propose(store: Any, owner: str, name: str, steps: list[str], *, by: str, why: str,
            evidence: list[str] | None = None, failures: list[str] | None = None) -> dict | None:
    name, steps = name.strip()[:80], [s.strip()[:200] for s in steps if s.strip()][:30]
    if not name or len(steps) < 2:
        raise ValueError("A skill needs a name and at least two steps.")
    evidence = evidence or []
    data = {"name": name, "purpose": name, "steps": steps, "inputs": "not recorded",
            "prerequisites": "not recorded", "expected_output": "not recorded",
            "failures": failures or [], "permissions": [], "evidence": evidence,
            "confidence": "low" if len(evidence) < 3 else "medium",
            "version": len(versions(store, owner, name)) + 1}
    return Registry(store).propose(owner, "skill", data, by=by, why=why,
                                   key=[_key(name), [_key(s) for s in steps]])


def from_plans(store: Any, owner: str, plans: list[dict]) -> int:
    """Suggest a skill from repeated successful plans, retaining observed failures and revisions."""
    done = [(p, {_key(s["title"]) for s in p.get("steps", [])})
            for p in reversed(plans) if p.get("status") == "completed"]
    added, used = 0, set()
    for plan, steps in done:
        if plan.get("plan_id") in used or not steps:
            continue
        alike = [p for p, other in done if other and len(steps & other) / len(steps | other) >= 0.6]
        used.update(p.get("plan_id") for p in alike)
        if len(alike) < 2 or versions(store, owner, plan["title"]):
            continue

        related = []
        for candidate in plans:
            candidate_steps = {_key(s.get("title", "")) for s in candidate.get("steps", [])}
            overlap = len(steps & candidate_steps) / max(1, len(steps | candidate_steps))
            if _key(candidate.get("title", "")) == _key(plan["title"]) or overlap >= 0.4:
                related.append(candidate)

        failures, corrections, evidence_details = [], [], []
        for observed in alike:
            evidence_details.append({
                "plan_id": str(observed.get("plan_id", "")),
                "status": "completed",
                "created_at": str(observed.get("created_at", ""))[:40],
                "updated_at": str(observed.get("updated_at", ""))[:40],
            })
        for observed in related:
            for step in observed.get("steps", []):
                for event in step.get("outcome_history", [])[-30:]:
                    if event.get("to") == "blocked" and event.get("note"):
                        failures.append(f"{str(step.get('title', 'Step'))[:200]}: {str(event['note'])[:300]}")
                for event in step.get("revision_history", [])[-30:]:
                    before, after = event.get("before", {}), event.get("after", {})
                    if before != after:
                        corrections.append({
                            "step": str(step.get("title", ""))[:200],
                            "before": str(before.get("title", ""))[:200],
                            "after": str(after.get("title", ""))[:200],
                            "at": str(event.get("at", ""))[:40],
                        })
                if step.get("status") == "blocked" and step.get("note"):
                    failures.append(f"{str(step.get('title', 'Step'))[:200]}: {str(step['note'])[:300]}")

        proposal = propose(
            store, owner, plan["title"], [s["title"] for s in plan["steps"]],
            by="mochi", why=f"{len(alike)} completed plans used a substantially similar sequence.",
            evidence=[str(p.get("plan_id", "")) for p in alike],
            failures=list(dict.fromkeys(failures))[:20],
        )
        if proposal:
            Registry(store).enrich_proposal(
                owner, proposal["id"],
                evidence_details=evidence_details[:10],
                corrections=corrections[:20],
            )
            added += 1
    return added


def approve(store: Any, owner: str, item_id: str) -> dict:
    """Approving a version retires the one in use."""
    registry = Registry(store)
    item = registry.set_status(owner, item_id, "approved")
    for other in versions(store, owner, item["data"]["name"]):
        if other["id"] != item_id and other["status"] == "approved":
            registry.set_status(owner, other["id"], "retired")
    return item


def retire(store: Any, owner: str, name: str) -> bool:
    current = [i for i in versions(store, owner, name) if i["status"] == "approved"]
    for item in current:
        Registry(store).set_status(owner, item["id"], "retired")
    return bool(current)


def rollback(store: Any, owner: str, name: str) -> dict | None:
    """Go back to the newest earlier version you had approved."""
    found = versions(store, owner, name)
    current = next((i for i in found if i["status"] == "approved"), None)
    used = {h["item"] for h in Registry(store).history(owner) if h["change"].endswith("-> approved")}
    earlier = [i for i in found if i["status"] == "retired" and i["id"] in used
               and (current is None or i["data"]["version"] < current["data"]["version"])]
    return Registry(store).restore_retired_skill(
        owner, max(earlier, key=lambda i: i["data"]["version"])["id"]
    ) if earlier else None


def relevant(store: Any, owner: str, message: str) -> list[dict]:
    wanted = retrieval.words(message)
    return [i for i in Registry(store).items(owner, "skill", "approved")
            if wanted & retrieval.words(i["data"]["name"])][:2]


def context(store: Any, owner: str, message: str) -> list[str]:
    lines = []
    for item in relevant(store, owner, message):
        data = item["data"]
        line = f"- {data['name']} v{data['version']}: " + "; ".join(data["steps"])[:600]
        trouble = " | ".join(" ".join(f.split()) for f in data.get("failures", [])[:3])
        if trouble:
            line += f" (went wrong before: {trouble[:400]})"
        lines.append(line)
    return lines
