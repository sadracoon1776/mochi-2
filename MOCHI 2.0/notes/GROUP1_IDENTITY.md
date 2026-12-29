# Group 1: identity, personality, governance and continuity

Implementation status: **Group 1 implementation complete.** Commit `7514cee258b099b62e96614711d1123a1fa552f2` passed the full 635-test suite on both Ubuntu and Windows Python 3.13 in CI run `52517409406`. Live scheduled execution remains dependent on host repository secrets and external key custody.

| Acceptance area | Implementation | Verification boundary |
| --- | --- | --- |
| Persistent identity | Encrypted, model-independent identity substrate with revision history, registry reconciliation, tamper recovery and pinned core-principles version/hash. | Covered by identity substrate and runtime restart/tamper tests. |
| Personality and affect | Explicit host-context expression regulation; affect does not change reasoning, identity, permissions or safety. | No sentiment scoring or automatic personality learning is claimed. |
| Consent and governance | Deny-by-default scopes; encrypted purpose-bound grants; expiry, one-time use and revocation; action proposals never execute on acceptance. | Runtime and backing consent/action stores enforce signed operator sessions in strict mode. |
| Operator authentication | Offline-root-signed operator registry; Ed25519 permission-specific attestations; five-minute validity window; encrypted one-use nonce ledger. | Persistent host startup requires `runtime.start`; agent lifecycle and scheduled wake require `agent.manage`; identity, consent, action and lesson review use their own scopes. |
| At-rest runtime state | Six distinct host-managed Fernet keys encrypt JSON runtime stores and in-memory SQLite approval data. Conversation sessions and workflow manifests use the same encrypted JSON layer. | Legacy plaintext migration requires explicit review approval. Rehabilitation source/candidate worktree files remain ordinary host files and should be stored on an encrypted volume when sensitive. |
| Scheduled wake continuity | Scheduled workflow restores/saves the encrypted runtime data directory and a separate encrypted private-state snapshot; it uses the same `mochi` identity substrate across wakes. | GitHub Actions cache is evictable and is not a durable backup. A fresh signed `agent.manage` attestation is required for every persistent wake. |
| End-to-end acceptance | Added a restart/provider-switch/objective-persistence/interrupted-task-resume test that checks identity and core-principles preservation. | Final result depends on the CI run for the exact current `main` SHA. |

## Host deployment requirements

- Provision six distinct Fernet keys: identity primary/recovery, consent primary/recovery, and runtime-state primary/recovery.
- Provision a separate private-state snapshot key and key ID for scheduled wakes.
- Provision an offline-root-signed operator registry, root public key, operator ID, and matching Ed25519 signing key.
- For existing plaintext runtime JSON, review it and set `MOCHI_RUNTIME_STATE_BOOTSTRAP_APPROVED=I_REVIEWED_MOCHI_STATE` for the one-time migration.
- For an existing plaintext approval SQLite database, review it and set `MOCHI_APPROVAL_DB_BOOTSTRAP_APPROVED=I_REVIEWED_MOCHI_APPROVAL_DB`; the migration verifies all table row counts and validates the restored records before deleting the plaintext file.
- Existing identity migration has its separate approval flag.
- Keep recovery keys and backups outside the repository. Cache-based wake continuity is not a substitute for a durable encrypted backup.
- Keep rehabilitation source/candidate workspaces on encrypted host storage if they contain private project material.

The persistent host and scheduled wake fail closed when their required keys or signed operator credentials are missing. Legacy boolean authorization remains available only in non-strict local/demo mode.
