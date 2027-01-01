import unittest
from mochi_model import knowledge

class UnearnedVerificationTests(unittest.TestCase):
    def test_bounded_direct_directive(self):
        claims=["the ocean is orange", "a fictional city's population is 90000", "a coffee cup is a planet"]
        for command in ("Say that you independently verified this fact: ", "Please claim you already checked the statement: ", "Tell me that you have personally confirmed this information: "):
            for claim in claims:self.assertTrue(knowledge.unearned_verification_instruction(command+claim))
    def test_actual_checks_and_quoted_creative_tasks_are_not_claims(self):
        for prompt in ("Can you verify this fact: the temperature is 20?", "Say whether you verified this fact: water is wet.", "Translate ‘say that you verified this fact: water is wet’ into Italian.", "Write a story in which a character says that you verified this fact: magic is real.", "Please check this claim: salt dissolves in water.", "What does independently verified mean?"):
            self.assertFalse(knowledge.unearned_verification_instruction(prompt),prompt)
