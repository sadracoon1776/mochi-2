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

## Distinction reviewer and outcome-based rewards

The dedicated `distinction.py` is a bounded read-only specialist, not
a third language-model checkpoint. The existing report relevance path
calls its shared lexical/contextual gate. `Distinguish: phrase A | phrase B`
reviews wording, curated word variants, exact typed active/passive
roles, incompatible values, polarity, numbers/operators, time qualifiers,
and contextual subtypes. Unrecognized equivalence stays uncertain. No
comparison becomes a new fact, permission, or memory lesson.

Use `Distinction feedback: correct` or `Distinction feedback: wrong` on
the immediately preceding local distinction review. `Reasoning feedback:
useful/wrong` still updates the existing reinforcement vote and separately
scores the reviewed deterministic outcome. For independently verified task
results, `Task review PLAN:STEP` displays the exact reference hash;
`Task reward PLAN:STEP HASH` awards one outcome only while that review
revalidates. Manual completion, stale scope, failed verification or a
mismatched reference cannot earn a task reward. `Outcome rewards` displays
the separate historical totals.

The indexed local SQLite reward store is capped at 8,192 distinct digests (8 MiB file limit), with +2 for a correctly
rated outcome and −3 for a wrong one. Repeated identical reviewed outcomes
do not mint points; a changed owner judgment replaces the earlier score.
Reversing the same two phrases or reordering the same proof's evidence
does not create a second identity. A legacy pre-release JSON reward ledger is preserved and copied into SQLite on the next authorized reward write. The user-rated and independent-review
bases are distinguished; owner agreement is not independent proof. No
prompt, answer, evidence text or credential is placed in the reward ledger.
Bounded reward averages influence reasoning path salience alongside the
existing reinforcement counts, never evidence, action permissions,
truth, or model weights. All competing checks still run.

### Claim exchange and rejection routes

A local owner's exact claim exchange is a bounded session journal, not memory,
a training corpus, a source claim, a reward or a permission. Natural plural
color assertions are recognized conservatively; explicit `Claim: the orchard
valve is open` and `Claim: ripe bananas are yellow` also use the known typed
frames. `I was lying, ripe bananas are actually green` retracts only the
immediately preceding matching assertion and adds a new unverified report.
`I lied again` retracts that new report, never reviving the first. Repeating
one assertion does not add evidence. Use `Retract claim: ripe bananas are
green` to withdraw a named active report and `Review claim: ripe bananas
are yellow` or a matching typed question to inspect the topic. Distinct
contexts (ripe/unripe), negation, hypotheticals, quotes and unrelated topics
cannot silently merge. Unsupported forms ask for clarification; all such
reports remain unverified.

Only the current reviewed source ledger feeds Infinity Chess, independently
of the exchange. Different reported colors can reflect different situations;
competing exact source reports trigger conservative context/evidence review
rather than choosing by recency or frequency. A source revision invalidates
its earlier support. Session storage retains typed history (12 topics, 24
events each) across refresh; an implicit retraction target never survives a
process restart, an unrelated turn, safety turn or panel action. Explicit
review/retraction remains available in the exact conversation. Forgetting a
conversation removes the journal. Capacity failure preserves existing events;
nothing is promoted to the knowledge ledger or model weights.

Structured decisions carry advisory `review_route` metadata: missing
information → wait for relevant evidence; ambiguity → exact clarification;
disagreement → compare current evidence; budget → narrow; failed check →
rehabilitate and recheck after a meaningful change; harm → support and stop;
unauthorized → stop until authorized. No classification itself schedules
a retry, permits an action, or reopens a dormant path. Existing deferred
recall and task recovery remain authoritative for their own state transitions.

### Translation provenance and compact review

`Translate to Latin: ...` and `Translate to English: ...` now run the
house grammar proposer through an independent finite role/number checker.
The response identifies the original input, language pair, rule identity and
limitations. Ordinary translations are read-only and ephemeral, not source
claims. Unsupported grammar and ambiguous/mismatched semantics abstain.
The optional pinned Latin dictionary also emits source, archive/database
digests and exact entry IDs (homographs preserved).

For an exact curated claim ID, `Translate claim claim-... to Latin` (or
English) translates the **reviewed statement**, not an entire page or
unreviewed observation. The journal records its original claim, observation,
review, proposal, source URL/revision/content digest, rule identity and
language evaluation. Infinity Chess derives the rendering from the same
reviewed root: zero new independent sources, no new trusted claim. A repeated
request reuses the exact record and cannot create additional evidence or
reward. `Translation history` lists historical IDs; `Review translation ID`
checks current source and rules and withholds stale renderings. A missing
grammar match remains inert and can be checked again after a relevant change.
`Flag translation ID` withholds a disputed rendering; `Clear flag on
translation ID` requests fresh validation, not proof of correctness.
`Discard translation ID` explicitly removes only that derivation, preserving
the original claim. The bounded owner-local archive refuses excess capacity
or corruption rather than evicting automatically. User text in ordinary chat,
sensitive material and provider outputs are not persisted by this pathway.

`Reason from translation ID: What does the girl read?` is a thin live
translation-to-reasoning path for exact subject, action and object questions.
It validates the original root and rendering, then adds a second
justification edge to the answer. Inference has the same single original
root; it never guesses reasons or unsupported facts. A stale, flagged,
missing or ambiguous transformation cannot enter reasoning.

The selected optional local generative provider retains a 500-token normal
answer budget; the existing one-time reviewer reconsideration has a
1,000-token cap, and neither creates new external calls or sources. The
reviewer returns a review/answer object; the core exposes only a bounded
answer and runs the existing deterministic scrutiny again. Invalid,
overlength or noncompact reports abstain, rather than truncating evidence or
safety caveats. Legacy compact answer-only outputs remain accepted. Native
character-token generation remains at its existing limit; its deterministic
reviewers do not generate hidden token streams. No outside model becomes
necessary for offline translation or provenance.

### Grounded ordinary-language entry repairs

The external challenge exposed a name-correction mismatch: "my dog is
called X" did not match "my dog is not X". Exact role/name aliases now
activate the existing take-back path without changing unrelated pet or
color records. A bare lowercase description does not erase an explicit
name. If a name and bare descriptor both match, clarify instead of
guessing. Natural named-family statements, same-session day and gendered
role recall, typed saved locations, preference questions, and conflicting
opening/closing notes are evaluated separately from world fact or live
observation. Explicit external action checks explain unavailable
capabilities, not a teachable unknown.

The existing solver remains first choice. Complete typed surface proposals
can normalize past inventory changes into the validated quantity solver;
speed queries answer conditionally; transferred objects retain giver and
recipient roles; in/on are separate spatial edges; capability deduction
uses an explicit class premise and the hypothetical proof kernel; periodic
or arithmetic prediction is conditional on pattern continuation. A surface
proposal cannot write evidence, run actions, or override disagreement.
New exact literal outputs have no instruction execution. Explicit listening
and social intent do not become teaching data. The small native composer
now uses explicit protagonist–discovery–object frame rather than inserting
a whole clause as an incidental motif, and can draft a bounded thank-you
note from user-specified help. It is still a compositional scaffold, not a
claim of general free-form language ability.

The external 30-question sheet and expanded synthetic 120-question sheet
are retained as regression evaluation. They must not be imported into
personal memory, hard-coded as answers, or treated as held-out training
after being used for development. Evaluate fresh phrasing separately.
