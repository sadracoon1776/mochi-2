"""Reusable procedures: proposed from experience, used only after you approve them.

A skill is guidance. It holds no permissions and nothing here runs a step.
"""
from __future__ import annotations

from typing import Any
import re

from . import retrieval
from .governance import Registry


def _key(name: str) -> str:
    return " ".join(name.casefold().split())


def versions(store: Any, owner: str, name: str) -> list[dict]:
    return [i for i in Registry(store).items(owner, "skill") if _key(i["data"]["name"]) == _key(name)]


def propose(store: Any, owner: str, name: str, steps: list[str], *, by: str, why: str,
            evidence: list[str] | None = None, failures: list[str] | None = None,
            reference_bindings: list[dict] | None = None) -> dict | None:
    name, steps = name.strip()[:80], [s.strip()[:200] for s in steps if s.strip()][:30]
    if not name or len(steps) < 2:
        raise ValueError("A skill needs a name and at least two steps.")
    evidence = evidence or []
    data = {"name": name, "purpose": name, "steps": steps, "inputs": "not recorded",
            "prerequisites": "not recorded", "expected_output": "not recorded",
            "failures": failures or [], "permissions": [], "evidence": evidence,
            "confidence": "low",  # repeated reported completion is not independent evidence
            "version": len(versions(store, owner, name)) + 1}
    key = [_key(name), [_key(s) for s in steps]]
    if reference_bindings is not None:
        if by != "owner" or not reference_bindings:
            raise ValueError("Only an explicit owner proposal can bind reviewed references.")
        data["reference_bindings"] = reference_bindings
        key.append(reference_bindings)
    return Registry(store).propose(owner, "skill", data, by=by, why=why, key=key)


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


def approve(store: Any, owner: str, item_id: str, *, application=None, reason=None) -> dict:
    """Approving a version retires the one in use, after dependency checks."""
    registry = Registry(store)
    target = next((i for i in registry.items(owner, "skill", "proposed") if i["id"] == item_id), None)
    if target is None:
        raise ValueError("A pending skill proposal is required.")
    ok, note = support_status(application, owner, target)
    if not ok:
        raise PermissionError(note)
    item = registry.set_status(owner, item_id, "approved", reason=reason)
    for other in versions(store, owner, item["data"]["name"]):
        if other["id"] != item_id and other["status"] == "approved":
            registry.set_status(owner, other["id"], "retired")
    return item


def retire(store: Any, owner: str, name: str) -> bool:
    current = [i for i in versions(store, owner, name) if i["status"] == "approved"]
    for item in current:
        Registry(store).set_status(owner, item["id"], "retired")
    return bool(current)


def rollback(store: Any, owner: str, name: str, *, application=None) -> dict | None:
    """Go back to the newest earlier version you had approved."""
    found = versions(store, owner, name)
    current = next((i for i in found if i["status"] == "approved"), None)
    used = {h["item"] for h in Registry(store).history(owner) if h["change"].endswith("-> approved")}
    earlier = [i for i in found if i["status"] == "retired" and i["id"] in used
               and (current is None or i["data"]["version"] < current["data"]["version"])]
    if not earlier:
        return None
    target = max(earlier, key=lambda i: i["data"]["version"])
    ok, note = support_status(application, owner, target)
    if not ok:
        raise PermissionError(note)
    return Registry(store).restore_retired_skill(owner, target["id"])



def teaching_impact(application, owner, claim_ids):
    """Report the existing approved skill dependencies of disputed references."""
    if owner!="mochi-local" or application.runtime.consent_ledger is not None or not claim_ids:
        return ""
    try:
        wanted=set(claim_ids)
        items=Registry(application.runtime.memory).items(owner,"skill","approved")
        names=[str(i["data"]["name"])[:80] for i in items
               if any(b["claim_id"] in wanted for b in i["data"].get("reference_bindings",()))]
        if names:
            return "\nDependent approved skills need rechecking: " + "; ".join(dict.fromkeys(names[:5])) + ". Reuse is withheld while an exact saved teaching conflicts."
    except (ValueError,TypeError,KeyError,OSError):
        return "\nI couldn't safely inspect dependent skills; review the affected references before reuse."
    return ""


def _check_owner_teachings(application, owner, rows):
    # A user teaching is not authoritative proof. It is a reason to pause
    # reuse of affected exact references, not to rewrite the knowledge ledger.
    from mochi_model import memory, offline_reasoning
    from .knowledge_reconciliation import reviewed_relation, incompatible_values
    wanted={}
    for row in rows:
        sig=reviewed_relation(row.statement)
        if sig:
            wanted.setdefault(sig[:2],set()).add(sig[2])
    if not wanted:
        return
    lessons=memory.lessons(application,owner)
    if len(lessons)>1000:
        raise ValueError("Owner teaching review exceeds the bounded skill check.")
    for _,question,answer in lessons:
        typed=offline_reasoning.reviewed_lesson_value(question,answer)
        if typed and typed[:2] in wanted and any(
                incompatible_values(typed[0],typed[2],v) for v in wanted[typed[:2]]):
            raise ValueError("A required skill reference conflicts with a current owner teaching; review the teaching or source before reuse.")


def reference_bindings(application, owner, claim_ids):
    """Bind exact, current reviewed claims to an owner-authored skill version.

    Select potential competing claims too; no repeated report adds reliability.
    A binding shows only review provenance, not permission, truth or tested skill
    competence. An uncertain/oversized snapshot fails closed.
    """
    from .knowledge_reconciliation import _possible_conflict
    if application is None or owner != "mochi-local" or application.runtime.consent_ledger is not None:
        raise PermissionError("Reviewed skill references require authorized local owner access.")
    if (not isinstance(claim_ids, tuple) or not 1 <= len(claim_ids) <= 4
            or len(set(claim_ids)) != len(claim_ids)
            or not all(isinstance(i,str) and re.fullmatch(r"claim-[a-f0-9]{12}",i) for i in claim_ids)):
        raise ValueError("Select 1–4 distinct curated claim IDs.")
    runtime = application.runtime
    runtime._require_operator_session(None, "knowledge.review", legacy_authorized=True)
    runtime._assert_audit_healthy()
    confidence = application.knowledge_confidence
    before = confidence.archive_fingerprint()
    claims = confidence.reconciliation.list_claims()
    if len(claims) > 1000:
        raise ValueError("Reviewed skill dependency check exceeds its claim budget.")
    by_id = {c["claim_id"]: c for c in claims}
    if any(i not in by_id for i in claim_ids):
        raise ValueError("Unknown curated claim; no skill reference was bound.")
    chosen = [by_id[i] for i in claim_ids]
    if any(len(c["statement"]) > 400 or len(c["source_url"]) > 400 for c in chosen):
        raise ValueError("Selected reference is too long to show in the skill review.")
    others = [c["claim_id"] for c in claims if c["claim_id"] not in claim_ids
              and c.get("lifecycle_status") == "active"
              and any(_possible_conflict(v["statement"], c["statement"]) for v in chosen)]
    if len(others) + len(claim_ids) > 32:
        raise ValueError("Too many possible conflicting references; review them first.")
    view = confidence.reviewed_focus("skill-reference", claim_ids + tuple(others), operator_authorized=True)
    if confidence.archive_fingerprint() != before:
        raise ValueError("Reviewed reference state changed; retry the check.")
    lineage = {row.claim_id:row for row in view.lineage}
    if any(i not in lineage for i in claim_ids):
        raise ValueError("A required skill reference is stale, retired, unreviewed or invalid.")
    for cid in claim_ids:
        if any(_possible_conflict(lineage[cid].statement, other.statement)
               for oid, other in lineage.items() if oid != cid):
            raise ValueError("A required skill reference has conflicting current evidence; review it before reuse.")
    _check_owner_teachings(application,owner,[lineage[i] for i in claim_ids])
    if confidence.archive_fingerprint()!=before:
        raise ValueError("Reviewed references changed during teaching cross-check.")
    return [{"claim_id": i, "observation_id": lineage[i].observation_id,
             "source_revision": lineage[i].source_revision, "content_hash": lineage[i].content_hash,
             "review_id": lineage[i].review_id, "proposal_id": lineage[i].proposal_id}
            for i in sorted(claim_ids)]


def support_status(application, owner, item):
    """Existing unlinked guidance remains manual; linked versions are gated."""
    if "reference_bindings" not in item["data"]:
        return True, "Owner-approved manual guidance; no reviewed reference dependency."
    bindings = item["data"]["reference_bindings"]
    try:
        if item.get("owner") != owner or not isinstance(bindings, list):
            raise ValueError("Invalid owner or bindings.")
        current = reference_bindings(application, owner, tuple(b["claim_id"] for b in bindings))
        if current != bindings:
            raise ValueError("Reference changed since skill review.")
        return True, f"{len({b['content_hash'] for b in current})} distinct current content digest(s); source support only, not independent proof of competence or permission."
    except (ValueError, KeyError, TypeError, AttributeError, PermissionError, OSError) as error:
        return False, f"Skill source check withheld reuse: {error}. Review a new version; nothing was executed."


def matching(store: Any, owner: str, message: str) -> list[dict]:
    wanted = retrieval.words(message)
    matched = [i for i in Registry(store).items(owner, "skill", "approved")
               if wanted & retrieval.words(i["data"]["name"])]
    return sorted(matched, key=lambda i: _key(i["data"]["name"]) != _key(message))[:2]


def relevant(store: Any, owner: str, message: str, *, application=None) -> list[dict]:
    return [i for i in matching(store, owner, message) if support_status(application, owner, i)[0]]


def context(store: Any, owner: str, message: str, *, application=None, context_filter=None) -> list[str]:
    lines = []
    for item in matching(store, owner, message):
        ok, note = support_status(application, owner, item)
        if not ok:
            # Do not leak unsupported steps into a provider's context.
            continue
        data = item["data"]
        # Classify complete values before rendering bounded excerpts.
        if context_filter is not None and any(context_filter(value) for value in
            [data["name"], *data["steps"], *data.get("failures", [])]):
            continue
        line = f"- {data['name']} v{data['version']}: " + "; ".join(data["steps"])[:600]
        if "reference_bindings" in data:
            line += " (" + note + ")"
        trouble = " | ".join(" ".join(f.split()) for f in data.get("failures", [])[:3])
        if trouble:
            line += f" (went wrong before: {trouble[:400]})"
        lines.append(line)
    return lines
