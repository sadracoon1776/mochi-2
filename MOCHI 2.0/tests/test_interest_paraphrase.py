import unittest
from mochi import consolidation
from mochi_model import memory
class InterestParaphrases(unittest.TestCase):
    def test_explicit_interest_preserves_original_wording_and_semantics(self):
        for text,subject in (("I'm really into pottery.", "pottery"),("I am a big fan of jazz.","jazz"),("I’m really fond of gardening.","gardening")):
            self.assertEqual(consolidation.note_signature(text),("liking",subject))
            self.assertIsNotNone(memory.natural_note(text))
    def test_ambiguous_hypothetical_or_compound_not_captured(self):
        for text in ("I'm into my third week.","I'm really into debt.","I'm really into you.","I'm really into trouble.",
                     "If I'm really into jazz.","I'm not really into jazz.","I'm really into jazz and cooking.",
                     "My friend said I'm really into jazz.","I'm really into jazz?","I'm into the room."):
            self.assertIsNone(consolidation.explicit_interest_target(text),text)
