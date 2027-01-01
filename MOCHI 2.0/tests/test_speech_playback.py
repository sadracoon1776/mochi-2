"""Regression checks for actual speech clock, stop/mute, stall and media errors."""
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import HTTPServer
from pathlib import Path
from urllib.request import Request, ProxyHandler, build_opener

from mochi_model import interface


class SpeechPlaybackTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node is required for capture event simulation")
    def test_microphone_resources_released_after_success_and_failure(self):
        root = Path(__file__).resolve().parents[1]
        subprocess.run(["node", str(root / "tests/speech_capture_events.js")],
                       cwd=root, check=True, capture_output=True, timeout=20)

    @unittest.skipUnless(shutil.which("node"), "Node is required for capture event simulation")
    def test_classic_microphone_resources_released_after_success_and_failure(self):
        root = Path(__file__).resolve().parents[1]
        subprocess.run(["node", str(root / "tests/speech_capture_events.js"), "--classic"],
                       cwd=root, check=True, capture_output=True, timeout=20)

    @unittest.skipUnless(shutil.which("node"), "Node is required for media event simulation")
    def test_waveform_and_media_events_from_local_endpoint(self):
        root = Path(__file__).resolve().parents[1]
        handler = type("SpeechPlaybackHandler", (interface.InterfaceHandler,), {"application": None})
        server = HTTPServer(("127.0.0.1", 0), handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{server.server_port}"
        opener = build_opener(ProxyHandler({}))
        try:
            with opener.open(url, timeout=10) as page:
                self.assertIn(b"const speechFrame=window.MochiSpeech?.lipFrame?.()", page.read())
            request = Request(url + "/speak",
                              json.dumps({"engine":"formant","text":"Mochi is listening. We can pause here, then speak again."}).encode(),
                              {"Content-Type":"application/json","Origin":url})
            with opener.open(request, timeout=10) as response:
                self.assertEqual(response.headers.get_content_type(), "audio/wav")
                audio = response.read()
            with tempfile.TemporaryDirectory() as tmp:
                wav = Path(tmp) / "actual-formant.wav"
                wav.write_bytes(audio)
                subprocess.run(["node", str(root / "tests/speech_playback_events.js"), str(wav)],
                               cwd=root, check=True, capture_output=True, timeout=20)
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=3)
