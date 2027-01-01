# Lab: capability-to-routing slice

Baseline: `941341332cce597040fd8de585ab3c35912ce6af`. This is experimental; it is not a main release.

## Integration and boundary

- Ordinary local routing, reference expression, translation and explicit checks now feed the existing selected-model roster receipt used by `/capabilities` and `/connectors`. The receipt records reachability, not inference quality. No new probe on readiness, no cross-turn roster cache, no authority from a status row.
- Explicit model selection reuses its actual roster result instead of immediately repeating the same query. If the selected route or policy changes during resolution, do not return the stale route.
- Expose configured provider-turn ceilings through the existing read-only endpoints. These are not measured token use or a permission grant.
- Restore the provider budget context at turn exit, including exceptions. Nested helpers share the existing allowance and cannot relax native foreground isolation. Direct independent requests cannot inherit a spent allowance. This fixes the original full Linux CI failure (run 53168928594, 1 failure in 1,994 tests; 3 skips).
- No memory, identity, provider selection defaults, source, consent, release, translation semantics, or model-weight changes. Existing proof and memory paths stay authoritative.

## Local measured evidence

Original 160 focused tests: baseline 159 passing, 1 failing (the same connector failure as full Linux CI). Candidate: all 170 tests passing, including the unchanged 160 original tests and 10 new independently exercised integration checks. Runtime bytes verified against the pinned CI artifact and original file blob hashes. No live model requests.

Use `python tools/capability_routing_benchmark.py` in each revision with the same test fixture and environment. This is a matched, loopback synthetic roster experiment, not a live Ollama model or GPU test. 3 alternating runs per revision; medians shown. All durable state bytes were unchanged; no generation requests or physical process writes were observed in either arm.

| Workload | Baseline | Candidate |
|---|---:|---:|
| Explicit selections correct | 120/120 | 120/120 |
| Roster HTTP requests for 120 selections | 240 | 120 |
| Selection wall time, ms | 1379.482 | 809.123 |
| Selection process CPU, ms | 1402.371 | 829.132 |
| Failure/recovery readiness correct | 60/90 | 90/90 |
| Incorrect green readiness | 30 | 0 |
| Roster HTTP requests for 90 routing checks | 90 | 90 |
| Failure/recovery wall time, ms | 547.717 | 535.855 |
| Failure/recovery process CPU, ms | 583.580 | 522.160 |
| Peak backend RSS, MiB | 47.81 | 47.80 |

Timings vary by run, including an initial trial with slower candidate timings. The exact request-count reduction and correctness gain are the principal evidence. No claims about global throughput, billed tokens, live GPU performance, or unmeasured resource use.

Release gates remain unchanged. Full exact-head CI, fresh holdouts, clean Windows installation and real selected-provider checks remain necessary before main promotion.
