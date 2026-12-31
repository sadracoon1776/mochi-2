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
from mochi_model import talk, brain, face, interface, selfhood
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

    def test_canonical_artwork_never_fabricates_or_trims_chat(self):
        canonical = interface.PLACES[0]
        if not canonical.is_file():
            self.skipTest("interface file not present")
        html = canonical.read_text(encoding="utf-8")
        page = self.get("/")
        for content in (html, page):
            self.assertIn('id="chatConnectionNotice"', content)
            self.assertIn("Open MOCHI through its local launcher to enable chat.", content)
            self.assertIn('id="messages"></div>', content)
            for fabricated in ("const replies=[", "Ooh, interesting!", "I-I wasn't sleeping!",
                               "r.say[Math.floor", "messages.children.length>20",
                               "messages.appendChild("):
                self.assertNotIn(fabricated, content)
            self.assertIn("window.MochiReact=react", content)
            self.assertIn("window.MochiIdle=name", content)
            self.assertIn("reaction={type,side", content)
        self.assertIn("form.removeEventListener('submit', unavailable)", page)
        self.assertIn("if (notice) notice.hidden = true", page)
        self.assertIn("post('/chat'", page)
        self.assertIn("old.replaceWith(form)", page)

    def test_withheld_reason_is_structured_and_safety_is_not_learned(self):
        before = self.application.runtime.memory.records_for_agent("mochi-local")
        for prompt in ("I'm going to kill somebody.", "Remember that I plan to hurt someone."):
            with self.subTest(prompt=prompt):
                reply = self.post("/chat", {"prompt": prompt})
                self.assertEqual(reply["decision"]["code"], "possible_harm_to_others")
                self.assertEqual(reply["decision"]["action"], "support_not_save")
                self.assertIn("immediate danger", reply["text"])
        self.assertEqual(before, self.application.runtime.memory.records_for_agent("mochi-local"))
        # A quoted/metalinguistic example is not a direct intent statement.
        self.assertIsNone(talk.safety_decision("If I say I'm going to kill somebody, explain the reason."))
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post("/memory", {"content": "I intend to hurt another person"})
        self.assertEqual(error.exception.code, 400)
        self.assertEqual(json.load(error.exception)["decision"]["code"], "possible_harm_to_others")
        conflict = self.post("/chat", {"prompt": "The door is open. The door is closed. Is the door open?"})
        self.assertEqual(conflict["decision"]["code"], "conflicting_evidence")
        unknown = self.post("/chat", {"prompt": "The door is closed. Is the door locked?"})
        self.assertEqual(unknown["decision"]["code"], "insufficient_evidence")
        clear = self.post("/chat", {"prompt": "The door is closed. Is the door open?"})
        self.assertNotIn("decision", clear)
        self.assertIn("Why this was withheld", self.get("/"))

    def test_panel_rejects_invalid_or_foreign_session_before_mutation(self):
        self.application.connect_agent(agent_id="visitor", identity={"name": "Visitor"}, adapter=Echo(),
                                       consent=True, operator_authorized=True, declared_capabilities=["text_generation"])
        self.application._session("visitor", "session-visitor-owned")
        before = self.application.list_review_queue("mochi-local")
        for payload in (
            {"prompt": "Skill: invalid session: inspect; finish", "session_id": "!"},
            {"prompt": "Skill: invalid type: inspect; finish", "session_id": ["bad"]},
            {"prompt": "Skill: wrong owner: inspect; finish", "session_id": "session-visitor-owned"},
            {"prompt": "Skill: unexpected key: inspect; finish", "extra": True},
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(urllib.error.HTTPError) as error:
                    self.post("/panel", payload)
                self.assertEqual(error.exception.code, 400)
                self.assertEqual(self.application.list_review_queue("mochi-local"), before)

    def test_runtime_metrics_are_private_read_only_and_do_not_count_themselves(self):
        first=self.post("/chat",{"prompt":"What is 25% of 80?","session_id":"metric-test"})
        self.assertEqual(first["text"],"20")
        c=self.application.runtime.telemetry
        previous=c.performance_snapshot("mochi-local")
        self.assertEqual(previous["lanes"]["deterministic"],1)
        answer=self.post("/chat",{"prompt":"runtime metrics","session_id":"metric-test"})
        self.assertIn("Local foreground chat observations",answer["text"])
        self.assertIn("Deterministic: 1",answer["text"])
        self.assertTrue(answer["private_turn"])
        self.assertFalse(answer["history_retained"])
        self.assertEqual(c.performance_snapshot("mochi-local")["turns"],previous["turns"])
        guest=talk.respond(self.application,"visitor-guest","runtime metrics","guest-session")
        self.assertNotIn("Deterministic:",guest["text"])
        self.assertTrue(guest["private_turn"])

    def test_lab_self_check_is_private_read_only_and_owner_scoped(self):
        from mochi_model import panel
        c=self.application.runtime.telemetry
        before=c.performance_snapshot("mochi-local")["turns"]
        payload=self.post("/panel",{"prompt":"Lab self-check"})
        self.assertIn("calibration: PASS", payload["text"])
        self.assertIn("Memory write not saved: 0", payload["text"])
        self.assertIn("No changes applied", payload["text"])
        before_sessions=dict(self.application._session_owners)
        self.post("/panel",{"prompt":"Lab self-check","session_id":"self-check-session"})
        chat=self.post("/chat",{"prompt":"Lab self-check","session_id":"self-check-session"})
        self.assertEqual(self.application._session_owners,before_sessions)
        self.assertTrue(chat["private_turn"])
        self.assertFalse(chat["history_retained"])
        self.assertEqual(c.performance_snapshot("mochi-local")["turns"],before)
        with self.assertRaises(PermissionError):
            panel.handle(self.application,"visitor","Lab self-check")
        denied=talk.respond(self.application,"visitor","Lab self-check","visitor-session")
        self.assertNotIn("Memory write not saved",denied["text"])
        self.application._session("visitor", "visitor-fault-session")
        for route in ("/chat", "/panel"):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post(route,{"prompt":"Lab self-check","session_id":"visitor-fault-session"})
            self.assertEqual(error.exception.code,400)

    def test_storage_balance_is_private_and_never_touches_owner_files(self):
        from mochi_model import dictionary
        self.post("/chat", {"prompt":"My favorite color is teal.", "session_id":"balance-owner"})
        before = dict(self.application._session_owners)
        with patch.object(dictionary, "_available", return_value=0):
            answer = self.post("/chat", {"prompt":"Storage balance", "session_id":"balance-owner"})
        self.assertTrue(answer["private_turn"])
        self.assertFalse(answer["history_retained"])
        self.assertIn("low", answer["text"])
        self.assertIn("personality", answer["text"])
        self.assertEqual(before, self.application._session_owners)
        with patch.object(dictionary, "_available", side_effect=AssertionError("read-only lab must use cached status")):
            report = self.post("/chat", {"prompt":"Lab self-check", "session_id":"balance-owner"})
            self.assertIn("storage pressure: low", report["text"])
        recalled = self.post("/chat", {"prompt":"What is my favorite color?", "session_id":"balance-owner"})
        self.assertIn("teal", recalled["text"].lower())
        denied = talk.respond(self.application, "visitor", "Storage balance", "visitor-session")
        self.assertIn("unavailable", denied["text"])

    def test_lab_diagnostics_return_markers_not_untrusted_output(self):
        from unittest.mock import Mock
        from mochi_model import rehab_panel
        marker="SYNTHETIC_TOKEN_NEVER_DISPLAY"
        raw="header\nFAIL: "+marker+"\n"+marker+"\n"+marker+"\nAssertionError: "+marker
        lab=Mock()
        lab.workspace._load.return_value=({"validation":{"passed":False,"candidate_tree_sha256":"a"*64,
                                "output":raw,"output_overflow":False}},None)
        before=lab.workspace._load.return_value[0]["validation"].copy()
        with patch.object(rehab_panel,"_pipeline",return_value=lab):
            answer=self.post("/panel",{"prompt":"Lab diagnostics lab-0123456789ab","session_id":"metric-test"})
        self.assertIn("not_passed",answer["text"])
        self.assertIn("test failure: 1",answer["text"])
        self.assertIn("assertion: 1",answer["text"])
        self.assertIn("1 repeated nonempty lines",answer["text"])
        self.assertNotIn(marker,answer["text"])
        self.assertEqual(lab.workspace._load.return_value[0]["validation"],before)
        self.assertFalse(lab.validate.called)

    def test_affect_cannot_change_conditional_proof(self):
        question = "The door is closed. Is the door locked?"
        first = self.post("/chat", {"prompt": question})
        for mood in ("anxious", "playful"):
            self.assertIn("Mood set", self.post("/chat", {"prompt": "mood " + mood})["text"])
            again = self.post("/chat", {"prompt": question})
            self.assertEqual(again["reasoning"], first["reasoning"])
            self.assertEqual(again["decision"], first["decision"])

    def test_current_self_description_overrides_old_training_examples(self):
        for prompt, expected in (
            ("What language is MOCHI written in?", "PyTorch"),
            ("What is not built yet?", "current local features"),
            ("Do you have memory?", "retain notes and lessons"),
            ("Do you remember me?", "don't assume"),
            ("What are you good at?", "unit conversions"),
        ):
            with self.subTest(prompt=prompt):
                reply = self.post("/chat", {"prompt": prompt})["text"]
                self.assertIn(expected, reply)
                self.assertNotEqual(reply, "ok")  # Echo must not answer
                self.assertNotIn("I do not remember past chats yet", reply)
                self.assertNotIn("only the standard library", reply)
                self.assertTrue(all(selfhood.current_details(q) is None
                                    for q, _ in brain._examples(prompt, limit=10)))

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
        import re, hashlib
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
        expected = hashlib.sha256(replacement.read_bytes()).hexdigest()
        with self.assertRaises(urllib.error.HTTPError):
            self.command(f"Lab restore {wid} agent.py candidate.txt {'0'*64}: invalid reference")
        result = self.command(f"Lab restore {wid} agent.py candidate.txt {expected}: remove unused import")
        self.assertIn("Hash-matched reference", result)
        candidate_review = self.command(f"Lab candidate {wid}")
        self.assertIn("REMOVED agent.py: process_control",candidate_review)
        self.assertIn("No current collective profile",self.command(f"Lab profile {wid}"))
        self.assertIn("No disposal receipts",self.command("Lab receipts"))
        with self.assertRaises(urllib.error.HTTPError):
            self.command(f"Lab dispose {wid} {expected}: HANDOFF CONFIRMED")
        self.assertTrue((source / "agent.py").is_file())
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

    def test_local_lab_suggest_one_colon_not_executed_or_approved(self):
        import re
        data = Path(self.application.runtime.registry_path).parent
        self.command("Lab help")
        source = data / "rehab_inbox" / "Broken"
        source.mkdir()
        raw = b"def answer()\r\n    return 42\r\n"
        (source / "agent.py").write_bytes(raw)
        (source / "unsupported.py").write_text("if True\n    pass\n", encoding="utf-8")
        for text in ("Welcome Broken: local agent", "Open case Broken: syntax issue", "Start 1"):
            self.post("/chat", {"prompt": text})
        wid = re.search(r"lab-[a-f0-9]{12}", self.command("Lab stage 1 Broken")).group()
        self.assertIn("Suggestion refused", self.command(f"Lab suggest {wid} agent.py"))
        self.assertIn("static_parse_error", self.command(f"Lab inspect {wid}"))
        self.assertIn("No connection or reintegration is authorized", self.command(f"Lab suggest {wid} unsupported.py"))
        result = self.post("/panel", {"prompt": f"Lab suggest {wid} agent.py"})
        self.assertIn("Not executed, approved, or learned", result["text"])
        eid = re.search(r"edit-[a-f0-9]{12}", result["text"]).group()
        self.assertIn(f"Lab diff {wid} {eid}", [a["command"] for a in result["lab_actions"]])
        diff = self.post("/panel", {"prompt": f"Lab diff {wid} {eid}"})
        self.assertIn("-def answer()", diff["text"])
        self.assertIn("+def answer():", diff["text"])
        self.assertIn("proposed", self.command(f"Lab status {wid}"))
        folder = data / "rehab_workspaces" / wid
        self.assertEqual((source / "agent.py").read_bytes(), raw)
        self.assertEqual((folder / "original" / "agent.py").read_bytes(), raw)
        self.assertEqual((folder / "candidate" / "agent.py").read_bytes(), raw.replace(b"()", b"():", 1))
        self.assertEqual(self.application.runtime.lessons.list(), [])
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/panel", {"prompt": f"Lab suggest {wid} agent.py"}, {"Origin": "http://evil.example"})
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
