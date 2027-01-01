# Everyday Italian: bounded native grammar and optional specialist draft (lab)

## What changed
Direct English ↔ Italian display translation only. Existing verified local
phrase/grammar routes remain first; direct native expansion composes complete
first-person singular/plural shopping, requests, quantities and literal
units, up to two coordinated items, explicit negation, object/color/possessive
and location clauses. Every new output must reparse to its unique source
signature. No word-by-word improvisation, conversion of units, general
grammar, change to the Latin/Sumerian paths or automatic training. A result
outside this bounded grammar is not certified.

A known ambiguous standalone clause such as Italian `Ci siamo?` or
`Pronto?`, or English unqualified `glasses`, presents possible readings
instead of silently selecting one. Verified neighbouring sentences are retained
in each complete alternative where possible (e.g. the New Year greeting);
ambiguous panino/panini is not certified as a bread roll or sandwich.
The original is retained. This does not
implement general contextual disambiguation. The local draft checks detect
selected explicit negation, quantity, unit, color, object, possessive,
personal-object and riverbank markers; a mismatch withholds the draft.
These checks can reject valid idioms or implicit expressions and miss
subtle errors. Even a draft that passes remains **unverified**. A recognized
first-person Italian marked-gender form can include a source grammar note,
not an inferred user identity. No source text, translation, or private
memory is written or sent to the cloud by this feature.

## Optional specialist engine (not bundled, not a fluency claim)
The separate **Use installed offline Italian specialist (experimental draft)**
checkbox is for typed English/Italian only and is hidden unless the matching
exact model files and tested package versions are already locally present.
No setup button or one-click Windows specialist preparation is certified. It does not modify ordinary chat,
automatic replies, Ollama selection, permissions, or offline lock. An explicit
specialist choice does not fall back to Ollama or cloud. Native matches still
take priority. The specialist uses one local CPU int8 CTranslate2 model,
one intra/inter thread, SentencePiece, beam 4, at most 128 input/output
tokens and one bounded sentence. No Stanza or pickle loading. It is separate
from the existing optional Ollama choice. Missing assets, unsupported
runtime or unsuitable input return unavailable and preserve the original.

For an explicit optional setup, close MOCHI. Download the exact official
Argos packages yourself while online, only if you choose this optional
feature, and use the prepared MOCHI Python environment. No automatic download
or dependency installation is performed by startup or this translator.

- EN→IT: https://argos-net.com/v1/translate-en_it-1_0.argosmodel
- IT→EN: https://argos-net.com/v1/translate-it_en-1_0.argosmodel
- Optional tested CPU dependencies: CTranslate2 4.6.0 and SentencePiece 0.2.1
  from https://pypi.org/project/ctranslate2/4.6.0/ and
  https://pypi.org/project/sentencepiece/0.2.1/ . Install only explicitly
  in the intended isolated environment (Windows wheels available, not
  verified running on Arthur's hardware).
- From `MOCHI 2.0`, using its prepared Python interpreter:
  `python -m mochi_model.italian_mt --direction en-it --import-model <local-file>`
  and respectively `--direction it-en`. The command validates exact
  whole archive size/hash, imports only five pinned direct model/metadata
  members, rejects symlinks and existing modified model files,
  and never overwrites personal data. No network call is made by import.

Official package index https://github.com/argosopentech/argospm-index ;
observed SHA256 of the exact HTTPS archives:
- en-it: 87,660,780 bytes, dde2180001a47904ecbbd688a41e35db8a040e4fd5b52e4f29b4bb499516ab32
- it-en: 87,190,224 bytes, d2dd23b8b702f612b8127f07c7a0391f5f2a8b93344e6ddc9dd93c81824e85cb

These are observed pins, not publisher-signed checksums. The model owner's
explicit direction-specific license audit is at
https://community.libretranslate.com/t/model-licenses-for-argos-translate/2442
and https://github.com/argosopentech/argos-translate/issues/533 ;
the metadata/archive itself lacks a license field. The owner's published
CC0 intent is positive primary evidence, not an independent determination
of every upstream corpus/third-party component. No weights or runtime
wheels are redistributed. Keep source and attribution notices; separately
review licensing before any redistribution. The two direct model directories
total ~183 MiB; additional tested packages require disk space and native
libraries. This is not a minimal legacy CPU or Windows install certification.

## Measured experiment
On Linux x86-64, actual direct CPU translations ran with the exact above
archive hashes, CTranslate2 4.6.0 and SentencePiece 0.2.1. The 24 original
evaluation sentences (12 each direction) were formulated with references
and meaning criteria before executing. Agent assessment (not independent
human judgment): raw model 19 meaning passes, 3 material misses, 2 unresolved
ambiguities. Native+guard replay after refining checks with those observed
errors yields 4 native correct, 15 draft meaning passes, 3 withheld (two
material misses and one correct implicit possessive), 2 unresolved
ambiguities. No wrong draft displayed on that replay; it is not a fresh
held-out accuracy claim after tuning.

Separate later 12 fresh examples through the actual specialist function and
preview API function (6 each direction, no native matches) used genuine
local models. Raw model preserved meaning in all 12 by agent review, but
only 10 drafts displayed at execution; two reasonable outputs were
conservatively withheld (Italian `sei persone` and implicit `in tasca`).
This demonstrates both utility and coverage limits, not general fluency;
subsequent guard changes are not counted as independent fresh success.
The real EN archive import and repeat import were verified; the real IT
direct members and inference were verified. No actual Windows installation
or professional bilingual evaluation has been completed. Native grammar and
read-only HTTP/browser tests are independent of optional runtime dependencies.

The earlier separate 32-sentence dedicated engine result was 27/32
meaning passes before this candidate; not a matched comparison to the
present fresh set or the much smaller general Ollama model. Do not promote
on these figures alone. An independently executed closed-grammar suite
matched 170/170 expected translations across both directions, including
fresh combinations of quantities, objects, polarity, location, and
possessives. These verify supported templates, not natural-language fluency.
Preserve native-first bounds, review more unseen
bilingual messages independently, and measure actual target hardware.
