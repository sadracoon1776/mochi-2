# MOCHI's local English dictionary

MOCHI bundles Princeton **WordNet 3.0**, a licensed English lexical database,
not Oxford's proprietary dictionary. The original source is
[WordNet-3.0.tar.gz](https://wordnetcode.princeton.edu/3.0/WordNet-3.0.tar.gz).
The full [redistribution license](../mochi_model/lexicon/LICENSE.txt) and
[provenance/checksum manifest](../mochi_model/lexicon/manifest.json) travel with
the data. Cite George A. Miller (1995), *WordNet: A Lexical Database for English*,
Communications of the ACM 38(11), and Christiane Fellbaum (1998),
*WordNet: An Electronic Lexical Database*, MIT Press.
See the [project's licensing page](https://wordnet.princeton.edu/license-and-commercial-use).

The original archive was parsed without running its bundled programs. The
result has 147,306 distinct indexed strings, 117,659 synsets, 206,941 word-sense
pairs and 5,940 distinct irregular forms. The indexed-string count is the
actual parsed archive count, not the slightly different published aggregate.
The four parts of speech, ordered senses, glosses, synonyms and morphological
exceptions are retained. The source's full semantic relationship graph is not
included in this compact lexical reference.

## Use from the main chat

- Click **Dictionary** to see the local resource and commands.
- `Define: bank` returns separate noun/verb senses, not one guessed meaning.
- `Synonyms: curious` shows synonyms in their respective senses.
- `Define: children` resolves irregular morphology.
- Unknown entries explicitly say they are not found. Dictionary lookups do not
  invoke the native model, Ollama, a web service, or training.
- Ordinary chat is unchanged. Lookups are explicitly attributed reference
  material, not evidence of raw-model comprehension.

The 5.84 MB compressed dataset is bundled in numbered parts. On first lookup
MOCHI checks the license and SHA-256 manifest, decompresses the bounded
18.53 MB SQLite database into a private temporary folder and opens it
read-only. No extra Python dependency or setup download is needed. Missing
or corrupt data fails closed without falling back to a web dictionary.

## Use as a native-model learning source

Keep the full lexical reference separate from the small chat corpus. To make
a curated vocabulary training source, save one word or short phrase per line to
`terms.txt`, then run from `MOCHI 2.0`:

```sh
python -m mochi_model.dictionary --terms terms.txt --output vocabulary.txt
```

The explicit export includes up to two senses per selected term with
attributed Q/A records and the full license alongside. It reports missing terms
and any definitions too long for the dataset grouping limit; it does not
overwrite existing files. The output is suitable for a separately reviewed
training dataset, not automatically appended to the shipped corpus or model.
Preserve the WordNet license when distributing derivative records. Use the
grouped split and candidate training process in [NATIVE_EVALUATION.md](NATIVE_EVALUATION.md)
to test improvements before promoting an experimental checkpoint.

## Rebuild from verified source

Only if rebuilding the bundled reference, download the pinned Princeton
archive while connected and run:

```sh
python tools/build_lexicon.py WordNet-3.0.tar.gz new-lexicon
```

The builder checks the exact source archive digest, reads named data members,
copies the supplied license, validates record counts and cross-references, and
generates a manifest and compressed parts. It refuses to overwrite an existing
directory. No network request is made by the builder.
