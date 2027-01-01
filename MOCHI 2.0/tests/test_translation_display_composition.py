import unittest
from mochi_model.translation_display import preview
class TranslationComposition(unittest.TestCase):
    def test_full_composition_not_partial(self):
        t=preview("Hello! The girls read the books. Thank you.","italian")
        self.assertEqual(t["translation"],"Ciao! Le ragazze leggono i libri. Grazie.")
        t=preview("Hello! I am MOCHI. Thank you.","latin")
        self.assertEqual(t["translation"],"Salve! MOCHI sum. Gratias ago.")
        t=preview("Rest well, and come back when you like.","italian")
        self.assertEqual(t["translation"],"Riposa bene e torna quando vuoi.")
        for q in ("Hello! I built a spaceship yesterday.","Good morning! Ask me about the dog.",
                  "Hello... Thank you.","Hello. Thank you. Goodbye. Yes. No.",
                  "Hello. The girl reads the book?","Hello! What would you like to talk about."):
            self.assertIsNone(preview(q,"italian")["translation"],q)
    def test_modalities(self):
        self.assertEqual(preview("Thank you! How are you doing?","italian")["translation"],"Grazie! Come stai?")
        self.assertIsNone(preview("Thank you. How are you doing.","italian")["translation"])
