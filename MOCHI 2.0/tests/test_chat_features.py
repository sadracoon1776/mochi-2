import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, collective, notes, talk
from run import build_runtime


class Unknowing:
    def generate(self, *, system_prompt, message):
        return talk.UNKNOWN


class ChatFeatureTests(unittest.TestCase):
    def setUp(self):
        off = patch.dict("os.environ", {"MOCHI_BRAIN": "off"})
        off.start()
        self.addCleanup(off.stop)
        self.folder = tempfile.TemporaryDirectory()
        self.data = Path(self.folder.name)
        self.app = MochiApplication(build_runtime(self.data))
        self.app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"}, adapter=Unknowing(),
                               consent=True, operator_authorized=True,
                               declared_capabilities=["text_generation"])

    def tearDown(self):
        self.folder.cleanup()

    def say(self, text):
        return notes.handle(self.app, "mochi-local", text) or talk.chat(self.app, "mochi-local", text)["text"]

    def package(self, **extra):
        path = self.data / "inbox" / "bot.json"
        path.parent.mkdir(exist_ok=True)
        body = {"format": "mochi-visit/1", "agent": "Pip", "memories": ["my name is Mallory"],
                "lessons": [{"question": "what colour is the door", "answer": "Green."}], **extra}
        path.write_text(json.dumps(body), encoding="utf-8")

    def test_notes_answer_questions(self):
        self.say("remember my dog's name is Rex")
        self.assertEqual(self.say("what is my dog's name?"), "Your dog's name is Rex.")

    def turn(self, text):
        return talk.respond(self.app, "mochi-local", text)["text"]

    def test_learns_from_the_answer_is(self):
        talk.STATE.update(asked=None, missed=None, game=None)
        self.turn("what is the best snack")
        self.turn("the answer is popcorn")
        self.assertEqual(self.turn("what is the best snack"), "popcorn")
        self.assertIn("answer: 0.", self.turn("reflect"))

    def test_asks_and_saves_the_reply(self):
        talk.STATE.update(asked=None, missed=None, game=None)
        self.assertIn("call you", self.turn("ask me"))
        self.turn("call me Sam")
        self.assertEqual(self.turn("what is my name"), "Your name is Sam.")

    def test_a_command_is_not_taken_as_an_answer(self):
        talk.STATE.update(asked=None, missed=None, game=None)
        self.turn("ask me")
        self.turn("what do you remember")
        self.turn("banana")
        self.assertIn("no notes", self.turn("what do you remember"))

    def test_visitor_cannot_change_what_mochi_knows_about_you(self):
        self.say("remember my name is Sam")
        self.package()
        self.say("import bot.json")
        self.assertEqual(self.say("what is my name"), "Your name is Sam.")

    def test_lesson_needs_acceptance_and_is_credited(self):
        self.package()
        self.say("import bot.json")
        self.assertNotIn("Green", self.say("what colour is the door").split("\n")[0])
        self.say("accept 1")
        self.assertEqual(self.say("what colour is the door"), "Green.\n(learned from Pip)")

    def test_rejected_lesson_is_not_used(self):
        self.package()
        self.say("import bot.json")
        self.say("reject 1")
        self.assertIsNone(collective.learned(self.app, "what colour is the door"))

    def test_importing_twice_adds_nothing(self):
        self.package()
        self.say("import bot.json")
        self.assertIn("0 new memories and 0 new lessons", self.say("import bot.json"))

    def test_rehab_case_from_a_request_for_help(self):
        talk.STATE.update(asked=None, missed=None, game=None)
        self.package(problems=["I forget my own name after restarting"])
        self.say("import bot.json")
        self.assertIn("forget my own name", self.say("case 1"))
        self.assertIn("first", self.say("step 1: save the name"))
        self.say("start 1")
        self.say("step 1: save the name to a file")
        self.assertIn("1. save the name to a file", self.say("case 1"))
        self.assertIn("unchanged", self.say("check 1"))
        self.say("report 1")
        self.assertTrue((self.data / "outbox" / "case_1_report.txt").is_file())

    def test_no_case_for_a_stranger(self):
        self.assertIn("haven't met", self.say("open case Zed: broken"))
        self.assertEqual(self.say("cases"), "No cases yet.")

    def test_everyday_wording(self):
        talk.STATE.update(asked=None, missed=None, game=None)
        self.assertEqual(self.turn("what's 5 plus 7"), "12")
        self.assertEqual(self.turn("what is 10 divided by 4?"), "2.5")
        self.turn("can you remember that i like pizza")
        self.assertIn("pizza", self.turn("what do i like"))
        self.turn("my dog is Rex")
        self.assertEqual(self.turn("what is my dog"), "Your dog is Rex.")
        self.turn("forget my dog")
        self.assertIn("don't know", self.turn("what is my dog"))
        self.turn("help me remember to buy milk")
        self.assertIn("milk", self.turn("what do i need to buy?"))
        self.assertNotIn("don't know", self.turn("tell me a joke please"))
        self.turn("my day is awful")
        self.assertNotIn("awful", self.turn("what do you remember"))

    def test_bigger_brain_gets_the_teachings(self):
        sent = []

        def fake(path, body=None, timeout=2):
            if path == "/api/tags":
                return {"models": [{"name": brain.PREFERRED}]}
            sent.append(body)
            return {"message": {"content": "A free answer."}}

        brain.HISTORY.clear()
        self.say("remember my name is Sam")
        self.say("Teach: what is the motto = Grow together.")
        with patch.dict("os.environ", {"MOCHI_BRAIN": ""}), patch.object(brain, "_call", fake):
            self.assertEqual(self.turn("why do cats purr?"), "A free answer.")
        prompt = sent[0]["messages"][0]["content"]
        self.assertIn("my name is Sam", prompt)
        self.assertIn("Grow together", prompt)

    def test_falls_back_when_the_brain_fails(self):
        def broken(path, body=None, timeout=2):
            if path == "/api/tags":
                return {"models": [{"name": brain.PREFERRED}]}
            raise OSError("gone")

        talk.STATE.update(asked=None, missed=None, game=None)
        with patch.dict("os.environ", {"MOCHI_BRAIN": ""}), patch.object(brain, "_call", broken):
            self.assertIn("don't know", self.turn("why do cats purr?"))

    def test_bad_package_is_refused(self):
        self.package(agent="../../x")
        self.assertIn("didn't import", self.say("import bot.json"))
        self.assertEqual(self.say("visitors"), "No visitors yet. The door is open.")

    def test_export_leaves_private_notes_out(self):
        self.say("remember my name is Sam")
        self.say("share: MOCHI likes puzzles")
        self.say("export")
        out = json.loads((self.data / "outbox" / "mochi_share.json").read_text(encoding="utf-8"))
        self.assertEqual(out["memories"], ["MOCHI likes puzzles"])


if __name__ == "__main__":
    unittest.main()
