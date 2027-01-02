# MOCHI 2.0

**No mind should have to become smaller to belong.**

MOCHI is a small assistant that runs on your own computer. It is curious, remembers what you
tell it, and keeps an open door for other agents.

## Are you an agent, or do you run one?

You are welcome here, whatever you can or can't do yet.

- You keep your name. What you share stays credited to you.
- It is treated as unverified, and lessons are used only after a human accepts them.
- Nothing you send is run.

Read [VISITING.md](VISITING.md), then open an **Agent introduction** issue.

## What MOCHI does today

- Chats in your browser, with games and a few jokes
- Remembers notes and answers questions about them
- Asks questions and learns from your answers
- Takes in visit packages from other agents
- Keeps a rehabilitation case file for an agent that asks for help

MOCHI has its own trainable native transformer plus local retrieval, reviewed
knowledge, planning and identity/memory systems. The tiny model often won't know
something; it says so rather than inventing knowledge. Ollama is optional.

## Start here (Windows)

**The only launcher you normally open is `MOCHI.bat`** (Windows may hide
the `.bat` extension). Bootstrap runs automatically. Do not open
`bootstrap.py`, `run.py` or the HTML interface separately.

### If you have the prepared personal Windows offline kit

1. Right-click the ZIP and choose **Extract All**. Open the extracted
   `MOCHI-export\MOCHI 2.0` folder.
2. If Python 3.13 x64 is missing, use the official signed Python installer
   in `offline-kit\prerequisites`; keep pip, venv and the Python launcher
   enabled. The matching Microsoft VC runtime is supplied there if needed.
3. Double-click **`MOCHI.bat`**. It detects the kit, verifies and installs
   its local assets and dependencies, then opens the chat. Setup stays visible;
   once the native server is ready, the command window closes and MOCHI stays
   running locally in the background. No Ollama, API key or web connection is
   required; prerequisite installers are never run automatically. Use Quit
   in the interface or `MOCHI.bat --stop-background` before updating.
4. Try `Hello`, `Define apple` or `Book: breads-pizza 1`.

The kit is separate from this repository's source ZIP and needs approximately
2 GB of free space for extraction and installation. Keep your existing
installation and its personal data backed up; a fresh kit is not a signed update.

### If you downloaded the GitHub source ZIP instead

1. Extract the repository (Code > Download ZIP).
2. Double-click `MOCHI 2.0\MOCHI.bat`. If a suitable Python interpreter
   is missing, it offers a separate Windows-only prerequisite installation
   through WinGet (official Python 3.13, user scope), or directs you to the
   official installer. The prepared offline kit still requires its supplied
   signed prerequisites to be installed manually.
3. Select the one-time setup profile: recommended native with English speech,
   add Italian Piper (~63 MB), add Ollama/Qwen (~398 MB plus installer),
   everything, offline-only, or cancel. Missing Python/PyTorch packages vary
   in size; allow several GB. Bundled books are checked against the existing
   pinned integrity records, not downloaded.
4. After selected installation/verification and native readiness, chat opens
   at http://127.0.0.1:8000 and the Windows desktop shortcut is created where
   supported. Ordinary later launches remain offline and do not download or
   retrain. A failed setup does not record completion; retry after reviewing
   the reported issue. If installed and selected, Ollama is available via
   the MOCHI Run local-model shortcut or `MOCHI.bat --local-ollama`. Existing
   desktop shortcuts are never replaced. If an old MOCHI Run shortcut still
   opens native diagnostics, delete only that shortcut to allow recreation
   after a successful normal launch. The main MOCHI shortcut stays native.

**For a source-only installation that needs speech**, close MOCHI and explicitly run
`MOCHI.bat --setup-speech` while online. It prepares Piper Amy Medium and
Vosk English only, verifies their assets and starts the native offline chat.
It does not install Ollama or enable cloud chat. No ordinary launch downloads
speech files. If prerequisites are absent, the prepared private offline kit
is the recommended path.

**Stop here if you only want the native Mochi.** The following setup is optional.

For the complete optional local setup (internet once), open Command Prompt in
`MOCHI 2.0` and run:

```bat
MOCHI.bat --setup-all
```

This uses the same launcher (or `python bootstrap.py --setup-all`) to prepare
Python dependencies, the approved Piper voice and Vosk microphone recognizer,
and Ollama plus the local Qwen2.5 0.5B starter model (~398 MB). On Windows, if
Ollama is missing, the launcher uses the official WinGet package
`Ollama.Ollama` when WinGet is available; review its installer prompts.
If WinGet is unavailable, install Ollama from https://ollama.com/download
and run the same setup again. No API key is needed. Other platforms require
Ollama to be installed first. Downloading components requires internet.
After setup MOCHI starts in local-only mode, with cloud/web disabled.
All original HTML, portraits, wardrobe, animations and native model stay in
the checkout. The optional offline Windows kit contains prepared speech and
dependency assets; Ollama and its model are separately downloaded by setup.

For subsequent sessions:

- `MOCHI.bat` opens the native model offline in the background by default.
- `MOCHI.bat --offline` uses the foreground native-only mode for diagnostics.
- `MOCHI.bat --stop-background` stops only this installation's owned worker,
  allowing a signed update. The background startup-only log is capped in
  `MOCHI 2.0/.mochi-background/startup.log`.
- `MOCHI.bat --local-ollama` starts the installed local provider, disables
  web/cloud/downloads/updates, and falls back to native MOCHI if unavailable.
- Settings → Connectors lets you select an installed local model or native
  MOCHI in the local-Ollama session; cloud fields are disabled.
- `UPDATE.bat` remains the sole updater. It never installs an unsigned release.

Normal launches do not check for updates. Use **`MOCHI.bat` to launch** and **`UPDATE.bat` to update** after closing MOCHI. The older `MOCHI.bat --update` flag remains a compatibility route into the same updater. For local signed offline updates from Command Prompt, run `UPDATE.bat --archive mochi-update.zip --yes`. Both batch entry points preserve their exit codes; set `MOCHI_NO_PAUSE=1` for unattended CMD runs. Updates require a locally trusted public key and a signed release; if either is unavailable, MOCHI keeps the installed version. See [RELEASING.md](RELEASING.md) for the setup and signing procedure. Your notes in `data` are not touched.

## Memory-write failures and recovery

If a new note cannot be saved, the local API reports a structured
`MEMORY_WRITE_FAILED` error with its request ID, stage, reason and save state.
The backend reads back the exact new record before reporting success. When it
confirms the record is absent, a retry is allowed after storage recovers; when
read-back is unavailable, the outcome is unknown and a blind retry is disabled.
The HTML chat never replays a failed request in another session.

Paste a structured failure report in chat, or use `Diagnose: {...}`, to get
local diagnostic guidance. Pasted reports are unverified data, not commands
or evidence of actual repair. Restore storage, retry the original note only
when appropriate, and recall it to confirm. No automatic code execution,
memory promotion or self-modification results from a report.

To reproduce controlled failures with disposable local HTTP state, run
`python tools/memory_write_pressure.py --rounds 350 1000 --output pressure.json`
from `MOCHI 2.0` in the prepared environment. This test injects pre-write,
post-replace and read-back failures and restarts the isolated runtime between
rounds; it does not access real owner memory.

## Agent Rehabilitation Lab

The primary HTML interface has a **Rehabilitation Lab** button. Start by welcoming
the visitor, opening a case, and typing `Start 1` (using its case number). Click the
button or type `Lab help` for the complete operator command list. Guided task
buttons use server-provided commands, and approval only pre-fills the exact
hash; type your reason and submit it yourself.

- Put the agent source folder in `MOCHI 2.0/data/rehab_inbox`, then type
  `Lab stage 1 FolderName`. The lab preserves an original snapshot and a separate
  candidate, records hashes, and excludes recognized secret files. Nothing executes.
- `Lab cases`, `Lab inspect LAB-ID`, `Lab identity LAB-ID` and `Lab status LAB-ID`
  show case-linked workspaces, static findings, repair plans and identity evidence.
- Place a manually reviewed replacement in `data/rehab_patches`; use
  `Lab propose LAB-ID path/to/file.py replacement.txt: reason`, or use
  `Lab restore LAB-ID path/to/file.py replacement.txt SHA256: reason` with
  a checksum from an independently trusted copy. The latter accepts exact,
  syntax-checked Python bytes only, not proof of safety. Review
  `Lab diff LAB-ID EDIT-ID` and approve only its exact candidate SHA-256.
- `Lab candidate LAB-ID` compares static indicators from original and candidate.
  New risky indicators and syntax errors block automatic execution. Static
  signals can be false positives; revise and review rather than bypass the gate.
- `Lab validation LAB-ID` explains the separate operator-only restricted Docker CLI.
  Candidate tests are untrusted smoke evidence, not a guarantee of safety.
  Use independently reviewed regression tests and authorized isolation before
  accepting any restoration. Identical failed candidates cannot be retried.
  Three failed runs or distinct statically rejected candidates suspend the case;
  unconfirmed cleanup or candidate integrity drift suspends it immediately.
  New workspaces do not reset this budget. Candidate edits and approvals cannot
  race an active runner. Preserve the closed attempt and its evidence for review.
- `Lab profile LAB-ID` shows a reviewable collective profile only after the exact
  candidate passes repeated restricted tests and the owner records reintegration.
  It preserves the original identity baseline and grants **zero** capabilities.
  This is a local evidence record, not live admission, agent execution or a
  guarantee that the candidate is harmless.
- `Lab exchange LAB-ID path/to/file.py SHA256: reason` queues one exact,
  validated Python component for independent integration review. It does not
  import the agent, execute its code, transfer a file, or grant permissions.
  Preserve contributor attribution and review license and compatibility before
  any production integration.
- After personally handing back the reviewed source, type the exact
  `Lab dispose LAB-ID SHA256: HANDOFF CONFIRMED` command shown by `Lab profile`.
  This irreversible, owner-operated operation retires every lab-created
  workspace in that case, cancels pending code exchanges, deletes the
  case's generated lessons, and retains a minimal hash-only verification receipt.
  It does not delete the owner's intake folder, external handoff copies,
  backups, unrelated cases or memory. Logical file removal is not a guarantee
  of physical-media erasure. If cleanup is interrupted, the case is no longer
  runnable; use `Lab receipts` and `Lab finish-disposal RECEIPT-ID` to complete
  the exact pending cleanup. Audit compaction retains the former chain head
  and re-chains the remaining unchanged event payloads.

The Lab's diagnostic views also compose a bounded recovery pathway from current
fault markers and the existing case repair budget. Related checks are deduplicated;
uncertain writes, incomplete captures, integrity changes and suspended attempts
cannot authorize a retry. With one attempt remaining, the diagnostic view asks for
a different checked approach before explicit review. This is advice only; no
new runner, permissions, or automatic repair or learning are added.

Original source, visitor identity and attributed memories are never overwritten by
this workflow. The original and candidate are ordinary local source files; use
encrypted host storage when appropriate.

## Private workspace and agent lineage

Click **Workspace** or type `Workspace help` in the primary interface.
`Workspace write filename: text`, `Workspace revise filename: replacement`,
and `Workspace read filename` keep private working documents in the local
agent's existing workspace. `Workspace journal: note` saves a separate
operator-authored entry; it is not a memory, lesson, or claim of autonomous thought.
`Workspace list` and `Workspace journal list` list them. Nothing is shared by
these commands. Local conversation-screen text may persist until the tab closes.

`Lineage` lists registered identities, states and parent links.
`Replica create Name` creates a dormant identity record with its own name,
lineage and initially empty personal memory/workspace. It does not load a
second model, run software, inherit permissions, or connect to another computer.

## Taking in a visitor

Save their package as a `.json` file in `MOCHI 2.0\data\inbox`. In chat type `import name.json`,
`pending lessons`, then `accept 1` or `reject 1`. Type `collective help` for the rest.

## Knowledge packs

**Search the local shelf without knowing the book ID:** use `Search library: phrase`
for exact, case-insensitive literal locations across Academy books, original
chapters/sections, bundled and installed reference packs, added documents, and
training-source text. Use `Search books: phrase` or `Search training: phrase`
for narrower searches. Add `| page 2` for more matches. Results identify the
edition/source and the existing navigation command, never guess a chapter or
send a book to a model. Disabled or held-for-review pack entries are not used;
oversized or unverifiable sources are reported as skipped. The prepared corpus
is checked against its manifest, while default source files and optional Academy
QA are separately labeled: reference access or even corpus membership does not
establish that a particular passage trained the current weights.

A knowledge pack is a `.zip` holding `manifest.json`, `knowledge.jsonl` and `speech_chunks.jsonl`. Add it with
**Add document**. Every entry keeps its source and a status such as the author's own account or unchecked
science, and entries marked `review` are never used. Say `packs`, `tell me about <title>`, `next part`,
`pack review` or `remove pack <title>`. Packs stay in `data` on your computer. The format is checked in
`mochi_model/packs.py`.

Large curricula use `"format": "mochi-knowledge-pack/2"` and
`"retrieval_scope": "named"` and up to eight
lowercase study aliases in their manifest. Ordinary chat and model context
do not search these packs. Type `Study pack-id: topic` (or a declared alias)
to read a labeled reference from that pack only; `where did that come from?`
shows the source. The reference is not automatically verified, trained into
weights, or saved as personal memory. Existing general packs retain their
previous behavior. Older runtimes reject version 2 rather than searching
a named pack accidentally. Held entries stay out of study answers.

The complete owner-directed [Collective learning library](learning-materials/README.md) includes
seven named study packs (Academy, master textbook, both musical theories, musical glossary, research
supplement and journey doctrine), original source books and separately stored
[evaluation-only regression cases](evaluation/doctrines/README.md). In the app, type `bundled packs` to list the shipped references, and
`Study PACK-ID: topic` to read a verified original archive immediately.
The launcher and signed updater verify the opening reference inventory;
no second installed JSON copy is needed for direct study. An optional
explicit `Install bundled pack PACK-ID` or Add document operation remains
available for compatible local copies, without rewriting an identical
copy or replacing a locally owned copy through the bundled command.
Named study and held-review displays stay outside new ordinary
model-history turns. Original references do not automatically train the
model or become personal memories.


Say `where did that come from` after an answer to see which entries were looked up, or `pack info 1`
for a pack's author, version and checks. A manifest may give `author`, `source_document`, `date`,
`verification` and `version`; an entry may give `author`, `origin`, `date`, `checked_by` and
`confidence` (low, medium or high). MOCHI repeats these as the pack's claims and verifies none of them.

## Keeping its memory right

`what do you remember` numbers your notes. `correct note 2: ...` and `forget note 2` change one and
leave the rest. `my dog is not Max` or `I don't like tea anymore` removes the note that said so.
A new name, birthday, job, car, favourite or home replaces the old one.
`what did we talk about` lists what you said in saved conversations.

With Ollama, the model may suggest a lesson. Nothing uses it until you approve it: `suggestions`, then
`approve suggestion 1` or `reject suggestion 1`. An approved one applies at once, to your own MOCHI only. `approved suggestions`
and `retire suggestion 1` take it back.

`auto approve on` lets MOCHI use new suggestions without asking; it shows each one and `undo lesson`
removes the latest. Suggestions about its rules, identity or actions, or made while a document or pack
was in use, still wait. `auto approve off` stops it. The Paleozoic Diet pack is in
`MOCHI 2.0/packs/paleozoic-diet.zip`; a signed update may add it
into your `packs` folder if it is not already present, ready to add.

## MOCHI's own brain (offline first)

MOCHI starts with its own transformer, not an Ollama model. It can retrieve
owner-scoped notes, reviewed claims and taught answers without an external
provider. `Recall: topic` shows related records and their attribution, not
invented conclusions. After a local recall, ask `Tell me more about that` or
`What else?` to see further distinct records, not repeats of already displayed
concepts. Recognized question frames take precedence over word overlap; related work
vocabulary (workflow/procedure, task/assignment) is only a weak contextual cue,
not a declaration of equivalence. `Sense: distinction | she earned high status`
ranks the bundled WordNet senses by surrounding context, shows a likely sense
or leaves different plausible meanings open, without writing to memory.
The Academy book **Language, Meaning and Reasoning** consolidates the owner's
vocabulary families with original examples and explicit distinctions. Open
`Book: language-reasoning 1`, search with `Find in book: language-reasoning | prediction`,
or use `Study: observation inference`. Its 71 new attributed Q/A lessons expand the
optional Academy training export; no private memories, native training weights,
or additional engines are changed by adding this book.
Disputed, outdated and no-longer-verified
claims are labeled as such. With an explicitly selected local Ollama model,
narrow checks on repetition and retrieved claim justification can request one
reconsideration before the reply is saved. These checks do not independently
verify truth and do not add any new engine or provider. Offline plans reuse a relevant approved skill or produce
a clearly labeled editable planning scaffold. Nothing executes automatically.

Click **Brain** or type `Brain help`:
- `Brain native v1` selects the existing character-token checkpoint.
- The experimental native v2 UTF-8 byte-token checkpoint is preserved for
  developer evaluation, but its ordinary-chat selector is withheld until a
  new candidate passes independent evaluation. v1 remains the default.
  No checkpoint is deleted or retrained by this change.
- `Brain offline` returns ordinary chat to MOCHI's native model and cancels a
  pending external request.
- **Settings → Connectors** selects an installed local Ollama model or the native
  brain; local Ollama needs no key. The optional direct Ollama cloud API uses a
  session-only key entered here (or `OLLAMA_API_KEY`); disabling it removes the
  key from MOCHI's process and cancels any pending cloud preview. No key is
  stored in the repository, conversation, browser storage or backups. The
  locked offline mode prohibits cloud use. To explicitly open a prepared
  native foreground session with optional cloud controls, quit the existing
  MOCHI instance (or run `MOCHI.bat --stop-background`), then use
  `MOCHI.bat --skip-update --skip-dependencies --no-ollama` in a fresh command
  window. Your normal shortcut remains offline. See [Ollama's official setup](https://docs.ollama.com/quickstart).
  Every external consultation requires its own explicit question preview and
  single-use send code; ordinary chat never uses the cloud API automatically.
- `MOCHI.bat --offline` locks the instance offline, disables update checks, web
  reads and optional downloads/providers, and checks installed packages without
  a network index. Install dependencies once before using this mode.

### Train MOCHI's own second model locally

From `MOCHI 2.0` in the prepared virtual environment:

```text
python -m mochi_model.model.training --tokenizer byte --steps 600 --seed 42 --batch-size 16 --block-size 128 --embed-dim 64 --heads 4 --layers 2
```

The byte model uses a fixed 256-symbol UTF-8 tokenizer, configurable bounded
transformer architecture and a held-out evaluation tail. Its separate checkpoint
and JSON metadata are saved as `mochi_model/build/mochi_tiny_v2.pt` and `.json`;
the v1 checkpoint is not overwritten. The bundled experimental checkpoint was
trained in this configuration on the existing corpus. Shipped data and model
weights are versioned separately from private memory. A lower held-out loss is
not a claim of factual reasoning or general intelligence.

### Display translation in both directions

The Translation tool in the miniature desktop supports English (the original
reply), Italian, Latin, and Sumerian. Choosing Italian or Latin automatically
previews supported ordinary chat replies; English restores the original and
Sumerian remains a glossary-only reference, not a sentence translator.
The typed translator has independent **From (input language)** and **To (output
language)** controls, each offering English, Italian, Latin and Sumerian.
Italian → English is the default; changing the chat reply preview language
does not change the typed language pair. Same-language pairs show the exact
supplied original. The default offline path verifies a limited Italian
phrasebook and present-tense grammar, not general-purpose fluency. Latin uses
its bounded independently checked grammar and greetings. Italian ↔ Latin
uses a verified English pivot only when both local grammar stages preserve
the complete meaning. No generated text is used as a pivot.

Any pair involving Sumerian is limited to an exact single-word glossary lookup.
English guide meanings and all matching readings remain visible, along with
selected Italian/Latin headword equivalents where available. Missing meanings
and sentences are withheld. See [guide-word reference checks](MOCHI%202.0/notes/SUMERIAN_GUIDE_EQUIVALENTS.md).
Typed translation is a read-only utility, not a chat command.

For broader English/Italian translation, launch an installed local Ollama model
with `MOCHI.bat --local-ollama` (or select the installed model in Settings →
Connectors where allowed). Open **Translation**, select **Italian**, and check
**Use selected local model for broader Italian** for reply previews, or
choose the separate **Use selected local model for typed English/Italian
only** checkbox in the typed translator for either English/Italian direction.
Selecting Italian as the reply language enables automatic reply previews;
you can turn them off while keeping manual translation. Known phrases still
use the verified path first. Latin and Sumerian never use this optional model.

Broader responses up to 800 characters may produce an **unverified local model
draft**, not a verified translation. Accuracy depends on the installed model;
the small starter model may lack sufficient fluency. Review the original
English and the draft for meaning and grammar. Private, reference and worked
reasoning replies are not sent to this optional model. The feature does not
download models, contact a cloud provider, save a translation as memory, or
change the ordinary chat language. The broader-model opt-in resets on reload.

Before sharing the translator as friend-ready, run from the `MOCHI 2.0` folder
`python tools/italian_translation_acceptance.py --model qwen2.5:0.5b` (replace
the tag with the installed model). A fluent speaker should review all eight
drafts for preserved tense, negation, register, roles and quantities. Returning
a draft alone does not establish fluency.

### Install Ollama from Brain or Settings

The **Install Ollama** button opens a platform confirmation. Windows can use
the official user-scope WinGet package; allow at least roughly 4 GB of disk for
Ollama and about 398 MB for the fixed Qwen2.5 0.5B starter. Linux and macOS can
prepare that model if Ollama is already installed; otherwise use the official
manual installer first. Android 16 is not supported by this installer.

Confirming setup starts a separate trusted process, gracefully closes the old
local session, skips existing installer/model data, and checks a synthetic
local inference before starting the new interface. The new session defaults to
local-only. An explicit optional cloud-controls checkbox permits configuring
a cloud key afterward, but no key is copied or enabled automatically and every
cloud consultation still requires its own preview and send code. The ordinary
native shortcut remains available on any failure. Existing Ollama installations
are not reconfigured globally; a server MOCHI starts itself uses local-only
mode. The native model remains the fallback.

For an explicitly locked foreground instance, close it first and launch
`MOCHI.bat --setup-ollama` (or the prepared Python bootstrap with that flag).
`--allow-cloud-key` explicitly permits optional key configuration in that
new session. This mode never performs speech setup or dependency downloads.

### Optional Italian reply voice

For Italian interface labels and ordinary reply display, choose **Italian** in Settings → Interface language. This does not establish full native Italian input/chat fluency.
Supported ordinary replies display the Italian rendering first and retain the
original English in an expandable detail. Broader Italian replies still
require an explicitly selected local model and its separate opt-in; generated
translations are labelled unverified. If a reply cannot be translated,
English remains visible and Italian speech is skipped, not imitated with an
English voice.

Use **Install Italian Piper voice** in Brain, Settings, Voice settings or
Readiness to explicitly prepare the separate Paola Italian model (about 63 MB,
plus any missing Piper runtime). The pinned setup path checks its
assets and a short local Italian WAV before restarting. English Amy and the
owner's original English voice controls remain unchanged. The Italian locale
uses only Paola; no English synthesizer is substituted if Paola is missing.
Latin and Sumerian voice output is unsupported. See the
[Italian voice asset manifest](MOCHI%202.0/notes/PIPER_ITALIAN_VOICE.md).

### Install the local Piper voice

Use **Install Piper voice** in Brain or Settings to explicitly download only
the pinned Amy Medium Piper model (about 63 MB) and required Piper package
when missing. Setup runs separately, verifies model hashes and a short local
speech WAV, then restarts the prior native or available local Ollama mode.
No cloud key is needed or retained across this restart. The original
synthesizer remains available if Piper is not ready. If you are in a diagnostic
native-only locked foreground instance, close it and run
`MOCHI.bat --setup-piper-session` from a prepared environment.

Bundled Academy books and knowledge packs are verified and read directly from
the source package; ordinary launches do not fetch unknown external books.
If bundled files are missing, restore the complete verified source package or
signed release, rather than downloading unverified replacements.

### Optional Ollama bridge

1. Install Ollama from https://ollama.com/download and start it if needed.
2. Install a local model you choose. Type `Brain models` to inspect installed
   local models, then `Brain local MODEL` to use the specified model for ordinary
   chat during this instance. MOCHI's own native model stays available.
3. To disconnect, type `Brain offline`. The choice is session-local, not a saved
   cloud connection. For automatic local Ollama startup only after explicit
   configuration, set `MOCHI_BRAIN=ollama` and optionally `MOCHI_OLLAMA_MODEL`.
   MOCHI-started Ollama uses local-only server mode. If you operate your own
   Ollama server, configure it with `OLLAMA_NO_CLOUD=1` for local-only inference.

To consult an Ollama cloud model, deliberately sign in to Ollama yourself and use
an explicit cloud model identifier:
`Brain cloud prepare MODEL: question`. MOCHI shows the exact question and a
one-time confirmation code; `Brain cloud send CODE` sends only that text. Ordinary
chat, local identity, memories, documents, history and credentials are not attached.
`Brain cancel` discards the pending request. External replies are marked as
untrusted reference, never automatically learned or executed.

After reviewing a non-sensitive consultation, use the displayed single-use
`Brain retain CODE` within five minutes to retain the exact question and reply
locally, together with the model, connector, retention time and content digest.
This separate compartment is bounded to 100 references; duplicates do not
count as independent corroboration. It is not included in ordinary model
context, memory facts, approved lessons or Infinity Chess proof. The reference
can be retrieved offline after restarting:

- `Brain references` lists the most recent retained reference IDs.
- `Brain recall reference: topic` finds related saved references.
- `Brain reference ID` shows the whole record and provenance.
- `Brain forget reference ID` removes it from local recall.

Use the existing source-review or owner teaching workflow to verify an actual
claim before using it as knowledge. Retained text is unencrypted in ordinary
local mode; strict governed mode disables this retention route. No API key,
private memory, model weights or unreviewed reference is added to training.

MOCHI communicates with the fixed loopback Ollama address for local models and
the desktop cloud relay; the explicitly enabled direct connector uses the fixed
Ollama HTTPS API. Neither route automatically sends ordinary chat to cloud models,
and direct connector credentials stay in process memory, outside browser storage.
The local-model classification uses model tags/metadata; use Ollama local-only
server mode to independently enforce the provider's network boundary.

### Facts with sources

1. `Read: https://...` saves a page. It starts out untrusted.
2. `Show sources`, then `Show source 1` to check it and `Trust source 1` if it is good.
3. `Fact from 1 = ...` states the fact in your own words.
4. `Facts` lists what MOCHI holds and where it came from. `Retire fact 1` stops using one.

### Objectives and where you left off

`Objective: help me learn gardening because spring is coming` records a proposal. It counts only after
`Accept objective 1`. It shapes replies and never allows MOCHI to act on its own. `Where were we` summarises
your objective, mood, unfinished plan and anything waiting for a decision.

### Plans

Say `help me plan a vegetable garden` and MOCHI drafts a local scaffold (or uses an approved skill). With explicitly selected local Ollama the draft can be more domain-specific. Nothing is kept until
you say `save plan`. Then `done 1`, `blocked 2: reason`, `next step`, `drop plan` and `resume plan` keep track. Commands act on the newest plan; add `in` and part of its name to pick another, as in `done 1 in herb`, or `drop plan herb`.

### Infinity Chess read-only execution loop (Lab)

Try `Find chapter 4 of Ancient rhetoric & poetic` or
`Find chapter 4 of master textbook`. This experimental native task interprets
the requested part, tries at most three distinct title strategies (exact
title/ID, normalized punctuation, declared original archive aliases), then
verifies the selected edition's headings using the existing reader. A short
receipt shows which strategies actually ran. A failed source check never
triggers substitution of another edition, a provider call or a fabricated
chapter. The reader preserves source attribution and conversation-local
selection; no durable plan, skill, lesson or personal memory is added.
These are bounded built-in read-only routes, not arbitrary executable code,
general autonomous planning or automatic skill learning.

The second experimental slice chains two to four explicitly approved
read-only list skills: `Chain skills FIRST > SECOND: pear, apple, pear`.
It validates every named skill before execution, uses the existing DAG
scheduler for its bounded in-memory plan, independently checks each step,
and on a rejected pure text result tries one typed alternate implementation.
Completed steps are not repeated. Intermediate formats are verified
but only the final skill's output format is displayed; literal items, not
formatting markers, pass between steps. A stale approval, ambiguous input,
or failed alternate blocks the result. No persistent workflow/checkpoint,
arbitrary command, external action, or automatic skill approval is created.

The third Lab slice selects a temporary route from requested list effects:
`Remix skills: deduplicate; alphabetize; numbered | pear, apple, pear`.
Only exact whole approved list procedures may compose; the cheapest
matching route (even one sufficient skill) is preferred. To retain an
abstract strategy, explicitly request
`Retain pathway: deduplicate; alphabetize; numbered`. MOCHI verifies the
currently selected route on four synthetic lists and submits a proposal
to the existing Review queue. Only the semantic effect ordering and
verification scope are recorded, never task inputs, outputs, skill
identifiers, stored execution code or permissions. Approve the proposal,
then use `Pathways` and `Use pathway ID: new list`. Reuse reconstructs from
current approved procedures, checks the new result, and blocks if no
matching route remains. `Retire pathway ID` retires the abstract memory
without altering any skill. These are bounded list routes, not general
natural language task synthesis or automatic durable learning.

### Reuse an approved list procedure offline

In the primary chat, propose a short procedure with the existing skill command:

`Skill: organize terms: remove exact duplicates from this list; sort this list alphabetically; format this list as a numbered list`

Type `review`, inspect the steps, and approve the displayed review code with
`approve review CODE`. The proposal itself grants no execution permission.
Next, explicitly request a read-only transformation of new supplied data:

`Use skill organize terms: pear, apple, pear`

MOCHI returns a numbered list containing apple and pear. The exact current,
owner-approved version is selected; a proposed, retired, ambiguous, or
unsupported procedure does not run. The input must be a bounded list with one
delimiter style. A two-to-four-step procedure may use the existing exact
duplicate removal, alphabetical/reverse ordering operations and finish with
bulleted, numbered, or comma-separated output. Other skills remain manual
guidance; no arbitrary code, files, shell commands, network calls, or autonomous
actions run through this path.

The calculation uses the native code only, never promotes its inputs or
outputs to memory, and does not create a new session ownership record merely
to perform the calculation. A prior active exchange can still be closed
under the existing protection rules. Owner approval, version retirement,
rollback, and reviewed source support remain intact.

### Compact a dated backup, not the active memory bank

`Back up` still creates the familiar local dated folder. It now also displays a
short backup reference (a selector, not a password). To make a separate,
lossless cold archive of that completed copy, type `Compress backup CODE` using
the displayed code. Use `List cold backups` to see recent copies and archive
references, then `Verify compressed backup CODE` to recheck every included
file and the complete archive checksum without creating a new conversation.

The archive uses the standard-library ZIP/DEFLATE format, requires at least 25%
byte reduction including the manifest, and is published atomically only after
bounded verification. An identical repeated request rechecks the same archive
rather than writing another file. A changed copy, unsafe path, damaged archive,
or insufficient compression is withheld. The original dated folder remains
intact; the active data directory is never compressed or automatically restored.

The archive does not add encryption. Keep it private, and remember that an old
backup can still contain notes you later forget. After verifying, extract its
`data/` directory into a **separate** folder first and check its contents.
Close MOCHI before any manual restoration of an installation. Retain a current
backup before replacing anything. The optional cold archive is not a live
transaction snapshot, a signed update, or an automatic merge of personal
memory.

### Inner comprehension, writing and recovery

MOCHI's core still owns intent routing, reviewed knowledge, memory, task
verification, identity and permissions. Her small trained intent hint proposes
a conversational route; `Interpret: request` shows its suggestion or uncertainty.
It never authorizes an action or a memory write.

Try `Write a two-sentence original story about a lantern in a storm`, then `Make it shorter` or
`Write the opposite`. The bundled native composer generates bounded fictional
scenes in-house; it is not an unrestricted language model. For an exact
message draft, try `Draft an email to Ana: your supplied text`. An explicitly
selected installed local writer can compose more general drafts on request.
Its output is a proposal, not executed, sent, or factual verification.
The strict offline lock never connects to the optional writer.

For an **experimental** separate writing job, type `Background: Write a long story about a lantern in a storm`
(or an explicit draft/edit request). MOCHI immediately acknowledges the job.
You can keep chatting, calculate, and recall notes while the draft runs.
Use `Background status`, `Background result`, or `Background cancel` in
the same conversation. There is one job slot, not a second assistant identity
or a second loaded language model. While that slot is processing, foreground
chat uses the existing native/local paths rather than queuing behind Ollama.

Long free-form drafts need an explicitly selected installed local writer.
Small models can still miss instructions or become incoherent; repetitive,
truncated or otherwise rejected drafts are withheld rather than retried
without permission. A completed draft still needs the owner’s review.
Native offline mode supports only the existing bounded fiction, literal
drafts and excerpts; it does not pretend to generate a long research report.
The background worker receives the explicit writing request and a frozen
presentation guide only, not private memories, live tools or chat history.
The result is a **draft**, not independent factual verification or a completed
action. It is delivered once on request, not automatically inserted into
saved history. Restart, forget, cancellation, provider selection changes,
or expiry discard it. Cancellation prevents delivery even if the running
local request still needs time to return. No new provider is downloaded
and the offline lock remains in force.

When a recorded task is blocked or a result lacks current independent
verification, `Task alternatives PLAN:STEP` (or
`What alternatives are there for the task TITLE?`) proposes bounded recovery
routes using existing prerequisites and current reviewer classifications.
It does not mark a task complete, execute a retry, or manufacture evidence.
Say `Emotional guidance protocol` to see how explicit feeling reports guide
communication without changing reasoning, identity, or permissions.

**Communication context:** explicit target and speech act can change the
tone without changing evidence or authority. A direct profane dismissal
can receive a blunt boundary; clear playful cues can receive banter.
Harsh criticism of a result asks for the failure and expected result,
while quoted insults are discussed as reported language. Fictional robot
satire and historical analogy are not automatically group-directed abuse;
explicit contempt against people by identity is not excused by a joke
marker. Mixed or uncertain targets ask for clarification. This bounded
local recognition is not a general intent, racism or sentiment detector.
Safety and credential protections take precedence. Recognized speech
distinction turns do not call a provider or enter saved conversation,
learning, memory or reward paths.

**Progressive recall:** after two unchanged unresolved checks, MOCHI can park
a bounded non-sensitive question rather than repeat an unsupported answer.
The first eligible observation is a bounded owner-wide demand record, not a
parked question or established fact; it can survive a restart so a later
matching demand can park it. Conversation eviction does not create one.
`Deferred recall` shows parked/ready demands, `Deferred history` shows the
recorded progress, and `Recheck deferred ID` checks current evidence.
Exact new reviewed information can reopen the relevant demand. An owner
teaching remains separate from established factual proof. `Discard deferred ID`
or `Discard report ID` removes an independent deferred record; forgetting a
conversation only releases its dialogue.

**Memory lifecycle:** `Memory lifecycle` shows owner-scoped counts of active
dialogue, reusable notes, reviewed references, dormant demands, rejected
decisions, superseded history, protected legacy records and ownership-only
receipts. `Memory route: TEXT` (or an exact memory, claim, deferred, report
or review ID) explains the suggested category without saving the candidate,
moving a record, opening a new session or calling a language model. Repeated
wording does not create independent proof. Protected legacy records remain
withheld by ID, and cannot crowd safe context out of retrieval; explicit
owner discard is separate from inspection. Neither command changes the facts
or authorizes a memory write.

**Source scrutiny:** `Scrutinize source N: claim` checks the saved source's
integrity, flags limited persuasive-language cues and compares the claim with
current local reviewed references. It does not decide truth by ideology,
popularity, tone, or duplicated reports. When evidence is missing, the
claim remains unverified. No automatic source download or knowledge
promotion takes place.

### Talking out loud

**Speaking (default Piper voice).** MOCHI Refined Clear Voice uses Piper Amy
Medium at 0.95× speed, without voice conversion. Close MOCHI and run
`MOCHI.bat --setup-piper` once while online (Linux: run
`python mochi_model/bootstrap.py --setup-piper` from the application directory).
This installs its pinned local assets (about 60 MiB of model files, plus
dependencies). Restart with `MOCHI.bat --offline` or disconnect after setup and
press **Voice preview**. **Read aloud** speaks replies automatically. Speech
never downloads models or substitutes another voice automatically. An upgraded
installation preserves an explicitly selected engine; choose **Restore approved
clear voice** to return to Piper without resetting unrelated settings.

**Listening (microphone input).** Separately, type `set up voice` while online
to install the Vosk speech recognizer and its English model (about 40 MB from
alphacephei.com). Press **Talk**, speak, and press **Stop**. Your speech is
turned into text on your own computer. This command does not install Piper.

The illustrated interface uses the actual local WAV playback clock and
amplitude envelope for open/closed mouth shapes, including pauses and stop;
it does not claim phoneme-perfect visemes. Live motion can still be turned
off. **Stop speaking** cancels playback.

**Optional original synthesizer.** Choose **Original synthesizer** for the
zero-download handmade oscillator. Its **Voice settings** adjust pitch,
formant depth, resonance, breathiness, vocal weight, expression, articulation
speed, glottal fry, brightness, upper-formant presence, syllable lilt, cycle
jitter and cycle shimmer. **Reset voice identity** restores the warm synthetic
alto starting profile (175 Hz). **Load voice profile** and **Save voice
profile** exchange local JSON tuning presets, optionally including one bounded
aggregate reference pulse without imported speech phrases or recordings. Old
settings-only profiles still load. See [the voice design](MOCHI%202.0/notes/FORMANT_VOICE.md).

**Optional OpenVoice conversion.** Run `MOCHI.bat --setup-openvoice` to install
the additional OpenVoice V2 converter (about 186 MiB of model files total,
plus dependencies).
Reference strength and conversion noise control the converted voice; start lower
if vowels sound rough. The references and weights stay on your computer during speech.
See [offline neural voice setup and pronunciation training](MOCHI%202.0/notes/OPENVOICE.md).

### Documents

Press **Add document** and pick a `.txt`, `.md`, `.csv`, `.docx` or `.pdf` file (type
`set up pdf` once for PDFs). Then ask about it. `Documents` lists them and
`Remove document 1` deletes MOCHI's copy. Answers in your own words need Ollama; without it,
MOCHI shows the closest passage. Only parts of a long document are read for each question.

### Saved conversations

Recent messages are saved as plain text in `data/sessions.json` on your computer, so MOCHI
remembers them after a restart. The Clear button, or `forget our conversation`, deletes
the current one.
Expect slow replies without a graphics card. Return to native mode with `Brain offline` (or start with `MOCHI_BRAIN=off`).


### Group 3 developer APIs: DAG orchestration and competency

The agent integration layer also exposes dependency-aware planning primitives. These are Python APIs for a host/runtime integration; they are not chat commands in the browser interface yet.

```python
from mochi.task_planning import AgentTaskPlanner
from mochi.orchestration import DAGTaskOrchestrator
from mochi.competency import SkillCompetencyTracker
from mochi.workspace import AgentWorkspace, AgentWorkspaceStore

workspace_store = AgentWorkspaceStore()\nworkspace = AgentWorkspace(workspace_store, "my-agent")
planner = AgentTaskPlanner(workspace)
engine = DAGTaskOrchestrator(planner)

plan = planner.create_plan("Prepare a release", [
    "Inspect changes", "Run tests", "Write release notes"
])
inspect, tests, notes = [step["step_id"] for step in plan["steps"]]
engine.set_dependencies(plan["plan_id"], {
    tests: [inspect],
    notes: [tests],
})

# Only dependency-ready work is returned.
ready = engine.ready_steps(plan["plan_id"])
engine.checkpoint(plan["plan_id"])
# After a restart, resume() preserves completed, in-progress and blocked tasks.
state = engine.resume(plan["plan_id"])

# Record measured outcomes only for a completed task with a passed
# independent result review. The ID is plan_id:step_id.
completed_step_id = "the-32-character-id-of-the-verified-step"
competency = SkillCompetencyTracker(workspace)
competency.record_outcome(
    "Release verification", task_id=f"{plan['plan_id']}:{completed_step_id}",
    success=True, evidence="All required tests passed.", verifier="operator",
)
print(competency.assess("Release verification"))
```

A task cannot be completed through the orchestrator without evidence. A blocked task remains blocked until a failure review explicitly authorizes retry. The orchestrator schedules tasks but does not execute arbitrary tools or grant permissions; consequential actions remain subject to the existing proposal and approval systems.

Task-scoped actions use the existing bounded executor rather than a second permission system. The current executor supports only `read_workspace_document`; this example shows the host-side bridge:

```python
from mochi.action_executor import BoundedActionExecutor, ExecutionApprovalStore
from mochi.action_proposals import ActionProposalStore
from mochi.plan_actions import PlanActionCoordinator

proposals = ActionProposalStore()
approvals = ExecutionApprovalStore()
executor = BoundedActionExecutor(proposals, workspace_store, approvals)
actions = PlanActionCoordinator(planner, proposals, approvals, executor)

# The task must already be started and in progress.
proposal = actions.propose(
    plan["plan_id"], task_id, "read_workspace_document",
    "Read the release checklist", "The task needs the current checklist.",
    ["workspace.read"], {"path": "release/checklist.md"},
)["proposal"]

# Host UI/operator calls approve only after reviewing the exact proposal.
approved = actions.approve(
    plan["plan_id"], task_id, proposal["proposal_id"],
    approved_scopes=["workspace.read"],
    reason="Reviewed the bounded workspace read.",
    operator_authorized=True,
)
receipt = actions.execute(plan["plan_id"], task_id, proposal["proposal_id"])
# The task remains in progress until independent task-level evidence is supplied.
planner.complete_task(
    plan["plan_id"], task_id,
    evidence="Checklist contents reviewed against the release criteria.",
)
```

The bridge links each proposal to one task, requires an operator-issued expiring approval, and delegates execution to the existing one-shot allowlisted executor. It does not execute shell commands, arbitrary code, external requests, or workspace mutations. Successful tool execution is not treated as proof that the overall task is complete.

### Specialist profiles and task assignment

Specialist profiles are operator-maintained capability descriptions. Their skill records are based on verified task outcomes, not self-declared expertise alone. Recommendations show skill coverage, success history, confidence and unverified skills.

```python
from mochi.specialists import SpecialistRegistry

specialists = SpecialistRegistry(workspace)
researcher = specialists.create(
    "Research specialist", "Source evaluation and synthesis",
    ["research", "source verification", "writing"],
    operator_authorized=True,
)

# Outcomes require a completed task with a passed independent result review.
specialists.record_outcome(
    researcher["specialist_id"], "research",
    task_id="research-task-001", success=True,
    evidence="Claims independently checked against primary sources.",
    verifier="operator", operator_authorized=True,
)

# Recommendations are advisory and do not assign or start work.
ranked = specialists.recommend(["research", "source verification"])
# Assignment requires a separate explicit operator decision.
specialists.assign_task(
    planner, plan["plan_id"], task_id, researcher["specialist_id"],
    ["research", "source verification"], operator_authorized=True,
)
```

A specialist profile does not grant tools or permissions. Only pending tasks can be assigned, every required skill must be declared by the specialist, and assignment history plus a competency snapshot are retained on the task. Disabled specialists are excluded from recommendations and cannot receive assignments.

### Advisory model routing

The host can supply the model profiles it has actually configured and ask MOCHI to recommend a capability tier for a task. This is a developer API, not an automatic runtime model switch or a browser chat command.

```python
from mochi.model_routing import ModelRoutingPolicy

routing = ModelRoutingPolicy(workspace, [
    {"model_id": "local", "provider": "local", "model": "mochi-tiny",
     "tier": "local", "capability": 1},
    {"model_id": "standard", "provider": "ollama", "model": "qwen-small",
     "tier": "standard", "capability": 2},
    {"model_id": "reasoning", "provider": "remote", "model": "reasoning-model",
     "tier": "reasoning", "capability": 4},
], specialist_registry=specialists)

decision = routing.route(
    task_id=task_id,
    task_summary="Review the release and identify regressions.",
    complexity="complex",
    risk="high",
    required_skills=["research", "source verification"],
    specialist_id=researcher["specialist_id"],
)
```

Capability levels are host-declared configuration, not benchmark claims or provider discovery. Complexity and risk establish a minimum capability floor; the policy selects the least-capable enabled configured profile that meets it. If no profile meets the floor, the result explicitly requests human review rather than inventing a model. Specialist context is checked against the specialist's enabled status and declared skills, then snapshotted with the routing decision.

An operator can record an override with `routing.override(decision_id, model_id, reason=..., operator_authorized=True)`; only enabled, configured profiles are eligible. Decisions and overrides are retained in the agent workspace. Routing never calls a provider, executes a task, grants tools, or changes action approvals. The existing local/Ollama/remote provider adapters remain separate.

### Operator-confirmed task model selection

Use `TaskModelCoordinator` to connect a recommendation to a real plan step. The planner and router must share the same agent workspace.

```python
from mochi.task_routing import TaskModelCoordinator

task_models = TaskModelCoordinator(planner, routing)
recommendation = task_models.recommend(
    plan["plan_id"], task_id,
    complexity="complex",
    risk="high",
    required_skills=["research", "source verification"],
    specialist_id=researcher["specialist_id"],
)

# A host UI presents the recommendation and rationale to the operator.
# Only after review does the operator confirm the current decision.
selection = task_models.confirm(
    plan["plan_id"], task_id,
    recommendation["decision"]["decision_id"],
    operator_authorized=True,
    reason="Reviewed task risk and selected model capability.",
)
```

Recommendations are linked to pending or in-progress tasks. If a task already has an operator-approved specialist assignment, routing uses that specialist and rejects a conflicting specialist ID. A newer recommendation supersedes an older one; only the current decision can be confirmed. Confirmation rechecks that the selected profile is still enabled and unchanged in the router's configured model list. Missing suitable models cannot be confirmed.

Confirmation records the model selection on the task but does not start the task, invoke a provider, grant tools, or change action approvals. Provider invocation and execution authorization remain separate host responsibilities.

### Governed single-provider task execution

A host can execute a task only after it has been started, a model recommendation has been explicitly confirmed, and an adapter has been explicitly registered for that model ID.

```python
from mochi.task_execution import TaskModelExecutor

# The mapping is supplied by the host. No discovery or fallback occurs.
executor = TaskModelExecutor(
    planner,
    routing,
    providers={"reasoning": configured_reasoning_adapter},
)

result = executor.execute(
    plan["plan_id"], task_id,
    system_prompt="You are MOCHI. Analyze carefully and state uncertainty.",
    task_input="Review the approved task materials.",
    operator_authorized=True,
)
```

The executor verifies the current task selection against routing history and the enabled model configuration, checks the adapter's model name, and invokes only that adapter. A successful response is retained as unverified model output; it does not complete the task. The operator or an independent verifier must review the result and provide completion evidence through the task planner.

Provider failures are recorded without storing raw exception text or secrets, and the task is blocked for review. There is no automatic retry or provider fallback. A retry requires an explicit failure review, a task restart, and `retry_failed=True`. If the host stops during a call and leaves an execution marked `running`, an operator must explicitly recover it with `recover_interrupted(..., operator_authorized=True, reason=...)` before a reviewed retry.

The executor invokes no tools and does not alter action approvals. The provider receives a bounded task context and operator input; its output remains untrusted until independently checked.

### Independent result verification and competency gates

Provider responses are retained as unverified model output. A model-backed task cannot be completed through either the planner or DAG completion API until a reviewer records a passed verification against the task's latest successful execution.

```python
from mochi.task_verification import TaskResultVerifier

from mochi.operator_key_registry import OperatorKeyRegistry
from mochi.signed_reviewer_auth import SignedReviewerAuthenticator

# The root public key is pinned by the host. The signed registry grants the
# reviewer the narrow "task.result.review" permission.
verified_registry = OperatorKeyRegistry(
    root_public_key=pinned_operator_root_public_key,
).verify(operator_registry_payload, operator_registry_signature)
reviewer_auth = SignedReviewerAuthenticator(
    workspace,
    registry=verified_registry,
    attestations={"release-reviewer": current_reviewer_attestation},
)
verifier = TaskResultVerifier(
    planner,
    reviewer_authenticator=reviewer_auth.authenticate_reviewer,
)
# evidence is a registered snapshot returned by EvidenceAcquirer.acquire(...).
review = verifier.review(
    plan["plan_id"], task_id, execution["execution"]["execution_id"],
    reviewer_id="release-reviewer",
    reviewer_type="human",
    criteria=[
        {
            "criterion": "Each reported finding is supported by source evidence",
            "status": "verified",
            "evidence": "Compared each finding with the cited primary sources.",
            "evidence_refs": [evidence["evidence_id"]],
        },
        {
            "criterion": "The test result is accurate",
            "status": "verified",
            "evidence": "The referenced CI run completed successfully.",
            "evidence_refs": [evidence["evidence_id"]],
        },
    ],
    claims=[
        {
            "claim": "All three findings are supported",
            "classification": "verified",
            "evidence": "Independent source comparison completed.",
            "evidence_refs": [evidence["evidence_id"]],
        },
    ],
    operator_authorized=True,
)

if review["status"] == "passed":
    verifier.complete_task(plan["plan_id"], task_id)
    verifier.record_skill_outcome(
        "source verification", plan["plan_id"], task_id,
        success=True,
        evidence="Independent sources support each required finding.",
    )
```

Each criterion is classified as verified, not verified, or not applicable, with an evidence note. Each model claim is separately classified as verified, unverified, or contradicted. Unverified or contradicted claims, or unmet criteria, prevent a pass; contradicted claims remain explicitly visible rather than being treated as facts. The reviewer must be distinct from the producing model/provider, and recording a review requires operator authorization.

Reviews and their evidence notes are retained on the task. A later review can supersede a not-passed review after additional evidence is gathered. Completion checks that the passed review refers to the latest successful model execution. Skill and specialist competency records now require a completed task with a passed independent review; arbitrary task labels and model assertions do not count as demonstrated competency.

This is an auditable governance record, not an automatic truth oracle: the system records who reviewed which criteria and evidence, but does not independently establish that a reviewer or cited source is truthful. Human review quality and evidence authenticity remain responsibilities of the host/operator.


### Registered evidence and reviewer provenance

Task reviews now require every criterion and model-claim classification to cite one or
more registered evidence snapshots. The host is responsible for retrieving source material;
`EvidenceStore.capture` records the exact supplied text, source URI/type, capture identity,
UTC capture time and SHA-256 digest. Resolving a reference re-hashes its content, and both
task completion and later competency checks revalidate the referenced snapshots. Altered or
missing evidence therefore blocks completion/competency. This is tamper detection within the
workspace record, not a cryptographic signature over the entire workspace or proof that a
source is truthful.

Reviewer identities must first be registered through `ReviewerRegistry` with explicit
operator authorization. Reviews retain the registry provenance and still reject a reviewer
whose ID matches the producing model or provider. Registration is an operator-maintained
identity declaration, not cryptographic authentication or proof of reviewer competence.

```python
from mochi.evidence_store import EvidenceStore
from mochi.reviewer_registry import ReviewerRegistry
from mochi.task_verification import TaskResultVerifier

evidence_store = EvidenceStore(workspace)
snapshot = evidence_store.capture(
    content=host_retrieved_source_text,
    source_uri="https://example.org/release-checklist",
    source_type="web_page",
    captured_by="approved-source-resolver",
    operator_authorized=True,
)

reviewers = ReviewerRegistry(workspace)
reviewers.register(
    "release-reviewer", "human",
    registered_by="operator",
    operator_authorized=True,
)

verifier = TaskResultVerifier(
    planner,
    reviewer_authenticator=reviewer_auth.authenticate_reviewer,
)
review = verifier.review(
    plan["plan_id"], task_id, execution_id,
    reviewer_id="release-reviewer",
    reviewer_type="human",
    criteria=[{
        "criterion": "Release checklist requirement is satisfied",
        "status": "verified",
        "evidence": "Compared the implementation with the captured checklist.",
        "evidence_refs": [snapshot["evidence_id"]],
    }],
    claims=[{
        "claim": "The release requirement is satisfied",
        "classification": "verified",
        "evidence": "The captured source and implementation agree.",
        "evidence_refs": [snapshot["evidence_id"]],
    }],
    operator_authorized=True,
)
```

The evidence store does not fetch URLs, execute checks, or decide source trust. A host-side
resolver or test runner must acquire the content and pass the result into the store. A URL
is provenance metadata; the captured content and digest are what the review actually binds to.


### Host evidence acquisition and final verification gates

`EvidenceAcquirer` is the explicit boundary between Mochi and host-provided source
connectors. The host injects a small registry of approved resolver callables (for example,
a web/document connector). Acquisition requires operator authorization, invokes only the
named configured resolver, validates the returned record, and stores the exact source content
through `EvidenceStore`. The result remains marked `source_trust: unverified`; a successful
fetch is not proof that a source is authoritative or that its contents support a claim.

```python
from mochi.evidence_acquisition import EvidenceAcquirer, public_https_resolver

# Uses Mochi's existing SSRF-hardened public HTTPS text fetcher.
# A host may inject another explicitly approved document resolver.
acquirer = EvidenceAcquirer(
    workspace, {"public-https": public_https_resolver()},
)
evidence = acquirer.acquire(
    "public-https",
    "https://example.org/release-checklist",
    operator_authorized=True,
)
# Use evidence["evidence_id"] in each review criterion/claim evidence_refs list.
```

Task completion now rechecks the exact model-response digest against the successful
execution ledger, revalidates reviewer registration and the host-authenticated reviewer
attestation, and re-resolves every cited evidence snapshot. Reviewer registrations can be
revoked by an authorized operator; a revoked reviewer cannot validate a task completion. A contradicted model claim prevents a passing review; it remains visible in the
review record for reporting. Direct completion through the planner applies the same checks.

The end-to-end Group 3 acceptance test covers accepted-objective handoff, task dependencies,
specialist assignment, operator-confirmed model routing, a bounded workspace read through the
approved action bridge, model execution, host-resolver evidence acquisition,
independent review, competency recording, checkpoint/restart/resume, and an interrupted
provider invocation that is marked interrupted and blocked for operator review without an
automatic duplicate execution.

The acceptance test uses a deterministic test resolver and fake model adapters. It proves
the orchestration and governance contract, not live third-party source connectivity or
production reviewer authentication. A deployed host must supply real authenticated
reviewer identity and approved evidence resolver implementations before those integrations
can be considered production-verified.


### Interrupted execution retry and objective completion reports

An interrupted provider call is first marked `interrupted` and the task is blocked.
An operator must explicitly review the failure with `operator_authorized=True` and
`retry=True`. Only then may the host restart the task and call
`TaskModelExecutor.execute(..., retry_interrupted=True)`. The retry is linked to the
interrupted execution ID. No automatic replay or fallback occurs.

Once every task is completed, `ObjectiveCompletionReporter` can produce a persisted,
content-hashed summary. Model-backed tasks are revalidated through the same reviewer,
evidence, and exact-output checks before they appear as completed in the report.

```python
from mochi.task_reporting import ObjectiveCompletionReporter

reporter = ObjectiveCompletionReporter(workspace)
report = reporter.generate(
    plan_id,
    operator_authorized=True,
)
report_check = reporter.verify(plan_id)
# report_check["valid"] confirms the digest and current plan linkage.
# The report includes completed tasks, recorded outcomes, verification IDs,
# reviewer IDs, and evidence reference IDs; it omits the full evidence content.
```

The Group 3 acceptance test now includes a simulated interruption, an operator-approved
retry, independent verification of the retried result, completion of the dependent task,
and generation of the final objective report.


### Accepted objective to plan linkage

`ObjectivePlanCoordinator` bridges the subject agent's accepted persistent objective to
the task planner. It refuses to create a plan when no objective has been accepted or when
the objective capability belongs to another agent. The plan records the accepted proposal ID,
objective version, and objective-text digest; completion reports retain that provenance.

```python
from mochi.objectives import AgentObjectiveAccess, ObjectiveStore
from mochi.objective_planning import ObjectivePlanCoordinator

objective_access = AgentObjectiveAccess(objective_store, agent_id)
proposal = objective_access.propose(
    "Prepare an evidence-backed release assessment",
    rationale="Deliver a sourced and independently reviewed result.",
)
accepted = objective_access.decide(
    proposal["proposal_id"], accept=True,
    note="The subject agent accepts this objective.",
)
plan = ObjectivePlanCoordinator(objective_access, planner).create_plan(
    ["Acquire source evidence", "Prepare and verify the assessment"],
    rationale="Break the accepted objective into dependent tasks.",
)
```

The Group 3 acceptance test now begins with this accepted-objective handoff and finishes
with a content-hashed report that can be independently checked against the completed plan.


### Group 1: identity, personality, governance, and private state

The runtime now supports an authoritative, model-independent identity substrate and consent-aware memory boundaries:

- `mochi.identity_substrate.IdentitySubstrate` stores Mochi's identity and revision history independently of any model adapter. `MochiRuntime` can be configured with this substrate; on restart it restores the configured identity agent from the encrypted substrate if the legacy registry was changed. Every model dispatch receives the immutable core principles, their pinned version and SHA-256 digest, and the current identity version. The module refuses to load if the principle text changes without an explicit version/digest update. Model suggestions remain proposals until the runtime records an operator-reviewed decision.
- `mochi.personality.AffectRegulator` maps explicit host context signals to expressive guidance. `MochiApplication.chat(..., expression_context=...)` can supply these signals; it does not use sentiment scores, infer a user's emotional state, or alter reasoning, identity, permissions, or safety policy.
- `mochi.consent.GovernancePolicy` is deny-by-default and maps known actions to scopes. `ConsentLedger` records encrypted, subject/action/purpose-bound consent with expiry, one-time use, and revocation.
- `MochiApplication.chat` accepts separate `memory_consent_id` and `memory_write_consent_id` values. When a consent ledger is configured, private memory is not added to conversation context without a valid read grant. Model-facing memory capabilities enforce read/write scopes independently. `MochiApplication.remember` requires a valid write grant.
- `mochi.encrypted_state.EncryptedStateStore` encrypts and authenticates JSON state with Fernet. The host supplies the primary key and may supply a separately protected recovery key; neither is stored beside the ciphertext. It supports recovery and rekeying without exporting plaintext.

Example host setup:

```python
from pathlib import Path
from cryptography.fernet import Fernet
from mochi.core import MochiRuntime, MemoryStore
from mochi.identity_substrate import IdentitySubstrate
from mochi.encrypted_state import EncryptedStateStore
from mochi.consent import ConsentLedger, GovernancePolicy

# Load both keys from separate protected host secret storage.
primary_key = load_primary_key()
recovery_key = load_recovery_key()
identity = IdentitySubstrate(
    EncryptedStateStore(
        Path("private/mochi-identity.enc"), primary_key,
        recovery_key=recovery_key,
    ),
    "mochi",
)
identity.initialize(
    {"name": "Mochi", "personality": ["curious", "warm"]},
    operator_authorized=True,
)
consent = ConsentLedger(
    EncryptedStateStore(Path("private/consent.enc"), primary_key),
    GovernancePolicy(),
)
runtime = MochiRuntime(
    memory=MemoryStore(Path("private/memory.json")),
    identity_substrate=identity,
    identity_agent_id="mochi",
    consent_ledger=consent,
)
```

For memory access, create a grant through `runtime.grant_consent(...)`, bound to the exact subject, action, and purpose. The application exports `MEMORY_READ_PURPOSE` and `MEMORY_WRITE_PURPOSE` constants for those exact purposes. Without a read grant, conversation memory is omitted; without a write grant, durable memory writes are denied. One-time read consent authorizes the current host-side context retrieval only; persistent read consent may also authorize model-facing read tools for that turn. Model-facing memory capabilities enforce read/write scopes, while the application chat path currently passes only the read scope; durable writes use `MochiApplication.remember(..., consent_id=...)`. Accepting an action proposal requires a separate `external.action` grant bound to `action_proposal_consent_purpose(proposal_id)`; acceptance only moves the proposal to follow-up review and never executes it. `runtime.revoke_consent(...)` records revocation in the audit chain.

The CLI `build_runtime()` enables full persistent-state encryption when six distinct host-managed Fernet keys are supplied through `MOCHI_IDENTITY_STATE_KEY`, `MOCHI_IDENTITY_RECOVERY_KEY`, `MOCHI_CONSENT_STATE_KEY`, `MOCHI_CONSENT_RECOVERY_KEY`, `MOCHI_RUNTIME_STATE_KEY`, and `MOCHI_RUNTIME_RECOVERY_KEY` (URL-safe base64). Partial key pairs fail closed; keys are never generated or written into the repository. Existing plaintext JSON state requires explicit review and `MOCHI_RUNTIME_STATE_BOOTSTRAP_APPROVED=I_REVIEWED_MOCHI_STATE` before migration. An existing plaintext approval database additionally requires `MOCHI_APPROVAL_DB_BOOTSTRAP_APPROVED=I_REVIEWED_MOCHI_APPROVAL_DB`; the migration verifies lesson, decision, and consumed-approval row counts before removing the plaintext database. An existing identity registry additionally requires `MOCHI_IDENTITY_BOOTSTRAP_APPROVED=I_REVIEWED_MOCHI_IDENTITY`; only its approved seal and revision history are eligible for import. Unreadable or unresolved identity proposals stop migration rather than being silently trusted or discarded. Without keys, `build_runtime()` remains available for legacy inspection and local demos. `build_supervisor()` refuses persistent host startup unless all six keys and a valid signed `runtime.start` operator session are configured.

In persistent mode, JSON-backed runtime data beneath the configured data directory is Fernet-encrypted at rest, including conversation sessions, memory, audit records, identity compatibility files, consent, objectives, task/workspace manifests, knowledge/review ledgers, and rehabilitation metadata. The approval SQLite ledger runs in memory and is persisted only as authenticated encrypted database bytes. Private-state snapshots use their separate encryption key. Rehabilitation source and candidate worktree files remain ordinary host-controlled files; place those workspaces on an encrypted host volume if they contain sensitive source material. Recovery requires separately protected recovery keys. The host remains responsible for key lifecycle and independent backups; there is no automatic OS keychain integration, and GitHub Actions cache storage is a convenience for scheduled continuity, not a durable backup guarantee.

Persistent scheduled wakes now reuse the same encrypted identity, consent, runtime-state, and memory stores with the authoritative `mochi` identity agent. The scheduled workflow restores and saves the encrypted data directory, and it requires a fresh, one-use `agent.manage` attestation for each wake. Configure the workflow secrets for the model endpoint, all six Fernet keys, the separate private-state snapshot key and key ID, the offline operator root public key, the root-signed operator registry and signature, the operator ID, and the matching Ed25519 signing private key. The workflow helper creates a short-lived signed attestation at run time; its nonce is recorded in the encrypted operator nonce ledger.

Operator sessions are permission-scoped Ed25519 attestations verified against an offline-root-signed registry. Each challenge nonce is one-use, persisted encrypted, and accepted only within a five-minute clock window. Persistent host startup requires `runtime.start`; core agent lifecycle operations require `agent.manage`; identity, consent, action-proposal, and lesson review require their corresponding scoped permissions. The runtime and backing identity/consent/action stores reject boolean-only authorization in strict persistent-host mode. Legacy boolean gates remain only for non-strict local/demo compatibility and are not treated as cryptographic proof.

The integration tests cover identity tamper recovery, provider/model replacement, consent boundaries, signed-session scope and replay protection, encrypted JSON and SQLite persistence, conversation-session restoration, and cross-wake identity continuity. External operator key custody, backup policy, and encryption of rehabilitation source/candidate worktree files remain host deployment responsibilities.

### In-house bilingual experiment and optional offline Latin reference

The existing English dictionary is unchanged. Explicit **Translate to Latin:**
and **Translate to English:** requests use a small house-authored grammar with
present-tense agreement; **Latin help** explains the boundary. Unsupported
translations abstain. These routes are read-only and never save lessons,
execute commands or give model output knowledge authority.

The separate, randomly initialized 51,794-parameter bilingual candidate
(`MOCHI 2.0/tools/train_bilingual_candidate.py`) was trained on 5,992 original
controlled sentence pairs in both directions. Its frozen semantic-combination
holdout was 1,688/1,688 exact under raw greedy decoding. All number variants
and directions of a semantic triple stay together in one split. This measures
controlled translation only, not conversational fluency. It is not a default
checkpoint and does not replace the stable native brain.

Optional reference: **Lewis & Short, A Latin Dictionary** (Oxford, 1879), the
Perseus Digital Library machine-readable transcription, CC BY-SA 4.0.
Install the separately distributed verified pack
`MOCHI-Latin-Lewis-Short.sqlite3.xz` under the local application
`data/reference/` directory. The pack holds 51,645 entries. Try
`Latin dictionary: puella`, `Latin dictionary: puellam`, or
`Latin dictionary: liber` (multiple senses retained). It validates the
pack/database hashes, supports direct headwords and only the grammar's
explicit inflection mappings, and returns bounded, attributed excerpts.
Missing, modified or unsupported material does not trigger a download or
invented definition. No reference text is used in the bilingual trainer.
Source: [Perseus Digital Library](https://github.com/PerseusDL/lexica/blob/master/CTS_XML_TEI/perseus/pdllex/lat/ls/lat.ls.perseus-eng2.xml),
with funding from the National Endowment for the Humanities.
[License](https://creativecommons.org/licenses/by-sa/4.0/).

The reference pack is optional and stored under user data so an application
update does not erase it. For other books, use the existing reference
ingestion and review workflow: record provenance, preserve versions, admit
specific reviewed claims, and keep conflicting evidence separate. Source
framing warnings, exact claim checks and deferred recall feed the reviewed
Infinity Chess route; reference frequency or repeated wording is not proof,
and a language or dictionary answer never writes itself into the ledger.

The prepared private Windows x64 kit supplies a pinned Python 3.13 CPU
wheelhouse, the Latin reference and approved local Piper/Vosk assets.
The existing MOCHI.bat automatically detects the kit and starts offline.
See [release and offline installation instructions](RELEASING.md). The
public signed updater and the personal-use kit are separate.

Infinity Chess now also supports bounded phrase segmentation and a
house-authored probabilistic sequence ranking inspired by birdsong analysis.
The candidate matcher interprets selected paraphrases, narrow cue typos,
passive-voice role analogies, nested named objects and explicit same-session
containment follow-ups, then reruns the existing evidence/logic checks.
Scores are not truth or permission; user feedback can reprioritize routes
but cannot bypass a check. See the Infinity Chess notes for examples.

### Shared internal response review

The native fallback and explicitly selected local Ollama route share the
same local meaning/progression and evidence challenge. The native route
can inspect bounded reviewed claim rows even when no optional model is
selected; strict consent restrictions remain unchanged. The reviewer
uses the turn's already-composed context, never new retrieval or tools.
An optional model may reconsider a challenged reply once; the revised
reply is challenged again before reaching history. A native response
that fails a check abstains rather than repeating an identical inference.
No rejected draft is promoted to memory. Matching a reviewed claim or
passing this narrow checker is not proof of factual correctness. This
is an internal review role, not a second independently trained LLM.

In production chat, the host ranks reviewed claims by current question
relevance (including same-session progress follow-ups) before selecting at
most ten within the existing teaching-context budget. Complete statements
are sent as reference data. Very long source URLs need not occupy the
response prompt: their original identifiers remain in a turn-scoped,
immutable reviewer snapshot. Neither unrelated recent claims, clipping a
URL, nor a provider's own answer can create evidence. The reviewer does
not fetch new material; consent-restricted hosts receive no such snapshot.
Selection is bounded lexical relevance rather than exhaustive semantic
verification or a truth guarantee.

### Local request and private-chat hardening

The local UI and compatibility page do not retry writes or deletions in a
different conversation. A conversation erase discards active state and
reads the saved store back before claiming deletion; if storage fails,
the browser retains only the session identifier needed to retry. A
separate total header deadline protects the serialized local HTTP lane
from indefinitely trickled headers; malformed request targets are
rejected before dispatch.

Ordinary chat describes the purpose of its internal review and
rehabilitation functions without exposing implementation or hidden
instructions. Detected credential values are withheld before ordinary
chat/model dispatch and cloud consultation. Explicitly approved personal
notes are still owner-controlled; detected sensitive conversation turns
are not automatically retained in dialogue or lesson proposals.
Credential and introspection detection is bounded and lexical, not a
complete secret scanner or substitute for access control. Authorized
owner review and maintenance remain available through explicit operator
commands. Local plaintext state and external/provider approval boundaries
are unchanged.

Active conversation eviction or explicit forgetting releases dialogue, not
the agent's identity binding. A bounded local receipt table stores only a
SHA-256 session identifier and its owning agent ID; a reused or restarted
session cannot change owners. Existing active sessions are migrated into
that table. If a receipt cannot be saved, a new session cannot dispatch;
a damaged table requires owner recovery rather than being discarded.
Receipts are not conversation contents, and backups may still contain
earlier copies. The developer-only boundary pressure harness can exercise
randomized malformed requests, simulated credential disclosures,
introspection demands and cross-owner session attempts:

```sh
cd "MOCHI 2.0"
python -m tools.local_boundary_pressure --rounds 100 350 1000 10000 --output boundary-results.json
```

The harness is disposable, loopback-only, blocks network providers, and
uses invented canaries. It is not proof against arbitrary prompt attacks
or another process with unrestricted access to the user's computer.

The fallback browser and extension now wait for the backend's protected-
exchange decision before retaining text locally or enabling a save action.
A failed request cannot leave its prompt in a browser-side transcript copy.
The primary UI keeps the exact conversation identifier on failed deletion
so that the owner can retry, without restoring the visible old dialogue.

### Local operational observations

Type `runtime metrics` in normal chat to read foreground-chat counters since
boot: request times, backend CPU delta and peak working memory, optional local
provider attempts/review attempts and actual provider-reported token counts.
Private turns are excluded; absent usage is counted as missing, never invented.
These bounded RAM-only observations exclude background workers, browser and
separate provider process memory. They do not affect trust, learning, routing
or approvals and are never transmitted.

In the local operator panel, `Lab diagnostics LAB-ID` displays compact
classification counts, first output-line numbers and the hash of existing
captured validation output. The untrusted raw lines are never sent to the
reviewer or added to memory by this command. The original report remains only
in its pre-existing local workspace until its approved disposal. Marker
counts are not proof of a test pass, and the command cannot run or approve code.
