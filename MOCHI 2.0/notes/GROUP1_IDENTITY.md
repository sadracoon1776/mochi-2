# Group 1: identity, personality and governance

Status on 2026-12-29, checked against the code.

| Task | State | What is there, and what is missing |
| --- | --- | --- |
| Identity core | Working | Saved apart from the model; survives restarts and model changes |
| Personality engine | Partial | Identity, `from now on` requests and short-lived tone hints. No learned or evolving behaviour |
| Emotional regulation | Partial | Word cues for anger, anxiety and grief set a tone for the bigger model. Cues miss things |
| Identity protection | Working in chat | Protected name, values, boundaries. Edits to `data/agents.json` are undone and shown. Editing or deleting `identity_seal.json` too is not detected |
| Governance | Partial | `mochi/policy.py` holds which memories only your typed commands may write. Other rules are still spread out |
| Consent | Partial | Sensitive-looking saves ask first, and auto approval holds sensitive lessons. A word list. Ordinary chat is still kept in conversation history, and documents, web pages and the direct `/plans` and `/objectives` routes are not checked |
| State protection | Partial | Encrypted snapshots from the command line only. Everyday data and backups are not encrypted |

## Next, in order

1. Encrypt everyday data. This needs a decision: a passphrase at each start, or a key kept by Windows.
   A lost passphrase would mean lost memories.
2. Gather the rules into one policy module, only where that removes a real gap.

No code from aman-agent was copied.
