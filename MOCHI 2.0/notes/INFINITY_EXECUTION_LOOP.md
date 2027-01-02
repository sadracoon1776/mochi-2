# Infinity Chess execution loop — first bounded Lab slice

Baseline: `108890aea6dbfee46ee6e64942f02845f241b316`.
This experiment connects an immutable chapter-discovery goal to the existing
verified local readers. It does not replace the task planner, governance,
skills registry, core model, ordinary book navigation or optional providers.

## Evidence

A matched 16-query synthetic deck through the actual panel-first HTTP route
used the same fixture model and explicit source/part labels. The expected
headings were manually selected from the original editions, not from model
output. The baseline had 0/9 verified positive results, no explicit
reference-only abstentions on the seven negative cases, and 15 fixture model
calls. The candidate had 9/9 positive results, seven explicit reference-only
abstentions, and zero model calls. This is new bounded command coverage, not
a measure of general intelligence or model quality. The candidate initially
missed a pasted title with author/year because the old panel intercepted it.
The pure routing predicate now defers that recognized goal to the guarded
chat path. The independent deck is preserved in test_infinity_execution.py.

The native loop uses exact title / ID, normalized punctuation, and declared
original-archive aliases, then calls the existing verified-heading reader once
for the uniquely identified edition. It does not scan private documents,
extract archives, substitute related books, retry corrupted sources, invoke
an LLM, run external code, or store task content in memory. Existing
conversation-local reader selection and source receipts remain intact.
Invalid part numbers and incomplete forms clarify rather than invoke a model.

Local tests: 8 execution tests, 23 existing library-search tests, 69 Academy
tests, 64 task tests, and 9 runtime export tests passed. Actual Chromium
test added to the existing passage workflow; the local cloud environment's
Chromium executable was missing and its replacement download was rejected,
so hosted browser CI must verify it. Full platform/regression gates are
required before any promotion.

## Next bounded experiment

A separate general step scheduler can reuse the existing dependency planner,
approved deterministic skill handlers, verifier and failure classifications.
Only a reviewed, scope-preserving alternate step may run under established
authorization; ambiguous side effects and interrupted state must remain
blocked. Keep completed receipts immutable, enforce time and attempt budgets,
and propose successful reusable procedures via the existing skill review
rather than granting self-authorizing writes.

Research direction: locality and sparse activation, as discussed in
[Unconventional AI's 4D computing article](https://unconv.ai/blog/4d-computing-beyond-the-flatland-of-conventional-computing),
are useful analogies for selecting only necessary pathways. This remains
ordinary digital computation. No physical-computing, GPU or energy-efficiency
claim follows from this experiment.
