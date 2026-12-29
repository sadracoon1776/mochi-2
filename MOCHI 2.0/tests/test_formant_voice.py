"""Original voice: offline pronunciation, waveform and the real loopback API."""
import io
import json
import math
import struct
import threading
import tempfile
from pathlib import Path
import unittest
import urllib.error
import urllib.request
import wave
from http.server import HTTPServer
from unittest.mock import patch

from mochi_model import formant, interface, voice


def read_wav(raw):
    with wave.open(io.BytesIO(raw)) as sound:
        return (sound.getparams(), tuple(s[0] for s in struct.iter_unpack("<h", sound.readframes(sound.getnframes()))))


class FormantTests(unittest.TestCase):
    def test_licensed_lexicon_and_full_phone_inventory(self):
        words = formant.lexicon()
        self.assertGreater(len(words), 126000)
        self.assertEqual(formant.pronounce("hello"), ("HH", "AH0", "L", "OW1"))
        self.assertEqual(formant.pronounce("MOCHI"), ("M", "OW1", "CH", "IY0"))
        known = set(formant.VOWELS) | set(formant.DIPHTHONGS) | set(formant.SONORANTS) | set(formant.FRICATIVES) | set(formant.STOPS) | {"CH", "JH"}
        self.assertFalse({p.rstrip("012") for word in words.values() for p in word} - known)
        for word in ("glimshazzle", "ZQX", "xylomochi", "blorptastic"):
            self.assertTrue(formant.pronounce(word))
            self.assertTrue(all(p.rstrip("012") in known for p in formant.pronounce(word)))

    def test_missing_or_altered_pronunciation_data_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            formant.lexicon.cache_clear()
            try:
                with patch.object(formant, "DATA", data):
                    with self.assertRaisesRegex(ValueError, "missing or incomplete"):
                        formant.lexicon()
                    (data / "cmudict-00.xzpart").write_bytes(b"broken")
                    (data / "cmudict-01.xzpart").write_bytes(b"altered")
                    with self.assertRaisesRegex(ValueError, "integrity"):
                        formant.lexicon()
            finally:
                formant.lexicon.cache_clear()

    def test_normalization_and_prosody(self):
        self.assertEqual(formant.number_words("1,234.56"), "one thousand two hundred thirty four point five six")
        self.assertEqual(formant.number_words("007"), "zero zero seven")
        self.assertIn("minus", formant.normalize("-1.5"))
        self.assertIn("degrees", formant.normalize("23°C"))
        self.assertIn("percent", formant.normalize("50%"))
        self.assertNotIn("https://", formant.normalize("Read https://example.test"))
        self.assertEqual(formant.phonetic_text("Hello?")[-1], ("?", 0))
        self.assertEqual(formant.phonetic_text("Hello.")[-1], (".", 0))
        self.assertNotEqual(formant.synthesize("Hello?"), formant.synthesize("Hello."))

    def test_pcm_is_bounded_reproducible_and_not_silent(self):
        with patch("socket.socket", side_effect=AssertionError("No network allowed")), patch("subprocess.Popen", side_effect=AssertionError("No external process allowed")):
            raw = formant.synthesize(formant.DEMO)
            self.assertEqual(raw, formant.synthesize(formant.DEMO))
        params, samples = read_wav(raw)
        self.assertEqual((params.nchannels, params.sampwidth, params.framerate), (1, 2, formant.SAMPLE_RATE))
        self.assertGreater(params.nframes, params.framerate)
        self.assertLess(params.nframes, 12 * params.framerate)
        self.assertGreater(max(abs(x) for x in samples), 5000)
        self.assertLess(max(abs(x) for x in samples), 30000)
        self.assertGreater(math.sqrt(sum(x*x for x in samples) / len(samples)), 500)

    def test_pitch_and_rate_change_the_actual_waveform(self):
        text = "Hello there."
        low = formant.synthesize(text, pitch=110)
        high = formant.synthesize(text, pitch=230)
        self.assertNotEqual(low, high)
        self.assertEqual(read_wav(low)[0].nframes, read_wav(high)[0].nframes)
        slower = read_wav(formant.synthesize(text, rate=.75))[0].nframes
        faster = read_wav(formant.synthesize(text, rate=1.3))[0].nframes
        self.assertGreater(slower, faster * 1.6)

    def test_rejects_invalid_or_unbounded_requests(self):
        for text in ("", "   ", "...", "🙂", 12, "a" * (formant.MAX_TEXT + 1)):
            with self.subTest(text=str(text)[:20]), self.assertRaises(ValueError):
                formant.synthesize(text)
        for setting in ({"pitch": True}, {"pitch": 99}, {"pitch": 241}, {"rate": 0},
                        {"rate": 1.31}, {"rate": float("nan")}, {"pitch": "165"}):
            with self.subTest(setting=setting), self.assertRaises(ValueError):
                formant.synthesize("hello", **setting)


class LocalSpeechEndpointTests(unittest.TestCase):
    def setUp(self):
        handler = type("SpeechHandler", (interface.InterfaceHandler,), {"application": None, "extension_id": "a" * 32})
        self.server = HTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, body, **headers):
        request = urllib.request.Request(self.url + "/speak", json.dumps(body).encode(),
                                         {"Content-Type": "application/json", **headers})
        try:
            return self.opener.open(request, timeout=10)
        except urllib.error.HTTPError as error:
            return error

    def test_real_api_returns_wav_without_model_or_microphone_setup(self):
        with patch.object(voice, "ready", side_effect=AssertionError("Recognizer not needed")):
            with self.request({"text": "Hello, I'm Mochi.", "pitch": 140, "rate": .9}, Origin=self.url) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers.get_content_type(), "audio/wav")
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                data = response.read()
                self.assertEqual(len(data), int(response.headers["Content-Length"]))
                self.assertGreater(read_wav(data)[0].nframes, 1000)
        # No application/brain was attached; synthesis is a read-only utility.

    def test_endpoint_rejects_cross_origin_and_malformed_input(self):
        for origin in ("https://elsewhere.invalid", "chrome-extension://" + "a" * 32):
            with self.request({"text": "hello"}, Origin=origin) as response:
                self.assertEqual(response.status, 403)
        for body in ({"text": "hello", "url": "https://elsewhere.invalid"}, {"text": []},
                     {"text": "x" * 401}, {"text": "hello", "pitch": 1000}):
            with self.request(body) as response:
                self.assertEqual(response.status, 400)
        with self.request({"text": "hello"}, **{"Content-Type": "text/plain"}) as response:
            self.assertEqual(response.status, 415)
        with self.request({"text": "hello"}, Host="elsewhere.invalid") as response:
            self.assertEqual(response.status, 403)

    def test_classic_ui_has_the_shared_local_player(self):
        with self.opener.open(self.url + "/classic", timeout=10) as result:
            self.assertIn(b'<script src="/speech.js"></script>', result.read())
        with self.opener.open(self.url + "/speech.js", timeout=10) as result:
            self.assertEqual(result.headers.get_content_type(), "application/javascript")
            js = result.read()
            self.assertIn(b"fetch('/speak'", js)
            self.assertNotIn(b"speechSynthesis", js)


if __name__ == "__main__":
    unittest.main()
