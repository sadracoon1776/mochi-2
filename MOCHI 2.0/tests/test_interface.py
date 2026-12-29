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

    def test_rehabilitation_lab_intake_review_and_hash_bound_approval(self):
        import re
        help_result = self.post("/panel", {"prompt": "lab help"})
        self.assertIn("Nothing runs here", help_result["text"])
        self.assertIn({"label": "Show cases", "command": "Lab cases", "mode": "run"}, help_result["lab_actions"])
        data = Path(self.application.runtime.registry_path).parent
        source = data / "rehab_inbox" / "Visitor"
        source.mkdir()
        original_text = "import subprocess\n"
        (source / "agent.py").write_text(original_text, encoding="utf-8")
        (source / ".env").write_text("private=test", encoding="utf-8")
        for text in ("Welcome Visitor: local agent", "Open case Visitor: needs review", "Start 1"):
            self.post("/chat", {"prompt": text})
        staged = self.command("Lab stage 1 Visitor")
        wid = re.search(r"lab-[a-f0-9]{12}", staged).group()
        self.assertIn("Nothing executed", staged)
        self.assertIn("process_control", self.command(f"Lab inspect {wid}"))
        self.assertIn("Original tree SHA-256", self.command(f"Lab status {wid}"))
        self.assertIn(wid, self.command("Lab cases"))
        self.assertIn("matches the case-opening baseline", self.command(f"Lab identity {wid}"))
        replacement = data / "rehab_patches" / "candidate.txt"
        replacement.write_text("value = 1\n", encoding="utf-8")
        result = self.command(f"Lab propose {wid} agent.py candidate.txt: remove unused import")
        edit = re.search(r"edit-[a-f0-9]{12}", result).group()
        diff_reply = self.post("/panel", {"prompt": f"Lab diff {wid} {edit}"})
        diff = diff_reply["text"]
        sha = re.search(r"SHA-256 ([a-f0-9]{64})", diff).group(1)
        self.assertIn("-import subprocess", diff)
        self.assertIn("+value = 1", diff)
        approval = next(a for a in diff_reply["lab_actions"] if a["label"] == "Prepare exact-hash approval")
        self.assertEqual(approval["mode"], "prefill")
        self.assertEqual(approval["command"], f"Lab approve {wid} {edit} {sha}: ")
        self.assertIn("proposed", self.command(f"Lab status {wid}"))
        with self.assertRaises(urllib.error.HTTPError):
            self.command(f"Lab approve {wid} {edit} {'0' * 64}: wrong hash")
        self.assertIn("Nothing executed", self.command(f"Lab approve {wid} {edit} {sha}: reviewed"))
        self.assertIn("approved", self.command(f"Lab status {wid}"))
        approved_diff = self.post("/panel", {"prompt": f"Lab diff {wid} {edit}"})
        self.assertFalse(any(a["label"] == "Prepare exact-hash approval" for a in approved_diff["lab_actions"]))
        self.assertIn("No code runs", self.command(f"Lab validation {wid}"))
        self.assertEqual((source / "agent.py").read_text(encoding="utf-8"), original_text)
        self.assertFalse((data / "rehab_workspaces" / wid / "original" / ".env").exists())
        self.assertIn("Nothing runs", self.command("Lab run anything"))
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/panel", {"prompt": f"Lab inspect {wid}"}, {"Origin": "http://evil.example"})
        self.assertEqual(caught.exception.code, 403)

    def test_private_workspace_and_replica_are_local_and_separate(self):
        import re
        app = self.application
        self.post("/chat", {"prompt": "remember my name is Sam"})
        self.assertIn("Saved private draft", self.command("Workspace write test.txt: private draft content"))
        self.assertIn("test.txt", self.command("Workspace list"))
        self.assertIn("private draft content", self.command("Workspace read test.txt"))
        with self.assertRaises(urllib.error.HTTPError):
            self.command("Workspace write test.txt: accidental overwrite")
        self.assertIn("Saved private draft", self.command("Workspace revise test.txt: revised draft"))
        journal = self.command("Workspace journal: private journal entry")
        key = re.search(r"entry-[a-f0-9]{32}", journal).group()
        self.assertIn("private journal entry", self.command(f"Workspace journal read {key}"))
        self.assertNotIn("revised draft", self.post("/chat", {"prompt": "what do you remember"})["text"])
        app.runtime.workspace.write_file("other-agent", "owner-drafts/test.txt", "other private content")
        self.assertNotIn("other private content", self.command("Workspace read test.txt"))
        started = self.command("Replica create Cedar")
        replica_id = re.search(r"replica-[a-f0-9]{12}", started).group()
        replica = app.runtime.get_agent_record(replica_id)
        self.assertEqual(replica["identity"]["lineage"]["parent_agent_id"], "mochi-local")
        self.assertEqual(replica["status"], "introduced")
        self.assertFalse(replica["operator_authorized"])
        self.assertEqual(replica["personal_memories"], [])
        self.assertEqual(app.runtime.workspace.list_files(replica_id), [])
        self.assertIn("Cedar", self.command("Lineage"))
        with self.assertRaises(urllib.error.HTTPError):
            self.command("Replica create Cedar")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/panel", {"prompt": "Workspace read test.txt"}, {"Origin": "https://other.example"})
        self.assertEqual(caught.exception.code, 403)

    def test_expression_follows_a_chosen_mood(self):
        self.assertIsNone(json.loads(self.get("/mood"))["emotion"])
        store = self.application.emotions
        if store is None:
            store = self.application.emotions = EmotionStore(self.application.runtime.memory.path.with_name("e.json"))
        store.update("mochi-local", {"playful": 0.7}, source="test", rationale="test")
        self.assertEqual(json.loads(self.get("/mood"))["emotion"], "playful")

    def test_temperament_requires_same_origin_and_preserves_affect(self):
        before = self.application.emotions.read("mochi-local")
        defaults = json.loads(self.get("/temperament"))
        self.assertEqual(defaults["source"], "owner_proposed_defaults")
        body = {k: defaults[k] for k in ("traits", "emotional")}
        body["traits"]["curiosity"] = 33
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/temperament", body)
        self.assertEqual(caught.exception.code, 403)
        saved = self.post("/temperament", body, {"Origin": self.url})
        self.assertEqual(saved["traits"]["curiosity"], 33)
        self.assertEqual(self.application.emotions.read("mochi-local"), before)
        body["emotional"]["expression"] = 101
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/temperament", body, {"Origin": self.url})
        self.assertEqual(caught.exception.code, 400)
        self.assertEqual(json.loads(self.get("/temperament"))["emotional"]["expression"], 85)

    def test_clock_settings_are_local_and_same_origin(self):
        initial=json.loads(self.get("/clock"))
        self.assertEqual(initial["zone"],"system")
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/clock",{"zone":"UTC-05:00"})
        self.assertEqual(self.post("/clock",{"zone":"UTC-05:00"},{"Origin":self.url})["zone"],"UTC-05:00")
        self.assertEqual(json.loads(self.get("/clock"))["offset"],"-0500")
        with self.assertRaises(urllib.error.HTTPError):
            self.post("/clock",{"zone":"UTC-99:00"},{"Origin":self.url})
        self.assertEqual(json.loads(self.get("/clock"))["zone"],"UTC-05:00")

    def test_every_mood_has_an_expression(self):
        self.assertEqual(set(face.MOODS), EMOTIONS)
