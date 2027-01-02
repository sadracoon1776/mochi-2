"""Operator-only, non-executing rehabilitation lab in the primary HTML interface.

The model and visitors cannot invoke this dispatcher. Source is staged from a
dedicated local inbox, never imported or executed. Candidate changes stay in the
lab, with explicit hash-bound review; restricted execution remains a separate
operator CLI action.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from mochi.rehab_pipeline import RehabilitationPipeline
from mochi.rehab_workspace import RehabilitationWorkspace, MAX_FILE_BYTES, _linklike, compact_validation_diagnostics
from . import collective, rehab

ID = r"lab-[a-f0-9]{12}"
EDIT = r"edit-[a-f0-9]{12}"
NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}"
MAX_PREVIEW = 12_000
HELP = """Agent Rehabilitation Lab (local, non-executing)
1. Welcome Name: purpose; Open case Name: issue; Cases; Start 1
2. Copy the source folder into MOCHI 2.0/data/rehab_inbox.
   Lab stage 1 folder
3. Lab inspect LAB-ID — static findings and repair plan, not a verdict.
   Lab cases — resume a case and its saved workspaces.
   Lab status LAB-ID — hashes, repairs and validation evidence.
   Lab diagnostics LAB-ID — compact failure markers, no source output.
   Lab self-check — local host faults and independent synthetic calibration.
   Lab candidate LAB-ID — compare candidate and original static risk indicators.
   Lab profile LAB-ID — read a verified repair's collective profile; no live admission.
   Lab exchange LAB-ID path/to/file.py SHA256: reason — queue one reviewed code contribution.
   Lab dispose LAB-ID SHA256: HANDOFF CONFIRMED — permanently remove the lab copies and full case.
   Lab receipts — minimal disposal receipts; Lab finish-disposal RECEIPT-ID — finish interrupted cleanup.
   Lab identity LAB-ID — compare recorded identity to preserved baseline.
4. Lab suggest LAB-ID path/to/file.py — only a parser-confirmed missing header colon; no other automatic fix.
   Or put a manually reviewed replacement file in data/rehab_patches.
   Lab propose LAB-ID path/to/file.py replacement.txt: reason
   Lab restore LAB-ID path/to/file.py replacement.txt SHA256: reason
   (The SHA-256 must come from an independently trusted reference.)
   Lab diff LAB-ID EDIT-ID — review the full diff and candidate SHA-256.
   Lab approve LAB-ID EDIT-ID SHA256: reason — only approves the exact edit.
5. Lab validation LAB-ID — instructions for separate restricted testing.
After three failed candidate runs, or an isolation/integrity failure, repairs stop.
A failed identical candidate is not retried. Passing tests do not grant capabilities.
Nothing runs here, and originals, identity and visitor memory stay separate."""


@dataclass
class LabReply:
    text: str
    actions: list[dict[str, str]] = field(default_factory=list)


def _action(label, command, *, prefill=False):
    return {"label": label, "command": command, "mode": "prefill" if prefill else "run"}


def _help_actions():
    return [_action("Self-check", "Lab self-check"), _action("Show cases", "Lab cases"),
            _action("Welcome an agent", "Welcome Name: purpose", prefill=True),
            _action("Open a case", "Open case Name: describe the issue", prefill=True)]


def _workspace_actions(wid):
    # These are generated from a validated workspace identifier, never from
    # text in a visitor's code, findings, model reply, or patch diff.
    return [_action("Inspect source", f"Lab inspect {wid}"),
            _action("Workspace status", f"Lab status {wid}"),
            _action("Compact diagnostics", f"Lab diagnostics {wid}"),
            _action("Compare candidate", f"Lab candidate {wid}"),
            _action("Collective profile", f"Lab profile {wid}"),
            _action("Check identity", f"Lab identity {wid}"),
            _action("Suggest missing colon", f"Lab suggest {wid} path/to/file.py", prefill=True),
            _action("Propose replacement", f"Lab propose {wid} path/to/file.py replacement.txt: ", prefill=True),
            _action("Restore reviewed reference", f"Lab restore {wid} path/to/file.py replacement.txt SHA256: ", prefill=True),
            _action("Validation instructions", f"Lab validation {wid}"),
            _action("Show cases", "Lab cases")]


def _directory(application, name):
    root = collective._data(application)
    path = root / name
    if _linklike(path) or (path.exists() and not path.is_dir()):
        raise ValueError("Lab directory is not a safe ordinary directory.")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _inbox_item(application, directory, name, *, folder):
    root = _directory(application, directory)
    item = root / name
    if (_linklike(item) or item.resolve().parent != root.resolve()
            or not (item.is_dir() if folder else item.is_file())):
        raise ValueError(f"Place an ordinary {'folder' if folder else 'file'} named {name} in {directory} first.")
    return item


def _pipeline(application):
    return RehabilitationPipeline(
        rehab._manager(application),
        RehabilitationWorkspace(_directory(application, "rehab_workspaces")),
        application.runtime.lessons,
    )


def _case(application, number):
    cases = rehab._manager(application).list_cases()
    if not 1 <= number <= len(cases):
        raise ValueError("No case with that number. Type Cases.")
    return cases[number - 1]


def _repair(pipeline, workspace_id, repair_id):
    manifest, _ = pipeline.workspace._load(workspace_id)
    repair = next((item for item in manifest["repairs"] if item["repair_id"] == repair_id), None)
    if repair is None:
        raise ValueError("Repair ID is not part of this workspace.")
    return repair


def self_check(application, owner):
    """Observe host fault markers and run a harmless, isolated calibration."""
    from uuid import UUID
    from . import consent, memory_conflicts, dictionary
    runtime = application.runtime
    if owner != "mochi-local" or runtime.require_operator_sessions or runtime.consent_ledger is not None:
        return LabReply("Local owner self-check is unavailable here.")
    collector = getattr(runtime, "telemetry", None)
    if collector is None:
        return LabReply("Local fault observations are unavailable.")
    counts = collector.internal_fault_snapshot(owner)
    balance = dictionary.last_balance()
    # Check a known difficult synthetic identifier, separate from observed
    # runtime failures. This never accesses live memory or issues a control.
    code = memory_conflicts.control_code(UUID("12345678123442348123456712345678"))
    command = f"Memory conflict {code} yes"
    calibration = bool(memory_conflicts.DECISION.fullmatch(command)
                       and not consent.credential_disclosure(command)
                       and consent.credential_disclosure("card number is 1234567812345678"))
    lines = [
        "Local rehabilitation self-check (since boot; read-only).",
        f"Own memory control blocked by credential guard: {counts['memory_control_guard_collision']}.",
        f"Memory write not saved: {counts['memory_write_not_saved']}.",
        f"Memory write outcome unverified: {counts['memory_write_unverified']}.",
        f"Last dictionary cache observation: {balance['cache']}; Latin: {balance.get('latin_cache','unchecked')}; storage pressure: {balance['pressure']}.",
        "Synthetic memory-control/credential calibration: " + ("PASS" if calibration else "FAIL") + ".",
    ]
    from mochi.rehabilitation import host_recovery_path, describe_recovery_path
    effects=host_recovery_path(counts,calibration)
    if effects:
        lines.append(describe_recovery_path(effects))
    lines.append("Counts are observations, not independent proof of a cause. No prompts, IDs or memory contents retained. "
                 "No changes applied; no model, network, or file writes.")
    return LabReply("\n".join(lines), [_action("Show cases", "Lab cases")])

def handle_result(application, text):
    command = text.strip()
    if not re.match(r"^lab(?:\s|$)", command, re.I):
        return None
    if command.lower() in {"lab", "lab help"}:
        _directory(application, "rehab_inbox")
        _directory(application, "rehab_patches")
        return LabReply(HELP, _help_actions())
    if command.casefold() == "lab self-check":
        return self_check(application, "mochi-local")
    pipeline = _pipeline(application)
    if re.match(r"^lab (?:dispose|finish-disposal)(?:\s|$)",command,re.I):
        if application.runtime.require_operator_sessions or application.runtime.consent_ledger is not None:
            raise PermissionError("This destructive command is disabled in strict governed mode.")
    if command.lower() == "lab receipts":
        receipts = pipeline.manager.disposal_receipts()
        lines = [f"{r['receipt_id']}: {'cleanup complete' if r['cleanup_complete'] else 'cleanup pending'} | "
                 f"candidate SHA-256 {r['candidate_tree_sha256']} | {r['created_at']}" for r in receipts[-20:]]
        return LabReply("Minimal disposal receipts (no source):\n"+"\n".join(lines) if lines else
                        "No disposal receipts.")
    if match := re.fullmatch(rf"lab dispose ({ID}) ([a-f0-9]{{64}}):\s*HANDOFF CONFIRMED",command,re.I):
        result = pipeline.dispose_verified(match[1].lower(),expected_candidate_sha256=match[2].lower(),
                                           operator_authorized=True,handoff_confirmed=True)
        return LabReply(f"{result['receipt_id']}: {'cleanup complete' if result['cleanup_complete'] else 'cleanup pending'}. "
                        "Lab copies and automatic case records removed; minimal receipt only. "
                        "Original intake, owner exports and backups are not deleted.",
                        [_action("Show receipts","Lab receipts")])
    if match := re.fullmatch(r"lab finish-disposal (receipt-[a-f0-9]{12})",command,re.I):
        result = pipeline.finish_disposal(match[1].lower(),operator_authorized=True)
        return LabReply(f"{result['receipt_id']}: {'cleanup complete' if result['cleanup_complete'] else 'cleanup pending'}.",
                        [_action("Show receipts","Lab receipts")])
    if command.lower() == "lab cases":
        lines, actions = [], _help_actions()[1:]
        for number, case in enumerate(pipeline.manager.list_cases(), 1):
            lines.append(f"Case {number}: {collective._name(application, case['agent_id'])} ({case['state']})")
            if number <= 999 and len(actions) < 24:
                if case["state"] != "rehabilitation":
                    actions.append(_action(f"Start case {number}", f"Start {number}", prefill=True))
                else:
                    actions.append(_action(f"Stage folder for case {number}", f"Lab stage {number} ", prefill=True))
            for artifact in case.get("artifacts", []):
                if artifact.get("artifact_type") == "workspace_staged":
                    wid = artifact["payload"]["workspace_id"]
                    lines.append(f"  {wid} — {artifact['payload']['file_count']} staged files")
                    if re.fullmatch(ID, wid) and len(actions) < 24:
                        actions.append(_action(f"Open {wid}", f"Lab status {wid}"))
        return LabReply("\n".join(lines)[:MAX_PREVIEW] or "No cases yet. Welcome an agent and open a case first.", actions)
    if match := re.fullmatch(rf"lab stage (\d{{1,3}}) ({NAME})", command, re.I):
        case = _case(application, int(match[1]))
        source = _inbox_item(application, "rehab_inbox", match[2], folder=True)
        result = pipeline.stage(source, case["case_id"], operator_authorized=True)
        manifest = result["workspace"]
        wid = manifest["workspace_id"]
        return LabReply(f"Staged {wid}: {len(manifest['files'])} files; "
                        f"{len(manifest['excluded_secret_files'])} secret-pattern files excluded. "
                        "Original and candidate are distinct. Nothing executed.\n"
                        f"Next: Lab inspect {wid}", _workspace_actions(wid))
    if match := re.fullmatch(rf"lab (inspect|status|diagnostics|validation|identity|candidate|profile) ({ID})", command, re.I):
        verb, wid = match[1].lower(), match[2].lower()
        if verb == "profile":
            profile = pipeline.collective_profile(wid, operator_authorized=True)
            if profile is None:
                return LabReply("No current collective profile. Exact candidate stability and owner review are required, and repair must not be suspended.",
                                [_action("Workspace status", f"Lab status {wid}")])
            return LabReply(f"Collective profile (record only): {profile['agent_id']}\n"
                            f"Candidate SHA-256: {profile['candidate_tree_sha256']}\n"
                            f"Identity baseline: {profile['identity_baseline_sha256']}\n"
                            f"Distinct passing rounds: {len(profile['stability_evidence_sha256'])}\n"
                            "Granted capabilities: none. No live connection or permission change. " + profile["policy"] +
                            f"\nAfter you have handed the reviewed source back, type Lab dispose {wid} {profile['candidate_tree_sha256']}: HANDOFF CONFIRMED "
                            "to erase the lab copies and full case. Only minimal hashes and verification receipt remain; pending exchange candidates are withdrawn. "
                            "This cannot be undone.",
                            [_action("Workspace status", f"Lab status {wid}")])
        if verb == "candidate":
            review = pipeline.inspect_candidate(wid, operator_authorized=True)["review"]
            lines = [f"Candidate SHA-256: {review['candidate_tree_sha256']}",
                     f"Static findings: {review['original_findings']} original, {review['candidate_findings']} candidate.",
                     f"New indicators: {len(review['added_signals'])}; removed indicators: {len(review['removed_signals'])}; syntax errors: {len(review['parse_errors'])}."]
            for label, field in (("ADDED", "added_signals"), ("REMOVED", "removed_signals")):
                lines.extend(f"{label} {item['path']}: {item['signal']} ({item['count']})" for item in review[field][:20])
            lines.append(review["interpretation"])
            return LabReply("\n".join(lines), _workspace_actions(wid))
        if verb == "inspect":
            result = pipeline.inspect(wid, operator_authorized=True)
            tasks = result["repair_plan"]["tasks"]
            lines = [f"{wid}: {len(tasks)} static findings. Heuristic, not a verdict."]
            for task in tasks[:30]:
                lines.append(f"{task['path']}:{task['line']} — {task['signal']}: {task['recommended_action']}")
            if len(tasks) > 30:
                lines.append("Showing first 30; complete repair plan retained in the case ledger.")
            return LabReply("\n".join(lines)[:MAX_PREVIEW], _workspace_actions(wid))
        manifest, _ = pipeline.workspace._load(wid)
        if verb == "diagnostics":
            validation = manifest.get("validation")
            if not isinstance(validation, dict) or not isinstance(validation.get("output"), str):
                return LabReply("No captured validation output. Nothing executed or changed.", _workspace_actions(wid))
            view = compact_validation_diagnostics(validation)
            lines = [f"Recorded restricted outcome: {view['recorded_outcome']} (not a new verdict).",
                     f"Candidate: {view['candidate_sha256'] or 'not recorded'}",
                     f"Stored output SHA-256: {view['stored_output_sha256']}",
                     f"{view['stored_output_bytes']} bytes; {view['lines']} lines; {view['repeated_nonempty_lines']} repeated nonempty lines."]
            for key, marker in view["markers"].items():
                positions = ", ".join(str(n) for n in marker["first_output_lines"])
                lines.append(f"{key.replace('_',' ')}: {marker['count']} (first output lines {positions})")
            if not view["markers"]:
                lines.append("No recognized failure markers; this does not establish success.")
            if view["capture_overflow"]:
                lines.append("Capture overflow: output was bounded; do not assume it is complete.")
            from mochi.rehabilitation import validation_recovery_path, describe_recovery_path
            try:
                status=pipeline.manager.repair_attempt_status(manifest["case_id"])
            except (KeyError,ValueError,TypeError,PermissionError,OSError):
                status=None
            effects=validation_recovery_path(view,status,validation)
            # Surface the existing case-wide repair budget. The recovery
            # projection neither resets it nor authorizes another attempt.
            if (isinstance(status,dict) and type(status.get("failed_runs")) is int
                    and type(status.get("limit")) is int and 0<=status["failed_runs"]<=status["limit"]):
                lines.append(f"Case failure pressure: {status['failed_runs']}/{status['limit']} recorded failures; existing stop gate applies.")
            lines.append(describe_recovery_path(effects))
            lines.append("Untrusted output markers only. Original capture remains in its existing local workspace until disposal. No raw lines, execution, approval, or learning.")
            return LabReply("\n".join(lines), _workspace_actions(wid))
        if verb == "identity":
            case = pipeline._case(manifest["case_id"])
            visitor = collective._visitors(application).get(case["agent_id"])
            if visitor is None:
                return LabReply("No current visitor identity is recorded; identity remains unverified.", _workspace_actions(wid))
            result = pipeline.review_identity(wid, visitor["identity"], operator_authorized=True)["comparison"]
            if result["unchanged"]:
                return LabReply("Recorded identity matches the case-opening baseline. This is not proof of live behavior.", _workspace_actions(wid))
            return LabReply("Recorded identity changes require separate review: " + ", ".join(
                item["field"] for item in result["changed_fields"]), _workspace_actions(wid))
        if verb == "validation":
            status = pipeline.manager.repair_attempt_status(manifest["case_id"])
            if status["suspended"]:
                return LabReply("Repair attempt suspended: " + status["reason"] +
                                ". No more candidate testing; review the retained evidence.",
                                [_action("Workspace status", f"Lab status {wid}")])
            return LabReply(f"No code runs from the interface. Review the candidate and independently "
                    "authored regression tests, use authorized disposable infrastructure, then run "
                    "the restricted CLI from MOCHI 2.0:\n"
                    f"python -m mochi.rehab_pipeline validate-stability --workspace-id {wid} "
                    "--operator-authorized\n"
                    "Docker is required; a passing candidate suite is not proof of safety. "
                    "Never replace or execute the original agent from chat.", _workspace_actions(wid))
        staged = next(event["details"] for event in manifest["events"] if event["kind"] == "workspace_staged")
        status = pipeline.manager.repair_attempt_status(manifest["case_id"])
        lines = [f"{wid}: case {manifest['case_id']}", f"Original tree SHA-256: {staged['original_tree_sha256']}",
                 f"Files: {len(manifest['files'])}; inspections: {len(manifest['inspections'])}",
                 f"Execution policy: {manifest['execution_policy']}",
                 f"Failed repair runs: {status['failed_runs']}/{status['limit']}; remaining: {status['remaining']}"]
        if status["suspended"]:
            lines.append("Repair suspended: " + status["reason"] + ". No new repair or execution.")
        lines.extend(f"{r['repair_id']} {r['status']}: {r['path']} SHA-256 {r['candidate_sha256']}" for r in manifest["repairs"])
        validation = manifest.get("validation")
        if validation:
            lines.append(f"Restricted result: {'passed' if validation.get('passed') else 'not passed'}; "
                         f"candidate SHA-256 {validation.get('candidate_tree_sha256')}")
        else:
            lines.append("No current passing validation evidence.")
        actions = ([_action("Show cases", "Lab cases")] if status["suspended"] else _workspace_actions(wid))
        for repair in manifest["repairs"][-12:]:
            if repair["status"] != "superseded":
                actions.append(_action(f"Review {repair['repair_id']}", f"Lab diff {wid} {repair['repair_id']}"))
        return LabReply("\n".join(lines)[:MAX_PREVIEW], actions)
    if match := re.fullmatch(rf"lab suggest ({ID}) ([^\s:]+)", command, re.I):
        wid, relative = match[1].lower(), match[2]
        try:
            result = pipeline.suggest_missing_colon(wid, relative, operator_authorized=True)
        except (ValueError, KeyError, PermissionError) as error:
            return LabReply(f"Suggestion refused: {error} No connection or reintegration is authorized. "
                            "An independently reviewed replacement may be proposed through the existing lab process.",
                            _workspace_actions(wid))
        edit = result["workspace_repair"]
        eid = edit["repair_id"]
        return LabReply(f"Suggested {eid}: one missing header colon. The complete file parses, "
                        "but behavior is unverified. Not executed, approved, or learned. "
                        f"Next: Lab diff {wid} {eid}",
                        [_action("Review proposed diff", f"Lab diff {wid} {eid}"),
                         _action("Workspace status", f"Lab status {wid}")])
    if match := re.fullmatch(rf"lab exchange ({ID}) ([^\s:]+) ([a-f0-9]{{64}}):\s*(.+)", command, re.I | re.S):
        wid = match[1].lower()
        artifact = pipeline.request_code_exchange(wid, match[2], expected_sha256=match[3],
                                                  reason=match[4], operator_authorized=True)
        return LabReply(f"Code contribution {artifact['artifact_id']} queued for independent integration review. "
                        "No agent imported, no source merged, no permission granted.",
                        [_action("Collective profile", f"Lab profile {wid}")])
    if match := re.fullmatch(rf"lab restore ({ID}) ([^\s:]+) ({NAME}) ([a-f0-9]{{64}}):\s*(.+)", command, re.I | re.S):
        wid, relative, name, expected, description = match[1].lower(), match[2], match[3], match[4], match[5]
        source = _inbox_item(application, "rehab_patches", name, folder=False)
        with source.open("rb") as stream:
            raw = stream.read(MAX_FILE_BYTES + 1)
        result = pipeline.propose_known_good(wid, relative, raw, expected_sha256=expected,
                                             description=description, operator_authorized=True)
        edit = result["workspace_repair"]
        eid = edit["repair_id"]
        return LabReply(f"Hash-matched reference staged as {eid}; syntax parses, but safety and behavior are unverified. "
                        f"No execution or approval. Next: Lab diff {wid} {eid}",
                        [_action("Review proposed diff", f"Lab diff {wid} {eid}"),
                         _action("Workspace status", f"Lab status {wid}")])
    if match := re.fullmatch(rf"lab propose ({ID}) ([^\s:]+) ({NAME}):\s*(.+)", command, re.I | re.S):
        wid, relative, name, description = match[1].lower(), match[2], match[3], match[4]
        source = _inbox_item(application, "rehab_patches", name, folder=False)
        with source.open("rb") as stream:
            raw = stream.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError("Replacement file exceeds the size limit.")
        result = pipeline.propose_repair(wid, relative, raw.decode("utf-8"), description=description,
                                         operator_authorized=True)
        edit = result["workspace_repair"]
        eid = edit["repair_id"]
        return LabReply(f"Proposed {eid}; not executed or approved. Next: Lab diff {wid} {eid}",
                        [_action("Review proposed diff", f"Lab diff {wid} {eid}"),
                         _action("Workspace status", f"Lab status {wid}")])
    if match := re.fullmatch(rf"lab diff ({ID}) ({EDIT})", command, re.I):
        wid, edit_id = match[1].lower(), match[2].lower()
        repair = _repair(pipeline, wid, edit_id)
        if repair["status"] == "superseded":
            raise ValueError("That edit was superseded by a later candidate.")
        diff = pipeline.workspace.compare(wid, repair["path"])
        if len(diff) > MAX_PREVIEW:
            return LabReply("Diff too large for complete review here. Review via the local CLI; chat approval is disabled for this edit.", _workspace_actions(wid))
        actions = [_action("Workspace status", f"Lab status {wid}")]
        if repair["status"] == "proposed":
            actions.insert(0, _action("Prepare exact-hash approval",
                                      f"Lab approve {wid} {edit_id} {repair['candidate_sha256']}: ", prefill=True))
        approval_hint = ("Review the entire diff before deciding. Preparing an approval only fills the command; "
                         "you must supply the reason and submit it yourself.\n"
                         f"Manual command: Lab approve {wid} {edit_id} {repair['candidate_sha256']}: reason"
                         if repair["status"] == "proposed" else "This edit is already approved.")
        return LabReply(f"Candidate {edit_id}; {repair['status']}; SHA-256 {repair['candidate_sha256']}\n"
                        f"Untrusted candidate diff (do not execute):\n{diff}\n{approval_hint}", actions)
    if match := re.fullmatch(rf"lab approve ({ID}) ({EDIT}) ([a-f0-9]{{64}}):\s*(.+)", command, re.I | re.S):
        wid, edit_id, sha, reason = match[1].lower(), match[2].lower(), match[3].lower(), match[4]
        repair = _repair(pipeline, wid, edit_id)
        if sha != repair["candidate_sha256"] or len(pipeline.workspace.compare(wid, repair["path"])) > MAX_PREVIEW:
            raise ValueError("Review the complete current diff and exact candidate hash before approval.")
        pipeline.approve_repair(wid, edit_id, approval_reason=reason, operator_authorized=True)
        return LabReply("Approved this exact candidate edit for separate validation. Nothing executed or restored.", _workspace_actions(wid))
    return LabReply(HELP, _help_actions())


def handle(application, text):
    """Text-only compatibility for the existing panel API."""
    result = handle_result(application, text)
    return result.text if result is not None else None
