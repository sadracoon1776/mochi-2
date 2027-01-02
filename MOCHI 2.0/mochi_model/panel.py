"""Owner chat commands for review, skills, links and handoff. Used by the interface."""
import hashlib
import json
import re

from mochi import consolidation, continuity, links, retrieval, skills
from mochi.governance import Registry
from . import academy, brain_panel, consolidation_panel, dictionary, kitchen, memory, packs, rehab_panel, workspace_panel, task_memory_panel

REASON = "Decided by the owner in chat."
MAX_SHOWN = 4000  # longer items can't be approved here, so you always see all of what you approve
# What Approve and Reject mean for each kind of item that isn't a skill or link
WORDS = {"action": ("approve", "reject"), "learning": ("approve", "reject"),
         "evidence": ("accept", "reject"), "claim": ("reaffirm", "retire")}
MEANS = {"action": "Approving records your OK. Nothing runs and no permission is given.",
         "learning": "Approving allows manual use only.",
         "evidence": "Approving keeps it for reference. It stays untrusted.",
         "claim": "Approve keeps this claim. Reject retires it."}


def _plain(text):
    return " ".join(text.lower().split()).rstrip(".!? ")


def _memory(store, owner, memory_id):
    for record in retrieval.owned(store, owner):
        if record["memory_id"] == memory_id:
            return " ".join(record["content"].split())[:160]
    return "(forgotten)"


def _steps(data):
    text = "".join(f"\n   {number}. {step}" for number, step in enumerate(data["steps"], 1))
    # one line each, so a saved reason can't pose as another review item
    trouble = [" ".join(item.split()) for item in data.get("failures", [])[:5]]
    changed = [" ".join(f"{c['before']} -> {c['after']}".split())
               for c in data.get("corrections", [])[:5] if c["before"] != c["after"]]
    for title, items in (("Went wrong before", trouble), ("Steps you changed", changed)):
        if items:
            text += f"\n   {title}:" + "".join(f"\n     * {item}" for item in items)
    return text


def _records(application, owner, kind):
    lists = {"action": (lambda: application.list_action_proposals(owner), "proposal_id"),
             "learning": (application.list_learning_proposals, "proposal_id"),
             "evidence": (application.list_evidence_reviews, "observation_id"),
             "claim": (application.assess_knowledge_lifecycle, "claim_id")}
    found, key = lists[kind]
    return {record[key]: record for record in found()}


def _fields(record):
    """Every field, one line each, so saved text can't pose as another review item."""
    lines = []
    for name, value in record.items():
        if value in (None, "", [], {}):
            continue
        shown = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        lines.append(f"\n   {name.replace('_', ' ')}: {' '.join(shown.split())}")
    return "".join(lines)


def _code(ref):
    kind, identifier = ref.split("/", 1)
    return identifier if kind == "registry" else hashlib.sha256(ref.encode()).hexdigest()[:12]


def _review(application, owner):
    store = application.runtime.memory
    links.find_contradictions(store, owner)
    skills.from_plans(store, owner, application.recovery_plans(owner))
    proposed = {item["id"]: item for item in Registry(store).items(owner, status="proposed")}
    lines, decidable, objectives = [], False, False
    for entry in application.list_review_queue(owner):
        kind, identifier = entry["ref"].split("/", 1)
        if kind == "objective":
            objectives = True
            continue
        if kind == "registry":
            item = proposed[identifier]
            data = item["data"]
            if item["kind"] == "skill":
                detail = f"Skill '{data['name']}' v{data['version']}{_steps(data)}"
                if "reference_bindings" in data:
                    ok, note = skills.support_status(application, owner, item)
                    detail += "\n   " + note
                    if ok:
                        ids = {b["claim_id"] for b in data["reference_bindings"]}
                        for claim in application.list_curated_knowledge():
                            if claim["claim_id"] in ids:
                                detail += f"\n   Reference {claim['claim_id']}: {' '.join(claim['statement'].split())} ({claim['source_url']})"
            elif item["kind"] == "pathway":
                from mochi.pathways import valid_record
                if valid_record(item):
                    detail = data["name"] + "\n   Abstract effects only; four synthetic checks passed. Approval does not authorize execution."
                else:
                    detail = "Invalid pathway record; reject it."
            elif item["kind"] == "link":
                detail = (f"Link: {_memory(store, owner, data['a'])} [{data['type']}] "
                          f"{_memory(store, owner, data['b'])}")
            else:
                detail = entry["title"]
            detail += f"\n   Why: {item['why']}"
        else:
            body = _fields(_records(application, owner, kind).get(identifier, {}))
            title = " ".join(entry["title"].split())
            detail = f"{entry['kind']}: {title}{body[:MAX_SHOWN]}\n   {MEANS[kind]}"
            if len(body) > MAX_SHOWN:
                detail += "\n   Too long to show in full, so it can only be rejected here."
        decidable = True
        lines.append(f"- {_code(entry['ref'])}: {detail}")
    if decidable:
        lines.append("Say 'approve review CODE' or 'reject review CODE', using the code before the item.")
    if objectives:
        lines.append("An objective is waiting too: say 'objectives'.")
    return "\n".join(lines) or "Nothing is waiting."


def _decide(application, owner, decision, code):
    store = application.runtime.memory
    ref = next((e["ref"] for e in application.list_review_queue(owner)
                if not e["ref"].startswith("objective/") and _code(e["ref"]) == code), None)
    if ref is None:
        return "Nothing waiting has that code. Say 'review'."
    kind, identifier = ref.split("/", 1)
    word = decision
    if kind == "registry":
        item = next(i for i in Registry(store).items(owner) if i["id"] == identifier)
        if decision == "approve" and item["kind"] == "link" and item["data"].get("type") == "equivalent_to":
            from mochi import consolidation
            if application.runtime.consent_ledger is not None:
                return "Equivalence review cannot bypass strict memory consent."
            records = {r["memory_id"]: r for r in retrieval.owned(store, owner)}
            try:
                a, b = records[item["data"]["a"]], records[item["data"]["b"]]
                consolidation.validate_pair(a, b, owner)
                if not consolidation.link_matches(item["data"], a, b):
                    raise ValueError("Wording changed.")
            except (KeyError, ValueError):
                return "The wording records changed or are no longer eligible. Reject the stale link."
        if decision == "approve" and item["kind"] == "skill":
            try:
                skills.approve(store, owner, identifier, application=application, reason=REASON)
            except (ValueError, PermissionError) as error:
                return str(error)
            return "Approved."
    else:
        body = _fields(_records(application, owner, kind).get(identifier, {}))
        if decision == "approve" and len(body) > MAX_SHOWN:
            return "That one is too long to show in full here, so I won't approve it from chat."
        word = WORDS[kind][decision == "reject"]
    application.decide_review_item(owner, ref, word, reason=REASON, operator_authorized=True)
    return "Approved." if decision == "approve" else "Rejected."


def handle(application, owner, text):
    """Return None when the message isn't one of these commands."""
    # Let the guarded chat clarify incomplete imperative roles before
    # the panel consults any source bank. No action is selected here.
    from . import infinity_execution, intentions
    # Named chapter discovery must pass through normal chat guards first;
    # otherwise the Academy's pasted-title branch can intercept the goal.
    if infinity_execution.matches_request(text):
        return None
    if intentions.action_demand(text) is not None:
        return None
    # With an explicitly selected local model, send a Sense request
    # through the normal guarded chat turn rather than invoking it inside
    # the short deterministic panel route. Native likely results still win.
    if dictionary.context_request(text):
        from . import brain
        if brain.local_sense_assistance_selected(application,owner):
            return None
    for reference in (kitchen.handle, academy.handle, dictionary.handle):
        # The primary HTML checks /panel before /chat. A definition the
        # owner explicitly taught must use the normal chat lesson lookup;
        # do not let a dictionary miss bypass the saved correction.
        # Keep explicit conversions, Academy commands and other panel
        # controls on their existing deterministic paths.
        if (reference is dictionary.handle and consolidation.question_signature(text)[0] == "definition"
                and memory.matching_lessons(application, owner, text)):
            return None
        result = reference(text)
        if result is not None:
            if reference is academy.handle and getattr(result, "geo_key", (None,))[0] in {"capital","role"}:
                return None  # preserve current reviewed evidence / teaching precedence
            if reference is academy.handle and getattr(result, "foundation_row", None) is not None:
                matches = memory.recall_lesson_matches(application, owner, text)
                if matches is None or matches:
                    return None
            # A direct Academy answer must not silently hide a taught answer.
            # Explicit book commands stay on the Academy path.
            if (reference is academy.handle and "\n[Local Academy reference:" in result
                    and memory.recall_lesson_matches(application, owner, text)):
                return None
            if reference is academy.handle:
                return packs.reference_view(result, "academy")
            if reference is dictionary.handle:
                return packs.reference_view(result, "dictionary")
            return packs.reference_view(result, "kitchen")
    # Explicit read-only Infinity Chess projection. This is not an ordinary
    # answer route: do not turn a raw chat question into reviewed evidence.
    if re.match(r"^reason shadow(?:\s|:|$)", text.strip(), re.I):
        if owner != "mochi-local" or application.runtime.consent_ledger is not None:
            raise PermissionError("Reviewed focus requires the authorized local owner workflow.")
        application.runtime._require_operator_session(None, "knowledge.review", legacy_authorized=True)
        application.runtime._assert_audit_healthy()
        if text.strip().casefold() in {"reason shadow", "reason shadow list"}:
            selected = application.knowledge_reconciliation.list_claims()[-20:]
            lines = [f"{c['claim_id']} — {c['lifecycle_status']}: " + " ".join(c["statement"].split())[:150]
                     for c in selected]
            return ("\n".join(lines) or "No curated knowledge claims.") + (
                "\nUse Reason shadow: claim-ID, claim-ID to inspect exact reviewed roots. "
                "No normal chat activation or inferred rules.")
        found = re.fullmatch(r"reason shadow:\s*(claim-[a-f0-9]{12}(?:\s*,\s*claim-[a-f0-9]{12}){0,7})", text.strip(), re.I)
        if not found:
            return "Use Reason shadow list, then Reason shadow: claim-ID, claim-ID (up to 8)."
        ids = tuple(x.strip().lower() for x in found[1].split(","))
        scope = "shadow:" + hashlib.sha256("|".join(sorted(ids)).encode()).hexdigest()
        view = application.knowledge_confidence.reviewed_focus(scope, ids, operator_authorized=True)
        lines = ["Read-only reference projection, not verified factual truth or an ordinary chat answer.",
                 f"Roots: {len(view.premises)}; reviewed source records: {len(view.lineage)}"]
        for row in view.lineage:
            lines.append(f"- {row.claim_id}: " + " ".join(row.statement.split())[:250]
                         + f"\n  {row.source_url} | observation {row.observation_id} | revision {row.source_revision}"
                         + f"\n  review {row.review_id} | proposal {row.proposal_id} | SHA-256 {row.content_hash}")
        lines.extend(f"- Withheld {key}: {reason}" for key, reason in view.withheld)
        lines.append("Semantic conflict detection, justifications and automatic answer routing are not activated by this command.")
        return "\n".join(lines)
    result = brain_panel.handle(application, owner, text)
    if result is not None:
        return result
    if owner != "mochi-local" and re.match(r"^lab (?:dispose|finish-disposal|receipts|self-check)\b", text.strip(), re.I):
        raise PermissionError("Only the local owner may access private lab diagnostics or erase lab copies.")
    result = rehab_panel.handle(application, text)
    if result is not None:
        return result
    result = workspace_panel.handle(application, owner, text)
    if result is not None:
        return result
    result = task_memory_panel.handle(application, owner, text)
    if result is not None:
        return result
    result = consolidation_panel.handle(application, owner, text)
    if result is not None:
        return result
    store = application.runtime.memory
    command = _plain(text)
    if command in ("review", "review queue"):
        return _review(application, owner)
    if found := re.fullmatch(r"(approve|reject) review ([0-9a-f]{12})", command):
        return _decide(application, owner, found.group(1), found.group(2))
    if command in ("handoff", "hand off"):
        return continuity.summary(application, owner)
    if command in ("skills", "show skills"):
        used = Registry(store).items(owner, "skill", "approved")
        shown = []
        for i in used:
            ok, note = skills.support_status(application, owner, i)
            shown.append(f"{i['data']['name']} v{i['data']['version']}" + (_steps(i['data']) if ok else "")
                         + ("\n   " + note if "reference_bindings" in i['data'] else ""))
        return "\n".join(shown) or "No approved skills yet. Add one with: Skill: name: step; step"
    if re.match(r"^skill with references\s*:", text.strip(), re.I):
        parsed = re.fullmatch(r"\s*skill with references\s*:\s*([^:]+):\s*(claim-[a-f0-9]{12}(?:\s*,\s*claim-[a-f0-9]{12}){0,3}):\s*(.+)", text, re.I | re.S)
        if not parsed:
            return "Use Skill with references: name: claim-ID, claim-ID: step; step (up to four claim IDs)."
        try:
            ids = tuple(s.strip().lower() for s in parsed[2].split(","))
            bound = skills.reference_bindings(application, owner, ids)
            item = skills.propose(store, owner, parsed[1], re.split(r"[;\n]", parsed[3]), by="owner",
                                  why="You described the skill and selected exact reviewed references.", reference_bindings=bound)
        except (ValueError, KeyError, TypeError, PermissionError, OSError) as error:
            return f"Skill not proposed: {error}"
        return "Saved as a reference-bound proposal. Say 'review' before approval. No permission or execution granted." if item else "I already have that exact version."
    if new := re.fullmatch(r"\s*skill\s*:\s*([^:]+):\s*(.+)", text, re.I | re.S):
        try:
            item = skills.propose(store, owner, new.group(1), re.split(r"[;\n]", new.group(2)),
                                  by="owner", why="You described it.")
        except ValueError as error:
            return str(error)
        return "Saved as a proposal. Say 'review'." if item else "I already have that exact version."
    if found := re.fullmatch(r"retire skill (.+)", command):
        return "Retired." if skills.retire(store, owner, found.group(1)) else "No skill in use has that name."
    if found := re.fullmatch(r"roll ?back skill (.+)", command):
        try:
            item = skills.rollback(store, owner, found.group(1), application=application)
        except PermissionError as error:
            return str(error)
        return f"Back to version {item['data']['version']}." if item else "There's no earlier approved version."
    if found := re.fullmatch(r"link note (\d{1,4}) to note (\d{1,4}) as ([a-z_ ]+)", command):
        saved = memory.notes(application, owner)
        a, b, kind = int(found.group(1)), int(found.group(2)), found.group(3).strip().replace(" ", "_")
        if not (1 <= a <= len(saved) and 1 <= b <= len(saved)) or a == b or kind not in links.TYPES:
            return "Use two different note numbers and one of: " + ", ".join(links.TYPES)
        if kind == "equivalent_to" and application.runtime.consent_ledger is not None:
            return "Equivalence review cannot bypass strict memory consent."
        try:
            item = links.add(store, owner, saved[a - 1]["memory_id"], saved[b - 1]["memory_id"], kind,
                             by="owner", why="You linked them.")
        except ValueError as exc:
            return str(exc)
        return "Saved as a proposal. Say 'review'." if item else "That link already exists or was turned down."
    if command == "learning history":
        entries = Registry(store).history(owner)[-15:]
        return "\n".join(f"{h['at'][:16]} {h['kind']} {h['change']} by {h['by']}"
                         for h in entries) or "Nothing has been proposed yet."
    return None
