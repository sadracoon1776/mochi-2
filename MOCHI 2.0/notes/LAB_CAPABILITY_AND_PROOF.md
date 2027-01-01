# Capability, evidence and recovery lab slice

Baseline: `f50d320eb2544ee9e10d29ccb930e9a9e9120bac` (six platform CI jobs passed). This is an experimental candidate, not a main release.

## Mechanisms, not copied identities

- [Letta memory blocks](https://docs.letta.com/v1-sdk/memory/memory-blocks): keep bounded frequently used context separate from archival evidence. MOCHI retains its owner-approved memory and source rules.
- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence): explicit state and recovery rather than replaying side effects. This slice fixes residence scope and preserves atomic storage; broader task checkpoints are a separate experiment.
- [Soufflé provenance](https://souffle-lang.github.io/provenance): show inspectable derivations. MOCHI uses its own finite implication graph; no new dependency.
- [llama.cpp](https://github.com/ggml-org/llama.cpp): benchmark on matched hardware, including native and optional model resource costs. No new model or hardware performance claim.
- [Home Assistant local voice pipeline](https://www.home-assistant.io/integrations/wyoming): separate prerequisite availability from verified readiness. MOCHI uses a single local capability snapshot.
- [Argos Translate](https://github.com/argosopentech/argos-translate): distinguish direct language routes from indirect guide equivalents. MOCHI retains its native bounded routes; no new external translation model installed.

## Local evidence

| Slice | Baseline | Candidate | Scope |
|---|---:|---:|---|
| Unary entailment, seed 9321701 | 1,369/1,500 | 1,500/1,500 | Explicit unary hypothetical rules and truth-table oracle |
| Separate seed 981377 | 1,831/2,000 | 2,000/2,000 | Same bounded synthetic family, no training |
| Independent release deck, seed 417823 | 2,014/2,200 | 2,200/2,200 | Pinned prior static-grammar baseline; no wrong supported answers in candidate |
| Synthetic residence recall | 5/16 | 16/16 | Corrections, qualifiers, restart, scope and privacy |
| Readiness open/failed/recovered | Multiple separate requests in old UI | Three snapshot requests across three refreshes, zero extra health/voice status requests | Real Chromium test; local data only |

The first two unary decks removed four incorrect supported answers on contradictory premises. CPU timings varied between decks; this is a correctness gain, not a verified global speedup. Existing solver projection regression gates remain, excluding only the new unary evaluation file whose intended changes are separately verified by the independent release deck.

Translation covers 12 directed paths and four identity selections in tests. This is route/fixture coverage, **not fluency**. Sumerian is a source-attributed lexical interpretation aid: ambiguous writings can return multiple selected entries, citation forms are distinct from writings, unknown senses remain unmapped, and no contextual translation is asserted. See [guide-source notes](SUMERIAN_GUIDE_EQUIVALENTS.md) for ePSD2 attribution and conventions.

## Release and automatic setup boundary

- `/capabilities` is a bounded read-only snapshot, not a permission grant or an inference test. Green readiness requires evidence; installed prerequisites are not proof of working speech or provider output.
- First-launch profiles verify bundled references and prepare explicitly selected dependencies/assets; ordinary offline launches never fetch books, models or cloud data. Signed updater verification and confirmation remain mandatory; private data is not overwritten by an update.
- `tools/browser_button_audit.py` instruments existing synthetic Chromium suites. It records observed controls and real browser click events separately from programmatic DOM activations; unclicked observed keys identify coverage gaps. Passing a suite is not proof of every button's backend effect or hidden UI state.
- Exact-commit CI, fresh browser/HUD checks, clean Windows installation/shortcuts, real voice and selected model tests, and independent human language review remain separate release gates. No promotion on unverified gains or regressions.

Next: close uncovered UI states with explicit backend-effect assertions, extend independent memory holdouts, evaluate provider fault isolation/recovery and measure low-spec native performance. Preserve identity, privacy, owner approvals, and optional rather than mandatory heavy models.
