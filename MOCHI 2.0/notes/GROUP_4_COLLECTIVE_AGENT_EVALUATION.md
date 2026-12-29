# Group 4: Collective Agent Evaluation

## Purpose

MOCHI needs measurable evidence about agent performance without turning identity,
confidence, or self-reported success into trust. The evaluation engine reports
transparent metrics from each agent's owner-scoped workspace.

## Evidence rules

- A completed task contributes to verified outcomes only when
  `load_verified_task` independently validates its passed review, reviewer
  registration/authentication metadata, evidence references, and linked model
  execution where applicable.
- Completed tasks that fail verification are counted separately and never
  promoted into verified successes.
- Blocked tasks remain distinct from verified task failures.
- Provider execution outcomes are reported separately from independently
  verified task outcomes. A provider saying "succeeded" is not proof that its
  task result was correct.
- Agent workspaces are evaluated independently. The collective report
  aggregates counts but does not copy private task content between agents.

## Reported measurements

- Independently verified task count and confidence band.
- Verified claims, criteria, and registered evidence reference counts.
- Distinct reviewers and reviewer outcome concentration.
- Recorded provider execution success/failure/interruption counts and rate.
- Completed-but-unverified and blocked task counts.

There is intentionally no opaque global trust score. A small sample remains
labelled insufficient evidence. Reviewer concentration is a governance signal,
not proof of collusion or misconduct.

## Circuit-breaker advice

The optional circuit-breaker assessment looks for a configurable consecutive
run of failed terminal provider executions (default: three). It can recommend
operator review. It cannot disable an agent, stop an adapter, retry a task,
change model routing, or alter capabilities.

## Explicit limitations

- This first version evaluates one agent's private workspace at a time.
- Cross-agent collusion and correlated-failure detection are explicitly
  unassessed; the engine does not infer intent from similar outcomes.
- Provider execution status records are operational telemetry, not a substitute
  for independent result verification.
- The caller must supply the correct owner-scoped workspace mapping. The engine
  rejects a workspace whose owner identity does not match the requested agent.
- Evaluation is advisory. Any circuit-breaker action remains an operator/host
  decision outside this module.

## Usage

```python
from mochi.agent_evaluation import AgentEvaluationEngine

engine = AgentEvaluationEngine()
report = engine.evaluate_collective({
    "agent-a": agent_a_workspace,
    "agent-b": agent_b_workspace,
})
advice = engine.circuit_breaker_advice("agent-a", agent_a_workspace)
```

The host must obtain each workspace through its existing authorization boundary;
do not expose a caller-controlled mapping that can grant cross-agent access.


## Operational circuit breaker and correlated failures

The execution path now includes an owner-scoped circuit breaker. It reads the
agent's terminal execution history and gates provider invocation after the
configured consecutive failure threshold (default three; bounded from two to
five). The breaker does not disable the agent, revoke identity, grant another
agent access, or change routing. Only an explicit operator-authorized review
can reset the breaker; the reset is persisted in that agent's workspace.

The collective evaluator can also compare sanitized failure metadata across
registered workspaces. It groups matching provider, model, and error categories
within a bounded time window. This is a possible shared provider/infrastructure
signal only; it is not proof of common cause, collusion, or agent misconduct.
No automatic trust, routing, or disable action follows.

## Collective knowledge package exchange

The CollectiveKnowledgeStore provides a bounded, persistent package workflow.
Publishing requires registered source evidence from the author's own workspace.
Packages retain the author identity, source references, content digest, and
append-only provenance events, and enter independent-review quarantine.

Validation requires:
- a reviewer identity different from the author;
- evidence references resolvable inside the reviewer's own workspace;
- explicit operator authorization;
- a single decision against the immutable package digest.

A validated package is available for reference only. It cannot write private
memory, alter identity, train a model, grant capabilities, or execute work.
The application facade exposes publish, review, list, and get-validated methods.
The host remains responsible for deciding when a validated reference is
presented to an agent.

## Current integration status

Implemented and wired:
- signed remote messaging and quarantine intake;
- specialist profiles and evidence-based task assignment;
- DAG scheduling, checkpoints, reviewed recovery, and explicit model execution;
- evidence-grounded individual and collective evaluation;
- correlated provider-failure analysis;
- enforced per-agent execution circuit breaker with operator reset;
- provenance-preserving collective knowledge packages with independent review;
- application-level entry points and focused regression tests.

The Group 4 acceptance target still requires a complete end-to-end multi-agent
exercise using separately registered agents and actual provider adapters,
including concurrent task execution, host process interruption, cross-agent
knowledge validation, malicious/poisoned package rejection, and recovery
verification on both supported CI platforms. Passing unit tests alone does not
establish that a live multi-agent deployment has met that target.


## Multi-agent acceptance harness

`tests/test_group4_multi_agent_acceptance.py` now exercises the integrated
workflow with two separately registered agents and distinct private workspaces.
Each agent receives its own deterministic provider adapter, creates and routes a
private task, obtains operator confirmation, and records its own execution.
The research agent publishes a knowledge package using its own evidence
register; the review agent must provide evidence from its separate register.
The test rejects author self-review and cross-workspace evidence reuse, then
checks that independent validation remains reference-only and that publish and
review events appear in the host audit log.

A second acceptance test simulates a provider process interruption. It confirms
that a running record is not silently retried, an operator must classify the
interruption, the failure review must explicitly authorize a retry, and only
then can the task resume. The retry must link back to the interrupted execution.

These tests use deterministic local adapters rather than live external
providers. They validate MOCHI's application/runtime integration and governance
boundaries, not provider uptime, production network transport, or a live
deployment's operational readiness.


## Host-managed collective task DAG

`mochi.collective_orchestration.CollectiveWorkflowCoordinator` now adds a
host-owned dependency graph above the existing per-agent task planners. An
operator can define tasks assigned to separately registered and connected
agents, with explicit cross-agent dependencies. The coordinator validates
unique task IDs, dependency references, and acyclic graphs before creating
each task as a private plan in its assigned agent's workspace.

Only dependency-ready tasks can be started, and each start requires explicit
operator authorization. Task state is read back from the owner's actual plan;
the host coordinator does not mark work complete on an agent's behalf. A
blocked task does not prevent unrelated ready tasks from progressing. The
coordinator stores workflow metadata only: no private workspace sharing,
provider invocation, or capability grants occur during scheduling.

The application facade exposes workflow creation, listing, status, ready-task
discovery, and operator-authorized task start. The multi-agent acceptance suite
covers dependency order, blocked starts, separate workspace ownership,
cycle rejection, and completion propagation.


## Confidential transport and replay protection

Signed agent messages can now be wrapped in recipient-specific authenticated encryption using X25519 ephemeral key agreement, HKDF-SHA256 key derivation, and AES-256-GCM. The sender signs the canonical MachineProtocol envelope with Ed25519 first; encryption then protects the signed envelope in transit. Routing metadata is authenticated as AEAD associated data, and decrypted sender and recipient fields must match the outer packet. A receiver must still verify the inner Ed25519 signature and send the message through the ordinary quarantine path. Decryption alone never authenticates an agent, promotes trust, grants capabilities, or authorizes execution.

AgentEncryptionKeyRegistry stores only operator-enrolled X25519 public keys, supports key rotation and revocation, and never persists private keys. Private keys remain in the recipient's host-managed key store and are supplied through a resolver callback. Use a fresh recipient key for rotation; revoked keys cannot be silently reactivated.

Signed-message replay protection now uses a SQLite ledger with a unique message ID constraint and transactional BEGIN IMMEDIATE claims. This prevents two MOCHI processes sharing the same local database from accepting the same message concurrently. The previous JSON replay ledger is migrated on first use. For multi-host deployments, inject CallbackReplayStore backed by a globally shared atomic insert-if-absent service; SQLite on a shared network filesystem is not a distributed consensus mechanism.

The application can be configured with an EncryptedAgentMessageTransport and receives encrypted packets through receive_encrypted_secure_agent_message. The method decrypts, then invokes the existing signature verification and quarantine flow. It never routes a payload to an agent or directly imports it into memory.

The transport and replay tests cover confidentiality, AEAD tampering, recipient key mismatch, operator-gated key lifecycle, inner-signature verification, persistence across store recreation, and concurrent duplicate claims. Production deployment still requires secure out-of-band key exchange, host secret protection, TLS for network endpoints, and a properly shared transactional replay backend when multiple machines receive messages.


## Persistent privacy-minimal self-review observations

RuntimeTelemetryCollector can now persist a bounded, owner-scoped event journal. It records task start/finish events, timestamps, outcome labels, and input character counts. It does not store prompts, task bodies, model responses, memories, or evidence contents. The journal is written atomically, validates its schema on startup, and is capped at 500 agents and 5,000 events.

The application exposes agent_activity_report(agent_id), which requires a registered eligible agent and returns only that owner's counters and recent events. The report explicitly states that it is operational observation, not identity/capability authority, and cannot change trust, routing, or agent availability. The journal is separate from the existing hash-chained runtime audit: telemetry supports bounded operational reflection, while audit remains the record of host decisions and governance actions.


## Single-use recipient prekeys

EncryptedAgentMessageTransport can now use OneTimePreKeyVault for single-use recipient X25519 keys. The vault creates bounded, expiring prekeys, exposes only public bundles, and reserves a distinct key for each outbound envelope. The receiver performs authenticated AES-GCM decryption while holding the vault lock and consumes the private key only after authentication succeeds. Invalid ciphertext does not burn the prekey; a successfully opened packet cannot be opened again with the same prekey. Concurrent duplicate opens have exactly one winner.

The existing recipient_key_id field identifies the selected one-time key, so the signed inner MachineProtocol envelope remains unchanged. The normal Ed25519 verification and quarantine process still runs after decryption. The vault is deliberately memory-only: private prekeys are not written to disk. A host restart invalidates its outstanding prekeys, and a host must replenish the pool. Sender-side OneTimePreKeyBundleDirectory imports public bundles, validates key fingerprints and recipient identity, and reserves each imported key once without ever receiving recipient private material. The importing caller must authenticate the directory response before calling import_bundles; the cache itself does not authenticate a network directory. Production multi-host use still needs an authenticated prekey directory with globally atomic reservation, secure private-key custody, replenishment, expiry, and delivery-failure handling. This implementation supplies local host and sender-cache primitives, not yet a complete distributed prekey service.


## Host-controlled HTTPS message ingress

The new `mochi.secure_agent_http.create_secure_agent_http_server()` factory builds a bounded HTTP ingress adapter for encrypted agent packets. It does not start a listener: the host explicitly owns `serve_forever()`, shutdown, and socket closure. The only write route is `POST /v1/agent-messages`; it accepts JSON encrypted packets and delegates exclusively to `MochiApplication.receive_encrypted_secure_agent_message()`, which decrypts, verifies the signed inner envelope, and quarantines it. There is no remote accept, execute, memory-write, capability-grant, or agent-management route. A minimal `GET /health` reveals only readiness.

Plain HTTP is allowed only when binding to the explicit loopback address or `localhost`, for local development. Any non-loopback bind requires a configured TLS certificate and private key; the TLS context enforces TLS 1.2 or newer. The adapter bounds request bodies (maximum 96 KB by default), requires JSON and Content-Length, rejects transfer-encoding/chunked requests, and returns generic authentication errors without exposing internals. The factory creates but never starts the server.

This is a host adapter, not a complete network deployment. Operators remain responsible for certificate issuance/rotation, client-side server certificate validation, network firewalling, service supervision, authenticated agent discovery, and a globally atomic prekey directory. The encrypted inner message still requires an enrolled Ed25519 sender key and replay protection; TLS does not replace those controls. The health endpoint is not an authentication endpoint.


## Authenticated trust-neutral agent discovery

`mochi.secure_agent_discovery.AuthenticatedAgentDirectory` publishes a
bounded, Ed25519-signed directory snapshot for agents that already have both
an active operator-enrolled Ed25519 message-signing key and an active
operator-enrolled X25519 encryption key. A peer cannot register itself by
appearing in discovery. The directory signer must be pinned out of band by
the recipient before a snapshot is accepted.

Each entry contains only public identity/key metadata and a bounded list of
single-use public prekeys. The snapshot verifier checks the pinned directory
key, signature, directory identifier, strict schema, key fingerprints,
prekey ownership, and duplicate IDs. Every result remains
`discovered_untrusted`, has an empty capability list, and explicitly denies
execution authorization. Discovery authenticates the directory response; it
does not independently establish that a listed agent is safe or authorize
messages from it. The normal sender-key verification, replay protection, and
quarantine flow remain mandatory.

The directory exposes an operator-gated prekey replenishment operation. The
recipient vault retains private prekeys in process memory; only public bundles
are published, and each bundle is reserved once. This is a signed local
directory primitive, not a complete remote discovery service: production
deployment still needs a mutually authenticated network endpoint, pinned
directory-key rotation, durable host key custody, and globally atomic
cross-host prekey reservation.


## Two-host distributed acceptance

`tests/test_group4_distributed_acceptance.py` exercises the real encrypted
application intake across two independently provisioned host states. The sender
and receiver use separate temporary data roots, signing identities, key
registries, replay databases, recipient prekey vaults, and transport
configuration. The receiver's actual `MochiApplication` is exposed through the
host-controlled loopback HTTP ingress; the test does not substitute a mock
quarantine implementation.

The acceptance cases verify:
- an encrypted, signed remote proposal crosses the HTTP boundary and enters
  the receiver's real review inbox as `authenticated_untrusted`;
- no capability, execution permission, or memory write is granted;
- ciphertext tampering is rejected without consuming the valid one-time
  prekey, allowing the untampered packet to be retried;
- duplicate delivery is rejected and cannot create a second inbox record;
- a temporary listener outage can be recovered by retrying the same packet
  after the receiver listener returns;
- a revoked sender signing key is rejected even after successful decryption.

These are deterministic integration tests using loopback HTTP and isolated
host state, not a claim of production multi-machine readiness. The deployment
gaps remain explicit: mutually authenticated TLS client configuration,
certificate/key lifecycle, a network directory service with authenticated
rotation, globally atomic cross-host prekey reservation, globally atomic
replay claims, firewalling, service supervision, and real-world provider
quality/latency evaluation. SQLite is suitable for one host's local replay
ledger; it must not be treated as a distributed coordination database.

## Group 4 completion boundary

Group 4's local implementation and deterministic integration acceptance cover
identity pinning, trust-neutral discovery, encrypted signed delivery,
quarantine, private workspaces, dependency scheduling, evidence-backed
independent review, operational evaluation, failure recovery, and audit
provenance. Production deployment readiness is a separate gate: it requires
the distributed services listed above and tests against the actual deployment
topology. Collaboration quality must be measured against a defined task
rubric and a solo-agent baseline; task count or provider-reported success alone
is not evidence that collaboration improved answer quality.


## Network-served signed discovery snapshots

`mochi.secure_agent_directory_http` now provides a read-only host-controlled
HTTP endpoint for the signed public directory snapshot. The host creates the
listener but starts and stops it explicitly. `GET /v1/agent-directory`
publishes the current Ed25519-signed snapshot; `GET /health` returns minimal
readiness metadata. There are no remote enrollment, key-revocation, or
prekey-replenishment routes. Those operations remain operator-controlled on
the directory host.

The companion `fetch_authenticated_agent_directory()` client accepts HTTPS
for network hosts and permits plain HTTP only on loopback for local testing.
HTTPS uses Python's default certificate and hostname validation; after
transport validation, the client also checks the pinned directory signing key,
directory ID, snapshot signature, expiry, and strict trust-neutral entry
schema. The test suite covers successful LAN-style discovery over loopback,
wrong signer pins, unsafe non-loopback plaintext URLs, read-only behavior, and
TLS enforcement for non-loopback listener binds.

This completes a usable authenticated directory distribution path for a
controlled local network when operators provide valid TLS certificates and
pin the directory signing key out of band. It does not provide automatic
directory-key rotation, global prekey reservation, or a distributed replay
database; those remain deployment-level responsibilities.


## Evidence-backed collaboration benchmark

`AgentEvaluationEngine.evaluate_collaboration_benchmark()` now compares a
single-agent baseline with two or more distinct specialist agents on the same
explicit rubric. Each task reference is resolved through
`load_verified_task()`; provider-reported success, unreviewed output, missing
evidence, invalid reviewer provenance, or an unverified task earns no rubric
credit. The collaborative score is the union of independently verified
criteria across specialist workspaces, so repeating the same criterion does
not inflate the score. A positive collaboration assessment requires a verified
solo baseline and verified results from at least two distinct specialists.

The report includes solo and collective rubric coverage, percentage-point and
relative improvement, per-criterion comparison, verified/unverified task
counts, evidence-reference counts, and the reviewers involved. A benchmark is
labelled insufficient when its solo baseline or all collaborative results lack
verified evidence. The application facade accepts only registered agents and
constructs each owner-scoped workspace itself. The report is read-only and
cannot change trust, memory, execution authorization, or routing.

The benchmark provides a repeatable measurement mechanism, not a guarantee
that collaboration will always win. Operators must run matched tasks against
the same rubric and compare actual model/provider deployments; fixture tests
only validate the scoring and governance logic.


## Authenticated one-time prekey claims

Reusable directory snapshots now publish enrolled signing/encryption identities
only; they no longer expose one-time prekeys that multiple clients could copy
and race to use. A sender obtains prekeys through `POST /v1/prekeys/claim`.
Each claim is signed by the sender's operator-enrolled Ed25519 identity,
timestamp-bounded, and replay-protected by the directory host's SQLite claim
ledger. The directory atomically reserves the requested public prekeys and
signs the response with its pinned directory identity. The client verifies the
response signature, request ID, directory ID, recipient, and each key
fingerprint before accepting the bundles.

Claims are bounded to 1–20 keys per request. Retries with the same request ID and same sender/recipient/count parameters
return the original signed response without consuming additional keys; reusing
a request ID for different parameters is rejected. Concurrent claim calls are
serialized by the recipient vault. Prekeys are still private-key material held in the directory
host process memory and are consumed only after successful authenticated
decryption by the recipient. Restarting that host invalidates unconsumed
in-memory prekeys; clients must refresh after a restart.

This closes the duplicate-public-prekey race for a single directory service
instance and supports multiple senders on a controlled LAN. It does not make
the in-memory recipient vault multi-host durable or globally coordinated. A
multi-replica directory requires a shared transactional prekey service and
durable recipient key custody before being considered production-ready.


The application facade can construct the directory listener without starting it
and supplies MOCHI's hash-chained runtime audit callback. Successful HTTP
prekey claims record the request ID, sender, recipient, issued bundle count,
and directory ID; private key material and bundle contents are not written to
the audit event. Hosts retain explicit control over listener startup and
shutdown.


## Durable encrypted recipient prekeys

`mochi.secure_agent_transport_persistent.SQLiteEncryptedPreKeyVault` adds an
opt-in durable prekey implementation with the same resolver/decrypt interface
as the in-memory vault. X25519 private bytes are encrypted with AES-256-GCM
before SQLite persistence. Each row uses a random nonce and authenticated
associated data binding the agent ID, prekey ID, and expiry. The 256-bit
encryption key is supplied by the host and is never stored in the database;
hosts should source it from an OS key store or operator-managed secret. A lost
key makes outstanding prekeys unrecoverable, and key rotation requires an
explicit migration.

SQLite `BEGIN IMMEDIATE` transactions make replenishment, public-key claims,
and successful one-time consumption atomic across processes using the same
local database. Failed authenticated decryption rolls back and preserves the
prekey; successful decryption deletes it. The database file is restricted to
owner read/write permissions where the platform supports POSIX modes.

This is durable single-host custody, not distributed consensus. Do not place
the SQLite database on a network filesystem or share it between independent
hosts. Multi-host deployments still need a transactional service with durable
encrypted key custody and atomic claim/consume semantics. The in-memory vault
remains available for ephemeral/offline tests; the durable vault is opt-in and
does not silently change existing deployments.
