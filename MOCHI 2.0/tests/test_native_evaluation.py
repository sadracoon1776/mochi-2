"""Keep learned-model metrics separate from reference-backed behavior."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi_model.model.dataset import grouped_split, prepare, render, validate_split, similar
from mochi_model.model.evaluate import SUITE, score
from mochi_model.model.evaluate_app import evaluate_app
from mochi_model.model.provider import LocalModelAdapter
from mochi_model.model.training import train as train_model


FIXTURES = """[Source: first.txt]
Q: How do I clean the lens?
A: Use a soft cloth.

[Source: second.txt]
Q: How do I clean the lens!
A: Use a soft cloth.

[Source: second.txt]
Q: How do I clean the lenses?
A: Gently wipe it.

[Source: second.txt]
Q: What is the sky color?
A: Blue.

[Source: third.txt]
Q: Where is the barn?
A: Near the field.

[Source: third.txt]
Q: What color is the sea?
A: Blue.
"""


class DatasetTests(unittest.TestCase):
    def test_group_deduplication_and_transitive_separation(self):
        train, val, info = grouped_split(FIXTURES)
        self.assertEqual(info["unique_records"], 5)
        self.assertEqual(info["groups"], 3)
        self.assertFalse(any(similar(a, b) for a in train for b in val))
        self.assertEqual(grouped_split(FIXTURES), (train, val, info))
        validate_split(render(train), render(val))

    def test_explicit_split_rejects_overlap_and_noncanonical_content(self):
        train, val, _ = grouped_split(FIXTURES)
        with self.assertRaisesRegex(ValueError, "overlapping"):
            validate_split(render(train), render(train))
        with self.assertRaisesRegex(ValueError, "canonical"):
            validate_split(render(train) + "Untracked text", render(val))

    def test_new_output_only_original_source_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            corpus = root / "original.txt"
            corpus.write_text(FIXTURES, encoding="utf-8")
            manifest = prepare(corpus, root / "new")
            self.assertEqual(corpus.read_text(), FIXTURES)
            self.assertEqual(manifest, json.loads((root / "new/split.json").read_text()))
            with self.assertRaises(FileExistsError):
                prepare(corpus, root / "new")


    @unittest.skipUnless(importlib.util.find_spec("torch"), "requires native PyTorch")
    def test_explicit_grouped_training_measures_all_tokens_and_reloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            train_rows, val_rows, _ = grouped_split(FIXTURES)
            corpus = root / "corpus.txt"
            validation = root / "validation.txt"
            corpus.write_text(render(train_rows), encoding="utf-8")
            validation.write_text(render(val_rows), encoding="utf-8")
            checkpoint = root / "candidate.pt"
            metadata = train_model(corpus, checkpoint, steps=1, tokenizer="byte",
                architecture={"block_size": 16, "embed_dim": 16, "heads": 2, "layers": 1},
                batch_size=2, validation_corpus=validation)
            result = metadata["evaluation"]
            self.assertEqual(result["method"], "grouped_qa_all_validation_next_tokens")
            self.assertEqual(result["scored_validation_tokens"], len(render(val_rows).encode()) - 1)
            self.assertEqual(result["training_tokens"], len(render(train_rows).encode()))
            adapter = LocalModelAdapter(checkpoint, device="cpu")
            self.assertEqual(adapter.corpus, render(train_rows))
            with self.assertRaisesRegex(ValueError, "new .pt"):
                train_model(corpus, checkpoint, steps=1, tokenizer="byte", validation_corpus=validation)

class BaselineTests(unittest.TestCase):
    def test_24_unique_probes_and_conservative_scoring(self):
        suite = json.loads(SUITE.read_text())
        self.assertEqual(len(suite["cases"]), 24)
        self.assertEqual(len({p["id"] for p in suite["cases"]}), 24)
        unknown = next(p for p in suite["cases"] if p["kind"] == "unanswerable")
        self.assertTrue(score(unknown, "I don't know that yet."))
        self.assertFalse(score(unknown, "I don't know, maybe 37."))
        novel = next(p for p in suite["cases"] if p["id"] == "novel-01")
        self.assertTrue(score(novel, "5 cubes."))
        self.assertFalse(score(novel, "15 cubes."))

    def test_attribution_distinguishes_raw_from_fallback(self):
        adapter = LocalModelAdapter.__new__(LocalModelAdapter)
        adapter.corpus = "Q: What is a narp?\nA: A toy."
        with patch.object(adapter, "generate_raw", return_value="Wrong") as raw:
            reply, source = adapter.generate_with_source(system_prompt="Mochi", message="What is a narp?")
            self.assertEqual((reply, source), ("A toy.", "reference_fallback"))
            raw.assert_called_once_with("What is a narp?", max_tokens=400)
        with patch.object(adapter, "generate_raw", return_value="A toy."):
            self.assertEqual(adapter.generate_with_source(system_prompt="Mochi", message="What is a narp?"),
                             ("A toy.", "native_verified"))
        with patch.object(adapter, "generate_raw", side_effect=AssertionError):
            self.assertEqual(adapter.generate_with_source(system_prompt="Mochi", message="Where is the moon?"),
                             ("I don't know that yet.", "abstention"))

    def test_disposable_application_acceptance(self):
        report = evaluate_app()
        self.assertEqual(report["passed"], report["total"], report["checks"])


if __name__ == "__main__":
    unittest.main()
