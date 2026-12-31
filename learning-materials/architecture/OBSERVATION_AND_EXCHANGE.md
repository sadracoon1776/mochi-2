# Infinity Chess: observation, exchange, and fault isolation

Original engineering lessons inspired by scientific practice. These are
software analogies, not claims that Mochi implements quantum physics or has
an animal nervous system.

* Rare-event detection: SNOLAB's CUTE testing facility separates component
  testing from the main detector. SNEWS compares separate detector reports.
  A repeated message is not an independently measured event. Isolate a
  suspected route, reproduce the fault separately, and count independent
  demonstrations distinctly.
* Instrument calibration: the OPERA timing anomaly was investigated and
  reconciled through other detectors and the faulty measurement system.
  The electron which-path detector experiment demonstrates measurement
  can interact with what is measured; in software, excessive diagnostics
  may alter timing. Compare instrumentation enabled/disabled and record
  only bounded, relevant markers.
* Versioned results: the muon magnetic anomaly was repeatedly measured,
  but the comparison against theory changed with revised estimates.
  Keep original observation, baseline version and derived conclusion
  separate. Reassess dependent claims on a changed baseline.
* Effective paths: Koch's exchange-mechanism discussion and downfolding
  appendix illustrate the value of a reduced model that reflects excluded
  components' relevant influence. Activate a minimal proof-checked slice;
  retain the full records, preserve dependency lineage, and expand only
  for unresolved constraints, changed roots, or conflicting evidence.
* Circuit and communication analogies: MICrONS maps connectivity together
  with measured functional activity; FlyWire provides annotated wiring.
  Structure is not by itself function. Sperm whale context-dependent codas,
  dolphin signature-whistle recognition, elephant behavioral observations,
  and Cornell animal sound collections suggest separating utterance,
  addressed identity, context, and inferred intent. Do not infer identity
  or emotions from similarity alone. Movebank's movement annotation
  demonstrates why time, environmental context, and provenance matter.
  Open Tree of Life distinguishes synthesized relationships from their
  supporting taxonomies and phylogenies; apply the same distinction to
  source grouping and evidence lineage.
* Repair: the practical IT troubleshooting sequence and controlled
  engineering trials motivate isolate, reproduce, test, verify, document,
  and stop/escalate when a fault cannot be verified. No self-modification
  of guardrails or automatic production changes.

## Applied host diagnostic pathway

The rehabilitation lab exposes a read-only self-check for the local owner.
The existing runtime telemetry collector accepts only fixed, bounded
aggregate host-fault markers for a currently issued memory control rejected
by the credential guard, a confirmed unsaved memory write, or an unverified
write outcome. Ordinary credential refusals and pasted diagnostic claims
do not count. The markers remain in process memory, clear on restart, and
contain no raw text, control identifiers, timestamps, paths, or memory
contents. There is no network or extra model call.

The synthetic control-format calibration independently exercises a difficult
numeric-input case and the actual credential recognizer. A live observation
and a calibration result remain separate evidence, not a verdict about a
cause. If indicated, reproduce in a disposable profile, inspect the specific
path, and verify the untouched system before accepting any change.

Background reading: SNOLAB Neutrinos, CUTE, and SNEWS; CERN OPERA updates
(2011–12); Buks et al., Nature 391 (1998), 871–874; Fermilab Muon g-2
final measurement (2025); Erik Koch, Exchange Mechanisms (2023);
MICrONS, FlyWire, CETI, ElephantVoices, NOAA's dolphin signature-whistle
research, Cornell Macaulay Library, Movebank, and Open Tree of Life.

Adaptive networks: Tero et al.'s 2010 Physarum experiment compared a
slime-mold transport network with Tokyo rail infrastructure. Google Research
has separately documented graph partitioning for road routing. In software
terms, use independently verified route outcomes, regional searches and
fault-tolerant alternatives; do not reward a route merely because it fires
frequently, and do not delete the underlying evidence when an active path
is pruned.

Sequence structure: Bengalese finch studies of context-dependent syllable
transitions (Jin and Kozhevnikov, 2011; Katahira et al., 2011) and Suzuki et
al.'s Japanese tit experiments (2016 and 2017) motivate testing compositional
meaning on unfamiliar combinations and reversed orders, not memorizing
fixed strings. A compact dialogue state may represent relevant prior
conditions, but it must preserve negation, roles, temporal order and
provenance. The Nicholson, Queen and Sober Bengalese Finch Song Repository
is CC BY 4.0 with annotated onset, offset and syllable labels. Its labels
are arbitrary across birds; keep individuals and train/holdout segments
separate. The full dataset is large, so use small reviewed annotation
samples for research only, not automatic ingestion or a claim of language
translation. Suzuki and Sugita (2024) also studied an apparent directed
wing gesture, illustrating why context matters across modalities.

Source-bound meaning: Suzuki and Matsumoto's 2022 Japanese tit playback
experiment changed the apparent origin of the two calls while holding their
timing constant; the response differed. The authors interpret this as
evidence for core-Merge. The stronger linguistic interpretation has been
debated (Beckers et al., 2024); the observed source/order distinction is
enough to inspire a software test. Suzuki's 2018 alarm-call experiment
found a selective response to snake-like movement, not to every movement.
A retrieval hint can prioritize a relevant representation, but a predicted
object is not an independently verified observation.

For Mochi, an explicit report binds subject, state, tense, and named source;
a reported state does not establish the real-world state. Explicit event
order can identify the final state of the supplied sequence, without
asserting that the sequence describes the current world. Missing identity,
uncertain wording, mismatched objects, unrelated state axes and conflicting
reports must not be silently fused. Test reversed order and changed speaker
independently, alongside abstention controls. Do not import bird audio,
external model weights, or test answers as training material.

## Conditional activation and independent review

Selective recall is not the same as finding similar words. The existing
memory compiler recognizes explicitly stated storage situations (such as
work, home, and named habitual periods), keeping the subject, circumstance
and original value distinct. Exact scoped recall can request clarification
when context is missing, refuse to infer an item's current location, or show
the unresolved same-scope disagreement. The saved records and ownership
boundaries remain unchanged. Neither a common keyword nor repetition gives
a record independent evidentiary support.

A request expressly grounded in reviewed local evidence requires relevant
host-selected records. A URL in the user's question is not a completed
review and cannot authorize an invented citation. The existing independent
draft reviewer can challenge unsupported attribution even when retrieval
found no matching reviewed claim. The ordinary generation pathway remains
separate; a quotation or a candid statement of a gap is not evidence of
misconduct. This is a bounded check, not a general proof of correctness.

Dependency recovery uses only current reviewed support to activate a
downstream typed branch. A stale former root must not lead to a conflict
or budget exhaustion in an unrelated surviving branch. Every live competing
path remains subject to the original conflict and proof checks. Exact
conflict screening can avoid expensive provenance validation of records that
cannot affect a targeted answer; any preflight proof is scoped to one
authorized turn and must be rechecked against the current archive before use.

Demand-driven routing keeps every applicable original verifier. Advisory
MLP, sequence-model and reviewed-feedback ordering are evaluated when
multiple eligible interpretations actually require ordering, rather than
spending that work on a sole recognized path or an unrecognized input.
An advisory score has no evidentiary authority. Ambiguous and contradictory
candidates still undergo complete checks; no paths are rewarded automatically.

## Speaker, intent and contextual recall

An utterance can contain similar words but refer to different people or
perform a different communicative act. In direct owner chat, first-person
self-reports concern the owner; second-person questions concern the local
assistant. A statement can supply a remembered assertion, while a question
cannot supply its own answer. Quoted speech, conditionals, mixed clauses
and unresolved pronouns need separate interpretation. Bind the subject,
predicate, speech act and explicit argument or situation before comparing
records, retrieving reference passages, or selecting a response.

This design is inspired by semantic frames and dialogue-act annotation.
It borrows the separation of participant roles from communicative
functions, but is not an implementation of FrameNet or the ISO 24617-2
annotation standard. The house-built syntax cue is bounded and advisory.
Unsupported wording falls through instead of being forced into a role.
No new model weights, external provider, or independent corroboration
result from this cue.

A past reported placement, a standing storage habit and a current
observation are different evidence types. A useful answer can recover an
exact saved assertion while explicitly declining to verify present-world
state. A situation stated in the source is already part of that assertion;
don't ask for other situations unnecessarily. When more than one relevant
record conflicts, ask only for the missing distinction. Keep the original
records and their provenance; don't transform a remembered report into
an independent observation or mistake a reference author's experience
for the current user's or the assistant's own history.

A short conversational follow-up can fill a missing role only when it is
bound to the immediately preceding owner-scoped public question. A
different session, interrupted turn, sensitive input or uncertain role
must not silently complete a stored assertion. An assistant's status
response may offer a local check, but cannot claim optimal performance
without actually verifying the relevant function. Tests and scoring
examples remain outside the runtime learning materials.

## Temporal continuity and separate speaker histories

A change can be reported long after it happens. Preserve the reported
event date and the time the memory was saved as separate concepts:
the bitemporal distinction between validity time and recording time.
Do not infer the first from the second. A report with only a year has
year-level precision; elapsed years are approximate until a complete
date is known. A former workplace's end date alone does not establish
the beginning of the next workplace.

An event sequence is sufficient to derive a current value only if the
recorded transitions connect, their dates can be ordered, and no
unresolved report contradicts the result. Keep earlier workplaces as
historical states rather than simultaneously claiming them as current.
A missing start date, an ambiguous same-year sequence, future dates,
and an unrelated new workplace require an explanation or clarification.
Use the local clock for duration, without asserting facts about an
external calendar. The owner can retain, correct or forget the original
reports through the existing memory controls.

The same reasoning is useful for revisions of preferences, plans, and
retrieved claims; each expansion must be independently measured before
reusing the rule. This draws on temporal databases, event sourcing and
dependency-directed truth maintenance, not a newly imported engine.
A bounded assistant-role transcript can recall what the assistant
actually said in the authorized conversation. Its earlier wording is
not a verified world fact, not the owner's statement, and not a new
training entry. A follow-up referring to a previous question must remain
bound to that conversation and be abandoned when the referent is missing.

## Convergence, receipts and fault isolation

A question's semantic identity and the answer to that question are
different things. Group equivalent supported demand frames using exact
role, intent and situation constraints. Keep the initial unresolved
receipt and its historical ID, cap repeated attempts, and avoid allocating
another record for an equivalent unresolved question. Do not cache answers
across revisions of mutable memory; reevaluate the current authorized
evidence instead. Older literal receipts remain readable at their original
keys, without destructive schema conversion. Compare equivalent variants
and challenging near-misses separately (convergence coverage and false
collision count); measure storage and runtime costs only on matching
workloads. Similarity does not establish truth or a new source.

The research ideas behind these checks include paraphrase adversaries,
natural language inference, context-aware semantic caching, constrained
equality graphs, and metamorphic testing. The implemented subset groups
only bounded question frames, rather than deploying a language model
or an unbounded equality-saturation engine.

Recovering a component once does not demonstrate lasting health.
A rolling, local restart budget for a registered input adapter caps
repeated automatic recovery across apparently successful reconnects.
Exhaustion marks that component failed, leaves other adapters alone and
requires an explicit host start or bounded manual recovery. A stale health
observation from an older lifecycle generation must not downgrade a newly
started adapter. A disconnect during startup is not evidence of success.
The approach is inspired by restart-intensity supervision; it is not
physical device isolation or a crash-proof operating system. The existing
consent, stop and callback-generation guards remain in place. Test failures
and recovery procedures in a disposable profile, not against user memory.

## Conditional proofs and the five-layer engineering audit

For exact one-variable affine equations, expanding coefficients and
evaluating at two distinct points provide two checks of the same bounded
mathematical demand; substituting the computed value into both original
expressions must verify the equality. This is congruent reasoning on
shared premises, not separate corroborating sources. Reject nonlinear
terms, variable denominators and unsupported syntax rather than
simplifying them past their domain restrictions. No executable expression
evaluation or extra model invocation is required. Preserve the original
equation and exact result in the proof. Metamorphic tests can swap sides,
scale both sides by a nonzero number, or add the same term to both sides
and verify that the solution stays invariant.

Engineering review by layer:
- Input: distinguish an actor, an intent and a predicate before
  interpreting a question. Keep quotations and missing referents outside
  automatic learning.
- Scoped memory: preserve event and recording times; keep facts and
  assistant dialogue distinct; converge only proven question identities.
- Reasoning: activate the few eligible routes, preserve exact conditions,
  verify conclusions and use common-mode failure tests instead of voting
  on correlated drafts.
- Output and task execution: require a recorded result before saying an
  action completed; preserve one-shot authorization and reject replays
  after an interrupted task rather than resubmitting blindly.
- Recovery and observation: isolate repeated faults; bind callbacks and
  health checks to the current lifecycle; retain bounded diagnostic
  counts without raw private content. Existing file writes use an
  atomic replacement pattern and flush content before replacement, while
  approval consumption uses transactional storage. A physical power-loss
  durability guarantee needs device/filesystem-specific evidence; do not
  infer it from a successful process-restart simulation.

These principles are informed by work on equality saturation, metamorphic
testing, idempotent retries, transactional storage, and restart-intensity
supervision. They are engineering inspiration, not a claim that this
small implementation conforms to those frameworks in full.

### Resource balance without forgetting

Separate authoritative records from disposable working copies. A periodic,
constant-size check examines free temporary storage and the cache's file
identity, not the contents of the person's memories. A healthy warm cache
stays available even under pressure. A missing or changed temporary copy is
regenerated lazily from the integrity-checked original. Preflight space
requirements and report storage exhaustion separately from source corruption.
Separate the low-space entry and recovery thresholds to avoid oscillation
(hysteresis). Least-recently-used and time-to-live policies are useful for
larger disposable caches, but should never decide the lifetime of knowledge,
identity, personality or personal memory. The rehabilitator observes the
latest local resource status, while the owning process performs its bounded
recovery. No broad temporary-directory cleanup, extra model or service.

A process-local cache limit alone does not bound disk use across sudden process
termination. Use one private fixed working copy per reference family, with a
fixed staging name and an OS-released rebuild lease. Reuse only a copy whose
size and full digest match the pinned original; atomically publish a rebuilt
copy after verification. A failed or interrupted write can leave at most one
known stage per bank, which is reclaimed under that lease. Read-only lookups
never create new copies after the bank is warm. Do not apply memory deduplication
rules to files, or treat shared subject matter as independent evidence.
