"""Bridge DAG tasks to MOCHI's existing human-approved action executor.

The bridge never executes an action merely because a task is ready. A task must
be in progress, its proposal must be explicitly reviewed by an operator, and
the executor still enforces its one-shot, proposal-bound approval.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .action_executor import BoundedActionExecutor, ExecutionApprovalStore
from .action_proposals import ActionProposalStore
from .orchestration import DAGTaskOrchestrator
from .task_planning import AgentTaskPlanner


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PlanActionCoordinator:
    """Associate task-scoped proposals with the existing bounded executor."""

    def __init__(
        self,
        planner: AgentTaskPlanner,
        proposals: ActionProposalStore,
        approvals: ExecutionApprovalStore,
        executor: BoundedActionExecutor,
    ) -> None:
        self.planner = planner
        self.proposals = proposals
        self.approvals = approvals
        self.executor = executor
        self.agent_id = planner._workspace.agent_id

    def _link(self, plan: dict[str, Any], step_id: str, proposal_id: str) -> dict[str, Any]:
        links = plan.get("action_links", [])
        if not isinstance(links, list):
            raise ValueError("Plan action links are invalid.")
        for link in links:
            if (
                isinstance(link, dict)
                and link.get("step_id") == step_id
                and link.get("proposal_id") == proposal_id
            ):
                return link
        raise KeyError(f"No action proposal {proposal_id!r} is linked to task {step_id!r}.")

    def propose(
        self,
        plan_id: str,
        step_id: str,
        action_type: str,
        summary: str,
        rationale: str,
        requested_permissions: list[str],
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a pending action proposal for an already-started task."""
        plan = self.planner._load(plan_id)
        step = next((item for item in plan["steps"] if item.get("step_id") == step_id), None)
        if step is None:
            raise KeyError(step_id)
        if plan.get("status") != "active" or step.get("status") != "in_progress":
            raise PermissionError("Only an in-progress task in an active plan may propose an action.")
        links = plan.setdefault("action_links", [])
        if not isinstance(links, list) or len(links) >= 100:
            raise ValueError("Plan action-link history is invalid or full.")
        proposal = self.proposals.propose(
            self.agent_id, action_type, summary, rationale,
            requested_permissions, payload,
        )
        link = {
            "step_id": step_id,
            "proposal_id": proposal["proposal_id"],
            "status": "pending_review",
            "created_at": _now(),
            "approval_id": None,
            "execution": None,
        }
        links.append(link)
        try:
            self.planner._save(plan)
        except Exception:
            # A failed plan write must not leave an untracked pending proposal.
            try:
                self.proposals.withdraw(self.agent_id, proposal["proposal_id"])
            finally:
                raise
        return {"proposal": proposal, "task_id": step_id, "status": link["status"]}

    def approve(
        self,
        plan_id: str,
        step_id: str,
        proposal_id: str,
        *,
        approved_scopes: list[str],
        reason: str,
        operator_authorized: bool,
        expires_in_seconds: int = 900,
    ) -> dict[str, Any]:
        """Operator-side approval; agent proposal acceptance is not execution consent."""
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required.")
        plan = self.planner._load(plan_id)
        step = next((item for item in plan["steps"] if item.get("step_id") == step_id), None)
        if step is None or step.get("status") != "in_progress" or plan.get("status") != "active":
            raise PermissionError("The linked task must still be in progress in an active plan.")
        link = self._link(plan, step_id, proposal_id)
        if link.get("status") not in {"pending_review", "accepted_for_follow_up"}:
            raise ValueError("This task action is not awaiting operator approval.")
        proposal = next(
            (item for item in self.proposals._load()
             if item.get("proposal_id") == proposal_id and item.get("agent_id") == self.agent_id),
            None,
        )
        if proposal is None:
            raise KeyError(proposal_id)
        if proposal.get("status") == "pending_review":
            proposal = self.proposals.review(
                self.agent_id, proposal_id, accept=True,
                reason=reason, operator_authorized=True,
            )
        elif proposal.get("status") != "accepted_for_follow_up":
            raise PermissionError("Only a pending or accepted proposal can receive execution approval.")
        approval = self.approvals.issue(
            proposal,
            approved_scopes=approved_scopes,
            reason=reason,
            operator_authorized=True,
            expires_in_seconds=expires_in_seconds,
        )
        link["status"] = "approved"
        link["approval_id"] = approval["approval_id"]
        link["approved_at"] = _now()
        self.planner._save(plan)
        return {
            "status": "approved",
            "proposal_id": proposal_id,
            "approval_id": approval["approval_id"],
            "expires_at": approval["expires_at"],
        }

    def execute(self, plan_id: str, step_id: str, proposal_id: str) -> dict[str, Any]:
        """Execute exactly one approved action and record a sanitized task receipt.

        Successful execution does not automatically complete the task: the
        caller must still provide task-level verification evidence.
        """
        plan = self.planner._load(plan_id)
        step = next((item for item in plan["steps"] if item.get("step_id") == step_id), None)
        if step is None:
            raise KeyError(step_id)
        if plan.get("status") != "active" or step.get("status") != "in_progress":
            raise PermissionError("The linked task must still be in progress.")
        link = self._link(plan, step_id, proposal_id)
        if link.get("status") != "approved" or not isinstance(link.get("approval_id"), str):
            raise PermissionError("The task action has no active operator-issued approval.")
        try:
            result = self.executor.execute(proposal_id, link["approval_id"])
        except Exception as exc:
            link["status"] = "failed"
            link["execution"] = {
                "status": "failed",
                "error_type": type(exc).__name__,
                "recorded_at": _now(),
            }
            self.planner._save(plan)
            DAGTaskOrchestrator(self.planner).block_task(
                plan_id, step_id, reason=f"Approved action failed: {type(exc).__name__}",
            )
            raise
        safe_result = result.get("result", {})
        link["status"] = "executed"
        link["execution"] = {
            "status": result.get("status"),
            "path": safe_result.get("path"),
            "content_sha256": safe_result.get("content_sha256"),
            "size_bytes": safe_result.get("size_bytes"),
            "recorded_at": _now(),
        }
        self.planner._save(plan)
        return {
            "status": "executed",
            "proposal_id": proposal_id,
            "task_id": step_id,
            "result": result.get("result"),
            "task_completed": False,
        }
