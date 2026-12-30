# Rehabilitation evidence hardening

The existing rehabilitation case ledger, preserved source snapshots, candidate review, restricted runner and explicit reintegration flow remain in place. No new engine, external provider, automatic permission change or native model modification is introduced.

A stability assessment now requires the most recent consecutive passing restricted-test reports, in order, for the same workspace and exact candidate. Each report must match its own canonical digest and the configured restricted Docker policy: pinned locally inspected image ID, no pull, disabled networking, read-only mount and container root, dropped capabilities, no-new-privileges, bounded resources and timeout, plus the current test-runner script hash and the same approved repair IDs. A failed attempt, intervening edit/approval, failed preflight, new assessment or later run cannot be skipped to combine old successful hashes. The lower-level ledger also requires the same consecutive validation outcomes in audit order. Older reports without the current binding do not authorize new reintegration; rerun stability validation.

Case artifacts now bind ID, type, payload hash and sequence to their append-only audit events. Recomputing a mutable payload checksum alone, removing or reordering a case artifact cannot authorize a ledger write. Authorization and validation-result switches must be genuine booleans. If the configured local Docker image cannot be pinned, preflight declines execution, records the failure and returns the case to rehabilitation.

Rehabilitation success remains a local, operator-reviewed evidence record, not proof of safety or an external deployment. Test output and candidate-authored suites remain untrusted; use independent regression expectations. Docker confinement is defense in depth. Repeated tests are separate runs, not independent scientific corroboration. The fixture tests use disposable synthetic data; actual Docker execution is covered by the repository's restricted CI fixture when Docker is available.

### Bounded Docker output and interrupted-run containment

The host merges the disposable test's binary stdout/stderr into a capped
200,000-byte buffer, aborts on overflow or timeout, and does not use Docker's
persistent container log driver. A short partial output is retained as untrusted
evidence, including its raw byte count/hash and the bounded decoded preview.
A successful return requires a stopped client, no overflow/capture failure,
verified local image, unchanged snapshot, and confirmed absence of the uniquely
named container. Failure reasons and report hash are recorded in the workspace
audit before case evidence is attached. Old reports without these capture and
cleanup fields cannot qualify for new passing stability evidence.

Every attempt records a unique container name and a validation-start event
before launch, with an exclusive per-workspace validation lock. The runner
requests removal only by this generated name and checks exact-name absence
through a successful Docker enumeration; a failed daemon query is not proof
of removal. Interrupted runs require confirmed removal, not merely an empty
list (daemon-side creation may be pending). If cleanup is unconfirmed, or the
process dies before recording completion, the workspace remains quarantined:
automatic retesting, even after repair approval, stops. Review the recorded
container name, Docker state, and evidence manually; do not delete the lock
or audit history to bypass the gate. Use a reviewed fresh workspace only after
the prior container's absence is established. This is defense in depth and
does not imply complete process isolation or genuine candidate correctness.

### Local deterministic candidate suggestion

After staging and inspecting a workspace, the owner may request
`Lab suggest LAB-ID path/to/file.py`. The local parser supports only a missing
trailing colon on an unambiguous single-line Python `def`, `async def`, or
`class` header, with a matching recorded parse finding. The precise edit is
one ASCII colon and the entire candidate must then parse; original bytes and
unrelated repairs remain untouched. A candidate is staged with provenance,
not approved, executed, learned, or integrated. The owner must inspect the
full diff, approve its exact hash, and separately run restricted validation.
Unsupported or ambiguous faults stage nothing and authorize no connection or
reintegration; the case remains available for an independently reviewed repair.
