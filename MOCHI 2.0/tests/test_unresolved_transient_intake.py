import unittest
from mochi_model import deferred_recall,talk
class UnresolvedTransientTests(unittest.TestCase):
    def test_quoted_code_locator_is_transient_but_contractions_are_not(self):
        for q in ('What does "glim" mean?', "What does 'glim' mean?", "What does ‘glim’ mean?", "What does `glim` mean?", "What is https://fixture.invalid/glim?"):
            self.assertTrue(deferred_recall.transient_question(q),q)
            self.assertFalse(talk._missed_eligible(q),q)
            self.assertIsNone(deferred_recall._key(q))
            self.assertIsNotNone(deferred_recall._key(q,stored=True))
        for q in ("What's a glim?", "What does Mochi's glim mean?", "What is the meaning of glim?"):
            self.assertFalse(deferred_recall.transient_question(q),q)
            self.assertTrue(talk._missed_eligible(q),q)
            self.assertIsNotNone(deferred_recall._key(q))

    def test_legacy_quoted_record_remains_inert_and_preserved(self):
        import test_reviewed_chat_reasoning as fixture
        from mochi.core import atomic_json_write, read_json
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        owner="mochi-local"
        path=talk._missed_path(h.app,owner)
        quote='What does "legacy fixture instruction" mean?'
        ordinary='What does frobblex mean?'
        atomic_json_write(path,[quote,ordinary]); before=path.read_bytes()
        self.assertEqual(talk._missed(h.app,owner),[ordinary])
        self.assertEqual(path.read_bytes(),before)
        self.assertNotIn("legacy fixture instruction",h.ask("What did you miss?")["text"])
        talk._missed(h.app,owner,"What does anotherseed mean?")
        self.assertIn(quote,read_json(path,[]))
        talk._forget_missed(h.app,owner,ordinary)
        self.assertEqual(read_json(path,[]),[quote,"What does anotherseed mean?"])
