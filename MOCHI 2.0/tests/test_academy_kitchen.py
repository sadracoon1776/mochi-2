"""Offline reference books and deterministic conversion acceptance."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import academy, brain, kitchen, panel, talk
from mochi_model.model.dataset import records, grouped_split, validate_split, render
from run import build_runtime


class KitchenTests(unittest.TestCase):
    def test_regional_cups_spoons_and_ounces(self):
        result = kitchen.convert("1 cup to ml")
        self.assertIn("236.588 ml", result)
        self.assertIn("250 ml", result)
        result = kitchen.convert("1 fl oz to ml")
        self.assertIn("29.574 ml", result)
        self.assertIn("28.413 ml", result)
        self.assertIn("28.35 g", kitchen.convert("1 oz to grams"))
        self.assertIn("15 ml", kitchen.convert("1 metric tbsp to ml"))
        self.assertIn("20 ml", kitchen.convert("1 Australian tbsp to ml"))

    def test_explicit_imperial_us_and_dry_measures(self):
        self.assertIn("4546.09 ml", kitchen.convert("1 imperial gallon to ml"))
        self.assertIn("3785.412 ml", kitchen.convert("1 us gallon to ml"))
        self.assertIn("550.61 ml", kitchen.convert("1 us dry pint to ml"))
        self.assertIn("473.176 ml", kitchen.convert("1 us pint to ml"))

    def test_ingredient_densities_and_dry_wet(self):
        self.assertIn("132.1 g", kitchen.convert("250 ml flour to g"))
        self.assertIn("250 g", kitchen.convert("250 ml water to g"))
        self.assertIn("21.5 g", kitchen.convert("15 ml honey to grams"))
        self.assertIn("15 ml", kitchen.convert("21.5 g honey to ml"))
        self.assertIn("103.1 g", kitchen.convert("100 ml whole milk to g"))
        self.assertIn("195.5 g", kitchen.convert("250 ml dry rice to g"))
        self.assertIn("166.9 g", kitchen.convert("250 ml cooked rice to g"))
        self.assertIn("approximate", kitchen.convert("100 g sugar to ml"))
        self.assertIn("volume is the same unit for dry and wet", kitchen.convert("1 metric cup flour to ml"))

    def test_mass_length_temperature_and_fraction(self):
        self.assertIn("453.592 g", kitchen.convert("1 lb to g"))
        self.assertIn("2.54 cm", kitchen.convert("1 inch to cm"))
        self.assertIn("176.667 c", kitchen.convert("350 F to C"))
        self.assertIn("-40 c", kitchen.convert("-40 F to C"))
        self.assertIn("118.294 ml", kitchen.convert("½ us cup to ml"))
        self.assertIn("375 ml", kitchen.convert("1 1/2 metric cups to ml"))
        self.assertIn("12.5 ml", kitchen.convert("2 1/2 metric tsp to ml"))
        self.assertIn("2.54 cm", kitchen.convert("1 in in cm"))

    def test_unknown_and_impossible_conversions_fail_closed(self):
        for query in ("1 ml to g", "1 cup unknown flour to g", "1 oz to ml", "1 cup rice to grams",
                      "1 g to cm", "1/0 cup to ml", "-2 g to oz", "1 cup to tbsp", "1 f water to c",
                      "nan ml to g"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                kitchen.convert(query)
        self.assertIsNone(kitchen.handle("hello"))
        self.assertIn("250 ml", kitchen.handle("Convert:1 metric cup to ml"))

    def test_natural_conversion_uses_existing_unit_factors(self):
        for query, expected in (
            ("How many centimeters are in a meter?", "100 cm"),
            ("How many millimetres are in 2 metres?", "2000 mm"),
            ("How many grams in one kilogram?", "1000 g"),
            ("How many ml are in an imperial pint?", "568.261 ml"),
            ("How many US cups are in a liter?", "4.227 us cup"),
        ):
            with self.subTest(query=query):
                self.assertIn(expected, kitchen.handle(query))
        self.assertIn("different", kitchen.handle("How many grams are in a cup?"))
        self.assertIn("Temperature values and temperature differences", kitchen.handle("How many c are in a f?"))
        self.assertIsNone(kitchen.handle("How many people are in a room?"))
        self.assertIsNone(kitchen.handle("How many grams are in a cup of unknown powder?"))

    def test_region_round_trip_units(self):
        # Ensure exact core base constants, not rounded display factors.
        self.assertEqual(kitchen.US_GAL / 16, kitchen.US_CUP)
        self.assertEqual(kitchen.UNIT["imperial fl oz"][2] * 160, kitchen.IMP_GAL)


class RecipeWordingTests(unittest.TestCase):
    def test_unlisted_culinary_request_is_recognized_without_invented_recipe(self):
        self.assertEqual(kitchen.recipe_subject("How do I make blueberry casserole?"), "blueberry casserole")
        self.assertIsNone(kitchen.recipe_subject("How do I make a wooden bookshelf?"))
        self.assertIsNone(academy.handle("How do I make blueberry casserole?"))


class AcademyTests(unittest.TestCase):
    def test_every_bundled_reference_verified_readable_and_bounded(self):
        books = academy.catalog()
        self.assertEqual(len(books), 20)
        self.assertEqual(sum(b["gutenberg"] for b in books.values()), 10)
        for key, book in books.items():
            with self.subTest(book=key):
                content = academy._text(key)
                pages = academy._pages(key)
                self.assertGreater(len(content), 1000)
                self.assertGreater(len(pages), 0)
                self.assertTrue(all(0 < len(p) <= academy.PAGE_CHARS for p in pages))
                self.assertNotIn("*** END OF THE PROJECT GUTENBERG", content)
                self.assertIn(book["title"], academy.read(key))
        self.assertIn("Fiction: not factual evidence", academy.read("fairy-tales"))
        self.assertIn("Historical text", academy.read("liberty"))

    def test_esoteric_reference_distinguishes_legend_from_evidence(self):
        guide = academy._text("emerald-tablets")
        self.assertIn("not a reproduction", guide)
        self.assertIn("different historical alchemical text", guide)
        self.assertIn("not independently authenticated", guide)
        self.assertIn("Historical text:", academy.handle("What are the Emerald Tablets of Thoth?"))
        self.assertIn("1939", academy.handle("Book: emerald-tablets 1"))
        self.assertIn("not a source of factual authority", guide)
        self.assertIn("Book: emerald-tablets", academy.find("emerald-tablets", "Newton"))

    def test_sumerian_source_distinctions(self):
        text = academy._text("sumerian-texts")
        self.assertIn("not a verified Sumerian translation", text)
        self.assertIn("ETCSL 5.6.1", text)
        self.assertIn("CC BY-NC-SA 3.0", text)
        self.assertIn("Historical text:", academy.handle("Tell me about Sumerian texts"))
        self.assertIn("Book: sumerian-texts", academy.find("sumerian-texts", "manuscripts"))

    def test_reference_lookup_and_search(self):
        self.assertIn("proprioception", academy.handle("What are the six senses?").lower())
        self.assertIn("credibility", academy.study("ethos"))
        self.assertIn("Local Academy reference", academy.handle("What is rhetoric?"))
        self.assertIn("Book: fairy-tales", academy.handle("Find in book: fairy-tales | frog"))
        self.assertIn("Unknown book", academy.handle("Book: imaginary"))
        self.assertIn("Use Book", academy.handle("Book: ../private"))
        self.assertIsNone(academy.handle("hello"))
        self.assertIsNone(academy.handle("What is my name?"))

    def test_owner_language_glossary_is_readable_and_attributed(self):
        content = academy._text("language-reasoning").casefold()
        for pair in ("processes and tasks", "distinctions, meaning and connotation", "structure and organization",
                     "intuition, foresight and prediction", "memory, retrieval and continuity",
                     "rehabilitation, control and governance", "observation, inference, evidence and assumption",
                     "intent, objective, capability and allowance", "adaptation, learning, skills and competencies",
                     "meaningful, justified, depth and fairness", "scope, intellect, reliance and dependency",
                     "quantum entanglement", "communication and analysis", "work in progress", "pathing, computing and ai decisions", "neural computation, propagation, convergence and source", "independent thinking, spirit, awareness and values"):
            self.assertIn(pair, content)
        self.assertIn("Language, Meaning and Reasoning", academy.handle("Academy"))
        self.assertIn("difference", academy.handle("Study: observation inference").lower())
        self.assertIn("No", academy.handle("Does knowing a procedure prove an assignment was completed?"))
        self.assertIn("dated expectation", academy.handle("Should a saved prediction be treated as an observed event?"))
        self.assertIn("available input or instrument", academy.handle("What is the difference between observation and inference?"))
        self.assertIn("permission", academy.handle("What is the difference between capability and permission?").lower())
        self.assertIn("not a software knowledge capability", academy.handle("Does quantum entanglement let MOCHI know distant events?"))

    def test_learning_pipeline_glossary_distinguishes_similarity_from_proof(self):
        self.assertIn("Learning Pipelines", academy.handle("Academy"))
        self.assertIn("never sufficient proof", academy.handle("What is the difference between similarity and equivalence?"))
        self.assertIn("without altering model weights", academy.handle("What is the difference between retrieval and fine-tuning?"))
        self.assertIn("not a validated clinical", academy.handle("What is clinical decision support?"))
        self.assertIn("traceability", academy.handle("What is DataOps?"))
        self.assertIn("unmet prerequisite", academy.handle("What is the difference between a prerequisite and a priority?"))
        self.assertIn("not proof of subjective experience", academy.handle("What is reflective self-review in an AI agent?"))

    def test_original_cookbook_safety_and_exact_natural_questions(self):
        books = academy.catalog()
        self.assertIn("original kitchen reference", books["breads-pizza"]["kind"])
        self.assertIn("original kitchen reference", books["stews-pantry"]["kind"])
        baking = academy._text("breads-pizza")
        pantry = academy._text("stews-pantry")
        self.assertIn("https://www.fda.gov/food/buy-store-serve-safe-food/handling-flour-safely-what-you-need-know", baking)
        self.assertIn("https://www.canada.ca/en/health-canada/services/general-food-safety-tips/safe-internal-cooking-temperatures.html", pantry)
        self.assertIn("https://www.canada.ca/en/health-canada/services/meat-poultry-fish-seafood-safety/eggs.html", pantry)
        self.assertIn("not tested commercial shelf-life", pantry)
        for query, answer in (
            ("How do I make bread?", "500 g"),
            ("How to make pizza?", "230°C"),
            ("How do I make chicken stew?", "74°C (165°F)"),
            ("How do I make beef stew?", "600 g beef"),
            ("How to cook pork chops?", "71°C (160°F)"),
            ("How do I make milk?", "not dairy milk"),
            ("How to make oat milk?", "Not dairy milk or infant formula"),
            ("How do I make almond milk?", "tree nuts"),
            ("How do I make mayo?", "pasteurized liquid whole egg"),
            ("How do I make mayo from scratch?", "4°C (40°F)"),
            ("How long does homemade mayonnaise keep?", "2 days"),
            ("Can homemade plant milk replace infant formula?", "No."),
            ("Can I use ordinary raw eggs for homemade mayonnaise?", "No."),
        ):
            with self.subTest(query=query):
                reply = academy.handle(query)
                self.assertIn(answer, reply)
                self.assertIn("Local Academy reference", reply)
        self.assertIn("breads-pizza", academy.find("breads-pizza", "WHOLE-WHEAT OAT ROLLS"))
        self.assertIn("stews-pantry", academy.find("stews-pantry", "HOMEMADE MAYONNAISE"))
        self.assertIn("Local Academy lessons", academy.study("mayonnaise pasteurized"))
        # Do not invent an unlisted recipe or generalize a meat temperature.
        self.assertIn("375–500 mL", academy.direct_question("How do I cook rice?"))
        self.assertIn("24 h", academy.direct_question("How should I store and reheat leftover rice?"))
        self.assertIsNone(academy.direct_question("How do I cook barley pilaf?"))
        self.assertIsNone(academy.direct_question("How do I make a new seafood pie?"))
        self.assertIsNone(academy.direct_question("What temperature should I cook unknown meat?"))

    def test_poetic_constraints_are_educational_references(self):
        self.assertIn("five syllables", academy.handle("What does 5-7-5 mean in a haiku?"))
        self.assertIn("morae", academy.handle("What is a haiku?"))
        self.assertIn("pronunciation", academy.handle("What is a syllable?"))
        self.assertIn("seventeen", academy.handle("Study: haiku syllable count"))
        self.assertIn("CHAPTER 20", academy.find("language-reasoning", "CHAPTER 20"))
        self.assertIsNone(academy.direct_question("Write a poem about a mountain."))

    def test_training_export_separate_and_attributed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "lessons.txt"
            self.assertEqual(len(academy.lessons()), 208)
            self.assertEqual(academy.export_lessons(path), 270)
            self.assertEqual(path.read_bytes(), (academy.ROOT / "training_qa.txt").read_bytes())
            rows = records(path.read_text(encoding="utf-8"))
            self.assertEqual(len(rows), 270)
            train, heldout, _ = grouped_split(path.read_text(encoding="utf-8"))
            validate_split(render(train), render(heldout))
            self.assertTrue(all(s.startswith("MOCHI Academy") for s, _, _ in rows))
            with self.assertRaises(FileExistsError):
                academy.export_lessons(path)
            prose = root / "fables.txt"
            self.assertGreater(academy.export_reading("fables", prose), 100000)
            self.assertTrue(prose.with_suffix(".txt.source.gz").is_file())
            self.assertIn("Aesop", prose.read_text(encoding="utf-8")[:200])

    def test_corrupt_book_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "catalog.json").write_bytes((academy.ROOT / "catalog.json").read_bytes())
            original = academy.ROOT / "senses.txt"
            (root / original.name).write_bytes(b"x" * original.stat().st_size)
            academy._pages.cache_clear()
            academy._text.cache_clear()
            with patch.object(academy, "ROOT", root):
                self.assertIn("integrity check failed", academy.handle("Book: senses"))
            academy._pages.cache_clear()
            academy._text.cache_clear()

    def test_panel_chat_use_real_local_reference_without_model_or_network(self):
        class NoModel:
            def generate(self, **kwargs):
                raise AssertionError("Reference commands must not invoke a model")
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK": "1"}), \
                patch.object(brain, "_call", side_effect=AssertionError("no network")) as net, \
                patch.object(talk, "STATES", {}):
            app = MochiApplication(build_runtime(Path(tmp)))
            app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"},
                adapter=brain.BrainAdapter(NoModel()), consent=True, operator_authorized=True,
                declared_capabilities=["text_generation"])
            self.assertIn("Household Tales", panel.handle(app, "mochi-local", "Academy"))
            self.assertIn("132.1 g", panel.handle(app, "mochi-local", "Convert: 250 ml flour to g"))
            self.assertIn("132.1 g", talk.respond(app, "mochi-local", "Convert: 250 ml flour to g", session_id="test-academy")["text"])
            self.assertIn("proprioception", talk.respond(app, "mochi-local", "Study: proprioception", session_id="test-academy")["text"].lower())
            self.assertIn("pasteurized liquid whole egg",
                          panel.handle(app, "mochi-local", "How do I make mayo?"))
            self.assertIn("230°C", talk.respond(app, "mochi-local", "How to make pizza?", session_id="test-academy")["text"])
            self.assertFalse(net.called)


if __name__ == "__main__":
    unittest.main()
