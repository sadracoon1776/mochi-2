# Learning from verified outcomes

MOCHI adopts the general discipline of verification and traceable feedback
in high-consequence AI applications, rather than claiming clinical capability.
See the [NIST AI Risk Management Framework](https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.100-1.pdf)
for measurement, documentation and risk management principles. The
[job-shop scheduling example](https://developers.google.com/optimization/scheduling/job_shop)
illustrates the separate importance of precedence and resource constraints.
These are design references, not imported tools or external services.

## Bind evidence to the work that was actually done

The existing model-task executor now records a digest of the task's scope:
plan identity/title/rationale, task identity/title/details, revision history,
declared prerequisite IDs, and specialist identity. Mutable progress status
is deliberately excluded. The result reviewer must reference the latest
successful execution of that same task and scope. A change in scope invalidates
that result for future completion or competency credit; repeated review cannot
convert the old execution into proof of a revised task.

New review references also preserve the evidence capture identity, and an
evidence summary separates distinct snapshot IDs, content digests and source
URIs. These are descriptive counts, **not** independence or reliability scores.
Two copies of the same evidence are not twice the support.

Legacy execution/review records without a scope digest can still be inspected
and recognized under the older verification rules only when the task has no
recorded revisions. They are not retroactively given a scope hash. Revised
legacy tasks must obtain fresh evidence. This compatibility path cannot
reconstruct scope changes made outside the application's revision history.

## Learning feedback

The competency tracker records the review/execution identity and scope alongside
new outcomes. On assessment, it rechecks the referenced task/evidence and
excludes stale or no-longer-verifiable outcomes from current proficiency
measurements. Historical outcomes remain stored rather than being erased.
The confidence labels describe sample-count bands, not calibrated probabilities.

No model weights, training data, permissions or external actions are changed
by these checks. The educational Academy now also distinguishes prerequisites
from priorities, bottlenecks from failures, repeated evidence from genuine
corroboration, and reflective review from simulated or human feelings.

## Cross-check a proposed lesson

From the primary HTML chat, use `Check lesson: question = proposed answer`.
The check compares the proposed text with exact or recognized equivalent
owner-taught lessons and explicit matching Academy references, labeling their
different origins. It reports matching normalized wording or a difference
requiring review, not independent proof or a guessed contradiction. It does
not make a new memory, change a stored lesson, retrain weights or contact
a provider. Correct or confirm a lesson deliberately with the existing
teaching commands.

The feedback web remains bounded: a retrieved association is not an inferred
fact, an unresolved question may invite clarification, and a reviewed update
can be used on later turns. A training failure may inform future examples but
is never itself a factual observation to train on automatically.

Fungal-network research on selective transport-route reinforcement and
resilience is another useful analogy ([Bebber et al., 2007](https://pubmed.ncbi.nlm.nih.gov/17623638/)).
A future routing experiment could prioritize independently verified outcomes
while preserving alternate routes, with bounded exploration and measured
cost. It would not infer meaning from biological resemblance, silently prune
owner lessons, or alter deployed weights without a reviewed evaluation.

### Owner teaching feedback

Explicit teachings and answers to a missed question are retained as
owner lessons, not independently verified facts. The existing lesson
handling cross-checks an exact Academy reference and deterministically
related owner notes; differing wording prompts review rather than a
claim of contradiction. Recall repeats this check against current
records. The primary interface defers direct Academy answers to the
lesson route when a matching teaching exists, so disagreement cannot
be silently hidden by the reference lookup. `Check lesson: question =
proposed answer` shows the read-only comparison. Deliberate reteaching
preserves superseded versions in history. No check changes model weights
or grants additional source authority.
