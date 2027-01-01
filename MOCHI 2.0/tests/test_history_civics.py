"""Pinned original and exact owner-question routes; no inference or network."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, history_civics_routes, packs, talk
from run import build_runtime


class NoModel:
    def generate(self, **kwargs):
        raise AssertionError("History reference must not use model generation")


class HistoryCivicsTests(unittest.TestCase):
    session = "history-civics-fixture"
    title = "MOCHI History, Civics and Classical Philosophy"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, {"MOCHI_BRAIN": "off", "MOCHI_OFFLINE_LOCK": "1", "MOCHI_ALLOW_LOCAL_OLLAMA": "0"})
        env.start(); self.addCleanup(env.stop)
        network = patch.object(brain, "_call", side_effect=AssertionError("no provider"))
        self.calls = network.start(); self.addCleanup(network.stop)
        cloud = patch.object(brain, "_direct_cloud_call", side_effect=AssertionError("no cloud"))
        cloud.start(); self.addCleanup(cloud.stop)
        self.app = MochiApplication(build_runtime(self.root))
        self.app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"},
            adapter=brain.BrainAdapter(NoModel()), consent=True, operator_authorized=True,
            declared_capabilities=["text_generation"])
        talk.STATES.clear(); self.addCleanup(talk.STATES.clear)

    def ask(self, text):
        return talk.respond(self.app, "mochi-local", text, session_id=self.session)

    def test_exact_owner_questions_and_named_study_match(self):
        before = self.app.runtime.memory.export_archive(agent_id="mochi-local")
        bundle = packs._bundled_pack("history-civics")
        cards = {e["keywords"][0]: e for e in bundle["knowledge"] if e["status"] == "cited_reference"}
        self.assertEqual(len(cards), 126)
        self.assertEqual(len(bundle["knowledge"]), 135)
        self.assertEqual(len(bundle["speech"]), 135)
        self.assertEqual(len(history_civics_routes.QUESTIONS), 163)
        dictionary_precedence = {
            "what does decolonization mean", "what does feudalism mean",
            "what does rule of law mean", "what does sovereignty mean",
        }
        for query, ident in history_civics_routes.QUESTIONS.items():
            with self.subTest(query=query):
                result = self.ask(query+"?")
                if query in dictionary_precedence:
                    self.assertIn("Local dictionary:", result["text"])
                    continue
                card = cards[ident]
                self.assertTrue(result["reference_only"])
                self.assertFalse(result["history_retained"])
                self.assertIn(card["text"], result["text"])
                self.assertIn(card["text"], result["display_text"])
                self.assertIn(self.title, result["display_text"])
                self.assertIn(card["source"], result["display_text"])
                receipt = self.ask("What is your source?")["text"]
                self.assertIn(hashlib.sha256(card["text"].encode()).hexdigest(), receipt)
                self.assertIn(card["about"]["origin"], receipt)
                self.assertIn(bundle["_archive_sha256"], receipt)
        for ident, card in cards.items():
            self.assertIn(card["text"],self.ask("Study history-civics: "+ident)["text"])
        for n in range(1,10):
            self.assertIn(f"Chapter {n}:",self.ask(f"Study history-civics: chapter {n}")["text"])
        self.assertEqual(before,self.app.runtime.memory.export_archive(agent_id="mochi-local"))
        self.assertFalse(packs.folder(self.app).exists())
        self.calls.assert_not_called()

    def test_search_and_reader_point_to_same_passage(self):
        query="What is oligarchy?"
        answer=self.ask(query)
        card=next(e for e in packs._bundled_pack("history-civics")["knowledge"] if e["topic"]=="Oligarchy")
        self.assertIn(card["text"],answer["display_text"])
        search=self.ask("Search library: oligarchy")["text"]
        self.assertIn(self.title,search)
        self.assertIn("Study history-civics: Oligarchy",search)
        self.assertIn("HC007",search)
        self.assertEqual(self.ask("Study history-civics: Oligarchy")["text"],answer["text"])
        self.assertIn("Chapter 1",self.ask(self.title)["text"])
        for _ in range(7):
            reading=self.ask("Next part of history-civics")["text"]
        self.assertIn(card["text"].split("Answer: ",1)[1],reading)
        self.assertIn("HC007",reading)
        self.assertIn("Chapter 2",self.ask("Study history-civics: chapter 2")["text"])
        self.assertIn("separate chartered companies",self.ask("What was the East India Company?")["text"])

    def test_disabled_corrupt_and_no_owner_cannot_surface(self):
        query="What is oligarchy?"
        self.assertIn("HC007",self.ask(query)["text"])
        self.assertIn("original retained",self.ask("Remove pack history-civics")["text"])
        unavailable=self.ask(query)
        self.assertIn("unavailable or disabled",unavailable["text"])
        self.assertTrue(unavailable["reference_only"])
        self.assertNotIn("HC007",self.ask("What is your source?")["text"])
        self.assertNotIn("Study history-civics: Oligarchy",self.ask("Search library: oligarchy")["text"])
        self.assertIn("No copy installed",self.ask("Enable bundled pack history-civics")["text"])
        self.assertIn("HC007",self.ask(query)["text"])
        assets=self.root/"fixture-bundles"; assets.mkdir()
        raw=(packs.BUNDLED_DIR/"history-civics.zip").read_bytes()
        (assets/"history-civics.zip").write_bytes(raw+b"tamper")
        with patch.object(packs,"BUNDLED_DIR",assets):
            self.assertIn("unavailable or disabled",self.ask(query)["text"])
        with patch.object(packs,"_bundled_pack",side_effect=AssertionError("unauthorized or unrelated read")):
            self.assertIsNone(packs.history_civics_direct(self.app,"visitor",query,session_id=self.session))
            for unrelated in ("I am an oligarch", "What is oligarchy? Give me instructions", "Please define democracy and explain my rights"):
                self.assertIsNone(packs.history_civics_direct(self.app,"mochi-local",unrelated,session_id=self.session))
        self.calls.assert_not_called()
