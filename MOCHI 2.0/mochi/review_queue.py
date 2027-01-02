"""Unified, owner-aware review view over MOCHI's existing decision stores.

This is an orchestration layer, not a second source of truth. Decisions are
routed to the existing subsystem so its provenance and audit trail remain intact.
"""
from __future__ import annotations

from typing import Any

from .governance import Registry


class UnifiedReviewQueue:
    """Aggregate pending review work without merging or weakening subsystem gates."""

    def __init__(self, application: Any) -> None:
        self.application = application

    def list_for_owner(self, owner: str) -> list[dict[str, Any]]:
        app = self.application
        store = app.runtime.memory
        items: list[dict[str, Any]] = []

        for item in Registry(store).items(owner, status="proposed"):
            data = item.get("data", {})
            title = data.get("name") or (
                f"{data.get('type', 'memory')} relationship" if item.get("kind") == "link"
                else item.get("kind", "Learning item")
            )
            items.append({
                "ref": f"registry/{item['id']}", "kind": item.get("kind"),
                "title": str(title)[:160], "status": "pending",
                "scope": "agent", "owner": owner,
                "summary": str(item.get("why", ""))[:1000],
                "provenance": {"proposed_by": item.get("by"), "created_at": item.get("created")},
                "evidence": {
                    "references": data.get("evidence", [])[:20] if isinstance(data.get("evidence"), list) else [],
                    "details": data.get("evidence_details", [])[:10] if isinstance(data.get("evidence_details"), list) else [],
                    "corrections": data.get("corrections", [])[:10] if isinstance(data.get("corrections"), list) else [],
                    "failures": data.get("failures", [])[:10] if isinstance(data.get("failures"), list) else [],
                    "reviewed_reference_bindings": data.get("reference_bindings", [])[:4] if isinstance(data.get("reference_bindings"), list) else [],
                },
                "decision_policy": "owner_review",
            })

        for item in app.runtime.action_proposals.list_for_agent(owner):
            if item.get("status") != "pending_review":
                continue
            items.append({
                "ref": f"action/{item['proposal_id']}", "kind": "action",
                "title": str(item.get("summary", "Action proposal"))[:160],
                "status": "pending", "scope": "agent", "owner": owner,
                "summary": str(item.get("rationale", ""))[:1000],
                "provenance": {"proposed_by": owner, "created_at": item.get("created_at")},
                "evidence": {"requested_permissions": item.get("requested_permissions", [])},
                "decision_policy": "operator_review_no_execution",
            })

        # Signed remote messages remain quarantined until an explicit operator
        # disposition. They are listed only for their authenticated sender.
        if app.secure_agent_inbox is not None:
            for item in app.list_secure_agent_messages(owner=owner):
                items.append({
                    "ref": f"agent_message/{item['inbox_id']}", "kind": "agent_message",
                    "title": f"Remote {item.get('message_type', 'message')} from {owner}"[:160],
                    "status": "pending", "scope": "agent", "owner": owner,
                    "summary": "Authenticated sender; payload remains untrusted and quarantined.",
                    "provenance": {
                        "message_id": item.get("message_id"),
                        "key_id": item.get("key_id"),
                        "created_at": item.get("created_at"),
                    },
                    "evidence": {
                        "payload": item.get("payload"),
                        "trust": item.get("trust"),
                    },
                    "decision_policy": "operator_review_no_execution_or_trust_promotion",
                })

        for item in app.runtime.objectives.proposals_for(owner):
            if item.get("status") != "pending_agent_decision":
                continue
            items.append({
                "ref": f"objective/{item['proposal_id']}", "kind": "objective",
                "title": str(item.get("objective", "Objective proposal"))[:160],
                "status": "pending", "scope": "agent", "owner": owner,
                "summary": str(item.get("rationale", ""))[:1000],
                "provenance": {"proposed_by": item.get("proposed_by"), "created_at": item.get("created_at"),
                               "base_version": item.get("base_version")},
                "evidence": {},
                "decision_policy": "subject_agent_only",
            })

        # These stores are host-level rather than agent-owned. They are deliberately
        # labelled as such and are never injected into another agent's memory.
        for item in app.learning_proposals.list_proposals(status="pending_operator_decision"):
            items.append({
                "ref": f"learning/{item['proposal_id']}", "kind": "learning",
                "title": str(item.get("proposed_knowledge", "Learning proposal"))[:160],
                "status": "pending", "scope": "host", "owner": None,
                "summary": str(item.get("rationale", ""))[:1000],
                "provenance": {"source_url": item.get("source_url"),
                               "observation_id": item.get("observation_id"),
                               "content_hash": item.get("content_hash"),
                               "review_id": item.get("review_id"),
                               "created_at": item.get("created_at")},
                "evidence": {"effect": item.get("effect")},
                "decision_policy": "operator_review_manual_use_only",
            })

        for item in app.list_evidence_reviews(status="pending_review"):
            items.append({
                "ref": f"evidence/{item['observation_id']}", "kind": "evidence",
                "title": str(item.get("source_url") or item.get("observation_id"))[:160],
                "status": "pending", "scope": "host", "owner": None,
                "summary": "External source observation; content remains untrusted.",
                "provenance": {"source_url": item.get("source_url"),
                               "observation_id": item.get("observation_id"),
                               "content_hash": item.get("content_hash")},
                "evidence": {"trust": item.get("trust", "untrusted")},
                "decision_policy": "operator_review_reference_only",
            })

        for item in app.assess_knowledge_lifecycle():
            if not item.get("requires_operator_review"):
                continue
            items.append({
                "ref": f"claim/{item['claim_id']}", "kind": "curated_claim",
                "title": str(item.get("statement", "Curated claim"))[:160],
                "status": "pending", "scope": "host", "owner": None,
                "summary": f"Lifecycle review required: {item.get('lifecycle_status')}.",
                "provenance": {"source_url": item.get("source_url"),
                               "claim_observation_id": item.get("claim_observation_id"),
                               "current_observation_id": item.get("current_observation_id")},
                "evidence": {"effect": item.get("effect")},
                "decision_policy": "operator_lifecycle_review",
            })

        return sorted(items, key=lambda item: (
            item.get("provenance", {}).get("created_at") or "",
            item["ref"],
        ))

    def decide(
        self, owner: str, item_ref: str, decision: str, *, reason: str,
        operator_authorized: bool, replacement_claim_id: str | None = None,
    ) -> dict[str, Any]:
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required.")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
            raise ValueError("A reason of 1–2000 characters is required.")
        if not isinstance(item_ref, str) or "/" not in item_ref:
            raise ValueError("Review reference must include its subsystem prefix.")
        kind, identifier = item_ref.split("/", 1)
        if not identifier or "/" in identifier:
            raise ValueError("Invalid review reference.")
        app = self.application

        if kind == "agent_message":
            decisions = {"accept": "accept_for_reference", "reject": "reject"}
            if decision not in decisions:
                raise ValueError("Agent messages can only be accepted for reference or rejected.")
            result = app.review_secure_agent_message(
                identifier, decisions[decision], reason=reason,
                operator_authorized=True,
            )
            return {
                "ref": item_ref,
                "status": result["status"],
                "effect": "quarantine_disposition_only_no_execution_or_trust_promotion",
            }

        if kind == "registry":
            target = next((item for item in Registry(app.runtime.memory).items(owner)
                           if item.get("id") == identifier), None)
            if target is None:
                raise KeyError(item_ref)
            statuses = {"approve": "approved", "reject": "rejected", "retire": "retired"}
            if decision not in statuses:
                raise ValueError("Registry decisions must be approve, reject, or retire.")
            if target.get("status") != "proposed":
                raise ValueError("Only pending proposals can be decided from the review queue.")
            if decision == "approve" and target.get("kind") == "skill":
                from . import skills
                result = skills.approve(app.runtime.memory, owner, identifier, application=app, reason=reason)
            else:
                if decision == "approve" and target.get("kind") == "pathway":
                    from . import pathways
                    if (owner!="mochi-local" or app.runtime.require_operator_sessions
                            or app.runtime.consent_ledger is not None or not pathways.valid_record(target)):
                        raise PermissionError("Pathway approval requires a valid abstract local-owner record.")
                result = Registry(app.runtime.memory).set_status(
                    owner, identifier, statuses[decision], reason=reason
                )
            return {"ref": item_ref, "status": result["status"], "effect": "review_decision_only"}

        if kind == "action":
            if decision not in {"approve", "reject"}:
                raise ValueError("Action proposals can only be approved for follow-up or rejected.")
            result = app.review_action_proposal(
                owner, identifier, accept=decision == "approve", reason=reason,
                operator_authorized=True,
            )
            return {"ref": item_ref, "status": result["status"],
                    "effect": "no_execution_or_permission_grant"}

        if kind == "objective":
            raise PermissionError("Objectives must be accepted or declined by their subject agent, not the host review queue.")

        if kind == "learning":
            decisions = {"approve": "approve_for_manual_use", "reject": "reject"}
            if decision not in decisions:
                raise ValueError("Learning proposals can only be approved for manual use or rejected.")
            result = app.decide_learning_proposal(
                identifier, decisions[decision], reason=reason, operator_authorized=True,
            )
            return {"ref": item_ref, "status": result["resulting_status"],
                    "effect": result["effect"]}

        if kind == "evidence":
            decisions = {"accept": "accept_for_reference", "reject": "reject"}
            if decision not in decisions:
                raise ValueError("Evidence can only be accepted for reference or rejected.")
            result = app.review_evidence(
                identifier, decisions[decision], reason=reason, operator_authorized=True,
            )
            return {"ref": item_ref, "status": result["decision"],
                    "effect": "source_remains_untrusted"}

        if kind == "claim":
            decisions = {"reaffirm": "reaffirm", "retire": "retire", "supersede": "supersede"}
            if decision not in decisions:
                raise ValueError("Claim decisions must be reaffirm, retire, or supersede.")
            result = app.decide_knowledge_lifecycle(
                identifier, decisions[decision], reason=reason,
                operator_authorized=True, replacement_claim_id=replacement_claim_id,
            )
            return {"ref": item_ref, "status": result.get("resulting_status"),
                    "effect": result.get("effect", "lifecycle_decision_only")}

        raise ValueError("Unknown review subsystem.")
