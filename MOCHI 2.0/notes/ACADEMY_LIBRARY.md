# MOCHI Academy: offline books, learning material and kitchen measurements

The canonical chat now includes **Academy** and **Convert** buttons.
No cloud provider or extra dependency is required. A local reference is not
the same as native LLM intelligence: the existing shipped model and its training
corpus remain unchanged while we build a larger, attributed learning collection.

## Books and reference material

The [catalog](../mochi_model/academy_data/catalog.json) records every book's
author, type, rights, source, exact byte counts and SHA-256 checksums. The core shelf includes five
complete public-domain eBooks with their original Project Gutenberg credits
and license; see the separate classics companion below for additions:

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

- `Academy` — list the current locally verified titles (18 with the classics companion).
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

A ready-to-use [training source](../mochi_model/academy_data/training_qa.txt) is included and verified against the exporter. The lesson export writes 270 original, attributed Q/A examples: 208 prepared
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
training export now contains 270 attributed Q/A records including unit
exercises; it is not automatically ingested into the shipped native corpus.


### Two original offline cookbooks

- [From Flour to Oven: Breads, Flatbreads and Pizza](../mochi_model/academy_data/breads-pizza.txt):
  everyday yeast bread, whole-wheat oat rolls, skillet flatbread, basic pizza dough,
  tomato cheese pizza and sheet-pan vegetable pizza. Includes metric working
  measurements, approximate US customary quantities and separate imperial-unit
  definitions, raw-flour handling and leftover guidance.
- [Everyday Pots and Pantry: Stews, Meats, Plant Drinks and Mayonnaise](../mochi_model/academy_data/stews-pantry.txt):
  beef, chicken-chickpea and lentil stews; chicken thighs, pork chops and
  meatballs; cooked oat drink, roasted almond drink, pasteurized-egg mayo and
  egg-free aquafaba dressing; white/brown rice, fried rice and rice storage. Canadian safe internal temperatures are clearly
  distinguished from approximate cooking times. The 24-hour plant-drink, 2-day
  dressing and 3-day cooked-leftover limits are conservative recipe choices,
  not tested commercial shelf-life guarantees. No infant formula, shelf-stable
  preservation or dairy equivalence is claimed.

The safety sections summarize [Health Canada cooking temperatures](https://www.canada.ca/en/health-canada/services/general-food-safety-tips/safe-internal-cooking-temperatures.html),
[Health Canada egg safety](https://www.canada.ca/en/health-canada/services/meat-poultry-fish-seafood-safety/eggs.html),
[FDA flour guidance](https://www.fda.gov/food/buy-store-serve-safe-food/handling-flour-safely-what-you-need-know),
[FDA egg safety](https://www.fda.gov/food/retail-food-industryregulatory-assistance-training/assuring-safety-eggs-and-menu-and-deli-items-made-raw-shell-eggs),
[FoodSafety.gov handling guidance](https://www.foodsafety.gov/keep-food-safe/4-steps-to-food-safety)
and other attributed government references in the books (checked December 30,
2026). Recipes and prose are newly written for MOCHI, not copied cookbooks.

29 additional curated Q/A entries and exact natural paraphrases are available
in ordinary chat: `How do I make bread?`, `How to make pizza?`, `How do I make
mayo?`, `How do I make oat milk?`, and the specific stew and meat recipes.
The reader also supports `Book: breads-pizza 1` and `Book: stews-pantry 1`.
Unlisted dishes do not receive a fabricated Academy answer. These references
are local and included in the optional training export; shipped native weights
and original corpus are unchanged.

### Short recipe questions and missing-source review

The local chat accepts concise exact aliases such as `bread recipe`,
`pizza recipe`, `recipe for beef stew`, `oat milk recipe` and
`mayonnaise recipe`. Unspecified recipes are not invented. For example,
`barley pilaf recipe` asks permission to check a reliable source rather than
extrapolating an unlisted recipe. White, brown and fried rice have explicit
local lessons with [rice-specific safety guidance](https://www.food.gov.uk/sites/default/files/media/document/sfbb-chinese-05-cooking-04-rice_0.pdf).

Answer yes to receive the local attachment or explicitly selected HTTPS
source workflow; answer no to decline. The offline lock is never changed
by this decision. With it enabled, no online source is read; attach a
local document instead. If web reads are enabled, an affirmative response
followed by a specific HTTPS URL uses the existing read-only source scanner
and retains an unverified observation for review, not an automatically
accepted fact. An unrelated chat turn cancels the pending request.

### Historical Gilgamesh and Latin study companion

The separately pinned `packs/academy-classics.zip` contains three complete
Project Gutenberg **plain-text editions** with credits and redistribution license
retained byte-for-byte:

- [An Old Babylonian Version of the Gilgamesh Epic](https://www.gutenberg.org/ebooks/11000)
  (1920), Morris Jastrow Jr. and Albert T. Clay, Yale University Press. It
  contains their introduction, commentary, transliteration and English
  translation of two fragmentary Old Babylonian (Akkadian) tablets. It is not
  a complete translation of the later twelve-tablet epic, and not a
  Sumerian-language text. Missing lines and conjectures are not reconstructed.
- [Latin for Beginners](https://www.gutenberg.org/ebooks/18251)
  (1909/1911), Benjamin L. D'Ooge, with 79 lessons, vocabulary and exercises.
- [New Latin Grammar](https://www.gutenberg.org/ebooks/15665)
  (1918 revised edition), Charles E. Bennett, reference grammar and examples.

These historic editions are public-domain works; the digital editions retain
Project Gutenberg's own credits and license. No modern translation or
illustrated/scanned plates have been copied. The archive records exact raw and
gzip sizes and hashes: 1,730,761 original bytes, 567,502 stored archive bytes,
SHA-256 `8cb57526e3efe0ffe98121ede0ad597c282c6ddb8a579945600cbe2402eea167`.
The preflight checks the fixed archive bytes without extraction, and reading
validates the selected gzip member and original text against its catalog.
The legacy opening manifest stays at 45 entries; there is only one copy of
each new book. Signed updates refuse replacing a modified companion.
Existing Latin dictionaries and the Sumerian literary source guide remain
distinct and unchanged.

Use `Book: gilgamesh 1`, `Book: gilgamesh sections`,
`Book: gilgamesh pennsylvania translation`, `Book: gilgamesh yale translation`,
`Book: latin-beginners lesson 1` (through 79),
`Book: latin-grammar 1`, or `Find in book: latin-grammar | declension`.
Named sections show a verified opening passage rather than inventing a chapter
or claiming a complete section summary. Full local reader pages remain accessible.
The source books and the independently bounded translator are separate:
historical text is not executable guidance, and importing a textbook does not
make the model fluent. Sumerian directions remain limited to lexical
references; Latin and Italian use existing verified limited constructions.
English/Italian optional explicit local-model drafts remain unverified. Arbitrary
whole-document translation across the four languages is not implemented.
