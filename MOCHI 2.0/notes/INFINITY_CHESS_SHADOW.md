# Infinity Chess: bounded reason-maintenance shadow

**Current status:** the bounded reason-maintenance kernel is now connected to selected ordinary chat, user-teaching review, skill checks, task review and local analogy recall. The original shadow and benchmark sections below are historical results, not descriptions of the current activation status. The full unrestricted knowledge graph and free-form native model are not activated by these changes. Reliability and correct revision outcomes are the acceptance criteria; compute bounds are constraints, not scores.

Current integration checkpoints:

| Prior design connection | Live bounded path |
| --- | --- |
| Intent/context → offline reasoning | Exact recognized source and hypothetical questions; unsupported language abstains |
| Reviewed ledger → support check → chat | Version-bound references, conflicts before answer, fresh `Why?` recheck |
| Owner teaching ↔ memory and learning checks | Separate owner records and reviewed-source comparison; no automatic truth promotion |
| Skill reuse ↔ reviewed knowledge | Owner-selected references checked on proposal, approval, context, draft and save |
| Task verification → memory and chat | Exact named-task review/recall; explicit hash-bound memory reference |
| Compiled memory and local knowledge → analogy → new task | Exact directed relations, explicit role mapping and revalidated comparison step in a draft |
| Sensitivity/activation vs. reliability | Bounded relevance selection and rejection gates; no automatic reward for repeated outputs |

These are connections between existing components, not evidence of broad language understanding, arbitrary analogy, or learned neural weights. Broader semantic ingestion, independent held-out generalization, native creative generation, edge-hardware profiling, and actual optional API benchmarking remain separate work.

## First slice

The existing `mochi/knowledge_confidence.py` now contains a pure, limited support snapshot for explicit, reviewer-supplied claim identifiers, evidence origins and chosen revisions. Unlike task prerequisites (all required), multiple reasons for a claim are alternatives, while each reason's premises must all hold. A support basis contains original origin/revision/claim triples. Copies that preserve an origin are deduplicated; a circular chain cannot bootstrap support. Explicit, simultaneous conflicts cause both affected claims to be withheld and their dependent support recomputed; unrelated supported conclusions remain. Superseded historical inputs can be replayed explicitly but are not current support. Unreviewed observations are provisional, not roots. An optional explicit focus acts as a relevance gate: it traverses the requested claims, all alternative prerequisite sets and potential conflicts, while leaving unrelated paths dormant. Dormant claims are reported as not evaluated, not false or invalid. Switching focus can reactivate a path using exactly the same reviewed evidence. This is binary activation, not learned pressure, and no confidence score can override a conflict check.

The scope and revision selection must come from trusted existing review records, not from raw user text or model guesses. Association, relevance, and path priority are not proof. In this experiment, all inputs are synthetic and controlled. A real adapter needs source lineage, version binding, explicit subject/claim normalization and a conservative conflict policy. Source labels alone do not establish independence. The prototype does not infer those from text, maintain a live knowledge graph, modify state, learn weights, execute actions, or activate as a user-visible response.

Bounds: 128 premise records, 64 justification rules, 8 prerequisites per rule, 32 explicit incompatibility pairs, 16 minimal support bases per claim and 4096 evaluation steps. If a bound is exceeded, the snapshot is incomplete with no support returned. The simple implementation recomputes a bounded snapshot of the selected focus rather than maintaining an incremental index. It conservatively withholds disputes and can over-abstain on mutually dependent conflicts. Repeated queries and external provider outputs cannot add evidence.

## Replay and comparison

`tests/test_infinity_chess_shadow.py` uses synthetic evidence, the actual `talk.respond` entry point for the fixed existing baseline, and the pure shadow path. In three independently named variants of a small atomic conflict scenario:

- Current document solver: safely abstains on 6/6 disputed or dependent questions, but also abstains on 3/3 unrelated, explicitly supported facts.
- Shadow: withholds all 6 disputed/dependent answers and preserves 3/3 unrelated supported facts with their original support.
- This is a narrow **6/9 vs 9/9** correct outcome comparison for conflict isolation. It is not a natural-language benchmark, an improvement in generation, or a general capability score. The shadow receives explicit structured facts and approved relations; the baseline receives equivalent atomic statements and implications in its supported grammar.
- Additional tests cover correction, alternative support, conjunction, duplicates, cycles, unresolved pending evidence, historical replay, deterministic reordered input, dormant path reactivation, cross-scope rejection, and fail-closed work bounds. The chat baseline does not invoke generation, and owner memory is unchanged.

## Next gate

Integrate only after a read-only adapter can validate root lineage and revision scope from existing reviewed records. Evaluate held-out paraphrases, corrected facts, contradictory sources, task-history integrity, permissions, restart and false-confident answers with unseen examples. Keep source review, uncertainty and authorization checks mandatory even when routing activation or confidence scores change.

## Design references

- Lesser and Erman, [A Retrospective View of the Hearsay-II Architecture (1977)](https://ijcai.org/proceedings/1977/0191.pdf): shared workspace and selective module coordination.
- Doyle, [A Truth Maintenance System (1979)](https://doi.org/10.1016/0004-3702(79)90008-0): reason tracking and revision.
- Bebber et al., [Biological Solutions to Transport Network Design (2007)](https://doi.org/10.1098/rspb.2007.0459): adaptive routing as inspiration, not biological simulation.
- Doorley and Naples, [Tips for Bouncing Back from Mistakes](https://learn.hms.harvard.edu/insights/all-insights/tips-bouncing-back-mistakes): inspiration for containing failure and reviewing outcomes, not a formal machine-learning validation.

No external reference is used as training data, and none validates this combined architecture in advance.

## 100-case application benchmark and larger routing trials

Run `python tools/infinity_chess_benchmark.py --output /tmp/mochi-infinity-100.json` from the application directory (with the installed local checkpoint, corpus and dependencies). This uses the real primary interface's /panel and /chat handlers through loopback, a native checkpoint, temporary runtime data, and a fresh server process on every restart. Five groups of 20 seeded examples cover bounded reasoning, confirmation/revision, taught recall and paraphrase, exact duplicate rejection and consolidation, and context-specific distinctions. No owner memory is loaded or changed. The checkpoint SHA-256 is checked before and after. Output enumerates individual checks and failed cases rather than silently removing them.

The initial run identified a test harness problem (too-short session IDs) and a real side-effect ordering bug: chat could save a lesson before returning a session validation error. The application now binds and validates a session before handling learning or memory commands. A focused regression covers invalid and cross-agent session IDs. Corrected the harness's expected terminal punctuation comparison as well. The rerun at seed 20261229 passed **100/100** examples (20/20 in every group), including fresh process restarts; checkpoint unchanged. After integrating the bounded language and rehabilitation changes, a second 100-case run with seed 73021 also passed 100/100, with the checkpoint unchanged. These are structured template families with varied values and some paraphrases, not proof of open-ended reasoning or broad linguistic generalization.

Larger isolated route-selector experiment:

- 10,000 reinforcement updates, 1,082 unique training prompts from 60 fixture rounds, 1,078 disjoint held-out prompts. Baseline and candidate both scored 1,018/1,078 (94.43%) and 32/33 separate existing wording cases. The 60 failures all proposed containment for an unsupported location question; the guarded solver still abstains.
- A second 10,000-update candidate balanced label/feature signatures and introduced 30 additional deliberately unanswerable training prompts. Raw prompt count hid heavy duplication: only 50 distinct label/feature patterns. On 30 disjoint unknown-boundary prompts, baseline 4/30, candidate 14/30. However the existing wording score declined from 32/33 to 31/33 and the original 1,078-case score stayed unchanged.
- Neither candidate was promoted. The primary solver still validates every recognized path and does not depend on the selector's score for truth. Improve diverse, supported language patterns and explicit unknown detection before increasing training steps again. The new balanced pathway trial is an opt-in developer experiment, not runtime learning or an expanded native model.

Example reproducible commands (fresh, non-production output filenames):

```sh
python -m mochi_model.model.pathway_routing --reinforce --steps 10000 --rounds 60 --holdout-rounds 60 --output /tmp/mochi-route-candidate.json
python -m mochi_model.model.pathway_routing --reinforce --steps 10000 --rounds 60 --holdout-rounds 60 --balanced-boundary --output /tmp/mochi-balanced-candidate.json
```

## Everyday language gap and bounded parser improvement

A separate 20-question conversational probe (ordinary chat, not explicit Analyze text commands) initially received 20 abstentions. The native guard avoided guessing but did not solve any. The lack of supported input-to-logic patterns was a more important bottleneck than the route classifier. Four existing-symbolic-path extensions now handle explicit multiword comparands, single-collection additions/removals with small spoken numbers, functional object/target matches and weekday offsets. Ambiguous or unsupported conditions still abstain. This remains a deterministic language compiler with deliberately narrow grammatical coverage, not a general language model.

On replay of the same 20 development probes through the real native HTTP chat server, six answered correctly and fourteen abstained (no invented answers). Since these probes motivated development, that is not an independent holdout score. A separate seeded regression of 40 new supported instances across the four families passed 40/40 through the actual chat logic with generation prohibited; ten ambiguous/contradictory/unsupported variants withheld answers. Continuing freeform story generation, arbitrary analogy and unstructured comprehension need more work. No external provider, owner data, model weights or production Infinity Chess shadow activation were introduced.

## Contextual meaning bridge and hypothetical proof adapter

A second bounded experiment extends the existing local solver, not the model
weights. A meaning frame records the intent, relation, arguments, original
clauses and a validated canonical question. Only complete, conservative
surface patterns activate existing solvers; the direct solver takes precedence.
The frame cannot establish new evidence or insert a memory. Comparative
dimensions, same-collection arithmetic, explicit functional relations and
weekday offsets are first supported families.

In an isolated candidate compared to the original native chat, the initial
fresh 20-question probe improved from 0 to 16 answers; three quantity answers
were then deliberately withheld because finding an item need not add to a
collection and using an item need not consume it. Under the unchanged initial
rubric, the hardened candidate scored 13/20, with 14/14 caution cases withheld.
Ten further explicit or ambiguous examples passed. This is narrow structured
coverage, not a general conversation score.

The next slice adds a strictly turn-local hypothetical proof adapter to the
existing bounded reason maintenance kernel. Its source tokens are marked
assumptions, never reviewed real-world facts. It handles named reference frames,
class membership, explicit prerequisites, and matching roles between two
supplied relations. A closed door need not be locked; states in different
reference frames are not contradictory merely because they differ. Explicit
incompatibilities gate only affected proofs, independent alternatives survive.
No source authority, actual observation, persistent memory write, permission
or training operation follows from a proof. The live curated knowledge adapter
remains experimental and is not enabled.

On 18 novel but grammar-bounded scenarios, the prior isolated meaning-bridge
candidate answered 0/18 and the context candidate 18/18. Both withheld all
15 uncertain/conflicting cases. On the original 20 open-ended development
questions, the context candidate answered 9/20; the remaining creative,
analogy and unfamiliar-language prompts still abstained. The two candidates
passed 994 and 997 local regression tests respectively. This result does not
establish broad intelligence or parameter equivalence.

## Interface and test isolation

The standalone visual HTML no longer fabricates a response if the local
bridge is unavailable. Avatar touch and idle animation no longer append
canned dialogue or trim chat history. Current operational self-description is
resolved independently of the original byte-bound model corpus; unchanged
corpus examples with obsolete self-descriptions are not fed to the optional
provider. Production memory is not seeded with benchmark examples. The
developer test suite remains available for regression; test runs use disposable
stores and their records can be archived separately as reviewed training
candidates. Evaluation holdouts must remain separate from any later training.

## Progressive offline chat reliability and retention

Five exact-count disposable HTTP `/chat` runs on the unchanged contextual
candidate completed: 100, 250, 500, 1,000, and 10,000 turns (11,850 total).
Every run used the native offline provider with external provider calls
blocked. Across all five, the expected outcomes were 88% correct answers,
8% correct withholding, 4% answerable abstentions, zero incorrect replies or
transport errors. The 10,000-turn run comprised 40 independent 250-turn cohorts;
it did not establish a single 10,000-turn history. The longest continuous
persistent test was 1,000 turns, 240 durable rows and 120/120 post-restart recall
checks. On 10,000 turns, 400/400 each consolidation, corrected and superseded
history, lesson and location record checks passed. An independent literal regrade
agreed. The 10k test used 25 prompt templates (22 classes), 5,802 distinct prompt
strings and 350 distinct arithmetic questions. These are structured route and
memory reliability measurements, **not general chat or intelligence scores**.
A matched 100-turn comparison with the initial meaning bridge answered 72
rather than 88 cases; appropriate withholding was 8/100 in both.

The one repeated answerable abstention family was natural unit conversion
phrasing. A separate change after that frozen run recognizes complete known-unit
questions with article/number quantities and reuses the existing conversion
calculator (not new facts or weights). The previous missed question and six
additional positive/guarded variants passed via the real chat HTTP endpoint.
No assumption of unknown density or temperature-difference conversion is made.
Full synthetic prompts, expected outcomes, actual responses, disposable memory
evidence and reproducibility scripts are retained in a separate developer
evaluation archive, not the live model corpus or production memory. Review
before making a training subset; preserve independent heldout evaluation.

## Why a valve stops

An explicit local decision record distinguishes supported reasoning from
withheld conclusions (conflicting evidence, interpretation disagreement,
insufficient evidence, unavailable local answer). The UI displays the reason
as text, not a model-generated command. A narrow direct harm-intent guard
responds supportively before the local learning/history path, and explicit save
does not treat such a direct statement as an approved lesson. This is not a
complete classifier or formal safety certification. An emotional state can
direct attention or prompt a recheck but cannot be proof of a claim. See
[Emotional Reasoning: When Feelings Become Facts](https://www.psychologytools.com/articles/emotional-reasoning-when-feelings-become-facts)
for the human-psychology inspiration; this does not establish subjective AI
experience or transfer clinical conclusions to software.

The matched 100-turn replay **after** the natural conversion and interface
changes returned 92 correct replies and 8 appropriate abstentions, all four
consolidation/correction cases passed. It is a development replay, not a fresh
independent test or a rerun of the 10,000-turn experiment. The complete local
suite after adding the reason display and direct harm safety guard ran
1,001 tests successfully. The browser rendering regression remains subject to
the real browser CI checks; locally, the actual launcher, HTTP panels, avatar
touch and offline speech were exercised without a browser binary.

## Architecture boundary review

The primary panel now checks a supplied session identifier before any command
can mutate the application, matching the ordinary chat boundary. Document
follow-up and pack provenance/narration are transient, application-local
references scoped to the validated agent and conversation, not global agent
memory. Same-conversation follow-ups remain available; a fresh, evicted or
forgotten session cannot inherit them. Source replacement or removal invalidates
the transient references. Optional provider context follows those same bounds.
The official user entry points remain `MOCHI.bat`, `UPDATE.bat` and the primary
`Mochi-2 Interface.html`, powered by one native offline runtime; optional
connectors are not required.

A possible future refinement is a lightweight rehabilitation reviewer integrated
with the existing personality and review pipeline, embodying the original
foundations of curiosity, humility, compassion, autonomy and honest reflection.
It may propose explanations and rechecks, not silently overwrite identity,
knowledge, model weights, permissions or approved results. The proposed
"inner voice" is a computational review role, not a claim of consciousness or
a second required model. This reviewer extension is a proposed direction,
not an automatically active background agent in this build.

Two native offline voice refinement trials were rejected: upper-formant presence
enhancement tied the baseline at 55/59 Vosk word errors, and a longer initial
diphthong target worsened a fresh held-out probe from 27/30 to 29/30 word errors.
Both had zero clipped samples and unchanged duration; two actual offline
`/speak` probes produced valid 22,050-Hz mono WAVs. Speech recognition agreement
is a limited proxy, not a human intelligibility assessment. No voice profile
was changed; clear articulation remains an important outstanding limitation.

Defensive integrity preservation builds on the existing signed-updater,
audit-chain, permission and rehabilitation gates. On an uncertain or failed
integrity check, stop the affected operation and preserve bounded evidence for
owner review. An internal reflective reviewer may propose a trusted recovery,
but may neither retaliate against an attacker nor override owner authority.

## Follow-up: contact synchronization and bounded repair

A shared visual contact clock waits for the destination cel before starting
the ear, expression and body movement. It distinguishes left/right contact,
uses the existing measured crease only with the original outfit, and returns
to the neutral resting sequence while respecting reduced motion. These are
visual reactions, not factual observations, learned emotions or chat text.
The underlying artwork, outfits and lip-sync pipeline are unchanged.
Deterministic Node tests and all-outfit script checks exercise the clock;
real browser smoke further checks the left/right reaction and return to rest.

The rehabilitation follow-up adds `Lab suggest LAB-ID path/to/file.py` for
a narrowly scoped parser-confirmed, one-character missing header colon.
It checks the existing case inspection and exact source hashes, parses the
entire candidate without executing it, and stages an unapproved diff with
provenance. Unsupported or ambiguous syntax, unrelated paths, and uncertain
cleanup refuse additional repair and grant no connection or reintegration.
The separate validation and lesson review requirements remain unchanged.

The inner rehabilitation reviewer and outward personality are distinct roles
within the local application, not automatically connected external agents or
separate trained models. The existing authenticated encrypted agent message
transport is intended for actual separate trust boundaries; encryption inside
one process is not a substitute for a protected execution boundary. The
in-process roles should exchange bounded, typed review records, not instructions
that bypass evidence, identity or permission gates.


## Reviewed-source demand adapter

The operator-only `Reason shadow list` panel lists the recent curated claim
IDs. `Reason shadow: claim-ID, claim-ID` projects only those explicitly
selected references (eight in the panel, 32 in the underlying adapter).
Each root binds the active admission, exact approved proposal, latest source
observation, content digest and accepted review. It recomputes the digest of
source bytes, excludes stale, retired, superseded, mismatched or outdated
records, and fails closed if the ledgers change during projection. Identical
statement/content copies collapse to one root while retaining exact record
lineage. A new source version invalidates the old reference until separately
reviewed and admitted. Unselected claims remain dormant; they are not false.

These are roots of **reference support**, not independently verified truth.
The operator's admitted statement is not automatically proven by the reference.
This adapter does not infer incompatible pairs, build semantic justifications,
or activate a global answer route. It exposes reviewed roots for the existing
shadow proof kernel and exact source inspection only. A later topic-limited
shadow comparison must explicitly cover competing claims, dependency cycles,
deduplication and revised source records before ordinary chat activation.
No new model weights, memory, learning permissions or execution authority
are produced.

## Thin live reviewed-reference route

The ordinary chat entry point now evaluates two explicit relation families after the existing owner memory/lesson command path: unqualified capital-of statements and simple open/closed states for named doors, windows, gates and valves. For example, an admitted reviewed record `The orchard valve is open.` can answer `Is the orchard valve open?`, `What state is the orchard valve in?` and `According to my reviewed sources, what is the state of the orchard valve?`. Capital-of reuses the existing consolidation signatures. No real-world observations, physical consequences (such as water flowing), unsupported converses, or novel facts are inferred. Unrecognized grammar and ordinary queries without a matching reviewed subject retain the existing routes; an explicit supported-form source request without a record abstains. Set `MOCHI_REVIEWED_REASONING=off` before launch to disable the pilot and compare against the previous chat route.

Demand selects all matching claim IDs, including retired or stale candidates, up to 32. The provenance adapter checks current source revision, bytes, accepted review, approved proposal, lifecycle and age in a single consistent byte snapshot. Each surviving exact root supports a relation value through a local justification; incompatible values are submitted to the existing reason-maintenance kernel. The kernel withholds conflicts before the answer, not after it. Unrelated records are dormant. Copies do not count as independent proof; competing records are not settled by popularity. The answer quotes original admitted statements and source revisions, and the structured reply carries the trace. Missing support, inconsistent archives, authorization errors and budget exhaustion stop the path. No native generation or network request is needed.

A same-session `Why?` follow-up repeats the check against fresh evidence instead of caching a possibly withdrawn conclusion. It expires after 180 seconds or a new turn, and does not cross sessions. Answers create neither durable memory nor knowledge claims; source admission and corrections still require the existing review workflow. Prior owner lesson handling remains separate. This is a bounded source-reporting pilot, not full semantic translation, general world knowledge, a native-model training improvement, or autonomous graph learning. The fixed proof budget and explicit toggle provide a stop valve. Wider relation schemas, reviewed inference rules, generalized intent and safe learning remain separate future milestones.

### Owner teaching feedback

The same bounded source check is now called by the existing owner teaching and `Check lesson` review path. A recognized user teaching can match a reviewed relation, diverge without an established contradiction, conflict, or remain uncomparable. Owner lessons are explicitly labeled as teachings during recall, not automatically promoted to reviewed facts. Revisions of either store are independently rechecked on recall; source changes do not silently overwrite the owner's lesson and reteaching does not re-review external evidence. An explicit source-bound question still reports only the reviewed sources. The comparison itself cannot write either store or call a provider. The supported relation families remain limited; unfamiliar meanings remain separate.

### Task outcome feedback to ordinary chat

An owner can ask `Was the task Review blue marker verified?`, `Did you verify the task "Review blue marker"?`, or `What do you remember about the task Review blue marker?` using an exact local step title, in the same HTML panel-first or direct chat route. A unique owner-scoped match delegates to the existing evidence-bound task ID review/recall. Duplicate titles, missing titles, stale scope and unavailable evidence stop the route rather than choosing a result. Manual completion stays operator-reported, and reviewed findings display their classification (verified, unverified or contradicted). A task review can provide its hash for explicit reference saving, but the natural question never automatically saves, runs, approves or modifies a task. A saved pointer is revalidated rather than treated as reusable factual knowledge.

### Approved skill reuse and current reviewed references

`Skill with references: orchard inspection: claim-ID, claim-ID: read marker; record result` creates a pending owner proposal with exact current observation, content digest, review, proposal and revision bindings (up to four explicit claim IDs). `review` displays the selected reviewed statements and their provenance; approval rechecks the bindings and the current related conflicting claims. Existing unlinked skills remain manually approved guidance. Repeated reported successes do not raise skill reliability on their own.

The existing planner, skill context and handoff check the same gate before using a bound version. Stale, retired, superseded, conflicting or oversized evidence withholds the original steps; a generic planning scaffold may be offered instead. A saved draft is revalidated against the same approved skill version before the user confirms it; an old draft cannot silently carry invalidated source-dependent steps into a newly saved plan. A current reference proves source provenance and suitability for reference only; it is not independent evidence of skill competence, permission, factual truth, or actual action. Owner lessons and source records remain unchanged. No external service or new execution engine is introduced.

### Recall analogies from local records and review them in a subsequent task

`Recall analogy: roof -> cabin; lid -> jar; roof` (or `Compare the relationship between the roof and the cabin with the relationship between the lid and the jar. What corresponds to the roof?`) demands two directed pairs. The shared role-transfer parser admits only its finite exact predicates. A matching relationship must be present in an active, local owner note or a currently reviewed claim; the compiler groups equivalent note wordings but does not invent a relationship. Identical source content is deduplicated. Missing, reversed, conflicting, multi-predicate and mismatched-predicate relationships cannot supply a mapping. The response identifies the source or owner note and labels the analogy as structural, not proof that any other properties transfer.

A same-session `Why?` rechecks the two relationships against current records. A subsequent `Help me plan a cover using that analogy` rechecks the demand, then adds a review step about the analogous role and its differences to a local plan scaffold. Saving is explicit, and the analogy proof and any linked skill dependency are revalidated first. Changing a source or note while the draft is pending prevents the old draft from being saved. This is a small feedback path from memory and checked new information to a reviewable task, not autonomous generalization, new training, or permission to run a task.

## Cross-path integrity hardening

The ordinary confidence/evidence retrieval path now uses the same current
provenance validation as the bounded Infinity Chess projection. Source bytes,
current revision, review, approved proposal, admitted claim, lifecycle and age
are checked against one snapshot of the local ledgers. A changed archive
invalidates the assessment. Exact content copies across different hostnames
do not count as multiple distinct references, and expired conflicts cannot
block a current supported path. Host/content diversity is only a limited
reference-coverage signal, not verified independence or truth. Historical
claims remain available with historical labels, rather than being silently
promoted. A newly reviewed revision can be admitted even when its statement
matches an older inactive source revision; repeating the same current
admission remains redundant. Corrupted source content cannot be accepted,
approved or admitted, while rejection remains available.

An independent finite oracle enumerates subsets of reviewed root evidence and
checks graph closure without reusing the production support-basis implementation.
A seeded 10,000-graph stress run (seed 382719) passed 20,000 full snapshots and
20,000 focused snapshots across original and revised evidence, including
reordered inputs, duplicate roots and conflict isolation; zero budget
exhaustions. This is synthetic graph correctness, not 10,000 natural-language
conversations. The regular suite includes a smaller 500-graph replay with a
separate seed. All examples are disposable and no model or owner memory is
modified.

## Everyday wording and owner feedback

The live reference demand recognizes additional complete polite question forms,
state/status questions and selected misspellings of grammar words. It never
rewrites an entity name to another entity; one-edit candidates prompt for
clarification, including multiple near matches. A supported exact prior
reference enables a bounded, same-session state follow-up and refresh of the
current source, not a cached answer or a live observation. Ambiguous pronouns
without a referent ask for an exact name. Recent-reference context is transient
and expires; a new session never inherits it.

After a supported local deterministic proof, the owner can say
`Reasoning feedback: useful` or `Reasoning feedback: wrong` once. The owner
can inspect aggregate counts with `Reasoning feedback status`. Only bounded
route-name counts are written to local runtime data, not prompts, answers,
weights or evidence. Positive net feedback may adjust existing parser order;
every parser is still evaluated and disagreements still withhold an answer.
Repeated positive feedback is not independent proof. Invalid feedback storage
falls back to existing ordering; strict-consent/guest routes cannot use it.

Owner teaching review now identifies existing approved skills directly
dependent on disputed exact reviewed relationships. Their reference checks
also compare active exact owner lessons, so conflicting teaching pauses use,
approval and stale draft saving without rewriting reviewed knowledge or
unrelated skill versions. Corrected or removed teachings can restore use only
if the original approved evidence is still current and unconflicted.
The teaching itself is never promoted into the source graph.

An additional 27-turn disposable contrast probe compares baseline and candidate
through the actual panel/chat HTTP handlers with a deliberately abstaining
model adapter. It covers equivalent wording, differing subjects, polarity,
time and relation changes, typo ambiguity, corrected source and session
boundaries. The baseline supported 5 of 15 answerable cases, the candidate
supported all 15; both withheld conclusions on 12 guard cases. No wrong
supported answers occurred. These are narrow reference-route results, not a
general conversation or native-generation benchmark. Reproduce with
`python tools/wording_contrast_probe.py --output /tmp/wording-probe.json`.


## Core as coordinator: inner comprehension, expression and recovery

The existing pathway selector now fits a tiny smoothed unigram/bigram intent
hint from 48 authored non-personal examples on first use. The 29-case
separate synthetic wording check yields 27 matched intents, two abstentions
and zero wrong hints. This is route classification only, not a claim of
general language comprehension. Hints can ask for clarification on the
unknown exit, never run a command or authorize a memory write.
`Interpret: ...` displays the bounded advisory route.

The existing brain adapter accepts explicit prose-draft requests. The
in-house native composer generates fictional scenes from a supplied motif,
coherent obstacle/choice/outcome arcs and controlled variations; explicit one
through four-sentence budgets are enforced by the native composer. It can
shorten or invert the outcome of its current session-local story, format a
literal user-supplied message or mark an extractive omission. It is not
unrestricted neural generation. A separately selected installed local model
can propose free-form prose and plans; the coordinator checks bounds, rejects
proposal markup, and does not dispatch its output as instructions. No provider
is contacted under the offline lock. The draft is marked as fictional or
unverified and never sent, saved to memory, or treated as factual proof.
One recent non-sensitive draft is transient and does not cross sessions.

Task recovery uses the actual current plan, dependencies and independent
review history, not model guesses. It suggests alternatives when a task is
blocked or a completion cannot be verified: check missing prerequisites,
gather different registered evidence for unmet criteria, reconsider
contradicted claims, or inspect another dependency-ready step. Failed-review
evidence is validated with a dedicated recovery-only flag; completion still
requires a passed independent review. No automatic execution, status
promotion or retry occurs.

Emotional guidance extends the existing AffectRegulator with the protocol
observe/acknowledge, separate feeling from evidence, choose a safe next
step or listen, and recheck. Mixed explicit self-reports are acknowledged
without inferring mood. The selected local expression component receives host-derived
guidance and explicit emotional reflections cannot submit lesson proposals.
Neither emotional state nor a learned intent
hint can establish knowledge, change identity, bypass verification or
grant permission.

## Deferred recall and source scrutiny

Repeated bounded checks of the same exact unresolved demand, with the same
gap/evidence signature, park the question after two attempts; repeated attempts
are capped at three. This is observed lack of progress, not proof of a literal
infinite loop. The owner-scoped journal retains a compact status history,
question, attempt count and evidence-signature digest, never a model
scratchpad, copied source content or an inferred answer. Sensitive questions,
commands, guest access and strict-consent paths do not enter this store.
A later exact owner teaching marks the demand ready for recheck without making
it a verified fact. A newly admitted source for the same typed relationship
triggers up to three current read-only proof checks; unrelated additions cannot
reactivate a parked demand. Corruption fails closed. Use
`Deferred recall`, `Deferred history`, `Recheck deferred ID` or
`Discard deferred ID`.

Source scrutiny flags bounded language patterns such as sweeping certainty,
pressure to share, vague attribution and emotionally loaded wording. These
are potential framing cues, not proof of propaganda, falsity, honesty or
partisan credibility. `Scrutinize source N: claim` checks the stored bytes
and compares exact supported relations or exact reviewed wording against
current local records. A copy with the same content is not independent
corroboration, and distinct hosts/content do not establish factual truth.
Unsupported claims remain unverified; disputed claims are retained as
references for review, not promoted as truth. Source admission remains an
explicit owner operation and shows the pre-admission comparison. No automatic
web access, source trust score, factual learning or identity change follows.

## Motif interpretation: phrase segments and candidate ranking

The new bounded `pattern_interpretation.py` is part of the existing live
Infinity Chess solver, not a second reasoning engine. It uses house-authored
clause episodes, smoothed token/phrase emissions and transition counts, and
a small Viterbi-style sequence ranking inspired by birdsong annotation.
Recognition scores have **no authority**: a complete explicit relationship
template must match each clause, and the existing deterministic verifier
checks the canonical premises. All competing proposals are checked. Only
narrow cue-word spelling variants are corrected, never subject names,
negation, quantities, or relationship directions. No external model/data,
neural checkpoint modification, or provider call is required.

Examples in ordinary chat:
- `The brass key is stored in the red box; the cabinet contains the red box; where can the brass key be found?`
- `The otter weighs more than the weasel; the weasel weighs more than the mouse; who weighs the least?`
- `The lock is opened by the key; the gate is opened by the lever; what plays the same role as the key in the second relationship?`
- After a supported containment example, `And where is the red box?` rechecks
  the exact same-session premises. Ambiguous pronouns require clarification.
- `Interpret: ...` exposes an advisory sequence label diagnostic.
- `Reasoning feedback: useful` / `Reasoning feedback: wrong` on a recent
  supported motif proof update the existing capped owner-scoped route counters;
  the counters change only path order, not evidence, permissions or truth.

Different predicates, negated or uncertain relations, mismatched objects,
cycles, missing premises and unknown templates cannot establish a supported
motif. Unsupported free-form language still falls back to the existing
paths. Unrestricted fluency, arbitrary fuzzy entity matching, and autonomous
self-labeling are outside this bounded milestone.

The independent synthetic motif benchmark is available with
`python -m tools.motif_benchmark --seed 71842 --output motif-report.json`
from the app directory. Its 60 positive and 40 contrast/uncertainty controls
are held out from the sequence-learning examples. These are intentionally
targeted controlled patterns, not general-purpose language benchmarks.
