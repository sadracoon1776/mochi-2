import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

from mochi import skills
from mochi.application import MochiApplication
from mochi.emotions import EMOTIONS, EmotionStore
from mochi_model import face, interface
from run import build_runtime


class Echo:
    def generate(self, *, system_prompt: str, message: str) -> str:
        return "ok"


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict("os.environ", {"MOCHI_BRAIN": "off"})
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        app = MochiApplication(build_runtime(Path(folder.name)))
        app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"}, adapter=Echo(),
                          consent=True, operator_authorized=True, declared_capabilities=["text_generation"])
        app.model_info = {"provider": "local", "model": "test"}
        self.application = app
        handler = type("Handler", (interface.InterfaceHandler,), {"application": app})
        server = HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"

    def get(self, path):
        with urllib.request.urlopen(self.url + path, timeout=10) as response:
            return response.read().decode("utf-8")

    def post(self, path, body, headers=None):
        request = urllib.request.Request(self.url + path, json.dumps(body).encode(),
                                         {"Content-Type": "application/json", **(headers or {})})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)

    def command(self, text):
        return self.post("/panel", {"prompt": text})["text"]

    def test_primary_interface_path_is_repository_root(self):
        self.assertEqual(interface.PLACES[0], interface.PACKAGE.parent.parent / interface.NAME)

    def test_health_reports_ready_backend(self):
        health = json.loads(self.get("/health"))
        self.assertEqual(health["status"], "ready")
        self.assertEqual(health["agent"], "mochi-local")
        self.assertEqual(health["protocol"], "MOCHI/1.0")

    def test_pages(self):
        if not any(path.is_file() for path in interface.PLACES):
            self.skipTest("interface file not present")
        page = self.get("/")
        self.assertIn("Living Parallax", page)
        self.assertIn("connectMochi", page)
        self.assertNotIn("connectMochi", self.get("/classic"))

    def test_skill_is_shown_before_approval_and_used_after(self):
        self.assertIn("proposal", self.command("Skill: repo fix: inspect; fix; test"))
        listing = self.command("review")
        self.assertIn("1. inspect", listing)
        code = listing.split("- ", 1)[1].split(":", 1)[0]
        self.assertEqual(self.command(f"approve review {code}"), "Approved.")
        self.assertIn("repo fix v1", self.command("skills"))
        self.assertIn("approved", self.command("learning history"))
        self.assertEqual(self.command("retire skill repo fix"), "Retired.")

    def test_link_shows_both_notes_and_can_be_rejected(self):
        self.post("/chat", {"prompt": "remember the laptop uses UHD 620"})
        self.post("/chat", {"prompt": "remember the game is demanding"})
        self.command("link note 1 to note 2 as related to")
        listing = self.command("review")
        self.assertIn("UHD 620", listing)
        self.assertIn("demanding", listing)
        code = listing.split("- ", 1)[1].split(":", 1)[0]
        self.assertEqual(self.command(f"reject review {code}"), "Rejected.")
        self.assertEqual(self.command("review"), "Nothing is waiting.")

    def test_ordinary_chat_passes_through_and_other_sites_are_refused(self):
        self.assertIsNone(self.command("hello there"))
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/panel", {"prompt": "review"}, {"Origin": "http://evil.example"})
        self.assertEqual(caught.exception.code, 403)

    def test_a_stuck_step_is_shown_with_the_skill_and_given_to_the_model(self):
        for text in ("Plan: build site = write pages; publish", "blocked 1: the editor crashed",
                     "done 1", "done 2", "Plan: build site = write pages; publish", "done 1", "done 2"):
            self.post("/chat", {"prompt": text})
        listing = self.command("review")
        self.assertIn("Went wrong before", listing)
        self.assertIn("the editor crashed", listing)
        code = listing.split("- ", 1)[1].split(":", 1)[0]
        self.command(f"approve review {code}")
        self.assertIn("the editor crashed", self.command("skills"))
        app = self.application
        lines = skills.context(app.runtime.memory, "mochi-local", "how do I build the site?")
        self.assertIn("went wrong before: write pages: the editor crashed", lines[0])

    def test_expression_follows_a_chosen_mood(self):
        self.assertIsNone(json.loads(self.get("/mood"))["emotion"])
        store = self.application.emotions
        if store is None:
            store = self.application.emotions = EmotionStore(self.application.runtime.memory.path.with_name("e.json"))
        store.update("mochi-local", {"playful": 0.7}, source="test", rationale="test")
        self.assertEqual(json.loads(self.get("/mood"))["emotion"], "playful")

    def test_every_mood_has_an_expression(self):
        self.assertEqual(set(face.MOODS), EMOTIONS)
