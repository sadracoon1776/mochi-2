# Group 1: identity, personality and governance

Status on 2026-12-29, checked against the code.

| Task | State | What is there, and what is missing |
| --- | --- | --- |
| Identity core | Working | Saved apart from the model; survives restarts and model changes |
| Personality engine | Partial | Identity plus short-lived tone hints. No learned or evolving behaviour |
| Emotional regulation | Partial | Word cues for anger, anxiety and grief set a tone for the bigger model. Cues miss things |
| Identity protection | Working in chat | Protected name, values, boundaries. Editing `data/agents.json` by hand is not detected |
| Governance | Partial | Rules are enforced in several places, not one central policy |
| Consent | Partial | Actions and objectives need approval. Memory has no separate step for sensitive facts, and auto approval of lessons does not screen for them |
| State protection | Partial | Encrypted snapshots from the command line only. Everyday data and backups are not encrypted |

## Next, in order

1. Ask before saving a sensitive fact.
2. Detect hand edits to the saved identity.
3. Encrypt everyday data. This needs a decision: a passphrase at each start, or a key kept by Windows.
   A lost passphrase would mean lost memories.
4. Gather the rules into one policy module, only where that removes a real gap.

No code from aman-agent was copied.
