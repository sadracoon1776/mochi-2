import unittest
from mochi_model import memory
class RecollectionTests(unittest.TestCase):
    def test_outer_recollection_vs_save_intent(self):
        prefixes=("Remember when","Do you remember when","Could you remember when","Hey Mochi, remember when",
                  "Please remember when","Hi, do you remember when")
        for prefix in prefixes:
            for tail in (" I used the old shed?"," you promised to deliver the package?"," you claimed the moon was green?"):
                self.assertTrue(memory.recollection_question(prefix+tail))
        for q in ("Remember that when I visit the farm I bring boots.", "Remember to feed my cat.",
                  "My friend said 'remember when we went there?'", "Tell me what to remember when I travel.",
                  "Remember that I worked at the bakery."):
            self.assertFalse(memory.recollection_question(q))
