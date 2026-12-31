"""Offline neural speech boundaries; no optional assets required for CI."""
import builtins
import hashlib
import io
import json
import os
import sys
import types
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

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

    def test_piper_only_setup_does_not_install_conversion_or_reference_assets(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"MOCHI_OFFLINE_LOCK": ""}), \
                patch.object(nv, "_installed", return_value=True), \
                patch.object(nv, "_download") as download, \
                patch.object(nv, "_verified", return_value=True), \
                patch.object(nv, "status", return_value={"piper_ready": True, "ready": False}), \
                patch.object(nv, "sample_paths", side_effect=AssertionError("reference")), \
                patch.object(nv, "vendor_root", side_effect=AssertionError("converter")), \
                patch.object(nv.subprocess, "run", side_effect=AssertionError("install")):
            directory = Path(tmp)
            self.assertTrue(nv.setup(directory, piper_only=True)["piper_ready"])
            self.assertEqual([call.args[1] for call in download.call_args_list], list(nv.ASSETS[2:]))
        with patch.dict(os.environ, {"MOCHI_OFFLINE_LOCK": "1"}), \
                patch.object(nv, "_download", side_effect=AssertionError("network")):
            with self.assertRaisesRegex(ValueError, "Offline lock"):
                nv.setup(Path("unused"), piper_only=True)

    def test_download_is_atomic_and_pinned(self):
        good = b"test asset"
        entry = nv.Asset("sample", "https://example.invalid", len(good), hashlib.sha256(good).hexdigest())
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"MOCHI_OFFLINE_LOCK": ""}):
            directory = Path(tmp)
            with patch.object(nv.urllib.request, "urlopen", return_value=io.BytesIO(b"bad!")):
                with self.assertRaises(ValueError):
                    nv._download(directory, entry)
            self.assertEqual(list(directory.iterdir()), [directory / ".mochi-atomic.lock"])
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

    def test_clear_voice_identity_matches_approved_reference(self):
        identity = nv.clear_voice_identity()
        self.assertEqual(identity["name"], "MOCHI Refined Clear Voice")
        self.assertEqual(identity["rate"], .95)
        self.assertEqual(identity["sample_rate"], 22050)
        self.assertEqual(identity["model"], "en_US-amy-medium")
        self.assertFalse(identity["conversion"])
        self.assertEqual(identity["preview"], "A, E, I, O, U. Beat, bit, bet, bat, but, boot, book. Hello, I'm Mochi.")
        self.assertLessEqual(len(identity["practice"]), nv.MAX_TEXT)

    def test_measurements_are_read_as_words_not_abbreviations(self):
        self.assertEqual(nv.pronunciation_text("Mix 250 mL with 1 kg, 0.5g, and 1.00 mg."),
                         "Mix 250 milliliters with 1 kilogram, 0.5 grams, and 1.00 milligram.")
        self.assertEqual(nv.pronunciation_text("ML systems, version v2kg, 4 GL, kg, 6 miles."),
                         "ML systems, version v2kg, 4 GL, kg, 6 miles.")
        self.assertEqual(nv.pronunciation_text("Measure 2cm, 3 mm and 4km."),
                         "Measure 2 centimeters, 3 millimeters and 4 kilometers.")

    def test_piper_opts_out_before_importing_native_runtime(self):
        ort = types.SimpleNamespace(disable_telemetry_events=Mock(), SessionOptions=Mock(),
                                    InferenceSession=Mock())
        piper = types.SimpleNamespace(PiperConfig=Mock(), PiperVoice=Mock(), SynthesisConfig=Mock())
        original_import = builtins.__import__

        def checked_import(name, *args, **kwargs):
            if name in {"numpy", "onnxruntime", "piper_tts"}:
                self.assertEqual(os.environ.get("ORT_DISABLE_TELEMETRY"), "1")
                return {"numpy": object(), "onnxruntime": ort, "piper_tts": piper}[name]
            return original_import(name, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"ORT_DISABLE_TELEMETRY": "0"}), \
                patch.dict(sys.modules), patch.object(nv, "_verified", return_value=True), \
                patch("builtins.__import__", side_effect=checked_import):
            sys.modules.pop("onnxruntime", None)
            directory = Path(tmp)
            (directory / "en_US-amy-medium.onnx.json").write_text(json.dumps(
                {"phoneme_type": "espeak", "audio": {"sample_rate": nv.SAMPLE_RATE}}), encoding="utf-8")
            nv.LocalPiper(directory)
            self.assertEqual(os.environ.get("ORT_DISABLE_TELEMETRY"), "1")
            ort.disable_telemetry_events.assert_called_once()
            self.assertEqual(ort.InferenceSession.call_args.kwargs["providers"], ["CPUExecutionProvider"])

    def test_piper_refuses_runtime_already_loaded_without_startup_opt_out(self):
        with patch.dict(os.environ, {"ORT_DISABLE_TELEMETRY": "0"}), \
                patch.dict(sys.modules, {"onnxruntime": object()}), patch.object(nv, "_verified", return_value=True):
            with self.assertRaisesRegex(ValueError, "Restart MOCHI"):
                nv.LocalPiper(Path("unused"))

    def test_explicit_renderers_are_distinct(self):
        with patch.object(nv, "_engine") as converter, patch.object(nv, "_piper_engine") as base:
            directory = Path("unused")
            converter.return_value.synthesize.return_value = b"converted"
            base.return_value.synthesize.return_value = b"base"
            self.assertEqual(nv.synthesize(directory, "hello", strength=.65, noise=.1), b"converted")
            converter.return_value.synthesize.assert_called_once_with("hello", 1., .65, .1)
            self.assertEqual(nv.synthesize(directory, "hello", engine="piper"), b"base")
            base.return_value.synthesize.assert_called_once_with("hello", .95)
