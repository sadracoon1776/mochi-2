# MOCHI native brain and optional API bridge

## Objective

MOCHI is a self-contained local agent, not a wrapper around another hosted
assistant. Its own native model, retrieval, memory, identity, planning, skills,
and operator permissions stay active with Ollama absent. The optional bridge is
an explicit model provider choice, not ownership of MOCHI's identity.

## Native model development

- v1 remains the default legacy character transformer, and its checkpoint format
  is unchanged. v2 is a separate experimental UTF-8 byte transformer, with 256
  fixed tokens, configurable bounded architecture, seeds, checkpoint/corpus
  provenance and a held-out loss measurement.
- v2 was trained on the checked-in conversation corpus (SHA-256
  `c15ad35a5517795a33abe5cbb1ce41d21fb0a0181bd2a07e96ff86aec208a23a`),
  using a CPU, 600 steps, 16 batch size, seed 42, context 128, embedding 64,
  4 attention heads, 2 layers. See `mochi_model/build/mochi_tiny_v2.json`.
- The same seeded held-out tail loss moved from 5.718059 to 2.231969. This
  measures token prediction on a small corpus, not factual accuracy or
  general reasoning. Repeated samples can overlap the training and validation
  splits. No cloud model or extra external training data was used.
- Both v1 and v2 load separately, answer a known corpus question with a
  reference-backed fallback, and decline an unseen question. The primary
  interface selects either model without changing identity, memory or approvals.
  The v2 weights are an opt-in experimental checkpoint, not a replacement for
  a larger pretrained LLM.
- `Recall: topic` produces bounded local evidence briefs, not new claimed facts.
  Hidden, superseded, untrusted and other-agent personal records are excluded.
  Strict consent mode does not open a new memory-read path.
- The native planner reuses a related approved local skill or drafts a labeled
  generic scaffold; the user must save it. It never executes a step.

## Provider and offline boundaries

- Normal launch does not poll an update service or probe/start Ollama unless
  explicitly configured. A one-time dependency installation may need the internet.
  `MOCHI.bat --offline` verifies installed dependencies with no package index,
  skips signed-update checks, refuses provider selection and web/setup downloads.
- Optional ordinary chat through an installed local Ollama model requires
  explicit selection. Cloud-named models and remote metadata are excluded from
  ordinary model discovery. For an externally managed Ollama instance, enforce
  `OLLAMA_NO_CLOUD=1` there if you need a strictly local Ollama service; model
  name classification alone is not a full network sandbox.
- Cloud consultation requires a named cloud model, owner-panel preview, and a
  matching one-time code that expires. It sends exactly one user question to
  the loopback Ollama API and attaches no saved context, model history, identity,
  documents or lessons. It does not automatically switch provider, call tools,
  store the answer as knowledge, or execute the result.
- The native agent never uses direct remote provider routing through its
  primary HTML interface. Ollama credentials are managed by Ollama itself.
  No real external cloud inference, sign-in, or paid API call was made in testing.

## Verification plan

The test suite includes real miniature byte-model train/reload, legacy checkpoint
compatibility, Unicode roundtrip, corpus mismatch rejection, default offline routing,
local-model selection, one-use cloud payload/confirmation with mocked transport,
private evidence filtering, reviewed-skill planning and strict offline locking.
The Chromium operator workflow now tests the Brain controls too, and the existing
cross-platform CI and synthetic restricted Docker test remain enabled.

Local acceptance before committing: all 757 Python tests passed, the real
Chromium operator workflow passed with no page errors, and a disposable clean
copy launched using `MOCHI.bat --offline`'s Python entry point with the pinned
dependencies already installed. It loaded the bundled v1, switched to v2 via
the owner panel, answered the known question, declined an unseen question, and
blocked cloud preview and web reads. The GitHub CI results for this revision
are checked separately.
