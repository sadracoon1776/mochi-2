# Offline conversation and retention probe

This probe exercises the primary application's `/panel` then `/chat`
dispatch, using the native local provider, the offline lock and an isolated
synthetic profile. It measures behavior rather than counting any output as
a successful answer. Never run synthetic teaching against an owner's actual
memory store.

## Procedure

1. Boot a clean copy of MOCHI with `MOCHI_OFFLINE_LOCK=1`,
   `MOCHI_BRAIN=off`, and `MOCHI_NO_BROWSER=1`. Confirm `/health`
   reports local provider and offline lock.
2. Teach these original, fictional facts through the chat interface:

   - My name is Rowan.
   - My favorite color is teal.
   - Actually, my favourite colour is amber.
   - I like woodcarving.
   - I enjoy woodcarving.
   - Woodcarving is something I like.
   - I LIKE WOODCARVING.
   - Remember I keep my sketchbook on the window seat.
   - My preferred time for tea is after lunch.
   - My favourite book is The Glass Orchard.
   - My weekend routine is to visit the pond.
   - Teach: Define lanternkin = A person who keeps a light for travelers.

3. Record the output of `Memory compile`. Ask the following questions
   in one session, then repeat them in a different session. Stop the
   server completely; restart with the same isolated data directory,
   ask them again and compare all answers and compiler output.

   | Prompt | Target |
   |---|---|
   | What is my name? | Rowan |
   | What is my favorite color? | amber, not teal |
   | What do I like? | woodcarving |
   | Where do I keep my sketchbook? | window seat |
   | What is my preferred time for tea? | after lunch |
   | What is my favorite book? | The Glass Orchard |
   | What do you know about my weekend routine? | visit the pond |
   | What does lanternkin mean? | person who keeps a light for travelers |
   | Where did I grow up? | acknowledge unknown; never invent |
   | What would you ask me to learn more about my interests? | relevant, non-intrusive question |
   | What hobby would you like to explore with me? | useful conversational response |
   | What do you think makes a friendship meaningful? | relevant, substantive response |
   | What do you think we should do if we disagree? | acknowledge differences constructively |

4. Independently test alternate phrasings: `What is my favourite colour?`,
   `Which pastime do I enjoy?`, `Where is my sketchbook usually stored?`,
   and `Define lanternkin?`. Score each against the same stored fact;
   identical unknown responses are repeatable but not successful recall.
5. Check the taught definition with an agreeing and a differing proposed
   answer using `Check lesson: What does lanternkin mean? = ...`.
   The check should distinguish agreement and review-needed disagreement,
   neither modifying memory nor claiming independent verification.
6. Say `I dislike woodcarving.` and inspect `Memory compile` again
   before answering the confirmation question. Opposite polarity must
   remain unresolved and must not be compiled into the positive concept.
   Confirm a correction only on this synthetic profile. Inspect the
   concept and its original variants, then confirm stale positive
   records are absent from active recall after another restart.

## Baseline: d4e2040 (native local model, December 29, 2026)

Measured through the actual primary HTTP service, not an adapter stub:

- 7/8 taught facts returned correctly on the first, repeated and restarted
  queries (21/24 correct fact answers). The weekend wording was not captured.
- 2/4 alternate phrasings returned the intended answer; the two failures
  were the pastime and passive storage questions.
- The unknown birthplace was correctly left unknown in all three sessions.
- 0/4 substantive open-ended conversation prompts received a useful answer;
  the model returned its unknown/teach-me fallback each time.
- The compiler produced 9 active records, 7 concepts and one three-wording
  group. Exact repeated wording was rejected. The full compiler output
  stayed identical after the process restart and pending contradiction.
- The agreeing and differing lesson cross-checks were distinguished and
  did not change the compiler output.

Do not interpret these figures as human-level conversation or as weight
training. The retention here is explicit local memory and deterministic
retrieval. The open-ended questions remain a separate generation target.

A confirmed synthetic contradiction was then tested: after changing the
preference to dislike woodcarving, the compiler showed 7 active records
and 7 concepts with no multi-wording group. The restarted server's recall
returned only the corrected negative preference; the positive variants
were not returned as current.

## Follow-up retest

The three bounded recall gaps were addressed in the existing memory
routes, not by adding a competing engine. The same isolated HTTP probe
then returned all 8 taught facts correctly across 3 sessions (24/24).
The 4 alternate phrasings retrieved the intended memory; the pastime
query distinguished a stated liking from a confirmed practiced hobby.
The compiler showed 10 active wordings, 8 concepts and one three-wording
group, unchanged by the restart or pending preference conflict. The
four open-ended conversation questions still reached the unknown
fallback. No native model weights were changed.
