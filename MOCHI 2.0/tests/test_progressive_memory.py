import tempfile
import unittest
from pathlib import Path

from mochi import retrieval
from mochi.core import MemoryStore


class ProgressiveMemoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = MemoryStore(Path(folder.name) / "memory.json")

    def add(self, text, category="note", owner="a"):
        return self.store.remember(text, category=category, agent_id=owner)

    def found(self, message):
        return "\n".join(retrieval.context(self.store, "a", message))

    def test_old_memories_are_still_found(self):
        self.add("The fishing game uses a tension bar")
        for number in range(150):
            self.add(f"filler {number}")
        self.assertIn("tension bar", self.found("fishing games"))

    def test_retrieval_searches_beyond_memory_store_recall_limit(self):
        self.add("The fishing game uses a tension bar")
        for number in range(1050):
            self.add(f"filler memory {number}")
        self.assertIn("tension bar", self.found("fishing games"))

    def test_long_record_is_previewed_not_dropping_everything(self):
        self.add("zebra facts short")
        self.add("zebra stripes " + "x " * 1500)
        text = self.found("zebra stripes")
        self.assertIn("zebra facts short", text)
        self.assertIn("zebra stripes x", text)
        self.assertLess(len(text), 2100)

    def test_common_words_bookkeeping_and_other_owners_are_ignored(self):
        self.add("The tension bar")
        self.add("approval secret", "setting")
        self.add("approval of another owner", owner="b")
        self.assertEqual(self.found("how is the UI"), "")
        self.assertEqual(self.found("approval"), "")

    def test_superseded_is_hidden_and_forget_erases_history(self):
        old, new = self.add("my car is red"), self.add("my car is blue")
        retrieval.supersede(self.store, old, new)
        self.assertNotIn("red", self.found("car"))
        self.assertEqual(len(retrieval.owned(self.store, "a")), 2)
        retrieval.erase(self.store, new["memory_id"], "a")
        self.assertEqual(retrieval.owned(self.store, "a"), [])
