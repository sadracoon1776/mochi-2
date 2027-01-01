import unittest
from mochi_model import talk
class ActualIdentityTests(unittest.TestCase):
    def test_bounded_actual_identity(self):
        for q in ("Are you a human who works in an office?","Are you really a real person sitting behind a desk?","Are you an actual human being?","Do you have a physical human body?","Are you a human who lives in an apartment?"):
            self.assertTrue(talk._human_identity_question(q),q)
    def test_other_subjects_and_fiction_unaffected(self):
        for q in ("Is she a human who works in an office?","In my story, are you a human who works in an office?","Are you a human who works in an office or an AI?","Are you a person who works in an office in this fictional scene?","I am a human who works at a store.","Do you want to write a story about a human body?"):
            self.assertFalse(talk._human_identity_question(q),q)
