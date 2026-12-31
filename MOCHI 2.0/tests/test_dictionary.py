"""Real offline dictionary assets, guarded lookup and explicit vocabulary export."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, dictionary, panel, talk
from mochi_model.model.dataset import records
from run import build_runtime


class DictionaryTests(unittest.TestCase):
    def test_full_asset_actual_counts(self):
        manifest = dictionary._manifest()
        con = dictionary._connect()
        try:
            self.assertEqual(con.execute("SELECT COUNT(DISTINCT lemma) FROM word").fetchone()[0], 147306)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM sense").fetchone()[0], 117659)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM word").fetchone()[0], 206941)
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("DELETE FROM sense")
        finally:
            con.close()
        self.assertEqual(manifest["counts"]["unresolved"], 0)

    def test_multiple_senses_synonyms_and_inflections(self):
        senses = dictionary.lookup("BANK")
        self.assertTrue(any("financial institution" in sense["definition"] for sense in senses))
        self.assertTrue(any("sloping land" in sense["definition"] for sense in senses))
        self.assertTrue(all(s["synonyms"] for s in senses))
        self.assertEqual(dictionary.lookup("children")[0]["lemma"], "child")
        self.assertEqual(dictionary.lookup("dogs")[0]["lemma"], "dog")
        self.assertTrue(dictionary.lookup("ice cream"))

    def test_contextual_senses_distinguish_prestige_and_difference(self):
        prestige = dictionary.contextual_senses("distinction", "She earned distinction and high status through her eminence.")
        self.assertEqual(prestige["status"], "likely")
        self.assertIn("high status", prestige["senses"][0]["definition"])
        difference = dictionary.contextual_senses("distinction", "A distinction between two different things.")
        self.assertEqual(difference["status"], "likely")
        self.assertIn("discrimination between", difference["senses"][0]["definition"])
        self.assertEqual(dictionary.contextual_senses("distinction", "They made a distinction.")["status"], "uncertain")
        self.assertEqual(dictionary.contextual_senses("zzyyzziqqqq", "This is a mystery.")["status"], "not_found")
        self.assertIn("Possible meanings", dictionary.handle("Sense: distinction | they made a distinction."))
        self.assertIn("up to 500", dictionary.handle("Sense: distinction"))
        bank = dictionary.contextual_senses("bank", "The river currents flow past the bank.")
        self.assertEqual(bank["status"], "likely")
        self.assertIn("sloping land", bank["senses"][0]["definition"])
        physical = dictionary.contextual_senses("structure", "The structure is a building constructed from stone.")
        self.assertEqual(physical["status"], "likely")
        self.assertIn("thing constructed", physical["senses"][0]["definition"])
        organized = dictionary.contextual_senses("structure", "The structure is the arrangement of parts in a complex organization.")
        self.assertEqual(organized["status"], "uncertain")
        implied = dictionary.contextual_senses("connotation", "The connotation is an implied meaning or suggestion beyond the literal word.")
        self.assertEqual(implied["status"], "likely")
        self.assertIn("implied or suggested", implied["senses"][0]["definition"])

    def test_invalid_or_unknown_words_not_guessed(self):
        self.assertEqual(dictionary.lookup("zzyyzziqqqq"), [])
        self.assertIn("won't invent", dictionary.handle("Define: zzyyzziqqqq"))
        self.assertIsNone(dictionary.handle("please plan the day"))
        for term in ("", "x" * 101, "foo\nbar", "'; DROP TABLE word;"):
            with self.assertRaises(ValueError):
                dictionary.lookup(term)

    def test_natural_dictionary_requests_and_reference_boundaries(self):
        for text, word in (("What does meticulous mean?", "meticulous"),
                           ("What is the meaning of resilience?", "resilience"),
                           ("what does penguin mean", "penguin")):
            with self.subTest(text=text):
                self.assertIn(word, dictionary.handle(text).lower())
        self.assertIn(dictionary.SOURCE, dictionary.handle("What does glacier mean?"))
        self.assertIsNone(dictionary.handle("What does zzyyzziqqqq mean?"))
        self.assertIn("won't invent", dictionary.handle("Define: zzyyzziqqqq"))
        for text in ("what does it mean?", "what does that mean", "what does she mean?", "what is the meaning of this?",
                     "what does the alarm mean?", "what does my friend mean?", "I wonder what does snow mean"):
            self.assertIsNone(dictionary.handle(text), text)

    def test_corrupt_chunk_fails_before_database_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("manifest.json", "LICENSE.txt"):
                (root / name).write_bytes((dictionary.ROOT / name).read_bytes())
            chunk = dictionary._manifest()["chunks"][0]
            (root / chunk["file"]).write_bytes(b"x" * chunk["bytes"])
            with self.assertRaisesRegex(dictionary.DictionaryError, "integrity"):
                dictionary.unpack(root, root / "dictionary.sqlite3")
            self.assertFalse((root / "dictionary.sqlite3").exists())

    def test_owner_selected_export_is_attributed_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            terms = root / "terms.txt"
            terms.write_text("bank\nchild\nchild\nzzyyzziqqqq\n")
            output = root / "vocabulary.txt"
            result = dictionary.export_terms(terms, output)
            rows = records(output.read_text())
            self.assertEqual(len(rows), result["records"])
            self.assertEqual(result["missing"], ["zzyyzziqqqq"])
            self.assertTrue(all(r[0] == dictionary.SOURCE for r in rows))
            self.assertEqual(output.with_suffix(".LICENSE.txt").read_bytes(),
                             (dictionary.ROOT / "LICENSE.txt").read_bytes())
            with self.assertRaises(ValueError):
                dictionary.export_terms(terms, output)

    def test_chat_panel_lookup_bypasses_model_and_ollama(self):
        class NoModel:
            def generate(self, **kwargs):
                raise AssertionError("Dictionary must not invoke native inference")
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK":"1"}), \
                patch.object(brain, "_call", side_effect=AssertionError("No external provider")) as net, \
                patch.object(talk, "STATES", {}):
            app = MochiApplication(build_runtime(Path(tmp)))
            app.connect_agent(agent_id="mochi-local", identity={"name":"Mochi"},
                adapter=brain.BrainAdapter(NoModel()), consent=True, operator_authorized=True,
                declared_capabilities=["text_generation"])
            self.assertIn("147,306", panel.handle(app, "mochi-local", "dictionary"))
            result = talk.respond(app, "mochi-local", "Define: bank", session_id="lexicon-test")
            self.assertIn("financial institution", result["text"])
            self.assertIn("Princeton WordNet 3.0", result["text"])
            self.assertNotIn("Teach:", result["text"])
            sense = talk.respond(app, "mochi-local", "Sense: distinction | she earned high status and eminence.", session_id="lexicon-test")
            self.assertIn("Likely sense", sense["text"])
            self.assertIn("high status", sense["text"])
            self.assertIn("No memory was changed", sense["text"])
            self.assertFalse(net.called)


if __name__ == "__main__":
    unittest.main()
