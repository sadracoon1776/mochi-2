"""Selected indexed guide words are not contextual translations."""
import unittest
from unittest.mock import patch
from mochi_model import sumerian_reference as s, translation_display as t


class IndexedReadingTests(unittest.TestCase):
    def test_indices_and_attested_overlap(self):
        # ETCSL manual §2.2: conventional examples; ePSD2 article IDs
        # attest overlapping writings, so neither guide is a unique reading.
        expected = {
            "gu": {"o0028484", "o0028495", "o0028503"},
            "gu₂": {"o0028484", "o0028495", "o0028503"},
            "gu₃": {"o0028495", "o0028503"},
        }
        for target in ("en", "it", "la"):
            for form, ids in expected.items():
                state, data = s.interpretation(form, "sux", target)
                self.assertEqual(state, "matched")
                self.assertEqual(data["normalized_input"], form)
                self.assertEqual({r["entry_id"] for r in data["candidates"]}, ids)
                self.assertTrue(data["multiple_entries"])
                self.assertFalse(data["context_resolved"])
                self.assertFalse(data["complete_sense_inventory"])
                self.assertIn("sign number alone cannot settle", s.render_interpretation(data))
                self.assertTrue(all(form in r["selected_writings"] for r in data["candidates"]))
            for alias, canonical in (("gu2", "gu₂"), ("gú", "gu₂"), ("gu3", "gu₃"), ("gù", "gu₃"), ("gu\u0301", "gu₂")):
                self.assertEqual(s.interpretation(alias, "sux", target), s.interpretation(canonical, "sux", target))

    def test_reverse_only_matching_headword(self):
        for source, words in (("en", ("thread", "neck", "voice")), ("it", ("filo", "collo", "voce")), ("la", ("filum", "collum", "vox"))):
            for word, guide, oid in zip(words, ("thread", "neck", "voice"), ("o0028484", "o0028495", "o0028503")):
                state, data = s.interpretation(word, source, "sux")
                self.assertEqual(state, "matched")
                self.assertEqual(data["candidate_count"], 1)
                self.assertEqual(data["candidates"][0]["entry_id"], oid)
                self.assertEqual(data["candidates"][0]["matched_english_guides"], [guide])
                self.assertFalse(data["context_resolved"])

    def test_display_scope_abstention_and_integrity(self):
        for text, source, target in (("AN", "sux", "english"), ("gu9", "sux", "english"),
                ("Buon anno, come stai?", "it", "sumerian"), ("gu₂ gu₃", "sux", "italian")):
            result = t.preview_with_local_model(text, target, None, "owner", source=source)
            self.assertEqual(result["status"], "unavailable")
            self.assertIsNone(result["translation"])
        for target in ("english", "italian", "latin"):
            result = t.preview_with_local_model("gu3", target, None, "owner", source="sux")
            self.assertEqual(result["status"], "lexical_reference")
            self.assertIsNone(result["translation"])
            self.assertEqual(result["lexical_interpretation"]["normalized_input"], "gu₃")
        with patch.object(s, "ROWS", s.ROWS[:-1]):
            self.assertEqual(s.interpretation("gu3", "sux", "en"), ("integrity_failed", None))
