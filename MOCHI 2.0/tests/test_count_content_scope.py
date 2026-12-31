"""A container count is not evidence of a contained-object count."""
import unittest
from mochi_model import offline_reasoning

class ContainedCountScope(unittest.TestCase):
    def test_missing_cardinality_of_contents(self):
        for sentence in (
            "There are 12 baskets of coins and 16 loose coins. How many coins?",
            "We have 4 boxes of pencils and 6 blue pencils. How many pencils?",
            "There are 3 pictures of cats and 2 real cats. How many cats?",
            "There are 2,300 crates of oranges and 700 green oranges. How many oranges?",
            "There are 7 jars of beads. How many beads?",
            "There are 6 pairs of shoes and 2 shoes. How many shoes?",
        ):
            with self.subTest(sentence=sentence):
                result=offline_reasoning.solve(sentence)
                self.assertIsNotNone(result)
                self.assertNotEqual(result.status,"supported")

    def test_existing_simple_count_and_unrelated_head(self):
        for sentence, answer in (
            ("There are 12 bronze coins and 16 silver coins. How many coins?",28),
            ("We have 2,300 paper cards and 700 red cards. How many cards?",3000),
            ("There are 4 boxes of pencils and 6 blue marbles. How many marbles?",6),
            ("One box contains 5 pencils and another box contains 7 pencils. How many pencils are in both boxes combined?",12),
        ):
            with self.subTest(sentence=sentence):
                result=offline_reasoning.solve(sentence)
                self.assertEqual(result.status,"supported")
                self.assertEqual(int(result.answer),answer)
