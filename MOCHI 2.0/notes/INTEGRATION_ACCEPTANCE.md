# MOCHI 2.0 integration acceptance — 2026-12-29

The primary user entry is still `MOCHI.bat` → bootstrap → local backend →
canonical `Mochi-2 Interface.html`. The tiny model remains the offline fallback,
with Ollama optional. The project is not complete simply because a source module
exists: an integration counts when it has a usable path, respects ownership and
approval boundaries, and passes an appropriate test.

## Current acceptance evidence

Baseline `d8c3521`: 746 tests passed locally and both Python 3.13 CI jobs passed.
The original Lab command workflow also passed in real Chromium 143 with no page
errors (disposable synthetic agent, original unchanged).

| Area | Current working path | Evidence / remaining boundary |
| --- | --- | --- |
| Startup and model | Single bootstrap, local health, canonical UI, known answer fallback | Prior real Linux launcher/PyTorch smoke; owner Windows hardware and real Ollama are still manual checks. |
| Operator interface | Main HTML, chat bridge, owner panel | Actual headless Chromium workflow, no external requests or script errors. |
| Memory and plans | Remember/recall, choose a named plan, record progress | Browser test exercises them and rereads after refresh; no automatic action. |
| Skills and review | Proposal → owner review → approval → use | Actual browser review; action review records permission intent, never silently executes. |
| Identity | Visible current identity, reviewed style/role changes | Actual browser identity proposal and approval; existing identity/audit/consent tests. |
| Private workspace | Local drafts and journal separate from ordinary memory or lessons | Existing per-agent JSON workspace, operator-only panel; no auto-sharing or model-authored reflection claims. |
| Agent lineage | Register dormant, distinct identity under local MOCHI | Browser/HTTP tests; introduced only, no copied conversation, private workspace, personal memory or live connection. |
| Collective knowledge | Imported visitor records and explicit lesson review | Existing regression coverage. Authenticated live multi-agent networking is not an active feature. |
| Rehabilitation | Guided case, source staging, inspection, identity check, diff, exact-hash approval | Actual Chromium and HTTP tests, re-open after refresh, original preserved; no code runs from chat. Independent restricted validation and restoration remain CLI-controlled. |
| Updates | Signed archive verification, backups, path preflight | Synthetic signing/rollback fixtures; no production signed distribution or trust-anchor provisioned. |
| Perception, voice, wake and autonomy | Existing backend foundations; voice exposed, wake CLI | Do not present test-only perception or CLI wake as normally available autonomous UI features. Real microphone, camera and remote network require separate verification and authorization. |

## This pass

- Lab actions come from structured local operator responses, not text in model or
  candidate output. Approval only pre-fills the exact candidate hash; an operator
  manually supplies the reason and submits. Stale/wrong hashes are rejected.
- Private working drafts, an append-only owner-authored journal, lineage, and
  dormant distinct identity registration are connected to the existing stores.
- The repeatable `tests/browser_smoke.py` uses a temporary runtime with a
  model adapter that refuses all calls. It tests actual Chromium controls,
  including plans, memory, skill review, identity, workspaces, lineage and Lab,
  verifies source preservation and no external request, and resumes after refresh.
- Before committing: 747/747 Python tests passed; Chromium operator workflow
  passed with zero JavaScript page errors. The CI matrix is extended to run
  the same browser test separately on Windows and Linux; its results must be
  checked after the commit. A separate Ubuntu Docker CI job exercises an independently specified harmless fixture through a failing test, approved repair, repeated passing stability tests and explicit reintegration. No Docker daemon was available locally, so this result is pending CI.

## Remaining integration gates (in order)

1. Restricted rehabilitation: verify the new independent-fixture Docker CI and then perform a separately reviewed validation and rollback demo
   with a harmless fixture in disposable infrastructure. No direct execution of
   unknown visitor code on the host; explicit operator review and validated copy.
2. Signed distribution: enforce monotonic release versions, define trust-anchor
   provisioning and recovery, then verify a signed install/update/rollback
   exercise. Production key custody and publication belong to the owner.
3. Local model, voice and perception: test real Ollama and the owner's hardware;
   expose consent-controlled observations with provenance and reviewed storage.
4. Supervisor and agent collaboration: expose bounded, interruptible wake
   supervision only after consent and policy tests; establish authentic sessions,
   isolation, replay protection and revocation before any live agent networking.
5. End-to-end acceptance on the owner's Windows PC using the real launcher and installed
   dependencies. Preserve a verified offline path and keep a reversible recovery
   mechanism.

No subsystem should be labeled production-ready just because its code or a
mocked test exists. Keep the previous working entry points and data compatible,
add an integration test for each exposed capability, and do not activate
unverified network, execution or permission expansion automatically.
