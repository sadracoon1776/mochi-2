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
