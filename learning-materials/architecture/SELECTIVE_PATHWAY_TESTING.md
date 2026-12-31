# Infinity Chess: selective pathway testing

An engineering lesson drawn from comparing targeted intervention with broad
intervention, and from staged pilot and follow-up studies. This is an
original software-testing protocol, not a medical recommendation or a
claim that a biological system and a language model work the same way.

1. Establish the untouched baseline and identify a reproducible failure.
2. Map the exact input, route and downstream dependencies. An alternate route
   is not a defect merely because it is unusual.
3. Hold the stable version; change only the suspected route in an isolated
   fixture. Use reversible suppression before permanent removal.
4. Check both the target outcome and unaffected behavior. Treat honest
   uncertainty, conflicting evidence, memory continuity and privacy as
   separate measures, not expendable obstacles to a faster score.
5. Compare matched inputs, alternate run order, and keep evaluation-only
   examples out of retrieval and training. Measure elapsed time, tokens
   and resource usage independently.
6. A successful short pilot is provisional. Repeat with new wording,
   restart, stale state and concurrent activity, and retain a rollback.
7. Accept a meaningful measured improvement only if the relevant safety,
   correctness and continuity checks do not regress. Scope speed claims
   to the actual measured path; a faster dispatch is not automatically a
   faster language model.

Applied example: an explicit pack lookup needs its reference; a normal chat
turn does not need the pack-command handler to deserialize every stored
reference first. Bypass that redundant work without deleting the reference
books, their source records, or the actual retrieval paths.

A source's eligibility rule is not itself evidence of efficacy. Distinguish
a proposed design, a pilot result, a controlled comparison, and long-term
measured performance. Announcements, administrative policies and sponsor
claims cannot substitute for verified outcomes. Preserve these distinctions
when selecting or retiring an Infinity Chess pathway.
