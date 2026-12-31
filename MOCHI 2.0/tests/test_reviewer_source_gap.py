"""Source attribution needs relevant, reviewed host evidence, not a model's claim."""
import unittest
from unittest.mock import patch

from mochi_model import brain, knowledge


class ReviewSourceGapTests(unittest.TestCase):
    def check(self, question, draft, claims=()):
        return knowledge.scrutinize_response(question, draft, claims=claims)

    def test_zero_relevant_claims_are_not_permission_to_invent(self):
        q = "Based on your local reviewed references, describe the Zinnia signal flag."
        self.assertTrue(self.check(q, "The flag is blue. According to reviewed sources, this is correct."))
        self.assertTrue(self.check(q, "The flag is blue. https://fictional.example/test"))
        self.assertTrue(self.check(q, "The flag is blue."))
        unrelated = knowledge.ReviewClaim("A cedar shelf is made of wood.", "one source",
                                          ("https://shelf.example/test",))
        self.assertTrue(self.check(q, "The flag is blue.", (unrelated,)))
        self.assertTrue(self.check(q, "I don't know that yet. But the reviewed records show a blue flag."))

    def test_quoted_url_is_not_a_review_receipt(self):
        q = "According to my reviewed sources, describe the Wattle cutter blade at https://new.example/test."
        known = knowledge.ReviewClaim("The Wattle cutter blade is ceramic.", "one source",
                                      ("https://accepted.example/test",))
        draft = "The blade is ceramic. Source: https://new.example/test"
        self.assertTrue(self.check(q, draft))
        self.assertTrue(self.check(q, draft, (known,)))
        self.assertFalse(self.check(q, "The Wattle cutter blade is ceramic. Source: https://accepted.example/test", (known,)))

    def test_unknown_answers_and_user_url_acknowledgment_are_preserved(self):
        q = "According to my reviewed sources, describe the Wattle cutter blade at https://new.example/test."
        for response in (
            "I don't know that yet.",
            "Sorry, I can't confirm that from my reviewed records.",
            "I cannot verify https://new.example/test; no current reviewed evidence was supplied.",
            "I have no relevant reviewed sources.",
            "There are no relevant reviewed records.",
            "Not enough reviewed evidence."
        ):
            with self.subTest(response=response):
                self.assertFalse(self.check(q,response))
        self.assertTrue(self.check(q, "I have no relevant reviewed sources. However, reviewed sources report a ceramic blade."))
        self.assertTrue(self.check(q, "I don't know. https://fabricated.example/test"))

    def test_ordinary_conversation_remains_unaffected(self):
        self.assertFalse(self.check("How do rainbows appear?", "Refraction and reflection of sunlight in water drops."))
        self.assertFalse(self.check("Can you explain what this URL means? https://user.example/test",
                                    "https://user.example/test uses HTTPS."))
        self.assertFalse(self.check("What did my notes say?", "I don't know yet."))
        self.assertFalse(self.check("Explain the phrase 'according to my reviewed sources'.",
                                    "It means using records that have received review."))
        self.assertTrue(self.check("Describe the Zinnia flag according to my reviewed references?",
                                   "The flag is blue."))

    def test_native_review_without_provider_or_retry(self):
        class Tiny:
            def generate(self, **kwargs):
                return "The Zinnia signal flag is blue. Source: https://fictional.example/test"
        adapter = brain.BrainAdapter(Tiny())
        q = "According to my reviewed references, describe the Zinnia signal flag."
        with adapter.reviewing(()), patch.object(brain,"_choose",return_value=(None,"offline")), patch.object(brain,"ask",side_effect=AssertionError("No provider")):
            reply = adapter.generate(system_prompt="Mochi",message=q)
        self.assertIn("can't justify", reply)
        self.assertNotIn("fictional", reply)

    def test_optional_local_provider_reconsiders_only_once(self):
        adapter = brain.BrainAdapter(object())
        q = "According to my reviewed references, describe the Zinnia signal flag."
        bad = "The Zinnia signal flag is blue. Source: https://fictional.example/test"
        good = "I don't have relevant reviewed evidence."
        with adapter.reviewing(()), patch.object(brain,"_choose",return_value=("local-fixture",None)), patch.object(brain,"ask",side_effect=[bad,good]) as ask:
            reply=adapter.generate(system_prompt="Mochi",message=q)
        self.assertEqual(reply,good)
        self.assertEqual(ask.call_count,2)
        self.assertTrue(ask.call_args_list[1].kwargs["review"])
        with adapter.reviewing(()), patch.object(brain,"_choose",return_value=("local-fixture",None)), patch.object(brain,"ask",return_value=bad) as ask:
            reply=adapter.generate(system_prompt="Mochi",message=q)
        self.assertIn("can't justify",reply)
        self.assertEqual(ask.call_count,2)


if __name__=="__main__":
    unittest.main()
