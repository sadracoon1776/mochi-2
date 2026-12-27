import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model.voice import numbers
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

    def turn(self, text, session="session-test-one"):
        return talk.respond(self.app, "mochi-local", text, session_id=session)["text"]

    def test_learns_from_the_answer_is(self):
        talk.STATES.clear()
        self.turn("what is the best snack")
        self.turn("the answer is popcorn")
        self.assertEqual(self.turn("what is the best snack"), "popcorn")
        self.assertIn("answer: 0.", self.turn("reflect"))

    def test_asks_and_saves_the_reply(self):
        talk.STATES.clear()
        self.assertIn("call you", self.turn("ask me"))
        self.turn("call me Sam")
        self.assertEqual(self.turn("what is my name"), "Your name is Sam.")

    def test_a_command_is_not_taken_as_an_answer(self):
        talk.STATES.clear()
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
        talk.STATES.clear()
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
        talk.STATES.clear()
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

    def test_plan_commands_can_name_an_older_plan(self):
        self.say("Plan: Herb garden = buy pots; add soil")
        self.say("Plan: Bike repair = order chain; fit chain")
        self.assertIn("Herb garden is done", self.say("done 1 in herb"))
        self.assertIn("add soil", self.say("next step in herb garden"))
        self.say("blocked 2 in herb: no soil")
        self.assertIn("stuck: no soil", self.say("show plans"))
        self.assertIn("order chain", self.say("next step"))
        self.assertIn("no unfinished plan", self.say("done 1 in boat"))
        self.say("drop plan herb")
        self.say("drop plan bike")
        self.assertIn("Back to Herb garden", self.say("resume plan herb"))

    def test_drafted_steps_keep_only_their_first_sentence(self):
        reply = "1. **Pick pots**: use ones with holes. They drain better.\n2. Add herbs, e.g. Basil. Water them."
        self.assertEqual(talk._steps(reply), ["Pick pots: use ones with holes", "Add herbs, e.g. Basil"])

    def plan_steps(self, title):
        plans = self.app.list_plans("mochi-local")
        return next(p["steps"] for p in plans if p["title"] == title)

    def test_a_blocked_step_lands_on_the_named_plan_only(self):
        for spoken in ("blocked 2 in herb: no soil", "blocked 2 in herb garden because no soil",
                       "blocked 2 on herb because no soil", "blocked 2 in herb garden no soil",
                       numbers("blocked two in herb garden because no soil")):
            with self.subTest(spoken):
                self.tearDown()
                self.setUp()
                self.say("Plan: Herb garden = buy pots; add soil")
                self.say("Plan: Bike repair = order chain; fit chain")
                self.say(spoken)
                step = self.plan_steps("Herb garden")[1]
                self.assertEqual((step["status"], step["note"]), ("blocked", "no soil"))
                self.assertEqual({s["status"] for s in self.plan_steps("Bike repair")}, {"pending"})

    def test_an_unclear_or_unnamed_blocked_step(self):
        self.say("Plan: Herb garden = buy pots; add soil")
        self.say("Plan: Bike repair = order chain; fit chain")
        self.assertIn("changed nothing", self.say("blocked 2 in herb no soil"))
        self.assertIn("no unfinished plan", self.say("blocked 2 in boat because rain"))
        for title in ("Herb garden", "Bike repair"):
            self.assertEqual({s["status"] for s in self.plan_steps(title)}, {"pending"})
        self.say("blocked 2 because shop closed")
        self.assertEqual(self.plan_steps("Bike repair")[1]["note"], "shop closed")
        self.say("blocked 1 in a meeting")
        self.assertEqual(self.plan_steps("Bike repair")[0]["note"], "in a meeting")

    def test_spoken_plan_commands_pick_the_named_plan(self):
        self.say("Plan: Herb garden = buy pots; add soil")
        self.say("Plan: Bike repair = order chain; fit chain")
        self.assertIn("Herb garden is done", self.say(numbers("done one in herb")))
        self.assertEqual(self.plan_steps("Herb garden")[0]["status"], "completed")
        self.assertEqual(self.plan_steps("Bike repair")[0]["status"], "pending")


if __name__ == "__main__":
    unittest.main()
