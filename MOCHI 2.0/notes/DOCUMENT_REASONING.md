# Native document reasoning

The same primary chat interface accepts local .html and .htm files using
Add a document. Static text is parsed with Python's HTML parser, not
rendered in a browser. Embedded scripts, styles, templates, visibly marked
hidden subtrees and remote assets are not executed or fetched. It is
not a full CSS layout/browser renderer. All extracted content is data,
not an instruction or a verified fact.

## How to use

Upload a short source document with explicit premises, then type:

    Analyze document 1: Where is the token?
    Analyze documents 1, 2: Where is the token?

Up to three explicitly selected documents can supply premises. They are
considered together; a shared or repeated source is not independent proof.
Missing or incompatible premises cannot be silently ignored.

Or, with text directly in the chat (nothing is saved as a lesson). The
primary single-line chat supports the delimiter `|| Question:`:

    Analyze text: Fern needs shade. Fern requires moist soil. || Question: Where should I grow Fern?

MOCHI can return a location with both required conditions, while
acknowledging that the input does not establish a specific place.
A source can also enumerate options (newline before Question is an
alternative for multiline clients):

    Analyze text: Fern needs shade. Fern needs moist soil.
    Courtyard has shade and moist soil. Porch has shade.
    Question: Which location meets Fern's requirements?

The existing deterministic paths are reused for containment, comparisons,
counting, explicit conditions and logical implications. The new requirement
path checks every stated attribute using exact terms; missing information
is not treated as evidence of absence. A source may omit attributes.
The analysis returns a conditional conclusion and a method explanation,
and the structured chat reply carries the original supporting premises.
It checks corresponding owner-taught answers where available, without
overwriting them or claiming different wording proves contradiction.

For explicit analysis, the complete short source and question must fit
the bounded grammar (up to 1900 combined characters; nonempty lines are
premise boundaries). Longer documents should be narrowed to a complete
excerpt; unrecognized facts are not silently dropped. Unsupported free-form
questions abstain. These commands neither train the neural weights nor
execute instructions inside a document. The existing document retrieval
path remains available for longer prose.

## Measured initial result (real local HTTP interface)

The baseline main commit 16f2e86 rejected all 11 HTML uploads and
returned unknown for a pasted multi-premise analysis command. The
candidate accepted all 11 uploads:
- Seven supported deductions (requirements, location, nested containment,
  age ordering, implications, quantities and hidden-content exclusion).
- Two recognized uncertain/contradictory cases abstained correctly.
- A document containing an embedded teaching instruction and a narrative
  question outside the supported grammar were both declined safely.

A separate pasted-text containment question returned the correct nested
location, and the saved HTML answer survived a full app restart. These
are tests of bounded source reasoning, not evidence of general free-form
language understanding. No weights were modified. No independent external
fact-checking is implied by the result.
