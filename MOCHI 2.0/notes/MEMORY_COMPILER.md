# Offline memory consolidation compiler

MOCHI keeps separate layers:

1. **Original memory records.** The normal `Remember` path rejects an already
   saved exact note ignoring case, whitespace and final sentence punctuation.
   This check now scans every current local owner note, not just the newest
   1,000. Repeated exact lessons are likewise not written again. A differently
   worded note remains a separate record. Single-value facts continue using the
   existing correction/supersession policy rather than silently creating a
   parallel value.
2. **Derived concept index.** Compiling is read-only. It groups local notes
   and lessons into a small, deterministic view derived from their IDs and
   original wording. It does not write a second memory database, rewrite
   records, adjust the weights of the native models or give one memory more
   independent evidentiary support because it is expressed many times.
3. **Owner-reviewed links.** Close word overlap can suggest a possible
   equivalence for review. Similarity is not meaning and cannot merge records
   by itself. An approved `equivalent_to` link can extend the derived grouping;
   the original endpoints stay intact. The approval is bound to exact content hashes, so editing either wording invalidates the link. Retiring the link removes that manual
   grouping, unless an independent deterministic rule still joins the records.

## Example

```
Remember I like coffee
Remember I LIKE COFFEE.
Remember I enjoy coffee
Remember Coffee is something I like
Remember I dislike coffee
Memory compile
Recall: coffee
```

The exact repeated note is rejected. The three positive wordings are stored as
three original records compiled to one concept; the negative note remains a
second concept. Recall returns one attributed result per matching concept with
the number of alternative wordings, not multiplied evidence. The actual
query-matching wording is preserved instead of generating a new claim.

Automatic rules are intentionally narrow: simple liking/enjoying patterns,
negative contraction forms, explicit favorite/name predicates, reversible
capital-of statements and certain lesson question patterns with matching
answers. Open questions are not assertions. No unrestricted synonym expansion,
embedding model, API or LLM is used to infer equivalence. Different answers,
polarity, quantities and known conflicting values are not automatically merged.
Manual candidate review rejects incompatible categories, known conflicts,
untrusted/superseded records, different owners, and endpoints too long to show
in full in the current review panel.

## Owner controls

The **Memory Compiler** button in the canonical chat shows the commands:

- `Memory compile` / `Memory concepts` — inspect current local concept counts
  and the newest relevant groups.
- `Memory concept CODE` — see original record IDs, wordings, sources and dates
  (paged previews); use the original note list for full long note text.
- `Memory candidates` — read-only preview of possible wording aliases from
  a bounded lexical scan (up to 1,000 recent records and 10,000 comparisons).
- `Memory propose` — create up to ten reviewable equivalence proposals.
- `Memory link MEM-ID MEM-ID` — explicitly propose one pair.
- `Review` — inspect both complete short wordings, then approve or reject.
- `Memory links` — list active approved manual equivalences.
- `Memory unlink LINK-ID` — retire a manual link without deleting notes.

The compiler handles only current local owner notes and lessons for grouping.
Other retrieval records remain separate, with their original source and trust.
The owner-only compiler panel refuses access under strict consent when it
cannot provide an explicit memory consent field; it does not bypass that gate.

Normal memory context and offline Recall use concept-ranked retrieval with
one result slot per concept. Group scoring counts matching concepts, not
individual duplicate wordings. Source labels and record IDs are retained,
but a label is not independent corroboration. A stale link to a forgotten or
superseded record stops influencing the index. Forgetting one variant does
not delete its other independently saved wordings; they are still explicit
records. Existing chat history and backups are separate from the memory index.

This is the first local consolidation layer, not proof that MOCHI has learned
general semantic equivalence. We can add more reviewed patterns and a
higher-quality candidate generator later, while preserving the host's
authority, identity, privacy and reversible memory behavior.

## Natural conversation regression check

The live chat check exposed two differences between explicit `Remember` and
normal conversation: `I enjoy dark coffee` and `Dark coffee is something I like`
were only saved when explicitly remembered; American/British spelling of a
favorite-color field could leave both old and new values active.

The natural-fact recognizer now shares the compiler's narrow positive
preference patterns and accepts a stated preferred time for a topic. It runs
before memory-saving consent as well as at capture time: recognizable sensitive
facts require the same consent prompt as explicit memory commands.
Unstructured conversation remains in saved chat history, not automatically
promoted to a durable note. Use `Remember` for an important narrative detail.
The sensitive-word heuristic is not a comprehensive privacy classifier.

Known single-value fields normalize favorite/favourite and color/colour in the
slot key, not in the original text. A new value supersedes earlier distinct
values; same-value wording variants survive, and exact duplicate text reuses
the active note. Explicit retractions such as `I no longer like dark coffee`
remove matching positive wording variants, not unrelated preferences. A
direct `What do I like?` answer now reports matching contradictory preferences
as unresolved rather than treating the positive statement as settled. Questions
or uncertain/negated slot values are not replacement assertions.

See the natural-memory regression tests for restart retention, explicit
consent/decline, spelling correction, alias retraction and general conversation
history boundaries. These features still use local records and deterministic
rules, not learned general semantic understanding.

## Interactive conflict confirmation

When normal chat or an explicit `Remember` introduces an incompatible
recognized preference, single-value field, or simple positive/negative fact,
MOCHI pauses before writing the incoming note. For example:

> I like coffee.
> I dislike coffee.
> Oh? I thought you liked coffee. Is that still true?
> **Yes** — keep the previous memory. **No** — keep the other wording as current.

The primary HTML interface uses real Yes and No buttons supplied as structured
host response metadata, not inferred from model-generated text. Yes rejects an
unsaved conflicting note (or retires the contradictory active legacy wording);
No saves or reuses the alternate note and supersedes the opposed original
variants. Superseded records remain available as history, not active recall.

Reads that encounter two opposed existing preferences or matching conflicting
notes (including `Recall: coffee` and `What do I like?`) can offer the same
decision. A related fact such as coffee timing is unaffected. More than two
distinct values are too ambiguous for a single binary choice; review the
numbered notes instead.

Each decision is bound to the exact session, owner, live application, active
record snapshot and random code, and expires after three minutes. A stale or
wrong-session button must not write anything. Other requests and a refreshed
chat cancel invisible decisions. Pending text is held in process memory only,
not appended to conversation history. A sensitive save still requires its
separate consent first; the conflict decision selects the value, not permission
to bypass consent. Explicit corrections (e.g. `Actually, my favourite colour is
amber`, `Call me Alex`, `Correct note N: ...`) and unambiguous retractions
(`I no longer like ...`, `I don't like ... anymore`) retain their existing
direct semantics. `Teach:` remains an explicit lesson-authoring command.
This is bounded factual/personal conflict recognition, not open-ended
semantic contradiction detection.
