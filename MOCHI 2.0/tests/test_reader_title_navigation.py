"""Exact mounted title and session-scoped chapter navigation, no provider."""
import unittest
import test_reviewed_chat_reasoning as fixture
from mochi_model import academy,packs

class ReaderTitleNavigationTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        self.h.setUp();self.addCleanup(self.h.doCleanups)

    def test_copied_titles_and_verified_chapters(self):
        h=self.h
        for q in ("Ancient rhetoric and poetic — Charles Sears Baldwin (1924)","Ancient rhetoric and poetic","Recall: Ancient rhetoric and poetic"):
            r=h.ask(q)
            self.assertTrue(r.get("reference_only"),r)
            self.assertIn("Reader page 1/",r["text"])
        menu=h.ask("what chapters does it have?")
        self.assertIn("Chapter 8:",menu["text"])
        self.assertTrue(menu.get("reference_only"),menu)
        result=h.ask("what does chapter 2 cover?")
        self.assertIn("Chapter 2: THE _RHETORIC_ OF ARISTOTLE",result["text"])
        self.assertIn("Verified opening passage",result["text"])
        self.assertTrue(result.get("reference_only"))
        self.assertIn("not", h.ask("chapter 98")["text"].lower())
        self.assertIn("John Stuart Mill",h.ask("On Liberty")["text"])
        self.assertIn("OF THE LIBERTY OF THOUGHT AND DISCUSSION",h.ask("chapter 2")["text"])
        self.assertIn("Which local book",h.ask("chapter 2","other-session")["text"])
        self.assertIn("not expose a verified",h.ask("Perception: The Senses and Their Evidence")["text"]+h.ask("what chapters does it have?")["text"])
        self.assertEqual(h.adapter.calls,0)

    def test_original_and_mounted_title_recall(self):
        h=self.h
        reply=h.ask("Recall: MOCHI Academy Master Textbook")
        self.assertIn("pinned original edition",reply["text"])
        self.assertIn("chapter 20:",h.ask("what chapters does it have?")["text"].lower())
        self.assertIn("chapter 20.",h.ask("chapter 20")["text"].lower())
        pack=h.ask("Recall: MOCHI World Home Cooking")
        self.assertNotIn("No sufficiently relevant",pack["text"])
        self.assertIn("not a verified chapter index",h.ask("what chapters does it have?")["text"])
        self.assertIn("No sufficiently relevant",h.ask("Recall: absent fixture query")["text"])
        self.assertEqual(h.adapter.calls,0)

if __name__=="__main__":unittest.main()
