"""Native-first provider routing, local evidence and one-shot cloud privacy."""
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, offline_reasoning, panel, talk
from run import build_runtime


class Tiny:
    def generate(self, *, system_prompt, message):
        return talk.UNKNOWN


class OfflineBrainTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        self.env = patch.dict("os.environ", {"MOCHI_BRAIN": "", "MOCHI_OLLAMA_MODEL": "", "MOCHI_OFFLINE_LOCK": ""})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.calls = []
        self.stub = patch.object(brain, "_call", self.fake)
        self.stub.start()
        self.addCleanup(self.stub.stop)
        self.app = MochiApplication(build_runtime(self.data))
        self.adapter = brain.BrainAdapter(Tiny())
        self.app.connect_agent(agent_id="mochi-local", identity={"name":"Mochi"}, adapter=self.adapter,
                               consent=True, operator_authorized=True, declared_capabilities=["text_generation"])
        talk.STATES.clear()

    def fake(self, path, body=None, timeout=2):
        self.calls.append((path, body))
        if path == "/api/tags":
            return {"models": [{"name":"local-model:latest","size":100},
                               {"name":"cloud-model:cloud","size":100},
                               {"name":"innocent-alias","remote_host":"https://example.invalid","size":100}]}
        return {"message":{"content":"Provider answer."}}

    def ask(self, text):
        return talk.respond(self.app, "mochi-local", text, session_id="session-native")["text"]

    def command(self, text):
        return panel.handle(self.app, "mochi-local", text)

    def test_default_native_never_even_discovers_ollama(self):
        self.assertIn("don't know", self.ask("Why is the moon shiny?"))
        self.assertIn("offline mode", self.command("Brain status"))
        self.assertEqual(self.calls, [])

    def test_unvalidated_v2_is_withheld_from_ordinary_chat(self):
        original = self.adapter.fallback
        self.app.model_info = {"provider": "local", "model": "MOCHI-native-v1"}
        with patch("mochi_model.model.provider.LocalModelAdapter") as loader:
            reply = self.command("Brain native v2")
        self.assertIn("withheld", reply.lower())
        self.assertIs(self.adapter.fallback, original)
        loader.assert_not_called()
        self.assertEqual(self.calls, [])

    def test_explicit_local_and_disconnect(self):
        self.assertIn("local-model:latest", self.command("Brain local local-model"))
        self.assertEqual(self.ask("Why is the moon shiny?"), "Provider answer.")
        self.assertEqual(next(body["model"] for path, body in reversed(self.calls) if path == "/api/chat"), "local-model:latest")
        self.command("Brain offline")
        previous = len(self.calls)
        self.assertIn("don't know", self.ask("Why are cats furry?"))
        self.assertEqual(len(self.calls), previous)
        with self.assertRaises(ValueError):
            self.command("Brain local cloud-model:cloud")
        with self.assertRaises(ValueError):
            self.command("Brain local innocent-alias")

    def test_cloud_requires_preview_single_use_and_sends_only_question(self):
        self.ask("remember my name is Sam")
        self.app.remember("mochi-local","private fixture secret 123",category="note")
        preview = self.command("Brain cloud prepare cloud-model:cloud: Explain rain in one sentence.")
        token = re.search(r"Brain cloud send ([a-f0-9]{12})", preview).group(1)
        self.assertEqual(self.calls, [])
        result = self.command("Brain cloud send " + token)
        self.assertIn("untrusted reference", result)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1]["messages"], [{"role":"user","content":"Explain rain in one sentence."}])
        with self.assertRaises(PermissionError):
            self.command("Brain cloud send " + token)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("Provider answer.", (self.data / "sessions.json").read_text(encoding="utf-8"))
        self.assertIsNone(brain.model(self.app))

    def test_cloud_cancel_and_offline_lock(self):
        preview = self.command("Brain cloud prepare cloud-model:cloud: hello")
        token = re.search(r"Brain cloud send ([a-f0-9]{12})", preview).group(1)
        self.command("Brain cancel")
        with self.assertRaises(PermissionError):
            self.command("Brain cloud send " + token)
        with patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK":"1"}):
            with self.assertRaises(PermissionError):
                self.command("Brain cloud prepare cloud-model:cloud: hello")
            with self.assertRaises(PermissionError):
                self.command("Brain local local-model")
            self.assertIn("Offline lock", self.ask("Read: https://example.invalid"))
        self.assertEqual(self.calls, [])

    def test_offline_retrieval_filters_untrusted_superseded_and_other_owner(self):
        self.app.remember("mochi-local","The telescope lens was replaced yesterday.",category="note",source="owner")
        self.app.remember("mochi-local","Telescope lens is broken.",category="superseded",source="owner")
        self.app.runtime.memory.import_archive([{"memory_id":"visitor-test","content":"Telescope lens was stolen.",
                                                "category":"visitor","agent_id":"mochi-local",
                                                "source":"visitor","tags":[]}])
        self.app.runtime.memory.remember("Other telescope lens private record.",agent_id="other",category="note")
        answer = self.ask("Recall: telescope lens")
        self.assertIn("replaced yesterday", answer)
        self.assertIn("Owner note", answer)
        self.assertNotIn("broken", answer)
        self.assertNotIn("stolen", answer)
        self.assertNotIn("private record", answer)
        self.assertIn("No sufficiently relevant", self.ask("Recall: unrelated flamingo"))
        self.assertEqual(self.calls, [])

    def test_native_planner_and_reviewed_skill(self):
        self.command("Skill: maintain telescope: inspect lens; clean gently; record result")
        review = self.command("review")
        match = re.search(r"^\- ([a-f0-9]{12}):", review)
        self.command("approve review " + match.group(1))
        answer = self.ask("help me plan maintain telescope")
        self.assertIn("Reusing approved local skill", answer)
        self.assertIn("inspect lens", answer)
        self.assertEqual(self.app.list_plans("mochi-local"), [])
        self.assertIn("Saved", self.ask("save plan"))
        self.assertEqual(len(self.app.list_plans("mochi-local")), 1)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
