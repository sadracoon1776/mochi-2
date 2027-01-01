# Final quality-of-life verification candidate

Previous lab revision: `e63869e393f4de2559324041aded669c5071894f`. Hosted Ubuntu Python ran 1,974 tests with two errors and three platform skips. Both errors came from legacy projection fixtures assuming the new pinned classics member was a loose file; both fixtures now verify the actual companion archive/member and preserve the earlier URL-free projections. No duplicate source files were created.

## Reproduced and corrected

- Academy next-part now binds to the selected pack, not whatever reader happened to be active. A mismatch asks the reader to open the selected pack; no silent navigation. Re-enabling a pack refreshes its canonical catalog row and preserves selection. Failed catalog requests can be retried without reopening. Unsent chat drafts are preserved.
- Offline source search withholds credential-bearing or malformed metadata, rejects malformed explicit pagination rather than silently searching it literally, and validates eligible pack rows before yielding any partial result from a malformed entry.
- Runtime export requires native checkpoint metadata, verifies the prepared corpus hash and records actual current training-source editions with explicit manifest-match status. Owner-edited source files and weights remain protected by signed updater rules.
- Independent delivery verification compares every intended exported source file and generated original archive to the pinned Git tree and checks manifest hashes, missing/extra/duplicate entries and release identifiers. CI uses the exact proposed checkout, creates the source runtime ZIP and independently verifies it before retaining the artifact.
- Synthetic unary proof certificates are checked edge-by-edge against independently parsed premises as well as truth-table outcomes.

## Evidence obtained before exact final platform run

- Integrated focused run: 85 test invocations passed (projection, library search, passage translation, bundled navigation, exporter, delivery manifest, unary proofs).
- Actual Chromium integrated Academy/Settings/Readiness edge workflow and actual book/document passage workflow passed; connector roster and install dialogs remain controlled fixtures, not live Ollama/Piper installer runs.
- Prior extracted Linux runtime audit: real local signature rejection/verification, exact restoration of missing reference files, preservation of customized owner/training data, native offline launch, three classics opened, relaunch and shutdown. Dependencies were preprepared; no real Windows install or download claimed.
- Prior all six CI jobs passed on `f50d320`. New capability/library features require their own exact-head gate. The browser audit records observed control keys, distinguishes trusted and scripted activations and identifies uncovered states; it does not claim every click verified a real-world adapter.

## Release blockers

Do not promote on any failing or incomplete required platform/backend/packaging gate. Real clean Windows first-launch profile, actual desktop link creation, real installed speech/optional model and independent conversational language review remain separate acceptance checks. Sumerian remains a selected sourced lexical interpretation aid, not unrestricted translation. Preserve user memories, original books, model weights, identity and permissions. CPU Unlocker is an independent experimental branch and is not part of this release candidate.
