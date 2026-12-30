"""Offline speech regressions: normalization, recognizer cache and profiling."""
import io
import json
import sys
import tempfile
import threading
import time
import types
import unittest
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from mochi_model import formant, neural_voice, speech_text, voice, voice_profile


def recording(rate=16000, frames=160):
    result = io.BytesIO()
    with wave.open(result, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(bytes(frames * 2))
    return result.getvalue()


class SpeechTextTests(unittest.TestCase):
    def test_cooking_and_temperature(self):
        original = "Mix 1,250 mL, 1.00 kg, 2 fl oz and ½ tsp. Freeze at −12°C."
        expanded = "Mix 1,250 milliliters, 1.00 kilogram, 2 fluid ounces and 1 half of a teaspoon. Freeze at -12 degrees Celsius."
        self.assertEqual(speech_text.normalize_measurements(original), expanded)
        self.assertEqual(neural_voice.pronunciation_text(original), expanded)
        normalized = formant.normalize(original)
        self.assertIn("milliliters", normalized)
        self.assertIn("half of a teaspoon", normalized)
        self.assertIn("degrees Celsius", normalized)
        self.assertEqual(speech_text.normalize_measurements("1½ oz and 3/4 lb"),
                         "1 and 1 half ounces and 3 quarters of a pound")
        # No guess at ambiguous inches, malformed fractions, versions or labels.
        untouched = "1/0 tsp, 2 in a jar, v1kg, 1,25kg, x1/2 tsp, ML systems."
        self.assertEqual(speech_text.normalize_measurements(untouched), untouched)

    def test_punctuation_varies_original_voice_timing_and_inflection(self):
        def render(text):
            raw = formant.synthesize(text)
            with wave.open(io.BytesIO(raw)) as sound:
                return raw, sound.getnframes()
        regular, short = render("Really?")
        mixed, longer = render("Really?!")
        self.assertNotEqual(regular, mixed)
        self.assertGreater(longer, short)
        _, statement = render("Wait.")
        ellipsis, pause = render("Wait…")
        self.assertGreater(pause, statement)
        self.assertEqual(ellipsis, render("Wait...")[0])
        self.assertEqual(formant.phonetic_text("Really?!")[-1], ("?!", 0))
        self.assertEqual(formant.phonetic_text("Wait…")[-1], ("...", 0))

    def test_clock_and_markdown_are_speech_only(self):
        original = "## Time\n**Mochi**, it is 04:05 PM. Meet at 9:00 a.m. Read [this](https://test.invalid)."
        expanded = "Time\nMowchee, it is 4 oh 5 pee em. Meet at 9 o'clock ay em. Read this."
        self.assertEqual(neural_voice.pronunciation_text(original), expanded)
        self.assertIn("pee em.", formant.normalize(original))
        self.assertEqual(neural_voice.pronunciation_text("I AM ready. Ratio 1:2. Visit https://test.invalid."),
                         "I AM ready. Ratio 1:2. Visit link.")
        self.assertEqual(formant.pronounce("AM"), formant.pronounce("am"))
        self.assertEqual(speech_text.plain_speech("- 3 plus 1"), "- 3 plus 1")


class RecognizerTests(unittest.TestCase):
    def test_offline_setup_does_not_install_or_download(self):
        with patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK": "1"}), \
                patch.object(voice.subprocess, "run", side_effect=AssertionError("install")), \
                patch.object(voice.urllib.request, "urlopen", side_effect=AssertionError("download")):
            with self.assertRaisesRegex(ValueError, "Offline lock"):
                voice.setup(Path("unused"))

    def test_setup_does_not_reinstall_a_ready_recognizer(self):
        with patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK": ""}), \
                patch.object(voice, "ready", return_value=True), \
                patch.object(voice.subprocess, "run", side_effect=AssertionError("install")):
            voice.setup(Path("local"))

    def test_concurrent_recordings_share_cached_model_not_listener_and_switch_path(self):
        loaded, listeners = [], []
        lock = threading.Lock()
        def model(path):
            loaded.append(path)
            time.sleep(.02)  # reveal duplicate initialization without a lock
            return object()
        class Listener:
            def __init__(self, model, rate):
                with lock:
                    listeners.append((self, model))
            def AcceptWaveform(self, data):
                return False
            def FinalResult(self):
                return json.dumps({"text": "hello"})
        fake = types.SimpleNamespace(KaldiRecognizer=Listener, Model=model, SetLogLevel=lambda level: None)
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {"vosk": fake}), \
                patch.object(voice, "_model", None), patch.object(voice, "_model_path", None):
            p, q = (Path(directory) / name for name in ("a", "b"))
            for path in (p, q):
                (path / voice.NAME).mkdir(parents=True)
            with ThreadPoolExecutor(max_workers=4) as pool:
                self.assertEqual(list(pool.map(lambda _: voice.transcribe(p, recording()), range(4))), ["hello"] * 4)
            self.assertEqual(loaded, [str((p / voice.NAME).resolve())])
            self.assertEqual(len({id(a) for a, _ in listeners}), 4)
            self.assertEqual(len({id(b) for _, b in listeners}), 1)
            self.assertEqual(voice.transcribe(q, recording()), "hello")
            self.assertEqual(len(loaded), 2)
            self.assertNotEqual(listeners[-1][1], listeners[0][1])

    def test_bad_recording_rejected_before_loading(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(voice, "ready", return_value=True), \
                patch.dict(sys.modules, {"vosk": types.SimpleNamespace(Model=lambda _: self.fail("loaded"))}):
            for raw in (recording(100), recording(96000), recording(frames=0), recording()[:-2], b"x" * 2_500_001):
                with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                    voice.transcribe(directory, raw)


class VoiceProfileTests(unittest.TestCase):
    def test_profiler_uses_fixed_local_audio_and_reports_cold_warm_metrics(self):
        with patch.object(formant, "synthesize", return_value=recording()), \
                patch.object(neural_voice, "synthesize", side_effect=AssertionError("neural load")), \
                patch("socket.socket", side_effect=AssertionError("network")):
            report = voice_profile.profile(repeats=1)
        self.assertEqual(len(report["observations"]), 6)
        self.assertEqual(report["first_render"]["repetition"], 0)
        self.assertAlmostEqual(report["first_render"]["audio_seconds"], .01)
        self.assertGreaterEqual(report["warm_median_real_time_factor"], 0)


if __name__ == "__main__":
    unittest.main()
