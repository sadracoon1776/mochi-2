"""A two-container count requires distinct containers and compatible units."""
import unittest
from mochi_model.offline_reasoning import solve

class TwoCollectionCountsTests(unittest.TestCase):
    def test_independent_container_counts(self):
        cases = [
            ("One tray holds 12 coins and another holds 7. How many coins are in both trays altogether?", 19),
            ("If a jar contains eleven buttons and a second jar contains four buttons, how many buttons are in both jars combined?", 15),
            ("The first box has 21 apples; the second box has 2 apples. What is the total number of apples in both boxes?", 23),
            ("A crate holds 5 books, another crate holds 0 books. How many books are in the two crates in total?", 5),
            ("One bag has 6 tickets, and the other has 9. How many tickets are in both bags all together?", 15),
            ("If a basket contains 1,200 beads and another contains 300, how many beads are in both baskets combined?", 1500),
            ("One crate holds 94 oranges and another holds 16 oranges. How many oranges are in both crates altogether?", 110),
        ]
        for prompt, total in cases:
            with self.subTest(prompt=prompt):
                proof=solve(prompt)
                self.assertIsNotNone(proof)
                self.assertEqual(proof.status,"supported")
                self.assertEqual(str(proof.answer),str(total))
                self.assertIn(prompt,proof.evidence)

    def test_insufficient_and_mixed_scope_not_counted(self):
        for prompt in (
            "A tray holds 12 coins and the same tray holds 7 coins. How many coins are in both trays combined?",
            "A tray holds 12 coins and another holds 7 marbles. How many coins are in both trays combined?",
            "A tray holds about 12 coins and another holds 7 coins. How many coins are in both trays combined?",
            "A tray holds 12 coins and another holds at least 7 coins. How many coins are in both trays combined?",
            "A tray holds 12 coins and another holds 7 coins. How many marbles are in both trays combined?",
            "A tray holds 12 coins and another holds 7 coins. How many coins are in both jars combined?",
            "A tray holds 12 coins and another contains a tray with 7 coins. How many coins are in both trays combined?",
            "A tray holds 12 coins and another holds 7 coins, but 3 were moved. How many coins are in both trays combined?",
        ):
            with self.subTest(prompt=prompt):
                proof=solve(prompt)
                self.assertTrue(proof is None or proof.status!="supported")

