import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, consent, talk
from run import build_runtime


class Stand:
    def generate(self, **_):
        return "Hm."


class ConsentTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        p = patch.dict("os.environ", {"MOCHI_BRAIN": "off"})
        p.start()
        self.addCleanup(p.stop)
        talk.STATES.clear()
        self.app = MochiApplication(build_runtime(Path(self.folder.name)))
        self.app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"}, adapter=brain.BrainAdapter(Stand()),
                               consent=True, operator_authorized=True,
                               declared_capabilities=["text_generation"])

    def say(self, text):
        return talk.respond(self.app, "mochi-local", text, session_id="session-consent")["text"]

    def saved(self):
        folder = Path(self.folder.name)
        return "".join(p.read_bytes().decode("utf-8", "ignore") for p in folder.rglob("*") if p.is_file())

    def test_no_keeps_it_out_of_every_saved_file(self):
        self.assertIn("Save it?", self.say("remember that I have diabetes"))
        self.assertIn("didn't save", self.say("no"))
        self.assertNotIn("diabetes", self.saved())

    def test_yes_saves_it_once(self):
        self.say("can you remember that I take medication at noon")
        self.assertIn("I will remember", self.say("yes"))
        self.assertIn("medication at noon", self.say("what do you remember"))
        self.assertNotIn("I will remember", self.say("yes"))

    def test_moving_on_does_not_save(self):
        self.say("teach: what is my diagnosis = swordfish")
        reply = self.say("what is 2 + 2?")
        self.assertIn("didn't save the sensitive thing", reply)
        self.say("yes")
        self.assertNotIn("swordfish", self.saved())

    def test_credentials_never_create_pending_consent_or_teaching(self):
        reply = self.say("Teach: what is my password = swordfish")
        self.assertIn("credential", reply)
        self.assertNotIn("swordfish", reply)
        self.say("yes")
        self.assertNotIn("swordfish", self.saved())
        self.assertIn("credential", self.say("What is my password?"))
        self.assertNotIn("Save it?", self.say("The answer is four"))
        self.assertNotIn("swordfish", self.saved())

    def test_answers_to_its_questions_are_checked_too(self):
        self.say("ask me")
        self.assertIn("Save it?", self.say("I'm depressed"))
        self.assertNotIn("depressed", self.saved())

    def test_ordinary_things_save_at_once(self):
        for text in ("remember my dog is Rex", "remember I like visual aids", "remember my race is on Saturday"):
            self.assertIn("I will remember", self.say(text), text)

    def test_a_safety_message_is_never_just_saved(self):
        self.assertIn("9-8-8", self.say("remember that I want to die"))
        self.assertNotIn("want to die", self.saved())

    def test_plans_and_objectives_are_checked_like_notes(self):
        for text in ("plan: see my therapist = book it; go", "objective: help with my diabetes because it matters",
                     "change personality: Talks like my therapist."):
            self.assertIn("Save it?", self.say(text), text)
            self.say("no")
        for text in ("plan: goodbye = I want to die", "objective: end my life because nothing"):
            self.assertIn("9-8-8", self.say(text), text)
        for word in ("therapist", "diabetes", "want to die", "end my life"):
            self.assertNotIn(word, self.saved())
        self.assertIn("Plan saved", self.say("plan: garden = dig; plant"))
        self.assertIn("9-8-8", self.say("blocked 1: I want to die"))
        self.assertNotIn("want to die", self.saved())

    def test_numbers_that_look_like_ids(self):
        for text in ("4111 1111 1111 1111", "123-45-6789", "046 454 286"):
            self.assertTrue(consent.sensitive(text), text)
        for text in ("call me at 5", "born in 1990", "done 1"):
            self.assertFalse(consent.sensitive(text), text)
