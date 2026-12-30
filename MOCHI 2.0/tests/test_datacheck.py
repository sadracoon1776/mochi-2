import tempfile
import unittest
from pathlib import Path

from mochi.core import atomic_json_write
from mochi_model import datacheck


class DataCheckTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.data = Path(self.folder.name)

    def test_healthy_and_missing_data_pass(self):
        self.assertEqual(datacheck.damaged(self.data / "not-there"), [])
        atomic_json_write(self.data / "memory.json", [])
        self.assertEqual(datacheck.damaged(self.data), [])

    def test_optional_reward_archive_does_not_block_the_backend(self):
        for name in ("outcome_rewards.sqlite3", "outcome_rewards.json"):
            (self.data / name).write_bytes(b"damaged reward history")
        self.assertEqual(datacheck.damaged(self.data), [])
        self.assertEqual((self.data / "outcome_rewards.sqlite3").read_bytes(),b"damaged reward history")

    def test_damaged_files_are_named_and_left_alone(self):
        (self.data / "memory.json").write_bytes(b"")
        (self.data / "objectives.json").write_text("{broken", "utf-8")
        (self.data / "approved_lessons.sqlite3").write_bytes(b"not a database" * 100)
        (self.data / "sessions.json").write_text("{broken", "utf-8")
        bad = datacheck.damaged(self.data)
        self.assertEqual([p.name for p in bad], ["memory.json", "objectives.json", "approved_lessons.sqlite3"])
        self.assertEqual((self.data / "objectives.json").read_text("utf-8"), "{broken")
        self.assertIn("memory.json", datacheck.message(bad))


if __name__ == "__main__":
    unittest.main()
