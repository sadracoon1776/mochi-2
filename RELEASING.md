# Signed MOCHI updates

MOCHI now looks for two assets attached to the latest stable GitHub release:
`mochi-update.zip` and `mochi-update.zip.sig`. The generated GitHub source ZIP and the
`main` branch are **not** update sources. If there is no trusted local key, no signed
release, a missing verifier, a bad signature, or a failed archive check, MOCHI keeps
running the installed version. `--yes` only skips the install prompt; it never skips verification.

## Experimental lab promotion gate

Keep changes on the existing mochi-lab branch until the exact candidate commit
passes the Windows and Linux Python suites, Chromium operator workflows, restricted
rehabilitation, and the lab backend proof/chat regression job. The backend gate
runs the pinned matched reasoning comparisons, frozen conversation scorecard,
and 1,250 synthetic HTTP chat stress turns; it retains JSON evidence for review.
Warm CPU timings are reported on matched inputs, not enforced as a brittle cloud
runner timing threshold. Run it locally from MOCHI 2.0 using:

    python tools/lab_release_gate.py --output lab-results

The browser fixtures exercise navigation, tools, connection state, translator,
mocked installers, safety confirmations, and responsive/resource behavior. They
are not proof of real Windows installation, physical microphone or GPU behavior,
or fluent multilingual output. Record those as separate acceptance checks;
never call an unavailable or lexical-only language a fluent translator.

If any check fails, retain the last stable main and inspect the failure before
retrying. Promote only the exact reviewed candidate after all required checks
pass, then follow the signed release procedure below. No test job promotes or
publishes a release automatically. A main-branch update alone does not install
software on a user's machine.

## Repository owner: establish the signing key once

From the repository root, using a Python interpreter with the requirements installed:

```text
python tools/sign_update.py keygen ../mochi-release.private.pem ../mochi-release-public.pem
```

This creates an encrypted private key and a public key and displays the SHA-256 fingerprint
of the public PEM. Use a strong passphrase, restrict access to the private key, and keep
an offline backup. Do not commit, upload, disclose, or copy the private key or passphrase
to a client installation. Do not generate a new key for each release.

Distribute the **public** PEM and its fingerprint through an independently trusted channel.
Clients must verify the fingerprint against that trusted channel before copying the PEM
to `MOCHI 2.0/.mochi-update-public-key.pem`. A file from the same untrusted download is
not independent verification. The updater will not download a key, install a key from
a ZIP, or rotate its trust anchor automatically.

## Publish a signed release

1. Review and test a specific commit. Create a version tag on that tested commit.
2. At the repository root, export that tag (replace `v2.0.1` with the actual tag):

   ```text
   python tools/export_runtime.py --ref v2.0.1 --output mochi-update.zip
   python tools/verify_runtime_delivery.py mochi-update.zip --ref v2.0.1
   python tools/sign_update.py sign ../mochi-release.private.pem mochi-update.zip
   ```

3. Create a **draft** GitHub release for that tag and attach both generated files, without
   modifying either. Review the release and publish it as the latest stable release.
   Never serve the private key. Keep the release assets immutable after publication.

The canonical runtime export includes the generated pinned original-book archives,
which a plain GitHub source ZIP or `git archive` does not assemble.

The detached signature is 64 raw bytes: Ed25519 over
`b"MOCHI 2.0 signed update archive v1\0" + SHA256(archive_bytes).digest()`.
It authenticates the entire ZIP before decompression. The ZIP still goes through the
existing path allowlist, archive checks, backup and rollback. The OpenVoice
converter runtime modules and license are installed within the app; the named default
reference clips are installed only if absent (existing owner audio is never replaced).
Optional model weights are not included. The trusted key file
is not an allowed update path.

## Client migration / first run

Install the new verifier from a trusted checkout or manually verified package once;
an old unsigned updater cannot establish a secure trust root on its own. If you have
not provisioned a verified public key, updates remain disabled. Normal launches are local-first and do not contact update servers. Run `UPDATE.bat` or `MOCHI.bat --update` explicitly; an existing isolated environment is used when present. On a fresh machine install dependencies before checking updates.

## Offline release installation and language-data migration

The new updater accepts a locally supplied signed archive using its existing
trusted public key. No network is contacted on this path:

```text
UPDATE.bat --archive "D:\MOCHI-releases\mochi-update.zip"
```

The adjacent `mochi-update.zip.sig` is required; use `--signature PATH`
if it has a different name. The same signature, archive validation, approval,
backup, rollback and path restrictions apply as for an online update.

The former signed updater did not permit the 13 WordNet and two CMUdict
binary parts. If upgrading an installation using that older verifier,
run its signed update once to install the new updater, then run the update
again against the same reviewed release **before** launching MOCHI. The
second pass recognizes the exact bundled language files. From the new
updater onward, a local signed archive is sufficient. Do not copy private
memory, model weights, or trust keys into the archive; those paths remain
protected. A fresh trusted checkout already includes all language parts.

A disposable migration using an ephemeral Ed25519 key verified both passes,
all 15 binary parts, dictionary lookup and handmade speech synthesis, while
preserving synthetic owner memory and an existing local checkpoint. This
does not publish a release or prove installation on every Windows machine.

## One launcher: complete setup and local model

For a trusted GitHub checkout, run `MOCHI.bat --setup-all` once online to
prepare the approved Piper/Vosk voice stack and optional local starter model.
Then run `MOCHI.bat --local-ollama` for an offline-locked local-provider
session (or `MOCHI.bat --offline` for strictly native inference).
MOCHI-owned Ollama binds loopback and runs with cloud disabled; an already
running local service remains operator-owned and should be configured with
`OLLAMA_NO_CLOUD=1`. No public release or model checkpoint is silently
downloaded or replaced on ordinary launches. The separate updater still
requires a trusted signature.

## Prepare a fresh offline installation

Python and the CPU dependency wheels for the target OS, Python version and
architecture must be available before disconnecting. On a matching connected
machine, prepare a local folder from the trusted package indexes:

```text
python -m pip download --only-binary=:all: --dest wheels --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple "torch>=2.6,<3.0" -r "MOCHI 2.0/requirements.txt"
```

Copy that folder and the verified MOCHI checkout to the offline machine. From
the app directory, run:

```text
MOCHI.bat --wheelhouse "D:\MOCHI-releases\wheels"
```

On Linux use `python mochi_model/bootstrap.py --wheelhouse /path/to/wheels`.
This creates the isolated environment, installs only local binary wheels
with no package index, and enables the offline provider lock. Incomplete
or incompatible wheelhouses fail closed instead of attempting a download.
The native model and the explicit alternate handmade synthesizer are bundled.
The default speech engine is the approved local Piper Amy Medium profile
(MOCHI Refined Clear Voice 1.0, 0.95×, no conversion). On an online machine,
run `MOCHI.bat --setup-piper` once; this installs only the pinned Piper
assets/dependencies. Then use `MOCHI.bat --offline`. The default never
silently downloads models or switches to a different engine. A prepared
offline installation needs the compatible Piper packages installed separately
(the base wheelhouse command does not install optional Piper merely because a
wheel is present) and three verified files in `MOCHI 2.0/data/voice/openvoice/` (the ONNX model, JSON configuration
and PIPER_MODEL_CARD). An existing installation retains those files; the
source/update ZIP does not replace them. Offline speech recognition assets
must also be prepared separately. Linux and Windows wheels are not
interchangeable.

The Piper model repository declares MIT for its model files, but the Amy
model card points to Mimic 3 without a documented per-dataset license.
The Piper maintainer's commercial-use guidance flags Amy's dataset license
as undocumented. Keep the pinned model as a separately obtained personal
installation asset; do not imply unrestricted redistribution of its
training recordings or bundle it in a public release without establishing
the relevant rights. See https://huggingface.co/rhasspy/piper-voices/blob/b35e8d70c72a6e090b48d2886a80bce91d8a9593/en/en_US/amy/medium/MODEL_CARD
and https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md .

**Current limits:** this protocol authenticates archives but does not yet enforce
monotonic release versions or expiration. An older correctly signed archive can still
verify if served as latest. Key rotation/revocation requires a separately verified
manual trust-anchor replacement. The signing key is not provisioned by the repository.

## Personal Windows x64 offline installation kit

The reviewed kit targets **64-bit CPython 3.13 on Windows**, with CPU
PyTorch 2.9.0, cryptography, Piper 1.9.3, Vosk 0.3.45 and the pinned
Lewis & Short reference. The exact wheel and asset hashes are embedded in
`MOCHI 2.0/mochi_model/offline_install_manifest.json`. A kit assembled
from a different set of wheels must be separately reviewed and pinned,
not silently substituted. The local bundle installer fails closed for
missing or changed files and refuses to overwrite different personal
voice/reference files. It calls pip with no index and required hashes.

The privately prepared ZIP includes the official Python 3.13.16 and
Microsoft Visual C++ runtime installers as optional prerequisites.
Install them if necessary, verifying their publisher signatures first.
Extract the kit to a local NTFS folder and run the existing `MOCHI.bat`
with no arguments. It detects `offline-kit/requirements.lock` and uses
`--offline-kit`; it starts offline-locked, verifies the payload, installs
the 30 wheels into its isolated venv and prepares the pinned language and
speech assets. The visible setup exits successfully after the native background
worker's readiness handshake; use the interface Quit control or
`MOCHI.bat --stop-background` before applying a signed update. Existing
foreground `MOCHI.bat --offline` and opt-in local Ollama modes remain
available. If the folder already has an incompatible venv, use a clean
installation directory rather than deleting any personal data.

To reproduce the private package from a prepared payload:

```sh
python tools/export_runtime.py --ref main --output mochi-runtime.zip
python tools/build_offline_kit.py --source mochi-runtime.zip --kit /path/to/verified-kit --output mochi-windows-offline.zip
```

The private kit is not a public redistribution of the Amy speech model.
The **public signed updater** remains a separate app-only archive with
no wheelhouse, prerequisite EXEs, optional speech models, personal data
or private key. The source package produced by `export_runtime.py` is
an unsigned archive until the owner signs its exact bytes; it can be
named `mochi-update.zip` and signed with the existing owner-operated
`tools/sign_update.py` command after testing. An ephemeral test key is
never the release trust anchor. The public release still requires the
owner's established signing key and independently verified client trust
root. Never send a private signing key or passphrase to an assistant.

## Backend and interrupted update recovery

Current backend and updater releases take the same OS-managed installation
lease. Close MOCHI before running UPDATE.bat; two backends or an update and
backend cannot share a single installation. Separate installation folders
can run on different ports with separate private data. Old releases without
the lease do not offer this protection.

An interrupted update or incomplete rollback leaves
`MOCHI 2.0/.mochi-update-incomplete` containing the backup directory and
planned files. Both the new backend and updater refuse to continue while
this marker exists. Keep the marker and backups, restore the affected
program files from the identified backup or a known-good verified package,
and verify that the installation is consistent before removing the marker.
Never remove or overwrite your data, checkpoint or trusted public key as
part of recovery. A failed explicit local archive install now exits nonzero;
an unavailable optional online check still leaves the installed build usable.

## Opening reference-package preflight

The launcher checks the reference shelf before dependency or model setup.
It verifies the 45 exact publisher-owned files in
`MOCHI 2.0/mochi_model/reference-assets.json`: eight knowledge-pack ZIPs,
the Academy shelf (including its compressed books), Princeton WordNet,
and CMU pronunciation data. These are local files, not links to download
during ordinary chat. The optional full Latin Lewis–Short archive is
verified separately by the pinned offline kit. Study packs remain explicitly
selected, and no new material is promoted to owner memory.

Use `UPDATE.bat --verify-references` (or `python update.py --verify-references`)
to check the opening shelf locally, with no network, API key or installation.
The complete signed update validates each manifest entry before the first
write; it preserves all owner data and the rollback backup. Existing custom
or modified pack archives are not overwritten. A changed shipped ZIP can
be refreshed if its old bytes match the installed opening manifest. For an
older client, install the updated verifier from the trusted source package
or run the existing signed updater twice before launching; the older
verifier may not restore the compressed books on its first pass. If the
new verifier detects a conflicting archive, keep the local copy separately
before restoring the publisher bundle. It never deletes it automatically.

When adding or replacing official material, update the exact reference
manifest and associated catalogs in the same reviewed release. The current
manifest format fixes its permitted inventory; a change to the inventory
itself needs a compatible verifier migration, not an unrestricted new file
allowlist. Rebuild fresh exports with `tools/export_runtime.py`, which
checks that the selected commit contains every listed asset.
