"""Owner controls for the derived memory compiler and reviewed aliases."""
import re

from mochi import consolidation, links
from mochi.governance import Registry

HELP = """Memory consolidation compiler (offline)
Memory compile — inspect the current concept index
Memory concept CODE — view original wordings and their sources
Memory candidates — preview possible wording aliases, not proof
Memory propose — queue up to ten possible aliases for review
Memory link MEM-ID MEM-ID — propose your own equivalence
Review — approve or reject an exact link
Memory links — list approved wording links
Memory unlink LINK-ID — retire an approved equivalence link

Original records remain intact. Exact duplicate chat notes are rejected; wording
variants can be kept. Compiled retrieval uses one slot per concept, with no
confidence boost, no automatic weight training and no authority transfer.
Only conservative rules group automatically; uncertain links require review."""


def _eligible_concepts(store, owner):
    groups = consolidation.compile_owned(store, owner)
    eligible = [c for c in groups if all(consolidation.eligible(r, owner) for r in c.records)]
    return sorted(eligible, key=lambda c: (c.variant_count > 1, str(c.representative.get("created_at", ""))), reverse=True)


def _preview(record, size=140):
    text = " ".join(record["content"].split())
    return text[:size] + ("…" if len(text) > size else "")


def handle(application, owner, prompt):
    if not isinstance(prompt, str):
        return None
    command = " ".join(prompt.lower().split())
    if command not in {"memory compiler", "memory compile", "memory concepts", "memory candidates",
                       "memory propose", "memory links"} and not re.match(
            r"^memory (?:concept|link|unlink)\b", command):
        return None
    if owner != "mochi-local" or application.runtime.consent_ledger is not None:
        return "Memory compiler requires an authorized local owner session; this panel cannot bypass strict memory consent."
    if command == "memory compiler":
        return HELP
    store = application.runtime.memory
    if command in {"memory compile", "memory concepts"}:
        concepts = _eligible_concepts(store, owner)
        records = sum(c.variant_count for c in concepts)
        merged = sum(c.variant_count > 1 for c in concepts)
        header = (f"Memory compiled: {records} current local records → {len(concepts)} concept(s); "
                  f"{merged} multi-wording groups. Original records unchanged. "
                  "The number of wordings is not independent evidence.")
        if not concepts:
            return header + "\nSave a note first: Remember I like coffee."
        output = [header]
        for c in concepts[:12]:
            output.append(f"- {c.concept_id}: {c.variant_count} wording(s) [{c.method}] — {_preview(c.representative)}")
        return "\n".join(output) + "\nUse Memory concept CODE to inspect the original variants."
    if match := re.fullmatch(r"memory concept ([a-f0-9]{16})(?: page (\d{1,5}))?", command):
        concept = next((c for c in _eligible_concepts(store, owner) if c.concept_id == match[1]), None)
        if not concept:
            return "That concept is no longer current. Run Memory compile."
        page = int(match[2] or "1")
        if not 1 <= page <= (concept.variant_count + 7) // 8:
            return "That concept page is outside the available range."
        lines = [f"Concept {concept.concept_id}: {concept.variant_count} original wordings [{concept.method}]. "
                 f"Recorded source labels: {' '.join(', '.join(concept.source_labels).split())[:300]}. "
                 "Labels are not verified independent sources."]
        for r in concept.records[(page-1)*8:page*8]:
            lines.append(f"- {r['memory_id']} [{r.get('category')}; {r.get('source')}; {str(r.get('created_at',''))[:10]}]: {_preview(r, 280)}")
        if page * 8 < concept.variant_count:
            lines.append(f"Next: Memory concept {concept.concept_id} page {page+1}")
        return "\n".join(lines)
    if command in {"memory candidates", "memory propose"}:
        pairs = consolidation.candidates(store, owner)
        if not pairs:
            return "No new close-wording candidates found in the bounded scan. Nothing was changed."
        if command == "memory candidates":
            return ("Possible wording variants (similarity only; not automatically joined):\n" +
                    "\n".join(f"- {a['memory_id']}: {_preview(a)} <-> {b['memory_id']}: {_preview(b)}" for a, b in pairs)
                    + "\nUse Memory propose to send suggestions to Review, or Memory link ID ID to propose one.")
        count = 0
        for a, b in pairs:
            item = links.add(store, owner, a["memory_id"], b["memory_id"], "equivalent_to",
                             by="mochi", why="Close lexical wording only; the owner must verify meaning. Does not establish truth or independent evidence.")
            count += bool(item)
        return f"Queued {count} possible equivalence links for Review. Nothing merged or deleted."
    if match := re.fullmatch(r"memory link (mem-[a-f0-9]{12}) (mem-[a-f0-9]{12})", command):
        try:
            item = links.add(store, owner, match[1], match[2], "equivalent_to",
                             by="owner", why="Owner proposed that these two original wordings express the same meaning; not proof.")
        except ValueError as exc:
            return str(exc)
        return "Equivalence proposal saved. Say Review." if item else "That exact proposal already exists or was turned down."
    if command == "memory links":
        active = [i for i in links.active(store, owner) if i["data"]["type"] == "equivalent_to"]
        return ("\n".join(f"- {i['id']}: {i['data']['a']} <-> {i['data']['b']}" for i in active[:30])
                or "No approved manual wording links yet.")
    if match := re.fullmatch(r"memory unlink ([a-f0-9]{12})", command):
        registry = Registry(store)
        link = next((i for i in registry.items(owner, "link", "approved")
                     if i["id"] == match[1] and i["data"].get("type") == "equivalent_to"), None)
        if not link:
            return "No current approved equivalence link with that ID. Say Memory links."
        registry.set_status(owner, link["id"], "retired", reason="Owner retired the wording link.")
        return "Retired equivalence link. Original records are intact; deterministic wording rules may still group matching text."
    return HELP
