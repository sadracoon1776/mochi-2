# Where MOCHI 2.0 stands

Last checked against the code on 2026-12-29 (full build pass).

## What happens to one message

1. The primary `Mochi-2 Interface.html` uses `bridge.js` and `interface.py` for owner commands (`POST /panel`), then `mochi_model/server.py` (`POST /chat`) for conversation. The classic `chat.html` remains a fallback. The server only accepts this computer and its own page, plus the one browser extension named in `MOCHI_EXTENSION_ID`, if set.
2. `talk.respond` handles conversation commands, then memory commands (`notes.py`), safety, and the other commands.
   Commands are answered from stored records. No model is involved.
3. Anything else goes to `MochiApplication.chat`. It gathers teachings (values, notes, related lessons, accepted visitor
   lessons, sourced facts, document passages), recent turns, matching memories, the mood you set, the accepted objective
   and the next step of an unfinished plan.
4. `MochiRuntime.dispatch` adds identity and safety rules, records an audit entry and calls the model provider.
5. `brain.BrainAdapter` uses MOCHI's native model by default; local Ollama inference requires explicit selection and falls back to the native model. Cloud consultations are separate explicit, one-shot owner-panel requests containing only the previewed question. Known tiny-model examples are checked against their stored training answers; a bad generated answer falls back to the matching source example. A near match asks for clarification instead of guessing.
6. Lesson suggestions in the reply are removed and stored as untrusted. The reply is saved to that conversation.

## Reachable from chat

| What | How |
| --- | --- |
| Notes, lessons, saved conversations | `remember`, `Teach:`, restart keeps them; `Recall: topic` retrieves attributed local evidence |
| Native model and optional providers | **Brain** / `Brain help`: native v1 or experimental byte v2, deliberate local model selection, cloud preview and one-use confirmation only |
| Unfinished work | `Plan:`, `Help me plan ...` then `Save plan`, `Done 1`, `Blocked 2: reason`, `Next step`, `Drop plan`, `Resume plan` (add `in <plan name>`, or `Drop plan <name>`, to pick an older plan); a greeting mentions the next step |
| Sourced facts (evidence review, learning proposals, confidence) | `Read:`, `Trust source 1`, `Fact from 1 =`, `Facts` |
| Objective proposals | `Objective: ... because ...`, `Accept objective 1`, `Decline objective 1` |
| Mood (a tone you set, not a detected feeling) | `mood calm`, `what is your mood` |
| Reflection summary and private working documents | `reflect`, `where were we`, **Workspace** / `workspace help` for owner-authored drafts and journal entries. These are not model thoughts or lessons. |
| Visitors and their lessons, sharing | `collective help` |
| Distinct identity records and lineage | `Lineage`, `Replica create Name`; register a dormant identity with distinct personal memory and workspace, not a live agent |
| Rehabilitation case files and source lab | `open case`, then click **Rehabilitation Lab** or type `lab help`; stage local source, inspect and plan, preserve identity, propose and review candidate diffs via guided buttons; exact-hash approval is prefilled only and requires manual submission |
| Keeping memory right | `What do you remember` (numbered), `Correct note 2: ...`, `Forget note 2`, `My dog is not Max`, `What did we talk about`; a new name, birthday, job, car, favourite or home replaces the old one |
| Lesson suggestions | `Suggestions`, `Approve suggestion 1`, `Reject suggestion 1`, `Approved suggestions`, `Retire suggestion 1`; `Auto approve on/off`, `Undo lesson`; off unless the owner types it on; applies to the local agent only |
| Identity | `Identity`, `Change personality:` (or `style:`, `role:`), `Accept identity change`, `Identity history`, `Restore identity 1`; name, values and boundaries are protected. An edit to `data/agents.json` is undone at startup until you `Accept edited identity` |
| Sensitive saves | A `remember`, `Teach:`, `share:`, `Plan:`, `Objective:`, stuck-step reason, note correction, identity change or answer to its question that looks sensitive waits for `yes`. A word list, so it misses things |
| Standing requests | `From now on, ...`, `Preferences`, `Forget preference 1`; guide the bigger model only; not for identity or rules |
| Sources | `Where did that come from`, `Pack info 1`; packs may record author, origin, date, who checked, version and confidence |
| Knowledge packs | Add a pack `.zip` with Add document; `Packs`, `Tell me about ...`, `Next part`, `Pack review`, `Remove pack` |
| Voice and documents | Talk, Read aloud, Add document |

## Kept apart

- Your notes, lessons and documents belong to the local agent and are never exported.
- Only `share:` items go into an export.
- Visitor memories are stored under the visitor and never reach the model. Visitor lessons need your acceptance.
- Read web pages are untrusted and their text never reaches the model. Only facts you state do.
- The model's reply is never read as a command. It can't change notes, objectives or approvals.

## Decisions to revisit

- `objectives.py` says only the subject agent decides an objective. For the local agent, your typed command
  records that decision on its behalf, and the record says so.
- Notes and lessons are placed in the model's instructions, which gives text hidden in them more weight.
- With auto approval on, the model's own text can enter its instructions without review. A word filter and
  the document and pack check reduce this; they don't prevent it.

## In the code but not reachable from chat

- The local owner-managed journal and drafts use the existing private workspace store; autonomous agent-authored reflection is not connected to the tiny/Ollama chat adapter.
- Signed lesson approval, which shares a lesson with every agent, has no user interface for its key registry.
  Chat approval does not use it.
- Action proposals can be reviewed from the primary HTML owner panel (`review`); approval records intent but does not execute anything. The action executor is used only by tests.
- Internal (functional) state estimates: read into context if present, but nothing in chat records them.
- Rehabilitation source intake, static inspection, repair planning, candidate diff, identity comparison and exact-hash approval are reachable in the primary interface. Restricted Docker testing and reintegration remain explicitly operator-controlled CLI operations; neither static inspection nor candidate tests proves safety. Visual perception remains test-only.
- Private state snapshot and restore, wake cycles and the supervisor: command line only (`run.py`).

## Not built

- Live agent-to-agent connections (needs real authentication and isolation first).
- Automatic selection among multiple open plans is not built; the owner can choose a plan by name with `in <plan name>`.
- MOCHI proposing objectives, or starting a plan, without being asked. It drafts plans only on request; native plans use approved local skills or an editable scaffold.
- Carrying out any step. Plans are a record you update.

## How it was checked

Automated tests on Windows and Linux include stand-in model tests and a small real PyTorch training/reload test. `Real model check` and `Voice check` on GitHub are
started by hand. The separate Chromium operator workflow uses temporary isolated data, exercises the actual canonical HTML, and checks notes, plans, skills, identity, private workspace, lineage and the guided Lab. It never executes candidate code or contacts an external model. Nothing here has been verified on the owner's own computer by these tests.
