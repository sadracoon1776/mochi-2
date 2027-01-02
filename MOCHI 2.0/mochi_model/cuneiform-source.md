# Offline cuneiform sign palette

The sign reference is an independently generated, bounded projection of the
[Oracc Sign List](https://github.com/oracc/osl/blob/6eab9ceaa0a4e779033806517262e990094949d9/00lib/osl.asl), CC0.
Pinned source SHA256:
`f5cf7a66d381e683e25615c5bb65145870d9d5293dd4d671681d5561cba6c53b`.

The 1,437 canonical encoded sign entries and 7,186 explicit unflagged reading
labels do not constitute a dictionary or a Sumerian grammar. Cuneiform was
used for multiple languages. Forms, obsolete/uncertain readings, and signs
without an exact complete Unicode representation in the selected projection
are omitted. Names and Unicode sequences retain original order and case.
ASCII digits may match subscripted reading values; h may match ḫ if the exact
reading is absent. These are explicitly labelled lookup aliases, not translations.
The selected sign's ID identifies the entry in the pinned source.

The compressed data is loaded only upon explicit lookup and checked against
pinned bytes. To reproduce, pass the exact original ASL file to
`python tools/build_cuneiform_palette.py path/to/osl.asl output.zlib`
from the source checkout. No network calls occur in the builder or runtime.
The original Noto Sans Cuneiform v2.001 OTF is distributed under SIL OFL 1.1
with its license and source receipt. Exact codepoints and transliteration
remain visible if a font does not load. A compound entry may render as multiple
glyphs; visual similarity does not imply semantic identity.
