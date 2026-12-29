# Household memory and local calendar

MOCHI uses the computer's system-local clock by default, checking it offline. Settings → Appearance → Local time zone can select system time, an installed IANA time zone, or an explicit fixed UTC offset. System time is recommended for daylight-saving rules on Windows; fixed offsets do not adjust with seasons. There is no external time/calendar service, and the clock can only be as accurate as the computer's clock.

The host exposes local date/time context, answers date/weekday/relative-day questions deterministically, and supports `Recall on yesterday` or `Recall on 2026-12-29: coffee`. Old memory timestamps are not rewritten: UTC creation timestamps are interpreted in the selected local time zone. Dated recall describes the day something was saved, not the day the saved event occurred, and only reads current authorized local memories.

The existing natural-note recognizer accepts explicit descriptions of household routines (e.g. “I usually have tea at seven” or “My morning routine is tea and music”), and existing sensitivity and conflict checks still apply. No passive monitoring or inference is added. Teachings and memories remain distinct from the native checkpoints. Correcting a record preserves replaced originals in one atomic lineage update. Long version histories use a separate revision list instead of relying on the bounded tag list. Owner-scoped forget removes every linked replaced version in one write and leaves other owners' data alone. Tests cover 42 older versions, restart of the local memory store and forgetting the entire lineage; existing tests cover retrieval beyond 1,000 newer records and explicit memory-conflict confirmation.

# Integration hardening

The primary UI no longer waits for an optional mood refresh before unlocking chat; stale visual replies are ignored and cancelled after a bounded timeout. Disconnects during JSON delivery are handled normally. The existing avatar and petal loops are capped at 30 Hz rather than increasing the render workload for the extra artwork.

Rehabilitation now requires distinct repeated passing evidence for one exact candidate tree, workspace, runner configuration and current validation, including at the lower-level ledger transition. Mixed or duplicate test evidence cannot count as stability. Repeated strategy findings from one case no longer inflate the observation count. Original code and identity remain preserved, candidate tests remain explicitly approved, isolated and untrusted, and no automatic external reintegration is performed.
