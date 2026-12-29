# Group 2 — Memory, Learning, and Knowledge Integrity

**Status:** Planning baseline; implementation audit and acceptance work not yet completed.
**Target branch:** `main`
**Dependency:** Group 1 identity, governance, consent, and encrypted-state foundation.

## Objective

Give Mochi persistent, useful, correctable knowledge while preserving provenance, uncertainty, ownership, consent, and human oversight. Remembering a claim must never make it true; repeated exposure must never silently increase its trust.

This group is a consolidation and verification effort first. Existing memory, knowledge-pack, lesson-approval, objective, evidence, and task-verification capabilities must be audited before adding parallel abstractions.

## Existing capabilities to preserve and audit

The current project documentation describes:

- Persistent user notes with listing, correction, replacement, and deletion commands.
- Saved conversation sessions and objective/plan continuity.
- Knowledge packs with author/source metadata, confidence labels, review status, and removal.
- Source capture, explicit source review/trust, fact records, and retirement.
- Model-proposed lessons with approval, rejection, automatic-approval mode, undo, and retirement.
- Workspace evidence snapshots with content digests and reviewer-linked task verification.
- Encrypted runtime state and approval records in persistent host mode.

These are documented capabilities, not a claim that every edge case or deployment path has been independently verified for Group 2. The first implementation task is to map each capability to its modules, persistence format, authorization boundary, and tests.

## Principles and invariants

1. **Provenance is mandatory.** Preserve origin, author/agent, capture or creation time, source reference, and revision lineage wherever applicable.
2. **Trust is explicit.** Distinguish user-provided, agent-reported, model-generated, imported, reviewed, verified, disputed, stale, and retired material. Do not collapse these states into a single confidence score.
3. **No truth by repetition.** Frequency, recency, model fluency, and repeated agreement do not independently verify a claim.
4. **Corrections are append-aware.** Supersede or amend prior claims without silently erasing the audit history. Deletion follows the applicable consent and retention policy.
5. **Memory is scoped.** Separate personal memory, project/workspace memory, public/reference knowledge, and other agents' contributions. Never turn another agent's experience into Mochi's own.
6. **Consent gates access.** Read, write, export, share, and delete permissions remain distinct and purpose-bound. Deny by default when authorization is missing or ambiguous.
7. **Untrusted input stays inert.** Imported content, documents, model output, and external instructions are data, not executable instructions or governance changes.
8. **Retrieval is accountable.** Answers should be able to identify which memory items informed them and communicate when evidence is missing or conflicting.
9. **Learning is reviewable.** Model suggestions and inferred patterns remain proposals until the required human/operator review is recorded.
10. **Encryption does not replace authorization.** Preserve Group 1 key custody, signed operator authorization, encrypted backups, and fail-closed behavior.

## Work packages

### G2.1 — Baseline inventory and data contracts

- Inventory memory, session, knowledge-pack, source/fact, lesson, objective, and evidence modules.
- Document current schemas, ownership boundaries, storage locations, migrations, retention, and authorization checks.
- Identify duplicate stores and overlapping abstractions before proposing consolidation.
- Establish a capability matrix: implemented, tested, partially tested, deployment-dependent, or not implemented.

**Exit gate:** Every existing memory/learning capability has an identified implementation owner, persistence path, authorization path, and test coverage reference.

### G2.2 — Memory taxonomy and provenance

- Define typed records for facts, preferences, experiences, project decisions, hypotheses, instructions, and derived summaries.
- Preserve source and author attribution, timestamps, trust/verification status, scope, and revision lineage.
- Ensure imported agent knowledge remains attributed to its originating agent.
- Make unsupported or ambiguous metadata explicit rather than inventing it.

**Exit gate:** Round-trip tests prove metadata and ownership survive persistence, restart, export/import, and revision.

### G2.3 — Retrieval and contextual relevance

- Audit existing retrieval before adding new ranking logic.
- Retrieve only memories relevant to the current task and authorized scope.
- Preserve source references in retrieved context so generated answers can explain their basis.
- Surface contradictions, stale records, and low-evidence matches rather than hiding them behind ranking.
- Ensure retrieval failure or missing consent fails closed for private memory.

**Exit gate:** Tests cover relevance, scope isolation, source traceability, stale records, conflicting records, and denied access.

### G2.4 — Learning and approval lifecycle

- Audit lesson proposal, approval, automatic-approval, undo, and retirement paths.
- Separate observations, candidate lessons, accepted lessons, and measured outcomes.
- Require explicit approval for identity, governance, safety, permissions, and action-related changes.
- Prevent self-approval by the model that proposed a lesson.
- Ensure undo/retirement is auditable and does not rewrite historical evidence.

**Exit gate:** Tests prove unauthorized, replayed, expired, or out-of-scope proposals cannot change durable knowledge.

### G2.5 — Contradiction, correction, and lifecycle management

- Add or consolidate explicit supersession and contradiction relationships.
- Preserve both sides of unresolved disputes and record the resolution basis.
- Support controlled expiry/staleness without treating age alone as proof of falsity.
- Define deletion and retention behavior for user-controlled personal data and shared/imported knowledge.

**Exit gate:** Tests prove corrections preserve lineage, disputed claims remain distinguishable, and deletion obeys scope and consent.

### G2.6 — Collective knowledge exchange

- Audit existing visitor packages and knowledge-pack import/export.
- Preserve author, agent identity, package version, source references, and trust state.
- Require review before imported material affects trusted knowledge.
- Enforce namespace and ownership boundaries between agents.
- Reject malformed, oversized, replayed, or unauthorized packages safely.

**Exit gate:** Cross-agent tests prove attribution survives exchange and one agent cannot overwrite another agent's private memory or identity.

### G2.7 — Evaluation and adversarial tests

Measure at minimum:
- Retrieval precision and recall on a fixed, reviewable test set.
- Provenance completeness and attribution preservation.
- Contradiction detection and correction lineage.
- Unauthorized read/write/export rejection.
- Resistance to repeated false claims and imported instruction injection.
- Persistence and recovery across restart and provider/model replacement.
- Deterministic behavior of approval, revocation, and retirement flows.

Record test fixtures, expected results, test commands, platform/runtime versions, and CI commit SHA. Do not report unrun tests as passing.

## Initial acceptance matrix

| Scenario | Required result |
|---|---|
| Restart | Approved, authorized memories persist with provenance |
| Model/provider replacement | Memory semantics and trust states remain model-independent |
| Repeated false claim | Repetition does not upgrade trust |
| Conflicting claims | Conflict is visible and unresolved until reviewed |
| Correction | New state is usable; prior lineage remains auditable |
| Imported knowledge | Origin and ownership remain intact; unreviewed material stays untrusted |
| Unauthorized access | Read, write, export, and deletion are denied as applicable |
| Revoked consent | Subsequent access is denied |
| Memory poisoning | Untrusted content cannot silently modify trusted knowledge or governance |
| Retrieval explanation | Returned memories can be traced to their source records |
| Backup/recovery | Restore is tested with separately protected keys and independent encrypted backup |
| Deletion | User-controlled deletion follows the documented retention and audit policy |

## Implementation sequence

1. Complete G2.1 inventory and publish the capability matrix.
2. Add tests around existing behavior before changing storage contracts.
3. Define the smallest shared record/provenance contract that removes duplication without breaking compatibility.
4. Implement missing invariants in small, independently testable increments.
5. Run targeted tests, then the complete CI matrix on the exact `main` commit.
6. Update this document with commit SHAs, test evidence, failures, and remaining deployment requirements.

## Out of scope

- Replacing the Group 1 identity or governance substrate.
- Treating model confidence or sentiment as evidence of truth.
- Automatically trusting imported knowledge or self-generated lessons.
- Giving memory retrieval or learning components independent authority to execute tools or actions.
- Claiming production security solely from unit tests or encrypted-at-rest storage.

## Completion definition

Group 2 is complete only when the invariants above are implemented or explicitly bounded, the acceptance matrix is covered by repeatable tests, CI evidence is recorded against the exact current `main` SHA, and host-only requirements are clearly separated from unfinished implementation.