"""Guarded verification requests for recipes absent from the local library."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, documents, kitchen, panel, talk
from run import build_runtime


class Tiny:
    def generate(self, **kwargs):
        return talk.UNKNOWN


class RecipeSourceReviewTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.env = patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK": "1", "MOCHI_BRAIN": "off"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = MochiApplication(build_runtime(Path(temp.name)))
        self.app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"},
                               adapter=brain.BrainAdapter(Tiny()), consent=True,
                               operator_authorized=True, declared_capabilities=["text_generation"])
        talk.STATES.clear()

    def ask(self, text, session="recipe-source-test"):
        answer = panel.handle(self.app, "mochi-local", text)
        return answer if answer is not None else talk.respond(
            self.app, "mochi-local", text, session_id=session)["text"]

    def test_unknown_recipe_prompts_and_offline_never_fetches(self):
        with patch("mochi_model.notes.SourceScanner.scan", side_effect=AssertionError("No external read")):
            for question in ("How do I cook barley pilaf?", "barley pilaf recipe", "Recipe for barley pilaf"):
                self.assertIn("May I check a reliable source? Yes or no.", self.ask(question))
                self.assertIn("Offline lock is active", self.ask("yes"))
                self.assertIn("web reads are disabled", self.ask("https://example.invalid/barley-pilaf"))
        self.assertIsNone(kitchen.recipe_subject("How do I make a website?"))
        self.assertIsNone(kitchen.recipe_subject("Convert: 250 ml barley pilaf to g"))

    def test_local_recipe_document_is_attributed_and_not_assumed_verified(self):
        documents.add(self.app, "barley-notes.html", b"<p>Barley pilaf instructions from an unreviewed notebook.</p>")
        reply = self.ask("barley pilaf recipe")
        self.assertIn("barley-notes.html", reply)
        self.assertIn("haven't verified", reply)
        self.assertIn("May I check a reliable source?", reply)

    def test_yes_and_selected_url_required_online(self):
        with patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK":"0"}), patch(
                "mochi_model.notes.SourceScanner.scan",
                return_value={"duplicate":False,"characters_extracted":42}) as scan:
            self.assertIn("May I check", self.ask("How do I cook barley pilaf?"))
            self.ask("https://example.invalid/not-approved")
            scan.assert_not_called()
            self.ask("How do I cook barley pilaf?")
            self.assertIn("won't look up", self.ask("no"))
            scan.assert_not_called()
            self.ask("How do I cook barley pilaf?")
            self.assertIn("Send the HTTPS address", self.ask("yes"))
            scan.assert_not_called()
            self.assertIn("Saved 42 characters for you to review", self.ask("https://example.invalid/approved"))
            scan.assert_called_once_with("https://example.invalid/approved")

    def test_pending_permission_is_session_scoped_and_unrelated_turn_clears(self):
        with patch("mochi_model.notes.SourceScanner.scan") as scan:
            self.ask("Barley pilaf recipe")
            self.assertNotIn("attach or paste a recipe", self.ask("yes", "other-recipe-session"))
            self.ask("hello")
            self.assertNotIn("attach or paste a recipe", self.ask("yes"))
            scan.assert_not_called()
        for prompt in ("How do I make bread from scratch?", "bread recipe", "recipe for pizza", "mayonnaise recipe", "rice recipe", "How do I cook rice?"):
            r = self.ask(prompt)
            self.assertIn("Local Academy reference", r)
            self.assertNotIn("May I check", r)
        self.ask("barley pilaf recipe")
        talk.cancel_recipe_source("mochi-local", "recipe-source-test")
        self.assertNotIn("attach or paste a recipe", self.ask("yes"))
