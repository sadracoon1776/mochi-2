"""Local operator controls for private workspaces and distinct agent identities.

These commands are handled by the owner panel, never by model output or visitor
messages. Drafts and journal entries use the existing per-agent workspace,
separate from the memory/lesson archive and task planner's documents. Replicas
are dormant identity records, not live or independently thinking agents.
"""
from __future__ import annotations

import re
from uuid import uuid4

from mochi.workspace import AgentWorkspace

NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}"
HELP = """Private workspace (operator-authored, local agent only)
Workspace list
Workspace write filename: text
Workspace revise filename: replacement text
Workspace read filename
Workspace journal: private reflection or working note
Workspace journal list
Workspace journal read entry-id
Saved here separately from conversation memory, lessons and exports.
Lineage — registered identities and parent links.
Replica create Name — register a separate, dormant identity from MOCHI.
No replica is connected or run automatically."""


def _workspace(application, owner):
    runtime = application.runtime
    if owner != "mochi-local":
        raise PermissionError("The owner panel can access only the local agent's workspace.")
    runtime._require_operator_session(None, "agent.manage", legacy_authorized=True)
    runtime._assert_audit_healthy()
    return AgentWorkspace(runtime.workspace, owner)


def handle(application, owner, text):
    text = text.strip()
    lower = text.lower()
    if not re.match(r"^(workspace|lineage|replica)(?:\s|$)", lower):
        return None
    if owner != "mochi-local":
        raise PermissionError("Only the local operator panel may access these controls.")
    if lower in ("workspace", "workspace help"):
        return HELP
    if lower == "lineage":
        records = application.runtime.list_agents()
        lines = []
        for record in records[:100]:
            identity = record["identity"]
            lineage = identity.get("lineage")
            parent = lineage.get("parent_agent_id", "none recorded") if isinstance(lineage, dict) else "none recorded"
            lines.append(f"{identity['name']} ({record['agent_id']}) — {record['status']}; parent: {parent}")
        if len(records) > 100:
            lines.append("First 100 registered identities shown.")
        return "\n".join(lines) or "No registered identities."
    if replica := re.fullmatch(r"replica create ([A-Za-z0-9][A-Za-z0-9 _-]{0,39})", text, re.I):
        name = replica[1].strip()
        runtime = application.runtime
        if any(r["identity"].get("name", "").casefold() == name.casefold() for r in runtime.list_agents()):
            raise ValueError("Choose a distinct name; that identity already exists.")
        key = "replica-" + uuid4().hex[:12]
        result = runtime.replicate_agent(source_agent_id=owner, new_agent_id=key, new_name=name,
                                         operator_authorized=True)
        return (f"Registered {result['identity']['name']} ({key}) with parent {owner}. "
                "This is a separate dormant identity. No personal memories, workspace, "
                "conversation, permissions or live connection were copied.")
    if not lower.startswith("workspace "):
        return HELP
    workspace = _workspace(application, owner)
    if lower in ("workspace list", "workspace journal list"):
        prefix = "owner-journal/" if lower.endswith("journal list") else "owner-drafts/"
        lines = [f"{item['path'].removeprefix(prefix)} ({item['size_bytes']} bytes)"
                 for item in workspace.list_files() if item["path"].startswith(prefix)]
        return "\n".join(lines) or "No private entries here yet."
    if write := re.fullmatch(rf"workspace (write|revise) ({NAME}):\s*(.+)", text, re.I | re.S):
        verb, name, content = write[1].lower(), write[2], write[3]
        path = "owner-drafts/" + name
        if verb == "revise":
            workspace.read_file(path)  # revision must target a real existing document
        try:
            workspace.write_file(path, content, overwrite=verb == "revise")
        except FileExistsError as exc:
            raise ValueError("That draft already exists. Use Workspace revise to replace it explicitly.") from exc
        return f"Saved private draft {name}. Not added to chat memory or shared lessons."
    if journal := re.fullmatch(r"workspace journal:\s*(.+)", text, re.I | re.S):
        key = "entry-" + uuid4().hex
        workspace.write_file("owner-journal/" + key, journal[1])
        return f"Saved private journal entry {key}. Operator-authored; not shared or used as a lesson."
    if read := re.fullmatch(rf"workspace (journal )?read ({NAME})", text, re.I):
        prefix = "owner-journal/" if read[1] else "owner-drafts/"
        content = workspace.read_file(prefix + read[2])["content"]
        return f"Private local entry {read[2]}:\n{content}"
    return HELP
