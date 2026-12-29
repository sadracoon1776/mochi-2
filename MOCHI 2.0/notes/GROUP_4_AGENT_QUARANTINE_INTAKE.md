# Group 4: signed agent quarantine intake

The signed transport layer now has a deliberately narrow staging adapter:
`SignedAgentQuarantineInbox`.

## Flow
1. Verify the Ed25519 signature, pinned sender identity, timestamp and replay ledger.
2. Persist the envelope in a bounded quarantine inbox.
3. Mark it `authenticated_untrusted` and `pending_operator_review`.
4. Allow an explicit operator to reject it or approve it for manual use.

## Safety boundary
- No message type is automatically dispatched.
- A valid signature never grants capabilities or execution permission.
- Operator approval records a review disposition only; it does not execute the payload or add it to memory.
- Payloads are preserved as untrusted data with a SHA-256 digest.
- The inbox is bounded to 5,000 messages and payloads to 64 KB.

## Integration note
This adapter is an explicit intake component for the host to call when receiving an inter-agent envelope. It is not silently wired into every application path: a transport listener must instantiate it with the configured gateway and call `receive(envelope)`. The existing review queue can surface these records in a later UI integration. The current JSON file storage is suitable for a single process; distributed deployments need a transactional shared store and coordinated replay/inbox writes.
