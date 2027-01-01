import unittest
from mochi_model import memory
class NameSurface(unittest.TestCase):
    def test_bounded_named_owner_reports(self):
        for q in ("Hi there, my sister goes by Mira.", "For the record, my cousin goes by Alina.", "Just so you know, my dog is called Scout.", "By the way, my cat goes by Maple."):
            self.assertIsNotNone(memory.natural_note(q))
        for q in ("For the record, my friend's dog is called Scout.", "Hi there, if my sister goes by Mira.", "Hey Mochi, I wish my dog was called Scout.", "My friend said 'my sister goes by Mira.'", "My brother goes by maybe.", "For the record, my dog goes by it.", "For the record, my sister goes by Mira?"):
            self.assertIsNone(memory.natural_note(q),q)
    def test_same_old_owner_name(self):
        self.assertEqual(memory.family_name("My brother's name is Aiden."),("brother","Aiden"))
        self.assertEqual(memory.family_name("My brother goes by Aiden."),("brother","Aiden"))
        self.assertIsNone(memory.pet_group("My dog goes by Cora."))
