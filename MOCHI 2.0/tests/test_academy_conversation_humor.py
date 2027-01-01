import unittest
from mochi_model import academy,reference_preflight

class AcademyConversationHumor(unittest.TestCase):
    def test_existing_limits_and_index(self):
        self.assertEqual(len(academy.lessons()),208)
        self.assertEqual(academy.topic_book_ids("humor"),("language-reasoning",))
        self.assertEqual(academy.topic_book_ids("conversational pragmatics"),("language-reasoning",))
        self.assertEqual(academy.topic_book_ids("conversation grammar punctuation"),("language-reasoning",))
        self.assertEqual(reference_preflight.verify()[0],45)
        self.assertIn("APPENDIX",academy.find("language-reasoning","conversation, pragmatics and humor"))
        self.assertIsNone(academy.direct_question('"What is conversational pragmatics?"'))
    def test_live_local_chat_no_learning(self):
        import test_reviewed_chat_reasoning as fixture
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        owner="mochi-local"
        before=h.app.runtime.memory.records_for_agent(owner)
        for q,fragment in [
            ("What is conversational pragmatics?","Greeting may need a greeting"),
            ("How does everyday conversation use context?","indirect request"),
            ("Why does punctuation matter in conversation?","negation"),
            ("How does conversational humour work?","pun plays"),
            ("What makes a pun funny?","pun plays"),
            ("Study: conversation grammar punctuation","Grammar relates words"),
            ("Do you know the book about humor?","Language, Meaning and Reasoning"),
            ("Which book covers conversational pragmatics?","Language, Meaning and Reasoning"),
            ("Find in book: language-reasoning | conversation, pragmatics and humor","APPENDIX"),
        ]:
            got=h.ask(q)
            self.assertIn(fragment.casefold(),got["text"].casefold(),(q,got))
        self.assertEqual(h.adapter.calls,0)
        self.assertEqual(h.app.runtime.memory.records_for_agent(owner),before)
