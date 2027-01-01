import unittest
from mochi_model import offline_reasoning as r
class NamedPropertyTests(unittest.TestCase):
    def test_literal_rules_and_targets(self):
        for prompt, answer in (
            ("All zibs are violet. Ada is a zib. What colour is Ada?","violet"),
            ("Every marn is rectangular. Lio is a marn. What shape is Lio?","rectangular"),
            ("All fexes are circular. Mara is a fex. What shape is Mara?","circular"),
            ("All glories are orange. Jo is a glory. What color is Jo?","orange"),
            ("Each zarn is teal. Bri is a zarn. What colour is Bri?","teal"),
        ):
            with self.subTest(prompt=prompt):
                out=r.solve(prompt);self.assertEqual(out.status,"supported");self.assertEqual(out.answer,answer)
    def test_no_inversion_contradictions_or_wrong_dimension(self):
        for prompt in ("All zibs are violet. Ada is a marn. What color is Ada?",
                       "All zibs are violet. Ada is a zib. What color is Bo?",
                       "All zibs are violet. All zibs are green. Ada is a zib. What color is Ada?"):
            with self.subTest(prompt=prompt):self.assertNotEqual(r.solve(prompt).status,"supported")
        self.assertIsNone(r._named_property("All zibs are violet. Ada is a zib. What shape is Ada?"))
        self.assertIsNone(r._named_property("Some zibs are round. Ada is a zib. What shape is Ada?"))
        self.assertIsNone(r._named_property("All zibs are not round. Ada is a zib. What shape is Ada?"))
