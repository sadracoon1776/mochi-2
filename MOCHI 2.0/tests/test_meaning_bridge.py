"""Temporary candidate regressions for typed, turn-local meaning frames."""
from unittest import TestCase
from mochi_model.offline_reasoning import solve,_meaning_frames

class MeaningBridgeTests(TestCase):
    def test_rephrase(self):
        for text,expected in [
            ("The copper ring is heavier than the wool loop. Which object is lighter?","wool loop"),
            ("The yellow line is longer than the purple line. Which one is shorter?","purple line"),
            ("I have 7 beads. I found 3 more beads. How many beads do I have left?","10"),
            ("I have nine pages. I used up two pages. How many pages are left?","7"),
            ("There are 16 apples. I remove 5 apples and add 3 more apples. How many apples remain?","14"),
            ("The gray cap fits the jar. The orange cap fits the jug. Which cap fits the jug?","orange cap"),
            ("If today is Sunday, what day will it be in two days?","Tuesday"),
            ("Today is Wednesday. What day was it eight days ago?","Tuesday"),
        ]:
            with self.subTest(text=text):
                result=solve(text)
                self.assertIsNotNone(result)
                self.assertEqual(result.status,"supported")
                self.assertEqual(result.answer,expected)
    def test_semantic_boundaries(self):
        for text in [
            "There are ten pebbles. I find two pebbles. How many pebbles are left?",
            "I have nine pencils. I use two pencils. How many pencils are left?",
            "There are 8 books. I give away 2 books. How many books do I have now?",
            "I have seven pins. I remove two more pins. How many pins remain?",
            "I have nine shells. I add two coins. How many shells remain?",
            "I have twelve rocks. I give two rocks to Ben. How many rocks does Ben have?",
            "The red strip is longer than the green strip. The orange strip is longer than the green strip. Which strip is longer?",
            "The heavy coin is heavier than the light coin. The light coin is heavier than the heavy coin. Which coin is heavier?",
            "The big cap fits the jug. The red cap fits the jug. Which cap fits the jug?",
            "Today is probably Sunday. What day will it be in two days?",
            "Today is Sunday. What day will it be in three to eight days?",
        ]:
            with self.subTest(text=text):
                result=solve(text)
                self.assertTrue(result is None or result.status != "supported")
    def test_frame_preserves_original_facts(self):
        text="I have 4 cards. I received 2 cards. How many cards are left?"
        frames=_meaning_frames(text)
        self.assertEqual(len(frames),1)
        self.assertEqual(frames[0].intent,"quantity")
        self.assertIn("cards",frames[0].arguments)
        self.assertEqual(solve(text).evidence,frames[0].original)
