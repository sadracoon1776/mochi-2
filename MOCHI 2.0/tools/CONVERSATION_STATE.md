# MOCHI live / captive conversation state

The state switcher is part of the existing chat/application paths, not a new
language model or independent personality.

| State | Location and lifetime | Can influence a reply? |
| --- | --- | --- |
| Live | Current owner + session incarnation; bounded in RAM, recently used sessions retained | Only within that conversation, subject to relevance and verification |
| Saved public tail | Existing bounded, owner-scoped sessions.json; marker indicates whether latest visible turn is public | Can repeat the last recorded public exchange after restart; not evidence, a learned fact, or permission |
| Captive / provisional | Existing pending teaching, draft, review and deferred-recall structures | Only when the exact relevant demand and review checks permit; approvals and uncommitted drafts do not automatically resume after restart |
| Durable owner memory / reviewed knowledge | Existing memory, lessons, reviewed source ledger and consolidation store | Retrieved with owner scope and provenance; explicit teaching is not independent proof |

The live teaching window closes on an intervening topic or handled panel
command. Declining or saying “I don't know” is not a lesson. A private or
intervening panel turn closes the public-tail marker (no private text is
written by that marker). Session incarnation IDs are process-local and
change when a session is recreated or restarted; they never restore stale
commands. Peer/loopback uncertainty boilerplate returns a structured pause
rather than becoming another question. Callers that automate peer exchanges
should stop on decision.action = pause_until_new_input.

The state switcher does not make the small native language model fluent.
Run the disposable conversation pressure harness plus raw-native and
open-ended conversation probes separately. Never train on held-out
evaluation prompts or load synthetic trial memories into a user's live store.


## Deferred-report specialist

A narrow anonymous incident phrase or explicit `Park report: label = claim`
creates a bounded unverified record, not a memory lesson or curated fact.
Only non-identifying information should be entered. The report archive is
separate from the unresolved-question journal (20 reports, eight recent
state transitions each, original wording retained). Exact duplicate labeled
reports are not added again; ambiguous similar incidents are never merged.

A small cached keyword index proposes up to three related IDs only when
there is meaningful overlap or an explicit revision cue. It retains vehicle
subtypes and contextual sense distinctions rather than equating every
related word. Ties use stable label/content keys, not random IDs, and
previews disclose the full candidate count when truncated. It returns
`deferred_report_candidates` with no authority; normal proof and chat
routes remain primary, and no reviewed-source scan or model runs for a
keyword hint. Only an explicit ID can bind an update. An owner correction
remains an owner report and can conflict with a current source.

`Deferred reports` lists last-checked states; `Show report ID` shows the
recent revision history; `Update report ID: fictional because reason`
(or real/unknown) records an owner classification. For independent
reference checking, use the existing source review and manually admit
an exact claim such as `Report ID is fictional` or
`Report ID is a real incident`. `Recheck report ID` projects current
reviewed roots into Infinity Chess and recomputes support/conflict.
A revised/retired source withdraws its support; neither an owner
correction nor a reviewed source alone establishes absolute truth.
