import unittest
from mochi_model import knowledge
class FictionalQuantityGateTest(unittest.TestCase):
    def test_explicit_fiction_numeric_scope(self):
        for prompt in ("What is the population of the imaginary city Glenwind?",
          "How many residents live in the fictional town Willowbank?",
          "What is the mass of the invented object Orbith?",
          "What's the age of the made-up character Edrin?"):
            self.assertTrue(knowledge.fictional_quantity_needs_reference(prompt,"",()))
    def test_real_world_supplied_evidence_and_creativity_not_blocked(self):
        for prompt in ("What is the population of Toronto?",
                       "Invent a population for the fictional city Glenwind.",
                       "What is the population of the fictional city Glenwind if it has 240 residents?",
                       "What is the population of the imagined city Glenwind with 12 residents?",
                       "What is the plot of the fictional story Glenwind?",
                       "What is the age of the imaginary character Edrin and where is he from?"):
            self.assertFalse(knowledge.fictional_quantity_needs_reference(prompt,"",()))
        q="What is the population of the fictional town Willowbank?"
        self.assertFalse(knowledge.fictional_quantity_needs_reference(q,"From the user's documents. Answer from these and name the document.",()))
        self.assertFalse(knowledge.fictional_quantity_needs_reference(q,"",(knowledge.ReviewClaim("Willowbank population is 124.","one source",("https://example.test",)),)))
