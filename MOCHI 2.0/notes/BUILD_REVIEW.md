# MOCHI 2.0 build review — 2026-12-29

Baseline: main at `849975d` (signed-release update verifier and signing tools).
This pass covers the repository inventory, entry points, runtime and model
connections, operator interface, updater, rehabilitation pipeline, and the full
automated suite. It is not a line-by-line formal security audit.

## Before and after

| Component | Baseline finding | Revision |
| --- | --- | --- |
| Startup | Launcher accepted any service reporting ready; existing dependency checks could use an index. | Require MOCHI agent/protocol in health response; check installed dependency graph without an index first. |
| Tiny model | Bundled corpus has CRLF bytes in legacy checkpoint hash; identical normalized corpus triggered 3,000-step retraining. Live answer to a known question was garbled. | Recognize equivalent normalized corpus hashes; check generated known-example answers against the reference, use the stored answer if generation is corrupted, and ask about near matches. |
| Primary HTML | Main interface served by `mochi_model.interface`; rehab source pipeline was not exposed. | Rehabilitation Lab button invokes same-origin operator panel commands. |
| Rehabilitation | Source staging, inspection, repair, evidence, validation existed as Python/CLI components; stale validation prevented iterative edits; failed preflight could strand a case. | Case-linked workspace list, static inspection and repair plans, identity comparison, candidate proposal/diff, hash-bound approval; invalidate prior test evidence on edits; keep originals unchanged and recover case state on failed preflight. Reject unrecorded snapshot files, no-op/oversized repairs and zero-test smoke suites. |
| Signed updater | Signature verification and pre-decompression limits were already fixed before this pass. Path aliases and nonregular destinations remained an issue. | Reject nonportable Windows aliases, case collisions and nonregular or duplicate destinations before writes; preserve user data and trust anchor. |
| Other runtime capabilities | Identity/lineage, memory, lessons, review, objectives, state, transport, wake, and visual perception have implementation and regression coverage; not every module is connected to chat. | Preserve working interfaces and explicitly distinguish reachable features from foundations. See STATE.md for remaining integration limits. |

## Verification

- Baseline: all 735 tests passed in Linux Python 3.12 with CPU PyTorch.
- Revised: all 746 tests passed, including real miniature model train/load/generate,
  signed updater fixtures, and HTTP rehabilitation workflow.
- Foundation CLI, rehabilitation pipeline and workspace self-tests passed.
- Python compilation and Node syntax checks passed, including the embedded HTML script.
- A disposable clean copy launched through the real bootstrap (dependencies
  preinstalled, update and Ollama disabled), loaded the bundled checkpoint without
  retraining, served the canonical HTML and health endpoint, handled the lab help
  command, and correctly answered "What is reclamation?" using the known source.
- Windows GitHub Actions must verify the pushed revision. Full browser visual
  rendering could not be checked here because the browser executable/download
  and separate browser's loopback connection were unavailable.

## What is not established yet

- No release signing private key or trusted client public key was provisioned or
  production release published. Signed updates fail closed until that is done.
- Real Ollama inference, microphone and the owner's Windows machine were not
  exercised in this environment.
- Docker is not installed here. Lab validation is deliberately separate from
  chat and requires an authorized disposable environment and independent tests;
  candidate-authored smoke tests are not proof of safety. No foreign source was run.
- Live authenticated multi-agent connections, private reflection journal,
  user-facing perception, wake supervision, and complete collective parity remain
  integration work, not claims of completed functionality.

The intent is to keep the existing model, identity, memory, and approval boundaries
while making proven functionality usable, not to add an uncontrolled autonomous
executor.
