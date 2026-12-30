"""Local owner view and explicit memory references to reviewed task evidence.

References are not claims or trusted memories. Only the current persisted,
scope-bound result can be displayed; nothing grants action authority.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading

from mochi.task_evidence import load_verified_task, task_scope_sha256
from mochi.task_planning import AgentTaskPlanner
from mochi.workspace import AgentWorkspace

CATEGORY = "task_verification_ref"
SOURCE = "owner_reviewed_task_reference"
_SAVE_LOCK = threading.Lock()
TASK_ID = r"[a-f0-9]{32}:[a-f0-9]{32}"
SHA = r"[a-f0-9]{64}"
HELP = (
    "Task reviews — list local task IDs (status only).\n"
    "Task review PLAN:STEP — check the current evidence-bound independent review.\n"
    "Task remember PLAN:STEP HASH — save only a reference to that exact review.\n"
    "Task recall PLAN:STEP — recheck the saved reference against current evidence.\n"
    "Task reward PLAN:STEP HASH — score one independently verified outcome, never manual completion.\n"
    "Task alternatives PLAN:STEP / What alternatives are there for the task TITLE? — read-only recovery routes.\n"
    "Was the task TITLE verified? / What do you remember about the task TITLE? — exact title lookup.\n"
    "Operator-reported completion is not independent verification. No claims are copied into memory."
)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _current(workspace, task_id):
    plan, step = load_verified_task(workspace, task_id)
    review = step["result_verification"]
    history = step.get("verification_history")
    scope = task_scope_sha256(plan, step)
    if (not step.get("model_execution_ids") or review.get("task_scope_sha256") != scope
            or not isinstance(history, list) or not history or history[-1] != review
            or not re.fullmatch(r"[a-f0-9]{32}", review["verification_id"])
            or not isinstance(review.get("execution_id"), str)
            or not re.fullmatch(r"[a-f0-9]{32}", review["execution_id"])
            or any(not isinstance(item.get("claim"), str) or not item["claim"].strip()
                   or len(item["claim"]) > 500 for item in review["claims"])):
        raise PermissionError("A current scope-bound review of the latest execution is required.")
    provenance = plan.get("objective_provenance")
    if provenance is not None and (
        not isinstance(provenance, dict) or provenance.get("agent_id") != workspace.agent_id
    ):
        raise PermissionError("Task belongs to a different owner.")
    # Hash all review fields, including claims, criteria, evidence references,
    # scope, reviewer and execution IDs. The memory payload contains none of
    # those actual claims or evidence text.
    reference = {
        "schema": "task-review-reference-v1", "owner": workspace.agent_id,
        "task_id": task_id, "verification_id": review["verification_id"],
        "execution_id": review["execution_id"], "task_scope_sha256": scope,
        "review_sha256": hashlib.sha256(_canonical(review).encode("utf-8")).hexdigest(),
    }
    digest = hashlib.sha256(_canonical(reference).encode("utf-8")).hexdigest()
    return {**reference, "reference_sha256": digest}, review


def _status(workspace, task_id):
    # Avoid leaking another owner's plan or unreviewed claims. A manual
    # completed checklist step may be described only as operator-reported.
    try:
        pid, sid = task_id.split(":")
        plan = AgentTaskPlanner(workspace).get_plan(pid)
        step = next(item for item in plan["steps"] if item["step_id"] == sid)
        provenance = plan.get("objective_provenance")
        if provenance is not None and (
            not isinstance(provenance, dict) or provenance.get("agent_id") != workspace.agent_id
        ):
            raise PermissionError
        if step.get("status") == "completed" and not step.get("model_execution_ids"):
            return "Operator-reported completion only; no independent task verification. Nothing saved."
        if step.get("status") in {"pending", "in_progress", "blocked"}:
            return "Task not independently verified as completed (" + step["status"] + "). Nothing saved."
    except (KeyError, StopIteration, ValueError, TypeError, AttributeError, PermissionError):
        pass
    return "Task not currently verified: review missing, failed, inaccessible, stale, or evidence no longer validates. Nothing saved."


def _show(reference, review):
    # Claims are quoted as reviewer findings, never treated as broadly
    # established facts. Preview is bounded; the digest binds the full review.
    claims = review["claims"]
    lines = [
        "Current task review: independently reviewed completion within the recorded scope.",
        f"Task: {reference['task_id']}",
        f"Review: {reference['verification_id']}",
        f"Reference SHA-256: {reference['reference_sha256']}",
        f"Reviewer-classified findings: {len(claims)} (not independent corroboration or permission to act).",
    ]
    for claim in claims[:5]:
        statement = " ".join(claim["claim"].split())[:300]
        classification = claim.get("classification")
        label = {"verified": "Verified reviewer finding", "unverified": "Unverified claim",
                 "contradicted": "Contradicted claim"}.get(classification, "Unclassified claim")
        lines.append(f"- {label}: {statement}")
    if len(claims) > 5:
        lines.append("Showing first 5; the digest binds the complete review.")
    return "\n".join(lines)


def named_demand(text):
    """Recognize explicit natural task-review/recall questions, never actions."""
    if not isinstance(text, str) or not 0 < len(text) <= 250:
        return None
    command = " ".join(text.strip().split()).rstrip("?")
    for action, pattern in (("review", r"(?:was|is) (?:the )?task (.+?) (?:independently )?verified"),
                            ("review", r"did you verify (?:the )?task (.+)"),
                            ("recall", r"what do you remember about (?:the )?task (.+)"),
                            ("alternatives", r"(?:what alternatives are there for|how can we recover|what else can we try for) (?:the )?task (.+)"),
                            ("alternatives", r"(?:i can't verify|we can't verify) (?:the )?task (.+)")):
        match = re.fullmatch(pattern, command, re.I)
        if match:
            title = match[1].strip().strip('"').casefold()
            if not 0 < len(title) <= 200 or any(c in title for c in '\n\r'):
                return None
            return action, title
    return None


def _resolve_named(workspace, demand):
    """Resolve exact title within a bounded owner workspace or report ambiguity."""
    _, title = demand
    planner = AgentTaskPlanner(workspace)
    paths = [row.get("path", "") for row in workspace.list_files()]
    plan_ids = [path[6:-5] for path in paths if re.fullmatch(r"plans/[a-f0-9]{32}\.json", path)]
    if len(plan_ids) > 100:
        return None, "Too many local plans to check safely by name. Use Task review with the exact task ID."
    matches = []
    seen = 0
    for pid in plan_ids:
        plan = planner.get_plan(pid)
        provenance = plan.get("objective_provenance")
        if provenance is not None and (not isinstance(provenance, dict) or provenance.get("agent_id") != workspace.agent_id):
            continue
        for step in plan["steps"]:
            seen += 1
            if seen > 500:
                return None, "Too many local tasks to check safely by name. Use Task review with the exact task ID."
            candidate = " ".join(str(step.get("title", "")).split()).casefold()
            task_id = f"{pid}:{step['step_id']}"
            if candidate == title and re.fullmatch(TASK_ID, task_id):
                matches.append(task_id)
    if not matches:
        return None, "I don't have an exact local task with that title. Use Task reviews to find its ID."
    if len(matches) != 1:
        return None, "More than one local task has that title. I won't choose between them. Use Task reviews to select its exact ID."
    return matches[0], None


def _alternatives(workspace, task_id):
    """Demand-driven recovery, from current task scope and actual dependencies.

    Candidate routes are advice only. Never change status, invoke an action,
    fabricate proof, or blindly repeat a failed model invocation.
    """
    from mochi.orchestration import DAGTaskOrchestrator
    from mochi.task_verification import TaskResultVerifier
    planner=AgentTaskPlanner(workspace)
    try:
        pid,sid=task_id.split(":")
        plan=planner.get_plan(pid)
        step=next(item for item in plan["steps"] if item["step_id"]==sid)
        provenance=plan.get("objective_provenance")
        if provenance is not None and (not isinstance(provenance,dict) or provenance.get("agent_id")!=workspace.agent_id):
            raise PermissionError
        title=" ".join(step["title"].split())[:160]
        schedule=DAGTaskOrchestrator.schedule(plan)
        by_id={row["step_id"]:row for row in plan["steps"]}
        try:
            _current(workspace,task_id)
            return "This task already has a current independent passed completion review. No recovery required."
        except (KeyError,TypeError,AttributeError,ValueError,PermissionError):
            pass
        routes=[]
        if schedule["waiting_on"][sid]:
            pending=[by_id[i]["title"][:120] for i in schedule["waiting_on"][sid][:3]]
            routes.append("Resolve unmet prerequisites first: "+"; ".join(pending)+". Do not skip their checks.")
        review=step.get("result_verification")
        # An unsuccessful review is a recorded classification, not proof
        # about the world. Only point to criteria/claims for current scope,
        # and never trust a stale producer result.
        current_failed=(isinstance(review,dict) and review.get("status")=="not_passed"
                        and review.get("independent_review") is True
                        and step.get("model_execution_ids")
                        and review.get("execution_id")==step["model_execution_ids"][-1]
                        and review.get("task_scope_sha256")==task_scope_sha256(plan,step)
                        and isinstance(step.get("verification_history"),list) and step["verification_history"]
                        and step["verification_history"][-1]==review
                        and TaskResultVerifier(planner)._reviewer_is_valid(review)
                        and TaskResultVerifier(planner)._review_evidence_is_valid(review,allow_unverified=True)
                        and TaskResultVerifier(planner)._review_execution_is_valid(pid,sid,review))
        if current_failed:
            unmet=[str(i.get("criterion",""))[:120] for i in review.get("criteria",[])
                   if isinstance(i,dict) and i.get("status")=="not_verified"]
            contradictions=[str(i.get("claim",""))[:120] for i in review.get("claims",[])
                            if isinstance(i,dict) and i.get("classification")=="contradicted"]
            uncertain=[str(i.get("claim",""))[:120] for i in review.get("claims",[])
                        if isinstance(i,dict) and i.get("classification")=="unverified"]
            if contradictions:
                routes.append("Reconsider the method or assumption behind reviewer-flagged contradictory claims: "+"; ".join(contradictions[:2])+". Obtain new independent evidence.")
            if unmet or uncertain:
                routes.append("Gather a different independent observation or test for the unmet criteria/uncertain claims: "+"; ".join((unmet+uncertain)[:3])+". Re-review before completion.")
        elif step.get("model_execution_ids"):
            routes.append("Use a fresh independent review of the latest execution and register evidence for the original criteria; old or missing reviews cannot verify its result.")
        elif step.get("status")=="completed":
            routes.append("Completion was operator-reported only. Establish an independent observable check rather than treating the report as proof.")
        else:
            reason=" ".join(str(step.get("note","")).split())[:180]
            if step.get("status")=="blocked" and reason:
                routes.append("Resolve the recorded blocker: "+reason+". Change one prerequisite or resource, then document why a new attempt differs.")
            else:
                routes.append("Define an observable test for this step: "+title+". Record the expected result and a separate observation before claiming success.")
        ready=[by_id[i]["title"][:100] for i in schedule["ready"] if i!=sid][:3] if DAGTaskOrchestrator.dependency_controlled(plan) else []
        if ready:
            routes.append("Another dependency-ready route is available: "+"; ".join(ready)+". Check suitability before explicitly starting it.")
        if len(routes)<3:
            routes.append("If the evidence is unavailable, keep the step unverified. Revise its scope or ask the owner for a reliable source, rather than repeating the same attempt.")
        # Re-read the exact plan before returning a recommendation. No stale
        # proposal is represented as successful completion or permission.
        if planner.get_plan(pid)!=plan:
            return "The task changed during the check. Ask again; no alternative was selected."
        label="Task recovery for "+title+" (recorded status: "+str(step.get("status"))+")."
        return label+"\n"+"\n".join(f"{n}. {route}" for n,route in enumerate(routes[:3],1))+"\nThese are alternatives to review, not executed actions or verified outcomes. Nothing changed."
    except (KeyError,StopIteration,ValueError,TypeError,AttributeError,PermissionError,OSError):
        return "I couldn't safely check the task and its prerequisites. Use the exact local task ID; nothing changed."


def handle(application, owner, text):
    command = " ".join(text.strip().split()).lower()
    demand = named_demand(text)
    if not demand and not re.match(r"^task (?:reviews|review|remember|recall|alternatives|reward)(?:\s|$)", command):
        return None
    if owner != "mochi-local":
        raise PermissionError("Only the local owner panel may access task-review references.")
    runtime = application.runtime
    runtime._require_operator_session(None, "task.result.review", legacy_authorized=True)
    runtime._assert_audit_healthy()
    if runtime.consent_ledger is not None:
        raise PermissionError("Strict consent requires an authorized host workflow; task references are unavailable from chat.")
    workspace = AgentWorkspace(runtime.workspace, owner)
    if demand:
        try:
            task_id, error = _resolve_named(workspace, demand)
        except (KeyError, TypeError, AttributeError, ValueError, PermissionError, OSError):
            return "I couldn't safely resolve that local task. Use its exact ID; no review claimed."
        if error:
            return error
        # The existing ID-bound handler independently validates the latest
        # review and saved-reference digest. No title match grants authority.
        command = f"task {demand[0]} {task_id}"
    if command == "task reviews":
        lines = []
        for plan in AgentTaskPlanner(workspace).list_plans():
            provenance = plan.get("objective_provenance")
            if provenance is not None and (
                not isinstance(provenance, dict) or provenance.get("agent_id") != owner
            ):
                continue
            for step in plan["steps"]:
                task_id = f"{plan['plan_id']}:{step['step_id']}"
                if not re.fullmatch(TASK_ID, task_id):
                    continue
                title = " ".join(str(step.get("title", "")).split())[:100]
                lines.append(f"{task_id} — {title} (recorded status: {step.get('status')}; verification not checked)")
                if len(lines) >= 20:
                    break
            if len(lines) >= 20:
                break
        return ("\n".join(lines) or "No local tasks recorded.") + "\n" + HELP
    alternative = re.fullmatch(rf"task alternatives ({TASK_ID})",command)
    if alternative:
        result=_alternatives(workspace,alternative[1])
        if demand:
            try:
                current,error=_resolve_named(workspace,demand)
                if error or current!=alternative[1]:
                    raise ValueError
            except (KeyError,TypeError,ValueError,AttributeError,PermissionError,OSError):
                return "The task title changed during my check. Ask again; nothing changed."
        return result
    parsed = re.fullmatch(rf"task (review|recall) ({TASK_ID})", command)
    save = re.fullmatch(rf"task remember ({TASK_ID}) ({SHA})", command)
    reward = re.fullmatch(rf"task reward ({TASK_ID}) ({SHA})", command)
    if not (parsed or save or reward):
        return HELP
    task_id = (reward or save)[1] if (reward or save) else parsed[2]
    try:
        reference, review = _current(workspace, task_id)
    except (KeyError, TypeError, AttributeError, ValueError, PermissionError):
        status=_status(workspace, task_id)
        return status + ("\n"+_alternatives(workspace,task_id) if parsed and not save and parsed[1]=="review" else "")
    if demand:
        # A task may be renamed, duplicated, or re-reviewed while selecting
        # it. Recheck the exact owner-visible demand before publishing.
        try:
            resolved, error = _resolve_named(workspace, demand)
            current, _ = _current(workspace, task_id)
            if error or resolved != task_id or current != reference:
                raise ValueError("Task changed during title lookup")
        except (KeyError, TypeError, AttributeError, ValueError, PermissionError, OSError):
            return "The task title or review changed during my check. Please ask again; no review claimed."
    content = _canonical(reference)
    # Exact references only; imported/untrusted or forged-source notes are not
    # authoritative. The current review must independently revalidate above.
    def saved():
        return any(r.get("category") == CATEGORY and r.get("source") == SOURCE
                   and r.get("trust") == "local" and r.get("content") == content
                   for r in runtime.memory.records_for_agent(owner))
    if reward:
        if reward[2] != reference["reference_sha256"]:
            return "Review changed or hash did not match. No reward recorded. Reopen Task review."
        from .model import pathway_routing
        with _SAVE_LOCK:
            try:
                current,_=_current(workspace,task_id)
            except (KeyError,TypeError,AttributeError,ValueError,PermissionError):
                return _status(workspace,task_id)
            if current!=reference:
                return "Review changed; no reward recorded."
            status=pathway_routing.record_outcome_reward(application,owner,"verified_task",
                      reference["reference_sha256"],"correct","independent_task_review")
            return "Independently reviewed task outcome reward "+status+". No action, claim, or permission changed."
    if save:
        if save[2] != reference["reference_sha256"]:
            return "Review changed or hash did not match. Nothing saved. Reopen Task review."
        with _SAVE_LOCK:
            # Revalidate inside the deduplication gate. A subsequent workspace
            # change will invalidate recall; the pointer is never a fact.
            try:
                current, _ = _current(workspace, task_id)
            except (KeyError, TypeError, AttributeError, ValueError, PermissionError):
                return _status(workspace, task_id)
            if current != reference:
                return "Review changed. Nothing saved. Reopen Task review."
            if saved():
                return "That exact task-review reference is already saved."
            application.remember(owner, content, category=CATEGORY, source=SOURCE,
                                 tags=["task-review-reference"])
        return "Saved only the exact task-review reference. No claims copied into memory, no training or permissions changed."
    if parsed[1] == "recall":
        if not saved():
            return "No saved reference matches this current review. It may be missing or stale. Reopen Task review."
        return "Saved reference revalidated against current evidence.\n" + _show(reference, review)
    return (_show(reference, review) +
            f"\nTo save only the reference: Task remember {task_id} {reference['reference_sha256']}"
            f"\nTo score the verified outcome once: Task reward {task_id} {reference['reference_sha256']}")
