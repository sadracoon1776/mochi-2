# Infinity Chess — temporary remix and reviewed pathway memory

Base: exact Lab `1e498c802c706d99ee19ca83db9f460e8dcf55ce`, tree
`59f4e5a10f438c9cc316262f9ea73dbccd7e461e`. Stage separately until
its hosted gates pass.

The current experiment accepts bounded, explicit list effects
(deduplicate; alphabetize; numbered, for example). It uses the existing
approved skill/support registry and dependency executor. Search is capped
at 64 approved skills, six desired transforms and four selected skills.
Dynamic selection matches exact ordered effect prefixes of whole approved
skills; it chooses the smallest sufficient number, never silently adds
or drops a transformation. Final output is independently checked against
the goal. No raw intermediate payload, model call, unapproved action or
durable write is needed for a temporary remix.

The explicit retain command rebuilds the route on four fixed synthetic
lists and creates an inert pathway proposal via the existing review
registry only on success. This is a bounded validity check, not proof
of universal utility: the owner decides whether to approve. Only a
fixed schema, semantic effect names/order, verification scope and
synthetic check count are stored; no user inputs, outputs, prior
skill names, IDs, exact versions or execution implementation are retained.
The registry fingerprint validates the effect record. Existing
review authorizes memory reuse, not execution or additional capabilities.
When a new list is supplied with an approved pathway ID, the current
approved skill registry is re-read and a fresh ephemeral plan is selected.
If original skills were retired or support changes, no former mechanism
may be replayed. A different currently approved equivalent skill can
reconstruct the route. Retiring the pathway leaves original skills intact.

## Evidence

Nine pathway tests passed through actual panel-first HTTP, including:
temporary remix with no durable writes; cheapest single adequate skill;
natural bounded effect headers; exact order/refusal; explicit proposal
and reviewed approval; restart reuse; retirement and replacement of
a source skill; malformed/fingerprint-mismatched record rejection;
foreign/strict scope and protected-input withholding; no proposal on
injected wrong results; no duplicate saved. The saved pathway record
contains none of the task input, original skill names or execution code.

Surrounding tests: 9 pathway, 9 chain, 6 approved-list, 4 text task,
8 chapter execution, 9 export inventory, 6 unified governance,
2 review-all, 3 review feature reuse, 25 group-1 identity/governance,
2 backup/update (83 total). New browser smoke scenario exercises
temporary remix, pathway proposal, explicit review/approval and reuse.
Local Chromium is unavailable; hosted browser and platform CI are required.

This is not a general model, autonomous memory permission or a durable
execution checkpoint. Next: define additional task families with typed
inputs and independent success conditions, then integrate checkpoint
recovery for work whose effects can actually be verified.


## Selective-pathway overhead correction

The initial candidate scanned all 40 approved synthetic skills but re-read
the entire registry per candidate and checked even irrelevant reference
support. One bounded current registry snapshot now checks exact-name
ambiguity, recognizes structurally eligible whole procedures and filters
nonmatching ordered effects **before** support checking. The selected
procedure is still re-resolved before each execution step and again at
publication; no authority or verification gate was removed.

Matched 100 measured calls per route after one warm-up, 40 approved
synthetic skills (37 irrelevant), same explicit goal and literal list,
no model, same machine and Python environment:

| Route | Original registry reads | Optimized reads | Original CPU median | Optimized CPU median |
| --- | ---: | ---: | ---: | ---: |
| Named chain | 8 | 8 | 3.980 ms | 3.942 ms |
| Temporary remix | 50 | 10 | 26.472 ms | 7.868 ms |
| Reviewed pathway reuse | 50 | 10 | 25.278 ms | 7.890 ms |

Support checks fell from 48 to 10 for both auto-selection routes.
Output was identical on every measured call. 1,008 fresh finite goal
combinations selected exactly the same current, approved route as the full
snapshot selector; duplicate approved names were withheld, and revocation
between selection and execution blocked the operation. These are local
synthetic CPU timings, not GPU, battery or general inference measurements.
Reproduce with `python tools/pathway_selection_benchmark.py` from
`MOCHI 2.0` on each tested source revision.

## Immune and code repair direction — avoid parallel mechanisms

The repository already has host-issued runtime markers, bounded diagnostic
projection, dependency-aware task recovery, candidate workspace snapshots,
static gates, distinct restricted validation rounds and explicit approval.
A shared semantic recovery route can eventually connect these components:
classify a current fault; preserve unaffected steps; choose the smallest
applicable diagnostic; propose a changed approach; validate current
candidate and independent evidence; retain only the abstract recovery
strategy for review. Diagnostic log text is untrusted, and neither a marker
nor a candidate's own passing output can prove a repair. No old patch,
permissions, candidate code, raw log or user data should be retained as an
automatic runnable recovery. Before adding automation, test a bounded
fault family against the existing recovery route and require matched
correctness, no weakened isolation, and measured useful work per cost.
