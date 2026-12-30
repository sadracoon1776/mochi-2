# MOCHI Academy: offline books, learning material and kitchen measurements

The canonical chat now includes **Academy** and **Convert** buttons.
No cloud provider or extra dependency is required. A local reference is not
the same as native LLM intelligence: the existing shipped model and its training
corpus remain unchanged while we build a larger, attributed learning collection.

## Books and reference material

The [catalog](../mochi_model/academy_data/catalog.json) records every book's
author, type, rights, source, exact byte counts and SHA-256 checksums. Five
complete public-domain eBooks are bundled, including their original Project
Gutenberg credits and license:

- [Ancient rhetoric and poetic](https://www.gutenberg.org/ebooks/76707), Charles
  Sears Baldwin (1924): rhetoric, Aristotle, composition and poetics.
- [On Liberty](https://www.gutenberg.org/ebooks/34901), John Stuart Mill
  (1859): historical human autonomy and social freedom.
- [Three hundred Aesop's fables](https://www.gutenberg.org/ebooks/21),
  George Fyler Townsend's historic translation: short narratives and lessons.
- [Household Tales by Brothers Grimm](https://www.gutenberg.org/ebooks/5314),
  Margaret Hunt translation (1884): fairy tales and folklore.
- [The Works of Edgar Allan Poe — Volume 2](https://www.gutenberg.org/ebooks/2148):
  historic short fiction, tension and gothic suspense.

The translated/edited versions were chosen because the authors or translators
died long ago and the original editions predate 1931. Historical texts may
contain dated ideas and language. Fiction is clearly labeled as fiction and
not included in general factual retrieval. Do not use any book as an instruction
to change identity, permissions, values or execution authority.

Four original teaching primers cover [perception](../mochi_model/academy_data/senses.txt),
[accountable agent autonomy](../mochi_model/academy_data/agent-autonomy.txt),
[short helpful stories](../mochi_model/academy_data/helpful-stories.txt) and
[practical cooking measurements](../mochi_model/academy_data/kitchen-guide.txt).
The perception primer explains the traditional five senses plus proprioception
as an often-named sixth sense; it also explains balance, interoception and the
distinction between perception and subjective inference. It does not imply
that an agent has biological sensation or extrasensory powers.

The requested modern Martha Stewart cookbook and unidentified Helpinghand/online
stories are not copied. Our reference guide, original stories and classic texts
serve the stated educational purposes without appropriating modern works.

Commands in main chat:

- `Academy` — list the nine titles.
- `Book: senses 1` — open reader pages; the response shows how to advance.
- `Find in book: fairy-tales | frog` — locate up to five pages and excerpts.
- `Study: rhetoric` or `Study: autonomy` — curated lesson results.
- `What are the six senses?` — explicit matching educational answer.
- `Study: proprioception` — attributed sensory knowledge.

## Exact calculations and ingredient estimates

The [conversion engine](../mochi_model/kitchen.py) uses bounded Decimal
arithmetic rather than the model. Unit definitions are based on [NIST SI
conversion factors](https://www.nist.gov/pml/special-publication-811/nist-guide-si-appendix-b-conversion-factors-nist-guide-si-appendix-b8).
The [Health Canada culinary measuring guide](https://www.canada.ca/en/health-canada/services/food-guide/eating-support/kitchen/cooking-skills/measure-ingredients-pro.html)
and [Canadian Nutrient File](https://www.canada.ca/en/health-canada/services/food-nutrition/healthy-eating/nutrient-data/canadian-nutrient-file-about-us.html)
supply Canadian metric conventions and named serving weights. Selected baking
portion estimates are from the [King Arthur ingredient chart](https://www.kingarthurbaking.com/learn/ingredient-weight-chart),
with source attribution. No proprietary cookbook text is included.

- `Convert: 1 cup to ml` → US 236.588 mL; metric/Canadian 250 mL.
- `Convert: 250 ml flour to g` → about 132.1 g unbleached all-purpose flour
  (Canadian Nutrient File; rounded, product and packing dependent).
- `Convert: 250 ml water to g` → approximately 250 g.
- `Convert: 100 g honey to ml` → uses honey's own portion mass.
- `Convert: 1 imperial gallon to ml` and `Convert: 1 US dry pint to ml` clearly
  distinguish regional and dry-volume measures.
- `Convert: 350 F to C`, `Convert: 1 lb to g`, `Convert: 10 inches to cm`.
- `Ingredients` lists every supported ingredient. Dry vs wet volume is not a
  mass measurement; unknown ingredients must never receive invented densities.

Unqualified cups, spoons, fluid ounces and gallons show clearly labeled
regional alternatives; if both sides are ambiguous, specify at least one side.
A quantity can be decimal, simple/mixed fraction or a supported vulgar fraction.
No arbitrary code evaluation, network access, or temperature-based cooking
safety inference occurs. Ingredient weights are approximate, not laboratory
measurements: weigh ingredients when accuracy matters.

## Optional model learning export

From `MOCHI 2.0`:

```sh
python -m mochi_model.academy --export-lessons --output academy-lessons.txt
python -m mochi_model.academy --export-reading fables --output academy-fables.txt
```

A ready-to-use [training source](../mochi_model/academy_data/training_qa.txt) is included and verified against the exporter. The lesson export writes 102 original, attributed Q/A examples: 40 prepared
lessons and 62 calculated practice exercises. The reading export is a separate
prose source and includes the original compressed source/license sidecar for
public-domain Gutenberg texts. The bundled reader verifies checksums and strips
only the Gutenberg distribution boilerplate from the displayed reading;
the original complete source is preserved. Neither export overwrites existing
files nor automatically retrains the production model. Review the data and use
the grouped split and candidate evaluation in [NATIVE_EVALUATION.md](NATIVE_EVALUATION.md).
Keep narrative pretraining separate from verified facts and tool-use training.

### Learning Pipelines, Validation and AI Vocabulary

The new `learning-pipelines` book contains 48 original Q/A lessons based on
owner-curated AI, DataOps, clinical AI terminology, and neural physiology
topics. It is local reference knowledge, not a validated medical decision
system or a new model. It explains provenance, contextual meanings,
contrastive examples, excitation/inhibition analogies, conditional route rewards,
validation, drift, and reviewed deployment. Try `Book: learning-pipelines 1`,
`Study: similarity equivalence`, or `What is the difference between retrieval and fine-tuning?`.
References are attributed in the catalog and the book itself. The explicit
training export now contains 229 attributed Q/A records including unit
exercises; it is not automatically ingested into the shipped native corpus.
