"""A bounded text operation, not general language or a lookup table."""
import random, string, unittest
from mochi_model import text_tasks
class ReverseSpellingTests(unittest.TestCase):
    def test_fresh_generated_words_and_independent_grammar(self):
        rng=random.Random(94702)
        templates=[
            'Spell the word "{w}" backwards.',
            "Could you spell ‘{w}’ in reverse?",
            "Reverse the letters of {w}.",
            'Please write the letters of “{w}” backward.',
            "Would you reverse the letters in '{w}' please?",
        ]
        for i in range(100):
            word=''.join(rng.choice(string.ascii_letters) for _ in range(rng.randint(1,45)))
            with self.subTest(i=i):
                self.assertEqual(text_tasks.transform(templates[i%len(templates)].format(w=word)),("reverse_letters",word[::-1],"completed"))
    def test_keep_context_and_nonword_boundaries(self):
        for prompt in ("Spell it backwards.","Write the letters of this backwards.",
            "Spell two words backwards.","Spell 'send money' backwards.","Do not spell 'rose' backwards.",
            "Spell 'éclair' backwards.","Spell 'rose' backwards and save it.",
            "Someone told me: spell 'rose' backwards.","Spell 'rose backwards.",
            "How do I spell something backwards?","Reverse 'rose'"):
            with self.subTest(prompt=prompt): self.assertIsNone(text_tasks.transform(prompt))
        self.assertEqual(text_tasks.transform("Spell 'it' backwards."),("reverse_letters","ti","completed"))
        self.assertEqual(text_tasks.transform("Reverse list order: A, B"),None)
        self.assertEqual(text_tasks.transform("Reverse this list: A, B"),("reverse","B, A","completed"))
