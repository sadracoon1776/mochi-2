from unittest import TestCase
from mochi_model import academy, packs


class PhraseDistinctions(TestCase):
    def test_distinct_phrases(self):
        for prompt, expected, forbidden in (
            ("What does Book of Life mean?", "biblical", "occupation"),
            ("What does the Book of Life mean?", "biblical", "occupation"),
            ("Define: walk of life", "particular occupation", "biblical"),
            ("What are walks of life?", "different occupations", "biblical"),
            ("What does all walks of life mean?", "many parts of society", "biblical"),
            ("What is the difference between the Book of Life, walk of life and walks of life?", "plural", "automatically equivalent"),
        ):
            answer=academy.handle(prompt)
            self.assertIn(expected,answer)
            self.assertNotIn(forbidden,answer)
        self.assertIsNone(academy.handle("What is life?"))
        self.assertIsNone(academy.handle("Define: river bank"))

    def test_phrase_does_not_activate_incidental_book(self):
        from mochi.application import MochiApplication
        from run import build_runtime
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as root:
            app = MochiApplication(build_runtime(Path(root)))
            self.assertEqual(packs.search(app, "What does the Book of Life mean?"), [])
            self.assertEqual(packs.search(app, "What is the meaning of unknown life book?"), [])
            self.assertEqual(packs._definition_phrase("What does the Book of Life mean?"), "book of life")
            self.assertIsNone(packs._definition_phrase("What does book mean?"))



    def test_unknown_book_title_is_private_no_learning(self):
        from mochi.application import MochiApplication
        from mochi_model import talk
        from run import build_runtime
        from pathlib import Path
        from tempfile import TemporaryDirectory
        class Native:
            def generate(self, **kwargs):
                return "Unverified fallback"
        with TemporaryDirectory() as root:
            app=MochiApplication(build_runtime(Path(root)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=Native(),
                              consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            session="book-title-test"
            packs.install_bundled(app,"paleozoic-diet")
            before=app.runtime.memory.records_for_agent("mochi-local")
            for question,match in (
                ("Do you know the book?", "title"),
                ("Rook of the Violet Harbor", "haven't heard"),
                ("Do you know the book Rook of the Violet Harbor?", "haven't heard"),
                ("Do you know the book Language, Meaning and Reasoning?", "local reference library"),
                ("Do you know the book?", "title"),
                ("Book of Thoth", "Emerald Tablets of Thoth"),
                ("Do you know the book?", "title"),
                ("Paleozoic", "Paleozoic Diet"),
            ):
                reply=talk.respond(app,"mochi-local",question,session_id=session)
                self.assertIn(match,reply["text"])
                self.assertTrue(reply["private_turn"])
                self.assertFalse(reply["history_retained"])
            self.assertEqual(before,app.runtime.memory.records_for_agent("mochi-local"))
