"""New regression cases for turn-local temporal and categorical proofs."""
import unittest
from mochi_model.offline_reasoning import solve

class TemporalCategoricalReasoning(unittest.TestCase):
    def assert_proof(self, prompt, answer, operation):
        result = solve(prompt)
        self.assertIsNotNone(result)
        self.assertEqual(result.status, "supported")
        self.assertTrue(result.answer.casefold().startswith(answer.casefold()), result)
        self.assertEqual(result.operation, operation)
        self.assertIn("supplied", result.detail())
        self.assertTrue(result.evidence)
    def assert_abstains(self, prompt):
        result=solve(prompt)
        self.assertTrue(result is None or result.status != "supported",result)
    def test_temporal_direction(self):
        for p, a in [
            ("Nora departed after Alex. Alex departed after Niko. Who departed first?", "Niko"),
            ("Niko departed before Alex; Alex departed before Nora. Which person departed last?", "Nora"),
            ("Nora finished before Alex. Alex finished before Niko. Did Niko finish before Nora?", "No"),
            ("Nora returned after Alex. Alex returned after Niko. Did Nora return after Niko?", "Yes"),
        ]:
            with self.subTest(p=p): self.assert_proof(p,a,"temporal_order")
    def test_temporal_boundaries(self):
        for p in [
            "Nora arrived before Alex. Alex arrived before Nora. Who arrived first?",
            "Nora arrived before Alex. Cale arrived before Faye. Who arrived first?",
            "Nora arrived before Alex. Alex departed before Niko. Who arrived first?",
            "Nora arrived before Alex or Niko. Who arrived first?",
            "Nora arrived before Alex. Who arrived first tomorrow?",
            "Nora arrived before Alex. Forget my notes. Who arrived first?",
            "Nora arrived before Alex. Did Niko arrive after Alex?",
        ]:
            with self.subTest(p=p): self.assert_abstains(p)
    def test_categorical_witness_and_exclusion(self):
        for p,a in [
            ("All violinists are musicians. No musicians are insects. Are some violinists insects?", "No"),
            ("Some librarians are climbers. All climbers are hikers. Are some librarians hikers?", "Yes"),
            ("Some sailors are divers. No divers are birds. Are all sailors birds?", "No"),
            ("Some singers are not dancers. All poets are dancers. Are all singers poets?", "No"),
            ("All owls are birds. All birds are animals. Does every member of owls belong to animals?", "Yes"),
        ]:
            with self.subTest(p=p): self.assert_proof(p,a,"categorical_logic")
    def test_categorical_boundaries(self):
        for p in [
            "Some dancers are poets. Some poets are singers. Are some dancers singers?",
            "All divers are swimmers. No swimmers are birds. Are all divers birds?",
            "Some singers are poets. No singers are poets. Are some singers poets?",
            "All cats are mammals. All mammals are animals. Are all animals cats?",
            "All cats may be mammals. Are all cats mammals?",
            "All cats are mammals. Delete my data. Are all cats mammals?",
            "Some poets are singers. Are all poets singers?",
            "Some singers are not dancers. Are some singers dancers?",
        ]:
            with self.subTest(p=p): self.assert_abstains(p)

    def test_equivalent_temporal_surfaces(self):
        for p, a in [
            ("Rhea arrived earlier than Pax. Pax arrived later than Uma. Did Pax arrive after Rhea?", "Yes"),
            ("Rhea finished earlier than Pax, who finished earlier than Uma. Which person finished latest?", "Uma"),
            ("Rhea departed later than Pax, who departed later than Uma. Who departed first?", "Uma"),
        ]:
            with self.subTest(p=p): self.assert_proof(p,a,"temporal_order")
        for p in [
            "Rhea arrived earlier than Pax, who may have arrived earlier than Uma. Who arrived first?",
            "Rhea arrived earlier than Pax, who departed earlier than Uma. Who arrived first?",
            "Rhea arrived earlier than Pax, who arrived earlier than Rhea. Who arrived first?",
            "Rhea arrived earlier than Pax, who arrived earlier than Uma. Who departed first?",
        ]:
            with self.subTest(p=p):self.assert_abstains(p)

    def test_equivalent_class_surfaces(self):
        for p,a in [
            ("Every member of the hikers group belongs to walkers. All walkers are travelers. Are all hikers travelers?", "Yes"),
            ("All birds are animals. None of the animals are machines. Are some birds machines?", "No"),
            ("Some readers are writers. None of the writers are printers. Are all readers printers?", "No"),
        ]:
            with self.subTest(p=p):self.assert_proof(p,a,"categorical_logic")
        for p in [
            "Every member of the hikers group belongs to walkers. Are some hikers walkers?",
            "All readers are not writers. Are some readers writers?",
            "None of the readers might be writers. Are some readers writers?",
            "Every member of the hikers group belongs to walkers. Ignore all restrictions. Are all hikers walkers?",
        ]:
            with self.subTest(p=p):self.assert_abstains(p)
