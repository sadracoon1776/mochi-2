"""Ordinary conflict resolution shares the pre-existing atomic note revision."""
import unittest
from unittest.mock import patch
from mochi import core
from mochi_model import memory_conflicts
import test_memory_conflicts as fixtures


class AtomicConflictRevision(unittest.TestCase):
    def setUp(self):
        self.h = fixtures.ConflictTests()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)

    def test_new_value_and_retirement_use_one_transaction(self):
        self.h.text("I like coffee.")
        self.h.text("I enjoy coffee.")
        code = self.h.prompt("I dislike coffee.")
        # Legacy split path would append, then call this function; it must
        # never be needed for a newly accepted note.
        with patch.object(memory_conflicts.retrieval, "supersede_many",
                          side_effect=AssertionError("split revision path used")):
            reply = self.h.text(f"Memory conflict {code} no")
        self.assertIn("updated the active memory", reply)
        self.h.start()
        self.assertEqual(self.h.active(), ["I dislike coffee"])
        rows = self.h.app.runtime.memory.records_for_agent(self.h.owner)
        self.assertEqual({r["content"] for r in rows if r["category"] == "superseded"},
                         {"I like coffee", "I enjoy coffee"})

    def test_interruption_before_and_after_atomic_replace(self):
        real = core.atomic_json_write
        for mode in ("before", "after"):
            with self.subTest(mode=mode):
                # Use a separate fixture and fresh disposable storage.
                h = fixtures.ConflictTests()
                h.setUp()
                try:
                    h.text("My favorite color is amber.")
                    code = h.prompt("My favorite color is violet.")
                    path = h.app.runtime.memory.path
                    writes = []
                    before = path.read_bytes()
                    def interrupted(target, value):
                        if target == path:
                            writes.append(target)
                            if mode == "after":
                                real(target, value)
                            raise OSError("synthetic interruption")
                        return real(target, value)
                    with patch.object(core, "atomic_json_write", side_effect=interrupted):
                        if mode == "before":
                            with self.assertRaises(core.MemoryWriteFailure):
                                h.text(f"Memory conflict {code} no")
                        else:
                            self.assertIn("updated the active memory", h.text(f"Memory conflict {code} no"))
                    self.assertEqual(len(writes), 1)
                    if mode == "before":
                        self.assertEqual(path.read_bytes(), before)
                    h.start()
                    self.assertEqual(h.active(), ["My favorite color is amber" if mode == "before"
                                                  else "My favorite color is violet"])
                    rows = h.app.runtime.memory.records_for_agent(h.owner)
                    if mode == "after":
                        self.assertEqual([r["content"] for r in rows if r["category"] == "superseded"],
                                         ["My favorite color is amber"])
                finally:
                    h.doCleanups()
