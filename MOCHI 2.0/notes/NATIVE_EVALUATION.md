# Native MOCHI evaluation

MOCHI remains an offline-first local agent. Its normal chat continues using
the stable native v1 adapter and existing evidence/approval guards. The native
weights, the guarded adapter, and the local application must be scored
separately: returning a stored reference is useful behavior, but not learned
reasoning.

## Run the benchmarks

From the `MOCHI 2.0` directory (with the existing local Python/PyTorch
installation):

```sh
python -m mochi_model.model.evaluate --output native-report.json
python -m mochi_model.model.evaluate_app
```

The first command forces CPU and greedy decoding, defaults to two threads and
400 generated tokens, and records checkpoint SHA-256, suite SHA-256, every
raw/guarded answer, exact-match results, error/abstention attribution and latency.
The guarded score calls the normal native adapter; its source is recorded as
`native_verified`, `reference_fallback`, `suggestion` or `abstention`.
No reference answer is passed to raw generation. The public development probe
suite has eight corpus controls, eight authored compositional prompts and eight
unanswerable prompts. It tests narrow behaviors only; normalized exact-match
can reject a valid paraphrase. A public suite isn't a secret final exam: don't
train on its questions or use it as an uncontaminated benchmark after tuning.

The second command creates a disposable application store with synthetic records,
an intentionally non-answering model and a network-call tripwire. It checks
attributed recall, conflicting local evidence, absent evidence, memory scope
and reviewed plan creation. It deliberately cannot award application points to
the model weights. Neither command connects to Ollama or a remote API.

## Prepare future experimental checkpoints

Keep future training artifacts separate from the shipped models. Start with
explicit Q/A examples, preserve source attribution and review content before
training.

```sh
python -m mochi_model.model.dataset --corpus mochi_model/build/corpus.txt --output native-experiment
python -m mochi_model.model.training --corpus native-experiment/corpus.txt --validation-corpus native-experiment/validation.txt --checkpoint native-experiment/candidate.pt --tokenizer byte --block-size 128 --embed-dim 64 --heads 4 --layers 2 --batch-size 16 --steps 300
python -m mochi_model.model.evaluate --checkpoints native-experiment/candidate.pt --output candidate-report.json
```

The split tool discards exact normalized duplicate question/answer pairs and
holds together identical questions, identical answers, and lexically similar
questions (symmetric sequence similarity >= 0.85, including transitive groups).
The fixed seed makes grouping reproducible. Only explicit Q/A records are
included; arbitrary prose is excluded. The splitter never overwrites existing
directories. The trainer checks that the two Q/A files don't cross those group
boundaries; the byte vocabulary is fixed and the model trains only on
`corpus.txt`. Every next token in the validation file is scored exactly once
using bounded sequential windows; the last partial window is included.
Both files are hashed for provenance. The candidate must be a new checkpoint
beside its own training corpus. This avoids accidentally publishing or replacing
the default native checkpoint.

Lexical checking is not semantic deduplication. A future topic-labeled dataset
should keep related families together, use a separate untouched evaluation set
and include actual independently authored reasoning and uncertainty examples.
Validation token loss measures next-token prediction, not factual accuracy or
reasoning. Do not compare loss numerically between different tokenizers.

## Recorded run (2026-12-29)

The [raw benchmark](evaluation/native-baseline-v1.json) uses the shipped v1 and
v2 weights and the same 24 public prompts. Results (correct / total):

| Model | Raw corpus controls | Raw new reasoning | Raw abstention | Guarded corpus controls | Guarded new reasoning | Guarded abstention |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| v1 | 5/8 | 0/8 | 0/8 | 8/8 | 0/8 | 8/8 |
| v2 | 0/8 | 0/8 | 0/8 | 8/8 | 0/8 | 8/8 |

v1 produced five verified reference-matching answers and three reference fallback
answers. v2 produced eight reference fallbacks. Both correctly abstained from
the eight unanswerable questions via the guard, not learned uncertainty.
v1 had one unsupported-character error on a novel prompt; v2 had none.
The guarded score is not a model intelligence score. Both models remain
experimental; v1 stays default. The measured latencies are in the report and
are illustrative only (other local checks were running).

The [application scorecard](evaluation/application-baseline-v1.json) passed
9/9 synthetic checks. The [grouped split](evaluation/grouped-split-v1.json)
contains 201 unique Q/A records in 68 connected lexical/answer groups,
161 training records and 40 validation records. A 300-step byte-model
[candidate training trial](evaluation/grouped-candidate-training.json) reduced
validation loss from 5.755252 to 2.043654 over 3,860 scored next tokens;
it is a pipeline smoke experiment, not evidence of intelligence.
The existing shipped models have not been replaced.

The [candidate probe report](evaluation/grouped-candidate-probes.json) found
0/8 raw corpus controls, 0/8 raw reasoning and 0/8 raw abstention. Six of the
eight familiar controls were actually in the candidate's training corpus;
the guarded adapter correctly answered those six using references and abstained
on the other two. The candidate failed to improve raw generation, so neither
its weights nor its training-only corpus replaces the shipped artifacts.

## Native latent-path training experiment (2026-12-29)

Inspired by [Native Reasoning Models (ICLR 2026)](https://arxiv.org/abs/2602.11549)
and [Fetzer's discussion of evaluated solution paths](https://www.trfetzer.com/reasoning-models-solution-paths-and-the-strange-new-value-of-ideas/),
we added a local-only controlled experiment in the existing transformer package.
It learns from explicit question/answer pairs, not human-written reasoning
traces. Each question has four possible learned, nonprinting latent byte codes.
The model learns a distribution over codes and an answer distribution conditioned
on each code. Exact marginalization supplies an answer likelihood objective;
a small aggregate usage regularizer discourages choosing only one path.
This is an intentionally small, in-house **NRT-inspired** experiment, not a
reimplementation of the paper's sampling-based policy-gradient method. The codes
are opaque; code usage is not evidence of distinct logical solution procedures.

```sh
python -m mochi_model.model.latent_training --dataset arithmetic --steps 800 --output new-arithmetic
python -m mochi_model.model.latent_training --dataset logic --steps 1200 --output new-logic
python -m mochi_model.model.latent_training --dataset logic-diverse --steps 1600 --output new-diverse
```

The existing native transformer architecture is reused with a 64-byte context,
48-dimensional embeddings, four heads and two layers. Both variants start with
identical initialization and minibatch sampling for a given cohort; direct
training predicts the answer without a latent code. The latent variant performs
more forward passes, so equal steps are not equal compute. Unordered operand
groups are held out across permutations and expression families. Wording
transfer uses the same held-out facts under a new surface format, not an
additional independent test population. The diverse curriculum adds alternate
wordings only to training groups. This is a synthetic single-byte answer task,
not a natural-language chat model or a private final benchmark.

| Cohort | Direct held-out | Latent held-out | Direct wording transfer | Latent wording transfer |
| --- | ---: | ---: | ---: | ---: |
| [Arithmetic, seed 42](evaluation/native-latent-arithmetic-seed42.json) | 20/104 | 19/104 | 12/104 | 10/104 |
| [Relational logic, seed 42](evaluation/native-latent-logic-seed42.json) | 272/288 | 274/288 | 161/288 | 111/288 |
| [Relational logic, seed 43](evaluation/native-latent-logic-seed43.json) | 220/240 | 214/240 | 126/240 | 132/240 |
| [Diverse wording, seed 42](evaluation/native-latent-logic-diverse-seed42.json) | 262/288 | 262/288 | 189/288 | 136/288 |

The experimental checkpoints are about 339 KiB each. All four latent codes
were used; the measured effective path count on held-out prompts was 3.69–3.98
out of four. Lower answer loss did not reliably yield better answers. The
latent variant costs more CPU and did not show repeatable accuracy/transfer
gains; no experimental model is promoted. The diverse wording curriculum
improved direct wording transfer in this run, but it used more training steps
and cannot be attributed solely to the additional wording. Next training
should favor diverse, independently checked examples and a larger untouched
transfer set, with an actual equal-compute comparison. Keep the shipped native
weights and deterministic proof gate intact. The learned-code diagnostic
oracle (any path gives the correct answer) is not deployable Pass@1.

For MOCHI's low-power target, the experiment is developer-only, uses CPU
PyTorch already present in the development environment, and adds no dependency
or inference cost to normal chat. Very small or locked-down photo frames and
e-readers have not been verified to run this application. No runtime redesign
is implied by this experiment.

## Conditional pathway reinforcement and stable training pipeline

The existing 256-feature, 18-hidden-unit route selector has a developer-only
conditional reinforcement exercise:

```sh
python -m mochi_model.model.pathway_routing --reinforce --steps 4800 --output new-route-candidate.json
```

The policy proposes one of the existing routes. It receives +1 for matching
the predeclared synthetic fixture's route, status and exact answer (including
a justified abstention), -0.5 for a route that recognizes nothing, and -1 for
an incorrect recognized outcome or incorrect unknown selection. The explicit
unknown action only earns credit on designated unknown fixtures. A small
exploratory sampling mixture tests alternate branches; the existing feature
layer stays frozen. No private chat, approval, external provider, native
language model weights or deployed routing weights are modified.

In the development run (seed 42 training, seed 71 new values, removing exact
training prompt overlaps), both base and reinforced candidates achieved
204/216 guarded route/status/answer checks and 32/33 wording holdout route
labels. The experimental conditional reinforcement did not warrant promotion.
The 12 misses were unknown prompts routed toward a similarly worded containment
pattern; the runtime returned no unsupported conclusion because it still
requires a full grammar match. These results test only the supplied grammars.
No claim of biological neural behavior or independent corroboration is made.

During normal chat each bounded grammar can now examine the same input; if
recognized paths disagree on a status or answer the system abstains, rather
than letting the highest confidence settle it. The learned selector remains
advisory. This is inspired by, not a simulation of, excitatory and inhibitory
signals described by the [Queensland Brain Institute](https://qbi.uq.edu.au/brain-basics/brain/brain-physiology/action-potentials-and-synapses).

Normal launcher startup verifies the existing checkpoint/corpus pair and
does not regenerate source text or retrain weights. Explicit `--retrain`
creates a separate candidate in `mochi_model/build/experiments/`. The candidate
corpus requires every configured source, rejects invalid UTF-8 and oversized
data, preserves distinctions in capitalization, records every source occurrence
of deduplicated paragraphs, and keeps the original sources read-only. It then
exports the verified Academy lesson shelf, combines only explicit project Q/A
records, and creates the existing grouped train/validation split before training.
Private household memory and fetched documents are never included. This is
a deliberate data-quality/lineage boundary, not automatic deployment. Compare
candidate evaluation with the known-good release before manually selecting it.

A real CPU smoke run of the [combined grouped split](evaluation/learning-pipeline-grouped-split.json)
created 422 unique Q/A records in 230 groups (325 training, 97 validation).
One training step completed and SHA-256 verification confirmed both previously
shipped checkpoints and their original corpus remained byte-identical. This
verifies the pipeline and isolation, not an accuracy improvement.
