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

    def test_invalid_or_unknown_words_not_guessed(self):
        self.assertEqual(dictionary.lookup("zzyyzziqqqq"), [])
        self.assertIn("won't invent", dictionary.handle("Define: zzyyzziqqqq"))
        self.assertIsNone(dictionary.handle("please plan the day"))
        for term in ("", "x" * 101, "foo\nbar", "'; DROP TABLE word;"):
            with self.assertRaises(ValueError):
                dictionary.lookup(term)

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
            self.assertFalse(net.called)


if __name__ == "__main__":
    unittest.main()
