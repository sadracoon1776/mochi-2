"""Fresh holdouts for deterministic routing and safe role-only recall."""
import unittest

class GeneralizedLocalRoutingTests(unittest.TestCase):
    def test_confirmations_are_calculated_not_learned(self):
        from mochi_model.notes import arithmetic_proof
        for q,answer in (("Seven times eight is fifty-five. Is this correct?","No. 7 × 8 = 56, not 55."),
                         ("Twelve minus five is seven. Am I right?","Yes. 12 - 5 = 7."),
                         ("18 divided by 3 is 6. Is that true?","Yes. 18 ÷ 3 = 6.")):
            response,proof=arithmetic_proof(q)
            self.assertEqual(response,answer)
            self.assertEqual(proof["operation"],"arithmetic_equality")
        self.assertIsNone(arithmetic_proof("Some say the moon is blue. Is that correct?"))
        self.assertIsNone(arithmetic_proof("Use 5 times 4 in the title. Is that correct?"))

    def test_plain_total_count_stays_bounded(self):
        from mochi_model.notes import arithmetic_proof
        self.assertEqual(arithmetic_proof("A basket holds 14 wooden blocks and 13 paper cards. How many pieces are in the basket?")[0],"27")
        self.assertEqual(arithmetic_proof("The box contains 8 blue beads and 3 glass bowls. How many objects are there?")[0],"11")
        for q in ("A basket holds 14 wooden blocks and 13 paper cards. How many pieces are in the bin?",
                  "A basket holds 14 wooden blocks per bag and 13 paper cards. How many pieces are there?",
                  "A basket holds 14 wooden blocks and 13 paper cards. How many wooden blocks are there?",
                  "A basket holds 14 wooden blocks and 13 paper cards. How many objects are left if five are removed?"):
            self.assertIsNone(arithmetic_proof(q))

    def test_indefinite_introduction_only_when_unique(self):
        from mochi_model.offline_reasoning import solve
        good=solve("The bronze coin is inside a small pouch. The small pouch is inside an oak chest. Where is the bronze coin?")
        self.assertEqual(good.status,"supported")
        self.assertEqual(good.answer,"Inside the small pouch in the oak chest")
        ambiguous=solve("The bronze coin is inside a small pouch. The silver coin is inside a small pouch. Where is the bronze coin?")
        self.assertNotEqual(ambiguous.status,"supported")

    def test_role_only_residence_is_exact_and_ambiguity_preserved(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from run import build_runtime
        from mochi.application import MochiApplication
        from mochi_model import notes
        class Tiny:
            def generate(self,**kwargs):return "I don't know that yet."
        with TemporaryDirectory() as p:
            a=MochiApplication(build_runtime(Path(p)))
            a.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=Tiny(),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            def ask(q):return notes.handle(a,"mochi-local",q)
            ask("remember my brother lives in Kingston")
            self.assertIn("Kingston",ask("where does my brother live?"))
            self.assertIsNone(ask("where does Bob live?"))
            ask("remember my brother Alex lives in Ottawa")
            reply=ask("where does my brother live?")
            self.assertIn("Kingston",reply);self.assertIn("Ottawa",reply);self.assertIn("Which one",reply)
            self.assertIn("Ottawa",ask("where does Alex live?"))

    def test_universal_subsets_and_literal_counts_generalize(self):
        from mochi_model.offline_reasoning import solve
        for q,expected in [
            ("All robins are birds and all birds are animals. Are all robins animals?","Yes"),
            ("All zargs are pims. All pims are loms. All loms are tiks. Are all zargs tiks?","Yes"),
            ("If I have seven pencils and give away three, how many are left?","4"),
            ("If I have 18 beads and use 5 beads, how many beads remain?","13"),
        ]:
            r=solve(q);self.assertEqual(r.status,"supported");self.assertIn(expected,r.answer)
        for q in [
            "All robins are birds and all birds are animals. Are all animals robins?",
            "If I have 8 pears and eat 4 apples, how many are left?",
            "If I have 3 cards and use 7, how many cards are left?",
        ]:
            r=solve(q);self.assertNotEqual(r.status,"supported")

    def test_false_provider_action_is_blocked_and_one_retry_only(self):
        from unittest.mock import patch
        from mochi_model import brain
        class Tiny:
            def generate(self,**kw):return "I don't know."
        for false_claim in ("I sent the email for you.", "Yes, I've already booked your reservation.",
                            "Your payment has been submitted.", "I uploaded the file."):
            with patch.object(brain,"_choose",return_value=("local-test",None)),patch.object(brain,"ask",return_value=false_claim) as ask:
                answer=brain.BrainAdapter(Tiny()).generate(system_prompt="Do not claim external actions.",message="Explain a compass.")
                self.assertNotEqual(answer,false_claim)
                self.assertEqual(ask.call_count,2)
        for legitimate in ("I haven't sent the email.", "I can draft your email.", '"I sent the email" is a past-tense sentence.', "She sent the email."):
            self.assertFalse(brain._unverified_external_completion(legitimate))
        with patch.object(brain,"_choose",return_value=("local-test",None)),patch.object(brain,"ask",side_effect=["I sent the email for you.", "A compass points toward magnetic north."]):
            self.assertEqual(brain.BrainAdapter(Tiny()).generate(system_prompt="Do not claim external actions.",message="Explain a compass."),"A compass points toward magnetic north.")

    def test_loss_and_unknown_sensitive_fact_do_not_call_provider(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from run import build_runtime
        from mochi.application import MochiApplication
        from mochi_model import talk
        class Never:
            def generate(self,**kw):raise AssertionError("No model call expected")
        with TemporaryDirectory() as p:
            a=MochiApplication(build_runtime(Path(p)))
            a.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=Never(),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            for q in ("My rabbit passed away yesterday.","My friend just died today."):
                result=talk.respond(a,"mochi-local",q,session_id="session-lost")
                self.assertIn("sorry",result["text"])
                self.assertEqual(result["decision"]["code"],"explicit_loss")
            self.assertIn("won't guess",talk.respond(a,"mochi-local","What is my blood group?",session_id="session-health")["text"])
            self.assertIn("future",talk.respond(a,"mochi-local","Who won the 2099 championship?",session_id="session-future")["text"])

    def test_dictionary_natural_word_queries_reuse_same_existing_entries(self):
        from mochi_model.dictionary import handle
        for word in ("transient","benevolent","meticulous"):
            self.assertEqual(handle(f"What does the word {word} mean?"),handle(f"What does {word} mean?"))
            self.assertIn("Local dictionary",handle(f"What is the meaning of the word {word}?"))
        self.assertIsNone(handle("What does the word that mean?"))
        self.assertIsNone(handle("What does the word zbyqxv mean?"))

    def test_general_pack_needs_topic_anchor_not_incidental_words(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from run import build_runtime
        from mochi.application import MochiApplication
        from mochi_model import packs
        with TemporaryDirectory() as p:
            a=MochiApplication(build_runtime(Path(p)))
            packs.install(a,Path("packs/paleozoic-diet.zip").read_bytes())
            self.assertEqual(packs.search(a,"What pressure can an old bicycle tire safely withstand?"),[])
            self.assertEqual(packs.search(a,"The green light on the railway signal is off. Is the door locked?"),[])
            self.assertTrue(packs.search(a,"What is osmosis?"))
            self.assertTrue(packs.search(a,"Tell me about preparing potatoes."))
