import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi_model import distinction, server, talk
from run import build_runtime


class SpeakerWorkContextTests(unittest.TestCase):
    def test_speaker_and_act_do_not_collapse(self):
        for text in ("I work", "I work.", "Mochi, I work"):
            self.assertEqual(distinction.work_exchange(text),("owner","report","employment"))
        for text in ("do you work?", "are you working?", "you work?"):
            self.assertEqual(distinction.work_exchange(text),("assistant","question","function"))
        self.assertEqual(distinction.work_exchange("Where do you work?"),("assistant","question","employment"))
        self.assertEqual(distinction.work_exchange("I'm working."),("owner","report","activity"))
        for text in ('"I work"', "My friend said I work", "I don't work", "I work at a cafe", "I work in a bakery and I cook", "Does she work?", "Write a story about how you work"):
            self.assertIsNone(distinction.work_exchange(text))

    def test_native_dialogue_and_session_scoped_followup(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(server,"build_runtime",lambda:build_runtime(Path(directory))), patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"}):
            app=server.build_application()
            talk.STATES.clear()
            def ask(q,session="speaker-work-01"):
                return talk.respond(app,server.AGENT_ID,q,session_id=session)
            before=app.runtime.memory.export_archive(agent_id=server.AGENT_ID)
            self.assertIn("Where do you work?",ask("I work")["text"])
            self.assertIn("you work",ask("Do I work?")["text"])
            self.assertIn("haven't told me where",ask("Where do I work?")["text"])
            self.assertIn("Where do you work?",ask("I work")["text"])
            self.assertIn("What kind of work",ask("At a bakery")["text"])
            self.assertIn("a bakery",ask("Where do I work?")["text"])
            self.assertEqual(ask("Do you work?")["decision"]["subject"],"assistant")
            self.assertIn("local assistant",ask("Where do you work?")["text"])
            self.assertEqual(ask("I am working.")["text"],"What are you working on?")
            from mochi_model import memory
            self.assertEqual([r["content"] for r in memory.notes(app,server.AGENT_ID)],["I work","I work at a bakery"])
            app=server.build_application();talk.STATES.clear()
            self.assertIn("a bakery",ask("Where do I work?",session="speaker-work-02")["text"])
            stable=app.runtime.memory.export_archive(agent_id=server.AGENT_ID)
            self.assertIn("verification",ask("Do you work?")["text"])
            self.assertEqual(stable,app.runtime.memory.export_archive(agent_id=server.AGENT_ID))
            self.assertNotIn("What kind of work",ask("At a bakery",session="speaker-work-02")["text"])

    def test_speaker_comparison_does_not_transfer_claims(self):
        self.assertEqual(distinction.compare("I work","You work")["classification"],"speaker_subject_difference")
        self.assertEqual(distinction.compare("I study","Do I study?")["classification"],"speech_act_difference")
        self.assertEqual(distinction.compare("I work","I work?")["classification"],"speech_act_difference")
        from mochi import consolidation
        record=lambda content: {"category":"note","agent_id":"mochi-local","content":content}
        self.assertFalse(consolidation.compatible(record("I work"),record("You work")))
        self.assertFalse(consolidation.compatible(record("I study"),record("Do I study")))
        self.assertFalse(consolidation.compatible(record("I like coffee"),record("You like coffee")))
        self.assertEqual(distinction.compare("I like coffee","Do you like coffee?")["classification"],"speaker_subject_difference")
        for verb in ("work","study","live","sleep","eat","read","travel","drive","like"):
            with self.subTest(verb=verb):
                self.assertNotEqual(consolidation.speaker_frame("I "+verb),consolidation.speaker_frame("Do you "+verb+"?"))
                self.assertIsNotNone(consolidation.personal_speaker_frame("Do I "+verb+"?"))
        self.assertIsNone(consolidation.personal_speaker_frame("Do you know what a neutrino is?"))
        self.assertIsNone(consolidation.personal_speaker_frame("Do you have a recipe for rice?"))
        self.assertIsNone(consolidation.personal_speaker_frame("Do I eat rice with curry?"))

    def test_assistant_possession_never_borrows_owner_records(self):
        from mochi_model import offline_reasoning, memory
        with tempfile.TemporaryDirectory() as directory, patch.object(server,"build_runtime",lambda:build_runtime(Path(directory))), patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"}):
            app=server.build_application();talk.STATES.clear();owner=server.AGENT_ID
            def ask(q):
                return talk.respond(app,owner,q,session_id="speaker-owner-boundary")["text"]
            ask("I left my umbrella in the porch.")
            ask("My hobby is pottery.")
            ask("I have a dog named Sprocket.")
            self.assertIn("porch",ask("Where did I leave my umbrella?"))
            for prompt, forbidden in (("Where do you keep your umbrella?","porch"),
                                      ("What is your hobby?","pottery"),
                                      ("Do you have dogs?","Sprocket")):
                with self.subTest(prompt=prompt):
                    result=ask(prompt)
                    self.assertNotIn(forbidden,result)
                    self.assertIn("I don't have",result)
                    self.assertEqual(app._memory_context(app.runtime,owner,prompt),[])
                    self.assertIsNone(offline_reasoning.evidence_page(app,owner,prompt))
            self.assertIn("pottery",ask("What is my hobby?"))
            self.assertIn("Sprocket",ask("What is my dog's name?"))
            # A question about user's memory isn't an assistant self-report.
            from mochi import consolidation
            self.assertIsNone(consolidation.assistant_personal_target("Do you remember my dog's name?"))

    def test_personal_questions_do_not_pull_author_accounts_from_packs(self):
        from mochi_model import packs
        from unittest.mock import Mock
        app=Mock()
        app.session_references.return_value={}
        with patch.object(packs,"saved",side_effect=AssertionError("Personal query must not load packs")):
            for q in ("Do you work?", "Do I work?", "Where do I work?", "Do you like coffee?", "I work at a bakery."):
                with self.subTest(q=q):
                    self.assertEqual(packs.search(app,q,agent_id="mochi-local",session_id="personal-test"),[])
        self.assertEqual(distinction.compare("I live","Do you live?")["classification"],"speaker_subject_difference")
