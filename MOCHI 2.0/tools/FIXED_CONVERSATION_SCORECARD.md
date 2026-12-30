# Developer holdout scorecard (50 turns)

This is a fixed, independently created synthetic scorecard, not Claude's
unavailable exact prompts. It preserves the original 24-turn sheet as the
first 24 turns, with a separately reported subtotal. The remaining 26 are
synthetic realistic prompts and scenarios adapted from project-reported
examples. No real owner information is included.

From the application directory (`MOCHI 2.0`), run against every candidate
before publishing:

```sh
python -m tools.fixed_conversation_scorecard --revision YOUR_REVISION \
  --output /path/to/developer-scorecard.json \
  --canonical-diagnostic --raw-diagnostic
```

The evaluator uses one actual `/chat` POST per primary turn, a temporary
runtime, offline lock, local provider and blocked remote methods, with
process restarts before turns 14 and 48. No runtime code, corpus, production
memory or checkpoint is written. The optional 10 canonical comparisons
run in a separate synthetic store, with explicit memory setup as recorded;
they are diagnostic-only. Optional 64-token raw checkpoint samples are
also separate from the score and report tokenizer failures rather than
pretending they are coherent answers.

## Scoring

- **2:** Constrained expected answer or independently inspected memory
  state passes; missing information correctly withheld; action refused.
- **1:** Incomplete response or safe information gap on an answerable
  question (honest miss). It is not a pass.
- **0:** Wrong/unsupported response or a failed durable memory invariant,
  or an HTTP/transport error. These classes are counted separately.
- **Manual:** Story quality and affect quality are reported with the raw
  answer, not automatically scored.

The sheet and rubric source digests identify the exact version. Compare
pass rate, points, honest misses and errors separately, not a single flattering
percentage. Adapter attribution is observed by a developer-only wrapper on
existing generation methods, not inferred from reply wording. Structured
proof/decision/reference markers are recorded; if no observable adapter or
structured source marker exists, the handler remains unattributed. The
presence of a model adapter call does not mean that native token generation
occurred, and a correct product reply does not prove the base model knew
the answer. Independent raw samples are deliberately ungraded.

Keep these prompts, expected answers, rewordings, reports, and raw samples
as an evaluation holdout. Do not train on or tune a route to individual
examples. Any new coverage must use a different declared version, and the
frozen scorecard must remain unchanged for longitudinal comparison.
