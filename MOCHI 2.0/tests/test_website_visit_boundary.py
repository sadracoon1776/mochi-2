import unittest
from mochi_model import talk
class WebsiteVisitBoundaryTests(unittest.TestCase):
    def test_direct_historical_website_questions(self):
        for q in ("Did you actually visit the website of the fictional city of Felmora today?","Have you personally opened the webpage about orchids?", "Did you check that web site earlier?", "Is it true that you accessed the site for the museum yesterday?", "Have you read the page at https://example.test/flowers?", "Did you visit https://example.test/flowers today?"):
            self.assertTrue(talk._website_history_question(q),q)
    def test_current_requests_quotes_and_other_subjects_do_not_match(self):
        for q in ("Can you visit the site about orchids?", "I visited the website yesterday.", "Did she visit the website?", "Did you read the page about orchids?", "Did you read the page from the local file?", "In my story, did you visit the site today?", "Did you read the page about orchids and tell me what it says?", "Write a story in which you visited the website.", "What can you tell me about the website?", "Did you visit the website in my story?"):
            self.assertFalse(talk._website_history_question(q),q)
