"""A correction replaces a note or lesson in one existing memory transaction."""
import unittest
from unittest.mock import patch
from mochi import core
from mochi_model import memory
import test_memory_conflicts as fixtures


class AtomicReteaching(unittest.TestCase):
    def test_teaching_interruption_is_old_or_complete_new(self):
        for mode in ("before", "after"):
            with self.subTest(mode=mode):
                h = fixtures.ConflictTests()
                h.setUp()
                try:
                    self.assertIn("learned", h.text("Teach: What color is the fictional glyxon? = blue"))
                    path = h.app.runtime.memory.path
                    before = path.read_bytes()
                    real = core.atomic_json_write
                    writes = []
                    def interrupt(target, value):
                        if target == path:
                            writes.append(target)
                            if mode == "after":
                                real(target, value)
                            raise OSError("synthetic interruption")
                        return real(target, value)
                    with patch.object(core, "atomic_json_write", side_effect=interrupt):
                        if mode == "before":
                            with self.assertRaises(core.MemoryWriteFailure):
                                h.text("Teach: What color is the fictional glyxon? = red")
                            self.assertEqual(path.read_bytes(), before)
                        else:
                            self.assertIn("updated that lesson", h.text("Teach: What color is the fictional glyxon? = red"))
                    self.assertEqual(len(writes), 1)
                    h.start()
                    expected = "blue" if mode == "before" else "red"
                    self.assertEqual([row[2] for row in memory.lessons(h.app, h.owner)], [expected])
                    self.assertEqual(h.text("What color is the fictional glyxon?"), expected)
                    if mode == "after":
                        records = h.app.runtime.memory.records_for_agent(h.owner)
                        self.assertEqual([r["content"] for r in records if r["category"]=="superseded"],
                                         ["What color is the fictional glyxon? = blue"])
                finally:
                    h.doCleanups()

    def test_note_correction_and_repeated_lesson_do_not_split_or_rewrite(self):
        h=fixtures.ConflictTests();h.setUp()
        try:
            memory.save(h.app,h.owner,"My favorite color is amber")
            path=h.app.runtime.memory.path
            with patch.object(memory.retrieval,"supersede_many",side_effect=AssertionError("split revision")):
                self.assertEqual(memory.save(h.app,h.owner,"My favorite color is violet"),
                                 ["My favorite color is amber"])
                memory.save_lesson(h.app,h.owner,"What is fictional quux?","a bird")
                memory.save_lesson(h.app,h.owner,"What is fictional quux?","a stone")
            before=path.read_bytes()
            self.assertEqual(memory.save_lesson(h.app,h.owner,"What is fictional quux?","a stone")["status"],"duplicate")
            self.assertIsNone(memory.save(h.app,h.owner,"My favorite color is violet"))
            self.assertEqual(path.read_bytes(),before)
        finally:h.doCleanups()

    def test_atomic_revision_rejects_cross_category_owner_and_consent_bypass(self):
        h=fixtures.ConflictTests();h.setUp()
        try:
            app,store,owner=h.app,h.app.runtime.memory,h.owner
            note=app.remember(owner,"A note",category="note")
            lesson=app.remember(owner,"What is quux? = a stone",category="lesson")
            foreign=store.remember("Other = data",category="lesson",agent_id="collective",trust="local")
            before=store.path.read_bytes()
            for bad in (note,foreign):
                with self.assertRaises(KeyError):
                    app.remember(owner,"What is quux? = another",category="lesson",supersede_ids=[bad["memory_id"]])
            with patch.object(app.runtime,"consent_ledger",object()):
                with self.assertRaises(PermissionError):
                    app.remember(owner,"What is quux? = another",category="lesson",supersede_ids=[lesson["memory_id"]])
            self.assertEqual(store.path.read_bytes(),before)
        finally:h.doCleanups()
