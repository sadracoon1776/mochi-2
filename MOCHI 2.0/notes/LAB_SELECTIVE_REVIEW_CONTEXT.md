# Lab trial: select reviewed-context targets before confidence assessment

Base: `e719cd1325b5902815baa8d5838605a0fcd29e95` (mochi-lab).
Main remains `963a73016c82025d6df1cf1a09124da7ff3d6b19`.

## Scope and invariant

The generic chat context selector called the full confidence assessor for
every curated record, then discarded irrelevant ones. The existing confidence
engine already had fresh snapshot/fingerprint validation and selective
dependency checks. Connect the chat's existing relevance and protected-data
filter to that engine before selecting display targets. The original claim
numbers, order, sources, review status, full contradiction/support search,
conflict-group rendering, budget, owner gates and full browsing API stay
unchanged. All possible conflicting or equivalent claims still participate,
even when the target selector excludes them. No new memory, cache, writes,
authority, provider call, inference or learned facts. Existing full archive
integrity validation is still performed even for a zero-match demand.

## Matched synthetic benchmark

`tools/selective_review_context_benchmark.py`: 76 admitted fixture claims,
same on-disk fixture, 4 queries (conflicted narrow, unique narrow, broad,
unrelated), 12 repetitions, 48 queries per process, 3 alternating processes
per revision. No concurrent benchmark workloads. Timing values are medians
of the 3 runs; the count probes are separate from timed calls.

| Metric | Base | Candidate |
| --- | ---: | ---: |
| Target assessments per 4 queries | 304 | 76 |
| Per-query target assessments | 76/76/76/76 | 3/1/72/0 |
| Per-claim provenance validations per 4 queries | 304 | 76 |
| Median wall ms / 48 queries | 1699.297 | 1032.863 |
| Median process CPU ms / 48 queries | 1692.696 | 1029.644 |
| Provider calls | 0 | 0 |
| Fixture files with changed bytes | 0 | 0 |

Every timed result serialized to the same SHA-256
`a1f7a1fc4f6dff282d58434f35b4d578703deb69de0ad0b54a3484a9ba011b82`.
All seven fixture files remained byte-identical. Counts fall by 75%; wall
and CPU approximately 39%. A broad query still checks all 72 relevant
targets. No physical disk-write or GPU measurement, model benchmark,
whole-application throughput or token reduction is claimed.

## Regression checks

Eight new tests pass. Baseline: 3 pass, 2 efficiency failures (41 instead of
4 or 0 assessments), 3 errors from absent selective API. Candidate preserves
full-view numbering, >32 matches, off-target conflicts, protected counterpart
withholding, stale/retired facts, identical output across budget and followup,
and fresh restart/change rejection. Tests use real local curated stores and
synthetic claims only. Benchmark includes full archive validation; not
a cache hit or speculative answer. Expanded original suite (34 files, including prior integration tests):
342 tests at baseline, 341 pass and one environment error; candidate 350
tests including eight new tests, 349 pass and the identical error. The
single affected original test (`test_exact_context_preserves_source_and_never_promotes_current_location`)
calls the real local model at startup and cannot run here because PyTorch
is not installed. No original tests were changed or skipped to hide it.
The predecessor's exact-head GitHub Ubuntu units, backend and restricted
rehab passed; candidate dependency-equipped CI remains necessary.

## Release boundary

Lab-only. Full exact-head Linux/Windows units, Chromium, restricted rehab,
backend regression and outstanding real installation/provider/resource gates
must pass before main promotion. No new branch or workflow changes.
