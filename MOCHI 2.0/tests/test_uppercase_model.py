"""End-to-end smoke tests for the canonical uppercase MOCHI model.

The regular framework suite can run without PyTorch. CI has a dedicated CPU
job that installs PyTorch and executes these tests against a freshly trained
temporary checkpoint; no repository data or model artifacts are modified.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TORCH_AVAILABLE = importlib.util.find_spec("torch") is not None

from mochi_model.model.corpus import prepare_corpus
from mochi_model.model.training import train
from mochi_model.model.provider import LocalModelAdapter, ModelProviderError
from mochi_model.model.tokenizer import ByteTokenizer


class UppercaseModelCorpusTests(unittest.TestCase):
    def test_corpus_preparation_is_deduplicated_and_auditable(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "input.txt"
            paragraphs = [f"Paragraph {index}: MOCHI learns from attributed source material."
                          for index in range(80)]
            source.write_text("\n\n".join(paragraphs + paragraphs[:5]), encoding="utf-8")
            result = prepare_corpus(
                source_dir=root,
                output_path=root / "build" / "corpus.txt",
                manifest_path=root / "build" / "manifest.json",
                sources=("input.txt", "not-present.txt"),
            )

            corpus = (root / "build" / "corpus.txt").read_text(encoding="utf-8")
            manifest = json.loads((root / "build" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(result["unique_paragraphs"], 80)
            self.assertEqual(manifest["unique_paragraphs"], 80)
            self.assertEqual(manifest["missing_sources"], ["not-present.txt"])
            self.assertEqual(corpus.count("[Source: input.txt]"), 80)
            self.assertEqual(len(corpus), result["corpus_characters"])
            self.assertTrue(result["corpus_sha256"])


@unittest.skipUnless(TORCH_AVAILABLE, "PyTorch is installed only in the dedicated model CI job")
class UppercaseModelTrainingIntegrationTests(unittest.TestCase):
    def test_train_reload_and_generate_through_host_adapter(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            corpus_path = root / "corpus.txt"
            checkpoint_path = root / "model.pt"
            corpus_text = ("Q: MOCHI says hello.\nA: Curious minds learn together.\n\n" * 120)
            corpus_path.write_text(corpus_text, encoding="utf-8")

            metadata = train(corpus_path, checkpoint_path, steps=1)

            self.assertTrue(checkpoint_path.is_file())
            self.assertTrue(checkpoint_path.with_suffix(".json").is_file())
            self.assertEqual(metadata["steps"], 1)
            self.assertEqual(metadata["corpus_sha256"], __import__("hashlib").sha256(
                corpus_path.read_bytes().replace(b"\r\n", b"\n")  # hashed without Windows line endings
            ).hexdigest())

            adapter = LocalModelAdapter(checkpoint_path)
            with patch("mochi_model.model.provider.MAX_GENERATED_TOKENS", 8):
                response = adapter.generate(
                    system_prompt="MOCHI says hello. Curious minds learn together.",
                    message="MOCHI says hello.",
                )
            self.assertIsInstance(response, str)
            self.assertEqual(response, "Curious minds learn together.")
            self.assertEqual(adapter.generate(system_prompt="MOCHI", message="What is the weather in Tokyo?"),
                             "I don't know that yet.")
            self.assertLessEqual(len(response), 400)


class NativeTokenizerTests(unittest.TestCase):
    def test_utf8_tokenizer_losslessly_accepts_unicode(self):
        codec = ByteTokenizer()
        text = "Mochi 🍡 café 中文 — hello"
        self.assertEqual(codec.decode(codec.encode(text)), text)
        self.assertEqual(codec.vocab_size, 256)


@unittest.skipUnless(TORCH_AVAILABLE, "PyTorch is required for native byte model training")
class ByteModelTrainingTests(unittest.TestCase):
    def test_native_byte_model_train_evaluate_reload_and_verify_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            corpus = root / "corpus.txt"
            corpus.write_text(("Q: What is café?\nA: A café sells coffee.\n\n" * 40), encoding="utf-8")
            checkpoint = root / "byte.pt"
            config = {"block_size": 32, "embed_dim": 32, "heads": 4, "layers": 2}
            metadata = train(corpus, checkpoint, steps=2, tokenizer="byte", seed=7,
                             architecture=config, batch_size=4)
            self.assertEqual(metadata["format_version"], 2)
            self.assertEqual(metadata["vocabulary_size"], 256)
            self.assertGreater(metadata["evaluation"]["validation_tokens"], 0)
            self.assertIsInstance(metadata["evaluation"]["initial_loss"], float)
            self.assertIsInstance(metadata["evaluation"]["final_loss"], float)
            self.assertEqual(metadata["architecture"], config)
            model = LocalModelAdapter(checkpoint)
            with patch("mochi_model.model.provider.MAX_GENERATED_TOKENS", 4):
                self.assertEqual(model.generate(system_prompt="MOCHI", message="What is café?"),
                                 "A café sells coffee.")
            corpus.write_text("unrelated", encoding="utf-8")
            with self.assertRaisesRegex(ModelProviderError, "Corpus does not match"):
                LocalModelAdapter(checkpoint)


class LauncherCheckpointTests(unittest.TestCase):
    def test_windows_legacy_line_endings_do_not_force_retraining(self):
        import hashlib
        from mochi_model.launch import checkpoint_matches
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corpus.txt"
            path.write_bytes(b"Q: hi\nA: hello\n")
            old_hash = hashlib.sha256(b"Q: hi\r\nA: hello\r\n").hexdigest()
            self.assertTrue(checkpoint_matches({"corpus_sha256": old_hash}, path))
            path.write_bytes(b"Q: hi\nA: changed\n")
            self.assertFalse(checkpoint_matches({"corpus_sha256": old_hash}, path))


if __name__ == "__main__":
    unittest.main()
