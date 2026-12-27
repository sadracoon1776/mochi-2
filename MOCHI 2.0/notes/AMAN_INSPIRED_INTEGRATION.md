# MOCHI learning-systems integration plan

## Purpose

Adopt useful ideas from Aman Agent without changing MOCHI's core promise: local-first continuity, owner-scoped memory, replaceable model providers, and permission-governed learning. This is an implementation plan, not a dependency on Aman Agent or its services.

## Existing MOCHI capabilities to preserve

The current code already has:
- Owner-scoped durable memory and relevance-ranked retrieval in `MochiApplication._memory_context`.
- Recent conversation persistence in `sessions.json`, with bounded history.
- Objectives, structured plans, next-step recovery, and a `where were we` reflection command.
- A manually selected mood, separate from identity.
- Source-aware knowledge, review queues, learning proposals, curated claims, and confidence/lifecycle assessments.
- Model-generated lesson proposals that require approval by default, plus opt-in auto-approval with restrictions.
- A local Ollama provider and a small-model fallback.

Do not duplicate these systems. Extend their contracts and tests.

## Proposed additions

### 1. Progressive memory retrieval

Replace the current one-pass token-overlap selection with a staged retrieval pipeline:

1. **Candidate search:** retrieve a bounded candidate set from the local memory store using normalized terms and existing tags/categories.
2. **Ranking:** score candidates using query relevance, recency, explicit importance, and source/trust status. Keep these signals visible; do not turn untrusted content into trusted knowledge.
3. **Compact preview:** construct short snippets for candidate memories.
4. **Selective expansion:** include full content only for the strongest matches and only within a strict context budget.
5. **Provenance:** include memory ID/category/source/trust in the internal context so MOCHI can explain what it relied on.
6. **Correction handling:** corrected or retired memories must not reappear through stale indexes or cached previews.

No cloud embeddings or hosted vector database may be required. A local lexical baseline must always work offline; an optional local semantic index can be considered later.

### 2. Linked knowledge

Add optional relationships between existing records rather than replacing their storage:
- related-to / supports / contradicts / derived-from / supersedes
- source and evidence links
- project, objective, plan, and session associations

Relationships are navigational hints, not proof. Contradictions should be surfaced for review, not silently resolved. Keep links owner-scoped and preserve existing provenance and lifecycle states.

### 3. Temporary state, not rewritten personality

Keep MOCHI's stable identity and values separate from temporary interaction state. Add a small, bounded state record for signals such as curiosity, confusion, frustration, or excitement.

- Signals are tentative estimates, not diagnoses or facts about the user.
- Prefer the current message and immediate conversation context.
- Decay temporary state over time and allow it to be corrected or cleared.
- Never let inferred state rewrite identity, values, permissions, or safeguards.
- Preserve explicit mood commands as a user override.

### 4. Experience-to-skill proposals

When a procedure or solution is repeated, MOCHI may propose a reusable skill:
- Capture the steps, prerequisites, known failure cases, and source sessions.
- Keep the proposal separate from approved lessons and curated factual knowledge.
- Require owner approval before it becomes a reusable skill.
- Version skills; allow correction, retirement, and rollback.
- A skill is guidance, not permission to execute actions.

### 5. Session handoff and continuity

Extend existing session persistence with a compact, owner-scoped handoff record:
- active objective and plan
- next unfinished step and blockers
- decisions awaiting the owner
- recent discoveries and relevant memory IDs
- timestamp and source session

Generate the handoff locally. Treat it as a summary, not a new source of truth; always resolve linked records against their current state. Provide a way to inspect, correct, and delete it.

## Security and offline invariants

- Identity, core values, permissions, safeguards, durable memory, and session recovery remain local and available without network access.
- Model output, documents, imported visitor packages, and external content remain untrusted input.
- No model-generated text can approve itself, change identity, change permissions, or execute actions.
- Keep owner and visitor data isolated.
- Never silently promote an observation into a fact, lesson, or skill.
- Preserve audit/provenance and explicit review decisions.
- Do not add a mandatory cloud API, subscription, remote vector database, or external MCP dependency.

## Implementation order

1. **Progressive retrieval** — extend `MochiApplication._memory_context`; retain a deterministic lexical fallback and add ranking/budget/provenance tests.
2. **Linked knowledge** — add a small local relationship store with validation, owner isolation, contradiction reporting, and migration tests.
3. **Temporary state** — extend the existing `emotions.py` and `internal_state.py` paths without changing stable identity; test decay, overrides, and prompt-injection resistance.
4. **Experience-to-skill learning** — propose reusable skills from completed work, with prerequisites, failure cases, human approval, versioning, retirement, and rollback.
5. **Session handoff and continuity** — build on existing sessions, objectives, plans, and `where were we`; add restart and deletion tests.
6. **Unified learning governance** — converge review queues, provenance, audit history, rejection/retirement propagation, and safe rollback without weakening existing approval boundaries.

## Acceptance tests

- MOCHI can start, answer, retrieve memories, recover an unfinished plan, and explain provenance with networking disabled and all external model providers unavailable.
- Retrieval returns relevant memories under a fixed context budget and does not expose another agent's records.
- Corrected, forgotten, rejected, or retired records are not resurrected by indexes, links, or handoff summaries.
- Contradictory records are surfaced with their sources and are not silently merged.
- Temporary emotional state cannot modify identity, values, permissions, or safeguards.
- Skills and lessons remain proposals until the owner accepts them; accepted items can be retired and audited.
- Imported content and model-generated instructions cannot trigger actions or change review settings.

## Scope boundary

Do not copy Aman Agent's implementation wholesale. MOCHI already has a more explicit separation between observations, evidence review, learning proposals, curated knowledge, objectives, plans, and owner-approved lessons. The integration should strengthen those boundaries, not flatten them into one generic memory store.
