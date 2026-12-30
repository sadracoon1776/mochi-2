"""Motif grammar, sequence path and real HTTP routing; no authority from scores."""
import unittest
from unittest.mock import patch

from mochi_model import offline_reasoning, pattern_interpretation
from mochi_model.model import pathway_routing
import test_reviewed_chat_reasoning as fixture


class PatternInterpretationTests(unittest.TestCase):
    def test_held_out_clause_variants_and_intent(self):
        examples=[
            ("Given that the brass key is stored in the red box; the wooden cabinet contains the red box; could you tell me where the brass key is?",
             "Inside the red box in the wooden cabinet","motif_containment"),
            ("The spool is stroed insdie the tray; the cupboard contians the tray; whre is the spool?",
             "Inside the tray in the cupboard","motif_containment"),
            ("The otter weighs more than the weasel; the weasel weighs more than the mouse; who weighs the least?",
             "mouse","motif_comparison"),
            ("Nora stands taller than Tessa; Tessa stands taller than Mara; wich is the tallest?",
             "Nora","motif_comparison"),
            ("The lock is opened by the key; the gate is opened by the lever; what plays the same role as the key in the second relationship?",
             "lever","motif_analogy"),
            ("The tent is protected by the tarp; the coat protects the bag; what corresponds to the tent in the second relationship?",
             "bag","motif_analogy"),
        ]
        for q,answer,path in examples:
            with self.subTest(q=q):
                r=offline_reasoning.solve(q)
                self.assertEqual((r.status,r.answer,r.pattern_path),("supported",answer,path))
                self.assertTrue(all(clause in q for clause in r.evidence))
                sequence=pattern_interpretation.sequence_hint(q)
                self.assertEqual(sequence["authority"],"none")
                self.assertEqual(sequence["labels"][-1],"question")
        novel=pattern_interpretation.sequence_hint("zqxv rpjq")
        self.assertTrue(novel["novelty"])

    def test_near_lookalikes_must_not_establish_answer(self):
        for q in [
            "The key is not stored in the box; the chest contains the box; where is the key?",
            "The key might be stored in the box; the chest contains the box; where is the key?",
            "The key is stored in the box; the chest contains the box; the box is made of paper; where is the key?",
            "The key is stored in the box; the box is stored in the key; where can the key be found?",
            "The key is stored in the box; the drawer contains the key; where can the key be found?",
            "The key is stored in the box; the case contains the tray; where can the ring be found?",
            "The lock is opened by the key; the gate is unlocked by the lever; what corresponds to the key in the second relationship?",
            "The tent is not protected by the tarp; the coat protects the bag; what corresponds to the tent in the second relationship?",
            "The suit is fitted by the tailor; the shoe fits the foot; what corresponds to the suit in the second relationship?",
            "The dog weighs more than the cat; the cat weighs more than the dog; who weighs the least?",
            "The dog weighs more than the cat; who has the most?",
            "The key is in the box; the box is in the chest; where is the kye?",
        ]:
            with self.subTest(q=q):
                r=offline_reasoning.solve(q)
                self.assertTrue(r is None or r.status!="supported",r)

    def test_model_hint_not_allowed_to_bypass_complete_parser(self):
        with patch.object(pattern_interpretation,"sequence_hint",return_value={"labels":["location","location","question"],"authority":"none"}):
            self.assertEqual(pattern_interpretation.proposals("The key might be in the box; the box is in the drawer; where is the key?"),())
            answer=offline_reasoning.solve("The lock is opened by the key; the latch is unlocked by the switch; what corresponds to the key in the second relationship?")
            self.assertEqual(answer.status,"insufficient")

    def test_actual_http_feedback_and_context_does_not_save_facts(self):
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        owner="mochi-local"
        before=h.app.runtime.memory.records_for_agent(owner)
        proof=h.ask("The blue bead is kept inside the tin; the safe contains the tin; where can the blue bead be found?")
        self.assertEqual(proof["reasoning"]["pattern_path"],"motif_containment")
        answer=h.ask("And where is the tin?")
        self.assertIn("Inside the safe",answer["text"])
        self.assertEqual(answer["reasoning"]["source"],"local_deterministic")
        self.assertIn("Feedback saved",h.ask("Reasoning feedback: useful")["text"])
        self.assertIn("motif_containment",pathway_routing.preferred_routes(h.app,owner))
        self.assertIn("No eligible",h.ask("Reasoning feedback: wrong")["text"])
        self.assertEqual(h.app.runtime.memory.records_for_agent(owner),before)
        h.ask("The blue bead is kept inside the tin; the safe contains the tin; where can the blue bead be found?")
        ambiguous=h.ask("Where is it then?")
        self.assertEqual(ambiguous["decision"]["code"],"clarify_context")
        h.start_app()
        self.assertIn("motif_containment",pathway_routing.preferred_routes(h.app,owner))
        other=h.ask("And where is the tin?")
        self.assertNotIn("Inside the safe",other.get("text",""))
        diagnostic=h.ask("Interpret: The blue bead is stored in the tin. The safe contains the tin. Where is the blue bead?")
        self.assertEqual(diagnostic["sequence_hint"]["authority"],"none")

if __name__=="__main__":unittest.main()
