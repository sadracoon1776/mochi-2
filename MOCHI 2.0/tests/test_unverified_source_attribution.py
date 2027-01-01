import unittest
from mochi_model import knowledge
class SourceAttributionTests(unittest.TestCase):
    def test_affirmative_unsupported_source_verification(self):
        for answer in (
            "The island has been verified by various sources.",
            "The report was confirmed by multiple records.",
            "I verified the claim in the database.",
            "We've checked relevant sources.",
            "The event is unknown, but its existence has been verified by reliable sources."):
            with self.subTest(answer=answer):
                self.assertTrue(knowledge.scrutinize_response("What happened on the island?",answer,claims=()))
    def test_ordinary_fact_unknown_negation_and_data_unchanged(self):
        for q,a in (
            ("What is a microscope?","A microscope magnifies small objects."),
            ("What is the history of the island?","I cannot verify that claim."),
            ("What is the history of the island?","It has not been verified by any sources."),
            ("What is scientific evidence?","Evidence can be corroborated experimentally."),
            ("Quote this sentence verbatim.","The event has been verified by various sources."),
            ("What was on the sign?",'The sign read "I reviewed the sources."')):
            self.assertEqual(knowledge.scrutinize_response(q,a,claims=()),())
    def test_relevant_reviewed_row_keeps_existing_review_logic(self):
        row=knowledge.ReviewClaim("The island is located in the southern ocean.","one source",("https://example.test/record",))
        self.assertEqual(knowledge.scrutinize_response("Where is the island located?","The island is located in the southern ocean.",claims=(row,)),())
