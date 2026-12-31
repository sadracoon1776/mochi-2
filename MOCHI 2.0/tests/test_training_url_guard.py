import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from mochi_model.model.training import train

class TrainingURLGuardTests(unittest.TestCase):
    def test_manual_url_corpus_refused_before_torch_or_any_write(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);corpus=root/"corpus.txt";checkpoint=root/"candidate.pt"
            source=b"Q: What is a link?\nA: https://example.invalid\n\n"*50
            corpus.write_bytes(source)
            with patch("mochi_model.model.training.require_torch",side_effect=AssertionError("model allocation")):
                with self.assertRaisesRegex(ValueError,"HTTP/HTTPS"):
                    train(corpus,checkpoint,steps=1)
            self.assertEqual(corpus.read_bytes(),source)
            self.assertFalse(checkpoint.exists())

