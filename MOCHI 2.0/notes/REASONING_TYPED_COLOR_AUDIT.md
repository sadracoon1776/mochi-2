# Native reasoning audit: typed property mismatch

Baseline main `4fb5e1941126fe87d7e2cc0e55c4beafc46882db`.
The older direct universal-color deduction accepted arbitrary adjectives,
nouns and negation words as colors. It ran before the newer typed named
property solver and could confidently answer "loud" or "circular".

A fresh synthetic matched deck of 64 questions (12 known color names and
20 non-color properties, each using two grammatical surfaces) measured
24/24 valid color answers on baseline and 40/40 incorrect non-color
answers. The candidate uses the existing shared color-property vocabulary,
extended with common unambiguous single-word color names, rather than a
second classifier or provider. It retains all 24 known-color answers
and withholds all 40 invalid answers in both the native solver and actual
local chat. Unknown property names remain insufficient rather than being
asserted as colors. The existing different-class guard and named shape
proof remain unchanged.

57 focused and neighboring unittest checks passed, including the fresh
deck, local chat with provider calls forbidden and unchanged memory,
named-property, compositional, temporal/categorical, chained proof,
everyday reasoning, proof shape, reasoning progress and routing suites.
The deck was deliberately authored and synthetic; no general intelligence
or energy-saving claim. Full exact-head hosted platform/browser, release
and Windows delivery gates remain required.

## Contextual sense boundary

An additional 29 matched examples separate the color predication
"orange" from object membership "an orange", and corresponding peach,
plum, lime and olive cases. Fruit queries require an explicit noun
membership premise and a fixed common fruit name; shape/color queries
require a compatible literal property, not a fruit membership. This is
not a full taxonomy or a general word-sense classifier. The baseline
answered 5/29 correctly and did not recognize the remaining 24 as
native proofs; the candidate produced the expected supported answer or
justified abstention on all 29 (and 64/64 original). Both through the
local chat path with no model or memory writes. The same 57 focused
test functions passed after this extension.

Future comparison: [WordNet](https://wordnet.princeton.edu/front)
provides distinct lexical senses; [WiC](https://aclanthology.org/N19-1128/)
and [XL-WiC](https://aclanthology.org/2020.emnlp-main.584/) supply evaluated
context-sensitive sense comparisons, including multilingual examples.
A compact word-sense disambiguator is worth benchmarking against local
Qwen and specialized models; [EMNLP 2025](https://aclanthology.org/2025.emnlp-main.45/)
reports a compact distilled model matching or beating its larger teacher
under specific conditions. This patch has not yet run those benchmarks.

## Historical gate reconciliation

Exact PR CI discovered six changes in historical projections when the newly
authored test fixtures entered the automatic AST-extracted comparison deck.
Each is intentional: one recognized additional literal color, two correct
new typed conclusions, two new local insufficient outcomes, and one old
unsupported color answer now withheld. Both baseline revisions and full
five-field candidate projections are pinned for all six. No prompt is
excluded; any changed or missing expected delta and every other difference
continues to fail the gate. Local historical decks: 2,879 and 4,468 cases,
exactly six verified intentional deltas each, zero unexpected; chained
1,014/1,014 and unary 2,200/2,200. The local full chat gate could not launch
because PyTorch is not installed in this workspace; hosted CI remains required.
