# Contextual word sense: separate retrieval from assertion

Base exact Lab `a6443a23dd7252b1184e6f8c0d2e58c6d991c01d`, tree
`f96e027728877541a5c7b152883daa6105d6fa82`. Hold until the preceding
exact hosted checks pass. This replaces the unshipped experiment
`69beb276d77c2a2ac344de3cc6dbca0993830efa`; do not advance that stale commit.

The broader prototype changed native confidence and introduced errors:
WiC 1,400 unofficially derived pair results 363/24/1013 correct/wrong/
abstain before vs 437/23/940 after. Five previously withheld became
wrong and 18 previously correct became abstentions. On GrainWiC
fine-grained 1,185 pairs, 600/7/578 vs 691/5/489; coarse 2,798 pairs
294/70/2434 vs 296/72/2430. A separate development-only stricter
confidence variant still had coarse coverage trade-offs. Not shipped.

## Replacement

Keep the existing dictionary's original local scoring, eight sense
lookup bound, displayed meanings and uncertainty exactly as they were.
Only when the owner has explicitly selected a verified installed local
Ollama model and the native explicit Sense/Meaning command is unresolved,
retrieve a larger inventory from the same bundled WordNet read path
(32 senses plus a sentinel; do not offer an incomplete inventory).
There is no new dictionary, persistent index, or changed native claim.

Use the existing guarded chat/provider path for exactly one model
request with only the term, present sentence, numbered definitions and
part of speech. Local-only, fixed loopback selected roster, existing
owner/security/foreground/budget gates, 32 output tokens, 30-second
timeout/keep-alive, no retries, JSON ID or 0. A selected existing
definition is labeled "Local Ollama suggestion (not verified)" after
the unchanged native uncertain answer. Unknown IDs, malformed/truncated
or tool-bearing responses, sensitive context, changed selection,
incomplete candidates and unavailable provider safely withhold. No
history/memory/credentials/cloud, automatic installation or writes.

## Evaluation and limits

Matched actual native outputs across WiC v1.0 (1,400 pairs) and
GrainWiC fine (1,185) and coarse (2,798) evaluation-only pairs:
10,766 context projections, zero differences including result status,
candidate rows, scores, cues and text. Same data, same WordNet edition
and no training on evaluation labels. Not a claim of general accuracy.

Among 746 distinct unresolved fine-grained sentence/definition
triples, the original visible top three definitions include the exact
normalized reference gloss in 389, the expanded complete inventory in
605; 679 proposals meet the transport content/privacy bounds and 602
of them include the reference gloss. 67 are withheld by bounds, including
64 incomplete inventories. Native displays remain available unchanged.
This is candidate availability, NOT model selection or conversational
accuracy. Gold definitions never entered the model prompt. Some examples
and glosses overlap WordNet; edition 3.0 vs 3.1 differences limit exact
gloss matches. Evaluation datasets not committed or used as training.

62 focused tests passed (existing dictionary/model/capabilities/brain/
bilingual/cache and two new tests). Injected local provider protocol
tested via actual outward chat and panel entry points, no calls on
native likely answers, no history writes, strict bounds and revoked/
malformed/cloud/budget/disabled cases. Real Ollama is unavailable here;
actual model accuracy remains unverified. Browser offline scenario added.

Sources: [WiC](https://pilehvar.github.io/wic/) (NAACL 2019, CC BY-NC 4.0,
evaluation use only), [GrainWiC](https://huggingface.co/datasets/cardiffnlp/GrainWiC)
(AACL 2026, CC BY-SA 4.0, WordNet/CoarseWSD-20 source licenses),
and [Princeton WordNet](https://wordnet.princeton.edu/front).

## Actual loopback transport regression check

In addition to injected adapter unit responses, a disposable HTTP server
exercised the real local application /panel and /chat entry points and
the real existing Ollama HTTP transport, with no production port or
real model. It confirmed one roster read and at most one generation
request; actual JSON payload stays limited to the term, present context
and candidate definitions. Valid fixture ID rendered an explicitly
unverified suggestion. Redirect (not followed), malformed JSON,
oversize response, HTTP 503, invalid ID, selection revoked during
response, cloud roster and disconnected loopback all withheld safely
without retry; native likely result performed no provider read. Memory
records were unchanged. This transport fixture is not inference accuracy
or a live installed Ollama test. 63 focused tests now passed.
