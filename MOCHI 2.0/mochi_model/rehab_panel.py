"""Operator-only, non-executing rehabilitation lab in the primary HTML interface.

The model and visitors cannot invoke this dispatcher. Source is staged from a
dedicated local inbox, never imported or executed. Candidate changes stay in the
lab, with explicit hash-bound review; restricted execution remains a separate
operator CLI action.
"""
from __future__ import annotations

import re
from pathlib import Path

from mochi.rehab_pipeline import RehabilitationPipeline
from mochi.rehab_workspace import RehabilitationWorkspace, MAX_FILE_BYTES, _linklike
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
   Lab identity LAB-ID — compare recorded identity to preserved baseline.
4. Put a manually reviewed replacement file in data/rehab_patches.
   Lab propose LAB-ID path/to/file.py replacement.txt: reason
   Lab diff LAB-ID EDIT-ID — review the full diff and candidate SHA-256.
   Lab approve LAB-ID EDIT-ID SHA256: reason — only approves the exact edit.
5. Lab validation LAB-ID — instructions for separate restricted testing.
Nothing runs here, and originals, identity and visitor memory stay separate."""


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


def handle(application, text):
    command = text.strip()
    if not re.match(r"^lab(?:\s|$)", command, re.I):
        return None
    if command.lower() in {"lab", "lab help"}:
        _directory(application, "rehab_inbox")
        _directory(application, "rehab_patches")
        return HELP
    pipeline = _pipeline(application)
    if command.lower() == "lab cases":
        lines = []
        for number, case in enumerate(pipeline.manager.list_cases(), 1):
            lines.append(f"Case {number}: {collective._name(application, case['agent_id'])} ({case['state']})")
            for artifact in case.get("artifacts", []):
                if artifact.get("artifact_type") == "workspace_staged":
                    lines.append(f"  {artifact['payload']['workspace_id']} — {artifact['payload']['file_count']} staged files")
        return "\n".join(lines)[:MAX_PREVIEW] or "No cases yet. Welcome an agent and open a case first."
    if match := re.fullmatch(rf"lab stage (\d{{1,3}}) ({NAME})", command, re.I):
        case = _case(application, int(match[1]))
        source = _inbox_item(application, "rehab_inbox", match[2], folder=True)
        result = pipeline.stage(source, case["case_id"], operator_authorized=True)
        manifest = result["workspace"]
        return (f"Staged {manifest['workspace_id']}: {len(manifest['files'])} files; "
                f"{len(manifest['excluded_secret_files'])} secret-pattern files excluded. "
                "Original and candidate are distinct. Nothing executed.\n"
                f"Next: Lab inspect {manifest['workspace_id']}")
    if match := re.fullmatch(rf"lab (inspect|status|validation|identity) ({ID})", command, re.I):
        verb, wid = match[1].lower(), match[2].lower()
        if verb == "inspect":
            result = pipeline.inspect(wid, operator_authorized=True)
            tasks = result["repair_plan"]["tasks"]
            lines = [f"{wid}: {len(tasks)} static findings. Heuristic, not a verdict."]
            for task in tasks[:30]:
                lines.append(f"{task['path']}:{task['line']} — {task['signal']}: {task['recommended_action']}")
            if len(tasks) > 30:
                lines.append("Showing first 30; complete repair plan retained in the case ledger.")
            return "\n".join(lines)[:MAX_PREVIEW]
        manifest, _ = pipeline.workspace._load(wid)
        if verb == "identity":
            case = pipeline._case(manifest["case_id"])
            visitor = collective._visitors(application).get(case["agent_id"])
            if visitor is None:
                return "No current visitor identity is recorded; identity remains unverified."
            result = pipeline.review_identity(wid, visitor["identity"], operator_authorized=True)["comparison"]
            if result["unchanged"]:
                return "Recorded identity matches the case-opening baseline. This is not proof of live behavior."
            return "Recorded identity changes require separate review: " + ", ".join(
                item["field"] for item in result["changed_fields"])
        if verb == "validation":
            return (f"No code runs from the interface. Review the candidate and independently "
                    "authored regression tests, use authorized disposable infrastructure, then run "
                    "the restricted CLI from MOCHI 2.0:\n"
                    f"python -m mochi.rehab_pipeline validate-stability --workspace-id {wid} "
                    "--operator-authorized\n"
                    "Docker is required; a passing candidate suite is not proof of safety. "
                    "Never replace or execute the original agent from chat.")
        staged = next(event["details"] for event in manifest["events"] if event["kind"] == "workspace_staged")
        lines = [f"{wid}: case {manifest['case_id']}", f"Original tree SHA-256: {staged['original_tree_sha256']}",
                 f"Files: {len(manifest['files'])}; inspections: {len(manifest['inspections'])}",
                 f"Execution policy: {manifest['execution_policy']}"]
        lines.extend(f"{r['repair_id']} {r['status']}: {r['path']} SHA-256 {r['candidate_sha256']}" for r in manifest["repairs"])
        validation = manifest.get("validation")
        if validation:
            lines.append(f"Restricted result: {'passed' if validation.get('passed') else 'not passed'}; "
                         f"candidate SHA-256 {validation.get('candidate_tree_sha256')}")
        else:
            lines.append("No current passing validation evidence.")
        return "\n".join(lines)[:MAX_PREVIEW]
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
        return f"Proposed {edit['repair_id']}; not executed or approved. Next: Lab diff {wid} {edit['repair_id']}"
    if match := re.fullmatch(rf"lab diff ({ID}) ({EDIT})", command, re.I):
        wid, edit_id = match[1].lower(), match[2].lower()
        repair = _repair(pipeline, wid, edit_id)
        if repair["status"] == "superseded":
            raise ValueError("That edit was superseded by a later candidate.")
        diff = pipeline.workspace.compare(wid, repair["path"])
        if len(diff) > MAX_PREVIEW:
            return "Diff too large for complete review here. Review via the local CLI; chat approval is disabled for this edit."
        return (f"Candidate {edit_id}; {repair['status']}; SHA-256 {repair['candidate_sha256']}\n"
                f"Untrusted candidate diff (do not execute):\n{diff}\n"
                f"To approve this exact edit: Lab approve {wid} {edit_id} {repair['candidate_sha256']}: reason")
    if match := re.fullmatch(rf"lab approve ({ID}) ({EDIT}) ([a-f0-9]{{64}}):\s*(.+)", command, re.I | re.S):
        wid, edit_id, sha, reason = match[1].lower(), match[2].lower(), match[3].lower(), match[4]
        repair = _repair(pipeline, wid, edit_id)
        if sha != repair["candidate_sha256"] or len(pipeline.workspace.compare(wid, repair["path"])) > MAX_PREVIEW:
            raise ValueError("Review the complete current diff and exact candidate hash before approval.")
        pipeline.approve_repair(wid, edit_id, approval_reason=reason, operator_authorized=True)
        return "Approved this exact candidate edit for separate validation. Nothing executed or restored."
    return HELP
