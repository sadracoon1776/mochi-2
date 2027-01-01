# Small typed-translator glossary bridge

The existing 14-entry Sumerian lexical guide is unchanged. It retains ORACC/ePSD2 article identifiers and alternative selected English guide meanings. The typed translator may present independently authored common Italian and Classical Latin headwords for a subset of those existing English guide labels; it never presents these as contextual Sumerian translations. No dictionary article prose, corpus, or copyrighted translation is reproduced. Unmapped meanings remain visible in English, and an unmatched or multiword query is withheld.

Reference checks for the small guide-word table (offline use does not fetch these pages):

| English guide | Italian reference | Latin reference |
|---|---|---|
| king | [re](https://dictionary.cambridge.org/dictionary/italian-english/re) | [rex](https://atlas.perseus.tufts.edu/dictionaries/entry/urn%3Acite2%3Ascaife-viewer%3Adictionary-entries.atlas_v1%3Alat.ls.perseus-eng2-n41625/) |
| bread | [pane](https://dictionary.cambridge.org/dictionary/italian-english/pane) | [panis](https://cld.bbaw.de/lemma/lat/panis) |
| food | [cibo](https://dictionary.cambridge.org/dictionary/italian-english/cibo) | [cibus](https://atlas.perseus.tufts.edu/dictionaries/entry/urn%3Acite2%3Ascaife-viewer%3Adictionary-entries.atlas_v1%3Alat.ls.perseus-eng2-n7957/) |
| bull | [toro](https://dictionary.cambridge.org/dictionary/italian-english/toro) | [taurus](https://atlas.perseus.tufts.edu/dictionaries/entry/urn%3Acite2%3Ascaife-viewer%3Adictionary-entries.atlas_v1%3Alat.ls.perseus-eng2-n47579/) |
| house | [casa](https://dictionary.cambridge.org/dictionary/italian-english/casa) | [domus](https://atlas.perseus.tufts.edu/dictionaries/entry/urn%3Acite2%3Ascaife-viewer%3Adictionary-entries.atlas_v1%3Alat.ls.perseus-eng2-n14720/) |
| temple | [tempio](https://dictionary.cambridge.org/dictionary/italian-english/tempio) | [templum](https://cld.bbaw.de/lemma/lat/templum) |
| water | [acqua](https://dictionary.cambridge.org/dictionary/italian-english/acqua) | [aqua](https://cld.bbaw.de/lemma/lat/aqua) |
| deity | [divinità](https://dictionary.cambridge.org/dictionary/italian-english/divinita) | not mapped |
| god | [dio](https://dictionary.cambridge.org/dictionary/italian-english/dio) | [deus](https://atlas.perseus.tufts.edu/dictionaries/entry/urn%3Acite2%3Ascaife-viewer%3Adictionary-entries.atlas_v1%3Alat.ls.perseus-eng2-n13573/) |
| goddess | [dea](https://dictionary.cambridge.org/dictionary/italian-english/dea) | [dea](https://atlas.perseus.tufts.edu/dictionaries/entry/urn%3Acite2%3Ascaife-viewer%3Adictionary-entries.atlas_v1%3Alat.ls.perseus-eng2-n12362/) |
| heart | [cuore](https://dictionary.cambridge.org/dictionary/italian-english/cuore) | [cor](https://atlas.perseus.tufts.edu/dictionaries/entry/urn%3Acite2%3Ascaife-viewer%3Adictionary-entries.atlas_v1%3Alat.ls.perseus-eng2-n11124/) |
| hand | [mano](https://dictionary.cambridge.org/dictionary/italian-english/mano) | [manus](https://cld.bbaw.de/lemma/lat/manus) |
| head | [testa](https://dictionary.cambridge.org/dictionary/italian-english/testa) | [caput](https://cld.bbaw.de/lemma/lat/caput) |

The Latin source is Lewis & Short, *A Latin Dictionary* (1879), as digitized by Perseus / the CLD. The Italian reference checks were at Cambridge's Italian–English Dictionary. The table is a limited guide-word aid, not a new scholarly source about Sumerian, corpus, or proof of contextual equivalence.

## Explicit alternative readings and provenance

The **Electronic Pennsylvania Sumerian Dictionary (ePSD2)** is directed by Steve Tinney at the University of Pennsylvania with Philip Jones, Niek Veldhuis and other contributors ([official ORACC project list](https://oracc.museum.upenn.edu/projectlist.html)). The [Sumerian lemmatization primer](https://oracc.museum.upenn.edu/doc/help/languages/sumerian/sumerianprimer/index.html) distinguishes citation forms, writings and lexical annotations. A sign's transliteration is not necessarily a single lemma. In the existing guide, e₂ matches four selected entries; the [ORACC E₂ sign list](https://oracc.museum.upenn.edu/osl/signlist/l0069/o0000180/) documents those writings and additional readings beyond this sample. Similarly, the [NINDA₂ sign list](https://oracc.museum.upenn.edu/osl/signlist/l0078/o0000483/) documents more readings than the two selected here. The absence of a reading in our small local guide is not evidence it was absent historically. The sign list is CC0; ePSD2 entries are attributed under [ORACC's default CC BY-SA 3.0](https://oracc.museum.upenn.edu/doc/about/licensing/).

The display endpoint retains its original lexical text and adds a structured `lexical_interpretation` object. It records each matching entry ID and article URL, selected writings, guide senses, match basis (citation form, writing, or guide word), matched input guide words, available Italian/Latin guide equivalents, and unmapped senses. It explicitly flags multiple entries and multiple selected senses; it never ranks them or marks context resolved. Reverse lookups separate the actual matching input guide from other senses of the same entry. A query matching only a citation form is labeled as such, not an attested selected writing. Source URLs are citation metadata; the runtime fetches nothing. No new corpus passages, additional lexical senses, or claims about sentence grammar have been added.

The bundled `academy_data/sumerian-texts.txt` separately identifies the Oxford ETCSL editorial project (Black, Cunningham and colleagues) and its literary source editions. Those are not the source of this lexical table. No ETCSL translations have been imported or relicensed. The system can offer selected scholarly lexical alternatives, not general Sumerian translation, decipherment, or context-based historical interpretation.
