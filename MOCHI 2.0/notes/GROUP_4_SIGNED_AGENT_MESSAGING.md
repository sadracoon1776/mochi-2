# Signed agent messaging (Group 4)

MOCHI's existing `MachineProtocol` envelope remains the message format. This
module adds optional Ed25519 sender authentication and replay protection without
changing the existing local visitor-package workflow.

## Security properties

- The operator pins each sender's Ed25519 public key out-of-band.
- The sender signs the canonical JSON envelope; payload changes invalidate it.
- Verification checks sender/key binding, message age, signature, and duplicate
  message IDs.
- Revoked or unknown keys are rejected.
- A valid signature yields `authenticated_untrusted`, never `trusted`.
- Verification grants no tools, permissions, memory writes, or execution rights.
- Private signing keys are supplied by the sender and are never persisted by MOCHI.
- The key registry contains public keys only. The replay ledger contains message
  IDs only; neither stores message payloads.

## Application intake

The application facade exposes the verified path once the host configures a
public-key registry:

```python
from mochi.agent_security import AgentMessageKeyRegistry
from mochi.application import MochiApplication

app = MochiApplication(runtime)
keys = AgentMessageKeyRegistry(private_data_dir / "agent_message_keys.json")
app.configure_secure_agent_messages(keys, recipient_id="mochi-local")
received = app.receive_secure_agent_message(signed_message)
pending = app.list_secure_agent_messages(owner="research-agent")
app.review_secure_agent_message(
    received["inbox_id"], "accept_for_reference",
    reason="Reviewed as a candidate reference; no automatic import.",
    operator_authorized=True,
)
```

Incoming messages are persisted in a separate quarantine inbox. A review
decision is only a disposition record: it does not promote the payload into
curated knowledge, trusted memory, prompts, or executable work. A separate
evidence/provenance review is still required before any manual knowledge use.

## Minimal use

```python
from cryptography.hazmat.primitives import serialization
from mochi.agent_security import AgentMessageKeyRegistry, SignedAgentMessageGateway
from mochi.core import MachineProtocol

# Sender creates and protects its own private key.
private_key = ...
public_text = ...

keys = AgentMessageKeyRegistry()
keys.enroll("research-agent", public_text, operator_authorized=True)

gateway = SignedAgentMessageGateway(keys)
message = MachineProtocol.create(
    "KNOWLEDGE_PROPOSAL",
    sender="research-agent",
    recipient="mochi-local",
    payload={"claim": "A claim to review", "source": "https://example.invalid"},
)
signed = gateway.sign(message, private_key)

# The application facade verifies and stores the message in its quarantine inbox.
verified = gateway.verify(signed)
assert verified["trust"] == "authenticated_untrusted"
assert verified["execution_authorized"] is False
```

The `operator_authorized` argument is an application-level authorization
assertion. A production host must only set it after its real operator approval
flow succeeds. Do not expose key enrollment or revocation as unauthenticated
network endpoints.

## Operational requirements

1. Generate private keys on the agent's own host; do not transmit or commit them.
2. Exchange public keys through a separately authenticated operator-controlled
   channel, verify the fingerprint, then enroll.
3. Use a distinct key per agent and rotate by enrolling a new key before
   revoking the old one.
4. Keep the registry and replay ledger in MOCHI's private data directory and
   include them in protected local backups.
5. Transport encryption (for example TLS) is still required for confidentiality.
   Ed25519 signatures provide authenticity and integrity, not secrecy.
6. Treat all payload fields as untrusted instructions/data after verification.
   Existing human approval and evidence-validation gates remain authoritative.

## Limits

This first version uses a bounded local replay ledger and a five-minute message
clock window. It is intended for a single MOCHI instance. A distributed
multi-host deployment will need a shared transactional replay store and a
clock-synchronization policy before it can safely share the same identities.
