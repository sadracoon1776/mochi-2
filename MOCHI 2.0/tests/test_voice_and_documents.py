"""Adding documents and talking out loud."""
import io
import json
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
import wave
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, documents, server, talk, voice
from run import build_runtime


class Tiny:
    def generate(self, *, system_prompt, message):
        return talk.UNKNOWN


def recording():
    out = io.BytesIO()
    with wave.open(out, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(16000)
        sound.writeframes(bytes(32000))
    return out.getvalue()


class VoiceAndDocumentTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        env = patch.dict("os.environ", {"MOCHI_BRAIN": "off"})
        env.start()
        self.addCleanup(env.stop)
        talk.STATES.clear()
        self.app = MochiApplication(build_runtime(Path(self.folder.name)))
        self.app.connect_agent(agent_id="mochi-local", identity={"name": "M"}, adapter=Tiny(), consent=True,
                               operator_authorized=True, declared_capabilities=["text_generation"])

    def turn(self, text):
        return talk.respond(self.app, "mochi-local", text, session_id="session-docs-test")["text"]

    def test_documents_are_saved_found_and_removed(self):
        documents.add(self.app, "..\\..\\garden.txt", b"Roses need pruning in late winter.\n\nThe shed key is blue.")
        self.assertEqual(self.turn("documents"), "1. garden.txt")
        self.assertIn("shed key is blue", self.turn("what colour is the shed key?"))
        self.assertIn("garden.txt", "\n".join(brain.teachings(self.app, "mochi-local", "when to prune roses")))
        self.assertIn("Roses", "\n".join(brain.teachings(self.app, "mochi-local", "summarize document 1")))
        self.assertNotIn("shed", "\n".join(brain.teachings(self.app, "mochi-local", "why do cats purr")))
        self.assertIn("Removed", self.turn("remove document 1"))
        self.assertEqual(documents.saved(self.app), [])

    def test_long_documents_find_the_right_part(self):
        text = "\n".join(f"Paragraph {i} talks about ordinary weather." for i in range(300))
        documents.add(self.app, "long.md", (text + "\nThe password of the treehouse is marmalade.").encode())
        self.assertIn("marmalade", documents.passages(self.app, "treehouse password")[0][1])

    def test_word_files_are_read_and_others_refused(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as bundle:
            bundle.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/'
                            'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hello from Word</w:t></w:r>'
                            "</w:p></w:body></w:document>")
        documents.add(self.app, "note.docx", out.getvalue())
        self.assertEqual(documents.passages(self.app, "hello word")[0][1], "Hello from Word")
        for name, raw in (("x.exe", b"MZ"), ("bad.docx", b"nope"), ("empty.txt", b"")):
            with self.assertRaises(ValueError):
                documents.add(self.app, name, raw)

    def test_follow_ups_keep_the_passage_until_the_subject_changes(self):
        documents.add(self.app, "garden.txt", b"The shed key is blue.")
        session_id, _ = self.app._session("mochi-local", "document-follow-up")
        taught = lambda text: "\n".join(brain.teachings(self.app, "mochi-local", text, session_id=session_id))
        self.assertIn("shed key", taught("what colour is the shed key?"))
        self.assertIn("shed key", taught("tell me more about that"))
        self.assertNotIn("shed key", taught("why do cats purr?"))
        self.assertNotIn("shed key", taught("tell me more about that"))

    def test_spoken_numbers_work_in_commands_and_sums(self):
        for spoken, typed in (("remove document one", "remove document 1"),
                              ("trust source twenty one", "trust source 21"),
                              ("twelve times three", "12 times 3"),
                              ("what is seven plus ten", "what is 7 plus 10"),
                              ("i have one dog and two cats", "i have one dog and two cats"),
                              ("stand by one moment", "stand by one moment")):
            self.assertEqual(voice.numbers(spoken), typed)

    def test_spoken_name_question_is_understood(self):
        self.turn("remember my dog's name is biscuit")
        self.assertEqual(self.turn("what is the name of my dog"), "Your dog's name is biscuit.")

    def test_transcription_reads_a_recording(self):
        class Recognizer:
            def __init__(self, model, rate): self.rate = rate
            def AcceptWaveform(self, chunk): return False
            def FinalResult(self): return json.dumps({"text": f"heard at {self.rate}"})

        fake = types.SimpleNamespace(KaldiRecognizer=Recognizer, Model=lambda path: None, SetLogLevel=lambda level: None)
        data = Path(self.folder.name) / "voice"
        with patch.dict(sys.modules, {"vosk": fake}), patch.object(voice, "_model", None):
            with self.assertRaises(ValueError):
                voice.transcribe(data, recording())  # no model downloaded yet
            (data / voice.NAME).mkdir(parents=True)
            self.assertEqual(voice.transcribe(data, recording()), "heard at 16000")
            with self.assertRaises(ValueError):
                voice.transcribe(data, b"not audio")

    def test_the_page_can_send_files_but_other_sites_cannot(self):
        server.MochiHandler.application = self.app
        server.MochiHandler.extension_id = ""
        web = ThreadingHTTPServer(("127.0.0.1", 0), server.MochiHandler)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        base = f"http://127.0.0.1:{web.server_port}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def post(path, body, kind, **headers):
            request = urllib.request.Request(base + path, body, {"Content-Type": kind, "Connection": "close", **headers})
            try:
                with opener.open(request, timeout=10) as response:
                    return response.status, json.load(response)
            except urllib.error.HTTPError as error:
                return error.code, json.load(error)

        status, reply = post("/document", b"Blue is the key.", "application/octet-stream", **{"X-Filename": "a%20b.txt"})
        self.assertEqual((status, documents.saved(self.app)[0].name), (200, "a b.txt.txt"))
        self.assertEqual(post("/document", b"x", "application/octet-stream", Origin="http://evil.example")[0], 403)
        self.assertEqual(post("/listen", recording(), "text/plain")[0], 415)
        status, reply = post("/listen", recording(), "audio/wav")
        self.assertEqual(status, 400)
        self.assertIn("set up voice", reply["error"])


if __name__ == "__main__":
    unittest.main()
