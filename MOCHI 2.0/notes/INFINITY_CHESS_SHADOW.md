# Infinity Chess: bounded reason-maintenance shadow

**Status:** first controlled offline experiment, not enabled in chat, not a new model or engine. No new dependencies, weights, network calls, owner-memory writes, or permissions. Reliability and correct revision outcomes are the acceptance criteria; compute bounds are constraints, not scores.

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
