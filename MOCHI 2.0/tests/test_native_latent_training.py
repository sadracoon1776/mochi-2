"""Native-path evaluation must not confuse answer likelihood with verification."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from mochi_model.model.latent_training import (
    ARCHITECTURE, PATH_IDS, encode, predict, run, split_examples, split_logic_examples,
)
from mochi_model.model.core import build_model, require_torch


class SplitTests(unittest.TestCase):
    def test_no_operand_group_leakage_and_reproducible(self):
        train, test, transfer = split_examples()
        self.assertEqual((train, test, transfer), split_examples())
        self.assertFalse({r.group for r in train} & {r.group for r in test})
        self.assertFalse({r.question for r in train} & {r.question for r in transfer})
        self.assertEqual([(r.family, r.group, r.answer) for r in test],
                         [(r.family, r.group, r.answer) for r in transfer])
        self.assertTrue(all(r.answer == "?" for r in test if r.family == "missing"))
        self.assertTrue(all(r.answer in "01234" for r in test if r.family != "missing"))
        train, test, transfer = split_logic_examples()
        self.assertFalse({r.group for r in train} & {r.group for r in test})
        self.assertFalse({r.question for r in train} & {r.question for r in transfer})
        self.assertEqual([(r.family, r.group, r.answer) for r in test],
                         [(r.family, r.group, r.answer) for r in transfer])
        self.assertEqual({r.answer for r in test}, {"Y", "N"})
        more, same_test, same_transfer = split_logic_examples(diversify=True)
        self.assertGreater(len(more), len(train))
        self.assertEqual((same_test, same_transfer), (test, transfer))
        self.assertFalse({r.group for r in more} & {r.group for r in test})
        self.assertFalse({r.question for r in more} & {r.question for r in transfer})


@unittest.skipUnless(importlib.util.find_spec("torch"), "requires native PyTorch")
class NativeLatentTests(unittest.TestCase):
    def test_probability_normalization_and_causal_padding(self):
        torch, _, _ = require_torch()
        torch.set_num_threads(1)
        model = build_model(256, ARCHITECTURE).eval()
        rows = split_examples()[0][:2] + split_examples()[2][:1]
        inputs, lengths, _ = encode(rows, torch)
        with torch.inference_mode():
            mixture, prior, conditional = predict(model, inputs, lengths, latent=True, torch=torch)
            self.assertEqual(mixture.shape, (3, 256))
            self.assertEqual(prior.shape, (3, len(PATH_IDS)))
            self.assertTrue(torch.allclose(mixture.exp().sum(-1), torch.ones(3), atol=1e-6))
            self.assertTrue(torch.allclose(prior.exp().sum(-1), torch.ones(3), atol=1e-6))
            self.assertTrue(torch.allclose(conditional.exp().sum(-1), torch.ones((3, len(PATH_IDS))), atol=1e-6))
            for i, row in enumerate(rows):
                single, lens, _ = encode([row], torch)
                single_mix, _, _ = predict(model, single, lens, latent=True, torch=torch)
                self.assertTrue(torch.allclose(mixture[i], single_mix[0], atol=2e-6))

    def test_smoke_outputs_experimental_checkpoint_and_no_overwrite(self):
        torch, _, _ = require_torch()
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "new"
            report = run(output, steps=1, threads=1, batch_size=2)
            self.assertEqual(report, json.loads((output / "report.json").read_text()))
            self.assertFalse(report["promoted"])
            self.assertEqual(set(report["variants"]), {"direct", "latent"})
            for variant in report["variants"]:
                model = torch.load(output / f"{variant}.pt", weights_only=True)
                self.assertEqual(model["format"], "mochi-experimental-latent-path-v1")
                result = report["variants"][variant]["held_out"]
                self.assertEqual(result["count"], report["test_count"])
            self.assertIn("oracle_any_path_correct", report["variants"]["latent"]["held_out"])
            with self.assertRaises(FileExistsError):
                run(output, steps=1, threads=1)


if __name__ == "__main__":
    unittest.main()
