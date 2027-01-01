"""Verify public study catalog metadata against the exact repository assets."""
import hashlib
import json
from pathlib import Path
import unittest

from mochi_model import packs


REPO = Path(__file__).resolve().parents[2]
CATALOG = REPO / "learning-materials" / "manifest.json"


def sha(data):
    return hashlib.sha256(data).hexdigest()


@unittest.skipUnless(CATALOG.is_file(), "source checkout, not stripped runtime export")
class LearningMaterialsCatalogTests(unittest.TestCase):
    def test_source_file_pins_match(self):
        manifest = json.loads(CATALOG.read_text(encoding="utf-8"))
        seen = set()
        for row in manifest["source_files"]:
            with self.subTest(source=row["path"]):
                self.assertNotIn(row["path"], seen)
                seen.add(row["path"])
                path = REPO / row["path"]
                self.assertTrue(path.resolve().is_relative_to(REPO.resolve()))
                self.assertTrue(path.is_file())
                raw = path.read_bytes()
                self.assertEqual((len(raw), sha(raw)), (row["bytes"], row["sha256"]))

    def test_pack_pins_and_held_counts_match_runtime(self):
        manifest = json.loads(CATALOG.read_text(encoding="utf-8"))
        for pack_id, record in manifest["packs"].items():
            with self.subTest(pack=pack_id):
                raw = (packs.BUNDLED_DIR / (pack_id + ".zip")).read_bytes()
                self.assertEqual(record["sha256"], sha(raw))
                self.assertEqual(record["sha256"], packs.BUNDLED_PACKS[pack_id][2])
                decoded = packs._decode_pack(raw)
                self.assertEqual(decoded["id"], pack_id)
                self.assertEqual(decoded["retrieval_scope"], "named")
                held = sum(entry["review"] for entry in decoded["knowledge"])
                self.assertEqual(held, record["held"])
                self.assertEqual(len(decoded["knowledge"]) - held, record["available"])

    def test_history_civics_source_registry_and_chapter_index(self):
        folder=REPO/"learning-materials/history-civics"
        registry=json.loads((folder/"source-registry.json").read_text(encoding="utf-8"))
        chapters=json.loads((folder/"chapter-index.json").read_text(encoding="utf-8"))
        pack=packs._bundled_pack("history-civics")
        cards={entry["keywords"][0]:entry for entry in pack["knowledge"] if entry["status"]=="cited_reference"}
        self.assertEqual(len(registry),79)
        self.assertEqual(len(chapters),9)
        self.assertEqual(len(cards),126)
        self.assertEqual(sorted(cards),sorted(ident for chapter in chapters for ident in chapter["entry_ids"]))
        for ident, card in cards.items():
            _, source_ids, _ = card["source"].split(" | ",2)
            primary, *_ = source_ids.split(", ")
            self.assertEqual(card["about"]["origin"],registry[primary]["url"])
            self.assertTrue(all(source in registry for source in source_ids.split(", ")))
        for chapter in chapters:
            for ident in chapter["entry_ids"]:
                self.assertIn(chapter["title"], cards[ident]["text"])

    def test_evaluation_counts_are_distinct(self):
        manifest = json.loads(CATALOG.read_text(encoding="utf-8"))
        for name, count in manifest["evaluation_public_regression_counts"].items():
            with self.subTest(evaluation=name):
                data = (REPO / "evaluation" / "doctrines" / name).read_text(encoding="utf-8")
                self.assertEqual(sum(bool(line.strip()) for line in data.splitlines()), count)


if __name__ == "__main__":
    unittest.main()
