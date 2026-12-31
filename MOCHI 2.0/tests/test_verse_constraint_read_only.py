"""Independent syntax, ambiguity, public route and privacy controls."""
import unittest
from unittest.mock import patch
from mochi_model import formant, verse_constraints as vc
from test_writing_coordinator import WritingCoordinatorTests

def check(s):
    return vc.inspect(*vc.demand(s))

class VerseConstraintTests(unittest.TestCase):
    def test_variants_canonical_regression(self):
        words={"fire","read","wind","cat"}
        first=formant.pronunciation_subset(words)
        variants=formant.pronunciation_variants_subset(words)
        for w in words:self.assertEqual(variants[w][0],first[w])
        self.assertEqual({len(vc._phones(p)) for p in variants["fire"]},{1,2})
        self.assertEqual(len(variants["wind"]),2)
        self.assertNotIn("qzjflap",formant.pronunciation_variants_subset({"qzjflap"}))
        with self.assertRaises(ValueError):formant.pronunciation_variants_subset({"a!"})
    def test_compact_and_expanded_pronunciations_match(self):
        words={"fire","read","wind","cat","hour","every","wound"}
        formant.lexicon.cache_clear();formant._pronunciation_index.cache_clear()
        try:
            compact=formant.pronunciation_variants_subset(words)
            formant.lexicon()
            self.assertEqual(compact,formant.pronunciation_variants_subset(words))
            self.assertEqual(formant._pronunciation_index.cache_info().currsize,0)
        finally:
            formant.lexicon.cache_clear();formant._pronunciation_index.cache_clear()
    def test_form_pass_and_guidance(self):
        lines="A copper light\nA quiet day\nThe winter night\nThe river's way"
        ok=check("Check verse (lines=4; syllables=4; rhyme=ABAB):\n"+lines)
        self.assertIn("Requested rhyme: met",ok)
        self.assertEqual(ok.count("; target 4: met"),4)
        bad=check("Check verse (lines=4; syllables=5; rhyme=AABB):\n"+lines)
        self.assertIn("Requested rhyme: not met",bad)
        self.assertIn("add syllables",bad)
        self.assertNotIn("copper",bad)
    def test_ambiguity_is_not_a_failure(self):
        self.assertIn("pronunciation-dependent",check("Check verse (syllables=1):\nFire"))
        r=check("Check verse (rhyme=AA):\nWind\nFind")
        self.assertIn("pronunciation-dependent or unknown",r)
        self.assertNotIn("Requested rhyme: not met",r)
        r=check("Check verse (rhyme=AA):\nQzjflap moon\nTune")
        self.assertIn("Unknown or unsupported",r)
        self.assertIn("Requested rhyme: met",r)
        self.assertNotIn("qzjflap",r.lower())
    def test_optional_stress_not_performed_meter(self):
        r=check("Check verse (lexical-stress=10):\nGarden")
        self.assertIn("lexical stress 10; target 10: met",r)
        self.assertIn("No claim about performed meter",r)
    def test_sections_and_repeated_words(self):
        r=check("Check verse (rhyme=AAA):\n[Verse 1]\nThe night\n[Chorus]\nThe light\n[Chorus]\nThe light")
        self.assertIn("identical text",r)
        self.assertIn("Same written end word",r)
    def test_plan_explicit_and_conflict(self):
        r=check("Plan verse (lines=6; rhyme=ABCABC; syllables=5):")
        self.assertIn("Rhyme A: lines 1, 4",r)
        self.assertIn("Target syllables: 5 per line",r)
        self.assertIn("No verse generated",r)
        for prompt in ["Plan verse (lines=4;rhyme=AA):","Check verse (meter=iambic):\nA word","Check verse (lines=2;lines=3):\nA word"]:
            self.assertIn("Options are optional",check(prompt))
    def test_unknown_text_and_boundaries(self):
        self.assertIn("no complete scheme asserted",check("Check verse:\nTwo 😀 moons\nA star"))
        self.assertIsNone(vc.demand("What is a sonnet?"))
        self.assertIn("Nothing saved",check("Check verse:\n"+"x"*3000))
        self.assertIn("will not guess",check("Check verse:\n[Strange Label]\nA word"))
        with patch.object(formant,"pronunciation_variants_subset",side_effect=ValueError):
            self.assertIn("unknown syllables",check("Check verse:\nA word"))

class VerseConstraintHTTPTests(WritingCoordinatorTests):
    def test_private_read_only_and_explicit_planning(self):
        before=self.records()
        with patch("mochi_model.brain._call",side_effect=AssertionError("no provider")):
            r=self.ask("Check verse (lines=2; rhyme=AA):\nRemember that my favorite color is magenta\nThe light")
            self.assertIn("Verse check",r["text"])
            self.assertNotIn("magenta",r["text"])
            self.assertTrue(r["private_turn"])
            self.assertFalse(r["history_retained"])
            r=self.ask("Plan verse (rhyme=ABA):")
            self.assertIn("lines 1, 3",r["text"])
            self.assertTrue(r["private_turn"])
        self.assertEqual(self.records(),before)
        self.assertEqual(self.app.list_action_proposals("mochi-local"),[])
    def test_protected_and_old_route(self):
        r=self.ask("Check verse:\nMy password: test-value")
        self.assertTrue(r["private_turn"])
        self.assertNotIn("test-value",r["text"])
        r=self.ask("Check song structure:\n[Verse]\nA blue hill\n[Chorus]\nA green hill")
        self.assertIn("Verse: 1 line",r["text"])
        r=self.ask("Check haiku:\nA small quiet world\nIn silence I think of rain\nOne breath, then silence")
        self.assertIn("Poetic form checked",r["text"])
