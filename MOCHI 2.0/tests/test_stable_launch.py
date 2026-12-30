"""Normal launch is read-only with respect to the model training pipeline."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mochi_model import launch


class StableLaunchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.corpus = root / "corpus.txt"
        self.corpus.write_bytes(b"Known good corpus")
        self.checkpoint = root / "model.pt"
        self.checkpoint.write_bytes(b"Known good weights")
        self.metadata = root / "model.json"
        self.metadata.write_text(json.dumps({"corpus_sha256": hashlib.sha256(self.corpus.read_bytes()).hexdigest()}))
        for key, val in (("CORPUS", self.corpus), ("CHECKPOINT", self.checkpoint),
                         ("METADATA", self.metadata), ("PACKAGE", root)):
            override = patch.object(launch, key, val)
            override.start()
            self.addCleanup(override.stop)
        env = patch.dict("os.environ", {}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    @patch("mochi_model.launch.run_module")
    @patch("mochi_model.launch.subprocess.run")
    def test_good_launch_uses_ready_weights_and_no_training(self, run, module):
        run.return_value.returncode = 0
        self.assertEqual(launch.main([]), 0)
        module.assert_not_called()
        self.assertEqual(run.call_args.args[0][-1], "mochi_model.interface")
        self.assertEqual(self.checkpoint.read_bytes(), b"Known good weights")

    @patch("mochi_model.launch.run_module")
    @patch("mochi_model.launch.subprocess.run")
    def test_bad_corpus_does_not_train_or_launch(self, run, module):
        self.corpus.write_bytes(b"changed corpus")
        self.assertEqual(launch.main([]), 2)
        module.assert_not_called()
        run.assert_not_called()
        self.assertEqual(self.checkpoint.read_bytes(), b"Known good weights")

    @patch("mochi_model.launch.run_module")
    def test_explicit_retrain_isolated_and_not_promoted(self, module):
        from mochi_model.model import corpus, dataset
        from mochi_model import academy
        def fake_corpus(*, output_path, require_all):
            self.assertTrue(require_all)
            output_path.write_text("[Source: authored]\nQ: What is the bell?\nA: A chime.\n")
        def fake_export(path):
            path.write_text("[Source: MOCHI Academy]\nQ: What is a tool?\nA: A hammer.\n")
        with patch.object(corpus, "prepare_corpus", side_effect=fake_corpus), patch.object(
                academy, "export_lessons", side_effect=fake_export), patch.object(
                academy, "lessons", return_value=[]):
            self.assertEqual(launch.main(["--retrain", "--steps", "1"]), 0)
        module.assert_called_once()
        command = module.call_args.args
        self.assertEqual(command[0], "mochi_model.model.training")
        self.assertIn("--validation-corpus", command)
        candidate = Path(command[command.index("--checkpoint") + 1])
        self.assertEqual(candidate.parent.parent.parent.name, "experiments")
        dataset.validate_split((candidate.parent / "corpus.txt").read_text(),
                               (candidate.parent / "validation.txt").read_text())
        self.assertNotEqual(candidate, self.checkpoint)
        self.assertEqual(self.checkpoint.read_bytes(), b"Known good weights")
        self.assertEqual(self.corpus.read_bytes(), b"Known good corpus")
