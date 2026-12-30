"""Original voice: offline pronunciation, waveform and the real loopback API."""
import io
import http.client
import json
import math
import struct
import socket
import threading
import time
import tempfile
from pathlib import Path
import unittest
import urllib.error
import urllib.request
import wave
from http.server import HTTPServer
from unittest.mock import patch

from mochi_model import formant, interface, neural_voice, server, voice, voice_identity as identity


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

    def test_identity_defaults_and_resonance_are_independent_of_pitch(self):
        self.assertEqual(formant.DEFAULT_PITCH, 175)
        self.assertEqual(formant.DEFAULT_RATE, 1.0)
        self.assertEqual(identity.DEFAULT.voice_depth, .90)
        neutral = identity.validated_profile({"voice_depth": 1})
        darker = identity.validated_profile({"voice_depth": .90})
        target = formant.VOWELS["IY"]
        neutral_formants = identity.resonances(target, neutral)
        dark_formants = identity.resonances(target, darker)
        self.assertTrue(all(x < y for x, y in zip(dark_formants, neutral_formants)))
        # Different formants shift by different ratios; front-vowel contrasts survive.
        self.assertNotAlmostEqual(dark_formants[0] / neutral_formants[0], dark_formants[2] / neutral_formants[2])
        self.assertGreater(identity.resonances(formant.VOWELS["IY"], darker)[1],
                           identity.resonances(formant.VOWELS["UW"], darker)[1] * 2)
        same_pitch = [formant.Voice(180, .95, p) for p in (neutral, darker)]
        self.assertEqual([v.pitch for v in same_pitch], [180, 180])
        self.assertNotEqual(identity.resonances(target, neutral),
                            identity.resonances(target, identity.validated_profile({"feminine_resonance": 0})))

    def test_formant_shift_preserves_fundamental_in_a_steady_vowel(self):
        # Autocorrelation measures the oscillator period in actual generated audio.
        def period(profile):
            speaker = formant.Voice(180, 1, identity.validated_profile(profile))
            target = formant.VOWELS["EH"]
            speaker.emit(.35, target, target)
            samples = speaker.samples[2200:6600]
            center = sum(samples) / len(samples)
            samples = [x - center for x in samples]
            def score(lag):
                a, b = samples[:-lag], samples[lag:]
                return sum(x*y for x,y in zip(a,b)) / math.sqrt(sum(x*x for x in a) * sum(y*y for y in b))
            return max(range(112, 134), key=score)
        self.assertLessEqual(abs(period({"voice_depth": .86}) - period({"voice_depth": 1.05})), 1)
        self.assertLessEqual(abs(period({"voice_depth": .94}) - round(formant.SAMPLE_RATE/180)), 1)

    def test_each_profile_control_changes_rendered_audio(self):
        text = "Ah, hello! What shall we learn?"
        for key, _, low, high, *_ in identity.CONTROLS:
            with self.subTest(control=key):
                a = formant.synthesize(text, pitch=145, profile={key: low})
                b = formant.synthesize(text, pitch=145, profile={key: high})
                self.assertNotEqual(a, b)
                params_a, samples_a = read_wav(a)
                params_b, samples_b = read_wav(b)
                self.assertLess(max(abs(v) for v in samples_a), 30000)
                self.assertLess(max(abs(v) for v in samples_b), 30000)
                if key != "emotional_intensity":
                    self.assertEqual(params_a.nframes, params_b.nframes)

    def test_fry_only_at_low_register_onsets(self):
        phrase = "Ah."
        self.assertNotEqual(formant.synthesize(phrase, pitch=130, profile={"glottal_fry": 0}),
                            formant.synthesize(phrase, pitch=130, profile={"glottal_fry": 1}))
        self.assertEqual(formant.synthesize(phrase, pitch=230, profile={"glottal_fry": 0}),
                         formant.synthesize(phrase, pitch=230, profile={"glottal_fry": 1}))

    def test_timbre_filters_are_frequency_selective(self):
        def gain(make_filter, profile, hz):
            filt = make_filter(profile, formant.SAMPLE_RATE)
            x = [math.sin(math.tau*hz*i/formant.SAMPLE_RATE) for i in range(6000)]
            y = [filt.step(v) for v in x]
            return 20 * math.log10(math.sqrt(sum(v*v for v in y[3000:]) / sum(v*v for v in x[3000:])))
        warmth = gain(identity.warmth_filter, identity.DEFAULT, 275)
        self.assertAlmostEqual(warmth, 1.95, delta=.07)
        self.assertLess(abs(gain(identity.warmth_filter, identity.DEFAULT, 3000)), .1)
        self.assertLess(gain(identity.brightness_filter, identity.DEFAULT, 10000), -.8)
        self.assertLess(abs(gain(identity.brightness_filter, identity.DEFAULT, 2000)), .1)

    def test_upper_formant_presence_differs_from_brightness(self):
        def high_energy(presence):
            speaker = formant.Voice(185, 1, identity.validated_profile({"upper_formant_presence": presence}))
            speaker.emit(.35, formant.VOWELS["EH"], formant.VOWELS["EH"])
            # Goertzel-style projection at harmonic frequencies around formant 3.
            audio = speaker.samples[2400:6400]
            def energy(f):
                c = sum(x*math.cos(math.tau*f*i/formant.SAMPLE_RATE) for i,x in enumerate(audio))
                s = sum(x*math.sin(math.tau*f*i/formant.SAMPLE_RATE) for i,x in enumerate(audio))
                return c*c+s*s
            return sum(energy(f) for f in range(185*11,185*19,185))/max(
                sum(energy(f) for f in range(185,185*6,185)), 1e-12)
        self.assertGreater(high_energy(.8), high_energy(0) * 4)

    def test_reference_pulse_is_bounded_and_changes_voiced_waveform(self):
        # Synthetic test pulse only; no uploaded singer samples are in this repo.
        pulse = [math.exp(-((min(i,128-i))/5)**2) for i in range(128)]
        mean = sum(pulse)/128
        peak = max(abs(v-mean) for v in pulse)
        pulse = [(v-mean)/peak for v in pulse]
        self.assertEqual(len(identity.validated_excitation(pulse)), 128)
        original = formant.synthesize("Hello, I'm Mochi.", pitch=205)
        custom = formant.synthesize("Hello, I'm Mochi.", pitch=205, excitation=pulse)
        self.assertEqual(custom, formant.synthesize("Hello, I'm Mochi.", pitch=205, excitation=pulse))
        self.assertNotEqual(custom, original)
        self.assertEqual(read_wav(custom)[0].nframes, read_wav(original)[0].nframes)
        for bad in (False, "pulse", [0]*128, [1]*128, [0]*127,
                    [float("nan")]+[0]*127, [True]+[0]*127):
            with self.subTest(bad=str(bad)[:30]), self.assertRaises(ValueError):
                formant.synthesize("Hello.", excitation=bad)

    def test_legacy_settings_profile_migrates_without_changing_base_voice(self):
        new = identity.profile_document(pitch=185)
        settings = dict(new["settings"])
        for key in identity.LEGACY_NEW_CONTROLS:
            settings.pop(key)
        old = {"format": identity.LEGACY_PROFILE_FORMAT, "settings": settings}
        self.assertEqual(identity.validated_document(old)["syllable_lilt"], 0)
        self.assertEqual(identity.validated_document(old)["jitter_percent"], 0)
        self.assertEqual(identity.validated_document(old)["shimmer_percent"], 0)
        self.assertEqual(identity.validated_document(old)["pitch"], 185)
        self.assertEqual(formant.synthesize("Hello.", pitch=185),
                         formant.synthesize("Hello.", pitch=185, profile={"syllable_lilt":0}))
        with self.assertRaises(ValueError):
            identity.validated_document({**old, "excitation": [0]*128})

    def test_expressive_lilt_changes_pitch_inside_a_stressed_vowel(self):
        # Autocorrelation of the voiced vowel near its center, not just a setting.
        def period(lilt):
            speaker = formant.Voice(205, 1, identity.validated_profile({"syllable_lilt": lilt}))
            speaker.phone("AA", 1, "", 1, 1)
            raw = speaker.samples[950:1650]
            mean = sum(raw)/len(raw)
            a = [x-mean for x in raw]
            def correlation(lag):
                x,y=a[:-lag],a[lag:]
                return sum(i*j for i,j in zip(x,y))/math.sqrt(sum(i*i for i in x)*sum(j*j for j in y))
            return max(range(67,121),key=correlation)
        self.assertGreater(period(0), period(1))
        self.assertLess(period(1), period(0) * .91)

    def test_portable_voice_document_contains_only_settings(self):
        document = identity.profile_document(
            pitch=185, rate=.95, profile={"voice_depth": .92, "brightness": .8})
        data = json.loads(json.dumps(document))
        self.assertEqual(identity.validated_document(data), data["settings"])
        self.assertEqual(data["settings"]["voice_depth"], .92)
        self.assertEqual(len(data["settings"]), len(identity.CONTROLS)+2)
        settings = dict(data["settings"])
        pitch, rate = settings.pop("pitch"), settings.pop("rate")
        self.assertEqual(formant.synthesize("Hello.", pitch=pitch, rate=rate, profile=settings),
                         formant.synthesize("Hello.", pitch=185, rate=.95,
                                            profile={"voice_depth": .92, "brightness": .8}))
        for bad in (None, {}, {"format": "unknown", "settings": data["settings"]},
                    {**data, "source_audio": "private.wav"},
                    {**data, "settings": {**data["settings"], "command": "do something"}},
                    {**data, "settings": {k:v for k,v in data["settings"].items() if k!="rate"}},
                    {**data, "settings": {**data["settings"], "pitch": 181}},
                    {**data, "settings": {**data["settings"], "voice_depth": True}},
                    {**data, "settings": {**data["settings"], "brightness": float("nan")}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                identity.validated_document(bad)

    def test_profile_rejects_untrusted_values_and_unknown_fields(self):
        for profile in ([], "warm", {"voice_depth": .85}, {"breathiness": True},
                        {"vocal_weight": float("nan")}, {"pitch_expression": float("inf")},
                        {"emotional_intensity": -1}, {"network": True},
                        {"feminine_resonance": "0.5"}):
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                formant.synthesize("hello", profile=profile)
        for key, _, low, high, *_ in identity.CONTROLS:
            self.assertEqual(getattr(identity.validated_profile({key: low}), key), low)
            self.assertEqual(getattr(identity.validated_profile({key: high}), key), high)

    def test_rejects_invalid_or_unbounded_requests(self):
        for text in ("", "   ", "...", "🙂", 12, "a" * (formant.MAX_TEXT + 1)):
            with self.subTest(text=str(text)[:20]), self.assertRaises(ValueError):
                formant.synthesize(text)
        for setting in ({"pitch": True}, {"pitch": 99}, {"pitch": 361}, {"rate": 0},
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
            with self.request({"engine": "formant", "text": "Hello, I'm Mochi.", "pitch": 140, "rate": .9}, Origin=self.url) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers.get_content_type(), "audio/wav")
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                data = response.read()
                self.assertEqual(len(data), int(response.headers["Content-Length"]))
                self.assertGreater(read_wav(data)[0].nframes, 1000)
        # No application/brain was attached; synthesis is a read-only utility.

    def test_profile_is_applied_in_the_real_local_endpoint(self):
        body = {"engine": "formant", "text": "Hello, I'm Mochi.", "pitch": 180, "rate": .95,
                "profile": {"voice_depth": .91, "vocal_weight": .8, "breathiness": .1}}
        with self.request(body, Origin=self.url) as response:
            self.assertEqual(response.status, 200)
            data = response.read()
        self.assertEqual(data, formant.synthesize(body["text"], pitch=180, rate=.95, profile=body["profile"]))
        self.assertNotEqual(data, formant.synthesize(body["text"], pitch=180, rate=.95))
        for bad in (None, [], {"voice_depth": 0}, {"vocal_weight": True}, {"command": "other"}):
            with self.request({"engine": "formant", "text": "hello", "profile": bad}) as response:
                self.assertEqual(response.status, 400)

    def test_endpoint_accepts_valid_reference_pulse_and_refuses_invalid_arrays(self):
        pulse = [math.exp(-((min(i,128-i))/5)**2) for i in range(128)]
        mean = sum(pulse)/128
        peak = max(abs(v-mean) for v in pulse)
        pulse = [(v-mean)/peak for v in pulse]
        body = {"engine": "formant", "text": "Hello.", "pitch": 205, "profile": {"syllable_lilt": .56}, "excitation": pulse}
        with self.request(body) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.read(), formant.synthesize("Hello.", pitch=205, profile={"syllable_lilt":.56}, excitation=pulse))
        for invalid in (False, [], [0]*128, [1]*128, [0]*129):
            with self.request({**body, "excitation": invalid}) as response:
                self.assertEqual(response.status, 400)

    def test_endpoint_rejects_cross_origin_and_malformed_input(self):
        for origin in ("https://elsewhere.invalid", "chrome-extension://" + "a" * 32):
            with self.request({"text": "hello"}, Origin=origin) as response:
                self.assertEqual(response.status, 403)
        for body in ({"text": "hello", "url": "https://elsewhere.invalid"}, {"text": []},
                     {"text": "x" * 401}, {"engine": "formant", "text": "hello", "pitch": 1000}):
            with self.request(body) as response:
                self.assertEqual(response.status, 400)
        with self.request({"text": "hello"}, **{"Content-Type": "text/plain"}) as response:
            self.assertEqual(response.status, 415)
        with self.request({"text": "hello"}, Host="elsewhere.invalid") as response:
            self.assertEqual(response.status, 403)

    def test_early_rejection_returns_http_error_for_split_post_delivery(self):
        body = b'{"text":"hello"}'
        port = self.server.server_port
        cases = (
            ("/speak", {"Host": "elsewhere.invalid"}, 403, "invalid_host"),
            ("/speak", {"Origin": "https://elsewhere.invalid"}, 403, "origin_not_allowed"),
            ("/speak", {"Content-Type": "text/plain"}, 415, "content_type_must_be_application_json"),
            ("/panel", {"Origin": "https://elsewhere.invalid"}, 403, "origin_not_allowed"),
        )
        with patch.object(formant, "synthesize", side_effect=AssertionError("rejected request rendered")):
            for path, headers, status, error in cases:
                with self.subTest(path=path, headers=headers):
                    headers = {"Host": f"127.0.0.1:{port}", "Content-Type": "application/json",
                               "Content-Length": str(len(body)), **headers}
                    head = f"POST {path} HTTP/1.1\r\n" + "".join(
                        f"{name}: {value}\r\n" for name, value in headers.items()) + "\r\n"
                    with socket.create_connection(("127.0.0.1", port), timeout=3) as client:
                        client.sendall(head.encode("ascii"))
                        time.sleep(.03)  # force the header/body split seen by real clients
                        client.sendall(body)
                        response = http.client.HTTPResponse(client)
                        response.begin()
                        self.assertEqual(response.status, status)
                        self.assertEqual(response.headers.get("Connection"), "close")
                        self.assertEqual(json.loads(response.read()), {"error": error})
                        response.close()

    def test_early_rejection_does_not_wait_for_an_unbounded_or_trickled_body(self):
        port = self.server.server_port
        for length in ("20", str(server.MAX_BODY_BYTES + 100)):
            with self.subTest(length=length), socket.create_connection(("127.0.0.1", port), timeout=3) as client:
                start = time.monotonic()
                client.sendall(f"POST /speak HTTP/1.1\r\nHost: elsewhere.invalid\r\nContent-Length: {length}\r\n\r\n".encode("ascii"))
                # Deliberately never send the declared body.
                response = http.client.HTTPResponse(client)
                response.begin()
                self.assertEqual(response.status, 403)
                self.assertEqual(json.loads(response.read()), {"error": "invalid_host"})
                self.assertLess(time.monotonic() - start, 2.0)
                response.close()

    def test_neural_routes_are_explicit_and_local(self):
        audio = formant.synthesize("Hello.")
        with patch.object(neural_voice, "synthesize", return_value=audio) as render:
            with self.request({"engine":"openvoice", "text":"Hello.", "rate":.9, "strength":.65, "noise":.1}, Origin=self.url) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), audio)
            self.assertEqual(render.call_args.kwargs, {"engine":"openvoice", "rate":.9, "strength":.65, "noise":.1})
            with self.request({"engine":"piper", "text":"Hello."}) as response:
                self.assertEqual(response.status, 200)
            self.assertEqual(render.call_args.kwargs["engine"], "piper")
            self.assertEqual(render.call_args.kwargs["rate"], .95)
            with self.request({"text": "Hello."}) as response:
                self.assertEqual(response.status, 200)
            self.assertEqual(render.call_args.kwargs["engine"], "piper")
            self.assertEqual(render.call_args.kwargs["rate"], .95)
            for body in ({"engine":"other","text":"hello"}, {"engine":"piper","text":"hello","noise":.2},
                         {"engine":"openvoice","text":"hello","pitch":200}):
                with self.request(body) as response:
                    self.assertEqual(response.status, 400)
            with self.request({"engine":"openvoice","text":"Hello."}, Origin="https://elsewhere.invalid") as response:
                self.assertEqual(response.status, 403)
            self.assertEqual(render.call_count, 3)
        with patch.object(neural_voice, "status", return_value={"ready":False,"piper_ready":True}):
            with self.opener.open(self.url + "/voice/status") as response:
                self.assertEqual(json.load(response), {"ready":False,"piper_ready":True})
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.opener.open(urllib.request.Request(self.url + "/voice/status", headers={"Origin":"https://elsewhere.invalid"}))
            self.assertEqual(error.exception.code, 403)

    def test_default_piper_missing_is_not_silent_formant_fallback(self):
        with patch.object(neural_voice, "status", return_value={"piper_ready": False}), \
                patch.object(formant, "synthesize", side_effect=AssertionError("unexpected fallback")):
            with self.request({"text": "Hello."}) as response:
                self.assertEqual(response.status, 400)
                self.assertIn("--setup-piper", json.load(response)["error"])

    def test_classic_ui_has_the_shared_local_player(self):
        with self.opener.open(self.url + "/classic", timeout=10) as result:
            self.assertIn(b'<script src="/speech.js"></script>', result.read())
        with self.opener.open(self.url + "/speech.js", timeout=10) as result:
            self.assertEqual(result.headers.get_content_type(), "application/javascript")
            js = result.read()
            self.assertIn(b"fetch('/speak'", js)
            self.assertTrue(js.startswith(b"window.MochiVoiceProfile="))
            config = json.loads(js.split(b"=", 1)[1].split(b";\n", 1)[0])
            self.assertEqual(config, {**identity.ui_spec(), "neural_defaults": {"strength": neural_voice.DEFAULT_STRENGTH, "noise": neural_voice.DEFAULT_CONVERSION_NOISE, "clear_identity": neural_voice.clear_voice_identity()}})
            self.assertNotIn(b"speechSynthesis", js)


if __name__ == "__main__":
    unittest.main()
