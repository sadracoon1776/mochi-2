"""Tests for local corpus preparation; these run without PyTorch."""
import tempfile
import unittest
from pathlib import Path
from mochi_model.data_pipeline import prepare_corpus

class LocalCorpusPipelineTests(unittest.TestCase):
    def test_combines_sources_deduplicates_and_records_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "input.txt").write_text("A useful opening paragraph.\n\nA repeated paragraph.", encoding="utf-8")
            (root / "grammar.txt").write_text("A repeated paragraph.\n\n" + ("A second unique paragraph. " * 60), encoding="utf-8")
            output = root / "build" / "corpus.txt"
            manifest = prepare_corpus(root, output, sources=("input.txt", "grammar.txt", "missing.txt"))
            corpus = output.read_text(encoding="utf-8")
            self.assertEqual(corpus.count("A repeated paragraph."), 1)
            self.assertIn("[Source: input.txt]", corpus)
            self.assertIn("[Source: grammar.txt]", corpus)
            self.assertEqual(manifest["unique_paragraphs"], 3)
            self.assertEqual(manifest["duplicate_paragraphs"], 1)
            self.assertEqual([x["source"] for x in manifest["paragraph_provenance"][1]["origins"]],
                             ["input.txt", "grammar.txt"])
            self.assertEqual(manifest["missing_sources"], ["missing.txt"])
            self.assertTrue(output.with_name("corpus_manifest.json").is_file())
    def test_sources_are_not_modified(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "input.txt"
            original = "Training source remains unchanged. " * 40
            source.write_text(original, encoding="utf-8")
            prepare_corpus(root, root / "build" / "corpus.txt", sources=("input.txt",))
            self.assertEqual(source.read_text(encoding="utf-8"), original)
    def test_required_missing_and_invalid_encoding_dont_modify_previous_corpus(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "build/corpus.txt"
            output.parent.mkdir()
            output.write_text("stable")
            (root / "input.txt").write_text("source " * 200)
            with self.assertRaisesRegex(ValueError, "missing or empty"):
                prepare_corpus(root, output, sources=("input.txt", "missing.txt"), require_all=True)
            (root / "bad.txt").write_bytes(b"\xff")
            with self.assertRaisesRegex(ValueError, "UTF-8"):
                prepare_corpus(root, output, sources=("input.txt", "bad.txt"))
            self.assertEqual(output.read_text(), "stable")

    def test_case_distinctions_and_source_output_collision(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "input.txt"
            source.write_text("Polish.\n\npolish.\n\n" + "Useful source " * 100)
            output = root / "build/corpus.txt"
            manifest = prepare_corpus(root, output, sources=("input.txt",))
            self.assertEqual(manifest["unique_paragraphs"], 3)
            self.assertIn("Polish.", output.read_text())
            self.assertIn("polish.", output.read_text())
            with self.assertRaisesRegex(ValueError, "must not replace"):
                prepare_corpus(root, source, sources=("input.txt",))
            with self.assertRaisesRegex(ValueError, "local .txt"):
                prepare_corpus(root, output, sources=("../outside.txt",))

    def test_empty_source_set_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(ValueError):
                prepare_corpus(Path(temporary), Path(temporary) / "corpus.txt", sources=("missing.txt",))

if __name__ == "__main__":
    unittest.main()
