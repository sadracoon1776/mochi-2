"""Offline neural speech boundaries; no optional assets required for CI."""
import hashlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi_model import neural_voice as nv


class NeuralVoiceTests(unittest.TestCase):
    def test_status_does_not_install_or_load(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(nv, "_installed", return_value=False), \
                patch.object(nv.urllib.request, "urlopen", side_effect=AssertionError("network")), \
                patch.object(nv, "LocalOpenVoice", side_effect=AssertionError("load")):
            result = nv.status(Path(tmp))
            self.assertFalse(result["ready"])
            self.assertFalse(result["piper_ready"])
            self.assertIn("converter.pth", result["missing"])

    def test_offline_setup_refuses_before_install_or_download(self):
        with patch.dict(os.environ, {"MOCHI_OFFLINE_LOCK": "1"}), \
                patch.object(nv.urllib.request, "urlopen", side_effect=AssertionError("network")), \
                patch.object(nv.subprocess, "run", side_effect=AssertionError("install")):
            with self.assertRaisesRegex(ValueError, "Offline lock"):
                nv.setup(Path("unused"))

    def test_download_is_atomic_and_pinned(self):
        good = b"test asset"
        entry = nv.Asset("sample", "https://example.invalid", len(good), hashlib.sha256(good).hexdigest())
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"MOCHI_OFFLINE_LOCK": ""}):
            directory = Path(tmp)
            with patch.object(nv.urllib.request, "urlopen", return_value=io.BytesIO(b"bad!")):
                with self.assertRaises(ValueError):
                    nv._download(directory, entry)
            self.assertEqual(list(directory.iterdir()), [])
            with patch.object(nv.urllib.request, "urlopen", return_value=io.BytesIO(good)):
                nv._download(directory, entry)
            self.assertTrue(nv._verified(directory / entry.file, entry))
            with patch.object(nv.urllib.request, "urlopen", side_effect=AssertionError("already verified")):
                nv._download(directory, entry)

    def test_piper_status_is_independent_of_converter(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(nv, "_installed", return_value=True), \
                patch.object(nv.importlib.util, "find_spec", return_value=True), \
                patch.object(nv, "_size_ok", side_effect=lambda path, asset: asset in nv.ASSETS[2:]):
            result = nv.status(Path(tmp))
            self.assertTrue(result["piper_ready"])
            self.assertFalse(result["ready"])

    def test_invalid_settings_are_rejected_before_loading(self):
        directory = Path("unused")
        for text, kwargs in (("", {}), ("x"*181, {}), ("hello", {"rate": True}),
                             ("hello", {"noise": float("nan")}), ("hello", {"strength": 1.1}),
                             ("hello", {"engine": "remote"})):
            with self.subTest(text=text, kwargs=kwargs), patch.object(nv, "_engine", side_effect=AssertionError("load")):
                with self.assertRaises(ValueError):
                    nv.synthesize(directory, text, **kwargs)

    def test_mochi_pronunciation_override_preserves_context(self):
        self.assertEqual(nv.pronunciation_text("MOCHI. Mochi's mochi2 antim o ch i."), "Mowchee. Mowchee's mochi2 antim o ch i.")

    def test_explicit_renderers_are_distinct(self):
        with patch.object(nv, "_engine") as converter, patch.object(nv, "_piper_engine") as base:
            directory = Path("unused")
            converter.return_value.synthesize.return_value = b"converted"
            base.return_value.synthesize.return_value = b"base"
            self.assertEqual(nv.synthesize(directory, "hello", strength=.65, noise=.1), b"converted")
            converter.return_value.synthesize.assert_called_once_with("hello", 1., .65, .1)
            self.assertEqual(nv.synthesize(directory, "hello", engine="piper"), b"base")
            base.return_value.synthesize.assert_called_once_with("hello", 1.)
