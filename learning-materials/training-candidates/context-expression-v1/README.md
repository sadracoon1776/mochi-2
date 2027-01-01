# MOCHI context and expression curriculum (optional candidate)

This source-only development material is separate from MOCHI's installed runtime and active model. No owner memories, weights, permissions or identity are changed; the runtime export deliberately excludes these optional shards. Reassembly does not install or train anything.

| Set | Training candidates | Separate evaluation |
|---|---:|---:|
| Preference recall (roles, explicit preferences, negation, corrections, ambiguity) | 50,000 | 1,000 |
| Conversational definitions (grounded source senses, context, ambiguity, abstention) | 50,000 | 2,000 |
| Original expression (eight writing forms) | 72 authored | 24 human-review prompts |

The two large decks are deterministic **synthetic** examples, not 100,000 independent application tests, not owner chat history, and not evidence of added intelligence. The known scorecard prompts are excluded from training. The preference state labels and source definition evidence were independently checked; train/evaluation target and template families are disjoint within each task. WordNet licensing and attribution, exact Academy source records, manifests, generation code, verifiers, and separate evaluation material are included.

## Obtain the complete optional archive

From the repository root:

```sh
python tools/reassemble_training_curriculum.py --output MOCHI-context-expression-curriculum.zip
```

The tool reads the numbered shards, verifies each exact digest and every ZIP member against the committed manifest, and saves one intact archive without extracting or overwriting an existing file. The ZIP contains the individual JSONL.GZ train and evaluation sets, original generators, independent verifiers, source/license records and usage documentation.

The existing native trainer is intentionally smaller and uses its own bounded data contract. **Do not feed the evaluation records, training labels' internal audit metadata, or candidate reference content straight into the active corpus.** Any future training must use an isolated candidate checkpoint, validate a compatible admission subset, compare matched baseline and candidate on fresh evaluation-only families, and preserve all existing behavior, trust and privacy. No actual training or new checkpoint is included.

The separate live routing experiment improved old exposed scorecard results from 94/96 to 96/96 without training; it is not a fresh holdout or proof that these data improved weights.
