# Offline compositional reasoning, first pass

The original native v1 and v2 checkpoints are retained. Their already-reported raw novel reasoning results remain 0/8; neural inference has not been retrained or credited with deterministic answers.

The existing offline reasoning module now selects narrowly scoped, finite operators using explicit current-turn premises: quantity aggregation, transitive ordering and comparison, nested containment, sequence indexing, hypothetical switch transitions, categorical deduction, literal current-turn recall, ownership disambiguation, and small finite constraint satisfaction. Every result carries the operation, supported/insufficient/contradictory status and the actual premises. The graph routes reject cycles and avoid claiming unique extremes from disconnected evidence. Constraint solving uses at most five distinct people and colors; a unique answer requires agreement across all feasible assignments. A hypothetical state transition does not operate any real device. Unrecognized language falls through to the existing knowledge and model pathways; recognized missing information results in abstention. No unreviewed learned facts or automatic weight mutations, no internet or external models, and no extra engines.

The primary chat API and HTML expose a local reasoning trace separately from model responses. The input assumptions are not externally checked facts.

## Development measurements

- Original public novel reasoning controls: 8/8 through the direct operator and the integrated chat route.
- 120 generated unseen parameterized reasoning cases: 120/120 on both routes.
- 120 generated missing-premise or contradictory controls: 120/120 classified and abstained correctly on both routes.
- Additional explicit relation, ambiguity, constraint and non-problem cases are covered by unit tests.
- The tests use a model adapter that raises if called; these answers are not evidence of improved model weights. The parameterized set is a synthetic development regression set, not 240 independently written hidden questions or a general-intelligence score.

Next steps: enlarge separately authored free-form holdouts; improve language-to-operator interpretation without loosening proof gates; add propositional implication/negation with checked assumptions and multi-step cross-operator composition; calibrate retrieval provenance and uncertainty on unseen data. A small in-house learned routing candidate could suggest paths, but must be evaluated separately and never execute an unverified inference. Preserve the existing offline native model as default; optional provider stays optional.
