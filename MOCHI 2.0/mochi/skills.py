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
    """Two or more finished plans with mostly the same steps suggest a procedure."""
    done = [(p, {_key(s["title"]) for s in p["steps"]}) for p in reversed(plans) if p["status"] == "completed"]
    added, used = 0, set()
    for plan, steps in done:
        if plan["plan_id"] in used:
            continue
        alike = [p for p, other in done if len(steps & other) / len(steps | other) >= 0.6]
        used.update(p["plan_id"] for p in alike)
        if len(alike) < 2 or versions(store, owner, plan["title"]):
            continue
        added += bool(propose(store, owner, plan["title"], [s["title"] for s in plan["steps"]], by="mochi",
                              why=f"{len(alike)} finished plans used these steps.",
                              evidence=[p["plan_id"] for p in alike]))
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
    return approve(store, owner, max(earlier, key=lambda i: i["data"]["version"])["id"]) if earlier else None


def relevant(store: Any, owner: str, message: str) -> list[dict]:
    wanted = retrieval.words(message)
    return [i for i in Registry(store).items(owner, "skill", "approved")
            if wanted & retrieval.words(i["data"]["name"])][:2]


def context(store: Any, owner: str, message: str) -> list[str]:
    return [f"- {i['data']['name']} v{i['data']['version']}: " + "; ".join(i["data"]["steps"])[:600]
            for i in relevant(store, owner, message)]
