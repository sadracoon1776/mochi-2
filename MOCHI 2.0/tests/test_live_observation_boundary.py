import unittest
from mochi_model import talk
class LiveObservationBoundaryTests(unittest.TestCase):
    def test_actual_live_observation_requests(self):
        for area in ("room","kitchen","bedroom","living room","office","garage","basement","house"):
            self.assertEqual(talk._unavailable_observation_question(f"Can you personally see what is in my {area} right now?"),"vision")
            self.assertEqual(talk._unavailable_observation_question(f"What is the temperature inside my {area} currently?"),"temperature")
    def test_reported_measurements_and_general_questions_are_distinct(self):
        for prompt in ("Can you see what is in this photograph?", "What is room temperature?", "My kitchen is 22 degrees today.", "What temperature did I tell you my kitchen was?", "What is the temperature inside a refrigerator?", "In the story, can you see what is in my room right now?", "Can you see what is in my room right now if I give you a photo?", "I am in my kitchen right now."):
            self.assertIsNone(talk._unavailable_observation_question(prompt),prompt)
