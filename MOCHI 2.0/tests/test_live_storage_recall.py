"""Temporal recall provides remembered evidence without claiming live observation."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi import consolidation, retrieval
from mochi_model import server, talk
from run import build_runtime


class LiveStorageRecallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK": "1", "MOCHI_BRAIN": "off"})
        env.start()
        self.addCleanup(env.stop)
        runtime = patch.object(server, "build_runtime", lambda: build_runtime(self.root))
        runtime.start()
        self.addCleanup(runtime.stop)
        talk.STATES.clear()
        self.owner = server.AGENT_ID
        self.app = server.build_application()

    def ask(self, text):
        return talk.respond(self.app, self.owner, text, session_id="live-recall-test")["text"]

    def restart(self):
        talk.STATES.clear()
        self.app = server.build_application()

    def test_one_saved_habit_is_recalled_without_rewriting_or_claiming_live_state(self):
        self.assertIn("remember", self.ask("At home, I keep my notebook on the stand.").lower())
        self.restart()
        before = self.app.runtime.memory.export_archive(agent_id=self.owner)
        for q in ("Where do I keep my notebook today?", "Where is my notebook right now?",
                  "Where do I store my notebook at home today?", "At home, where do I keep my notebook tomorrow?",
                  "Where is my notebook today at home?", "Today, where do I keep my notebook?"):
            with self.subTest(q=q):
                answer = self.ask(q)
                self.assertIn("Your saved note says", answer)
                self.assertIn("on the stand", answer)
                self.assertIn("can't verify", answer)
        self.assertEqual(before, self.app.runtime.memory.export_archive(agent_id=self.owner))

    def test_multiple_scopes_require_scope_and_do_not_choose_current_location(self):
        self.ask("Remember: At school, I store my planner in the locker.")
        self.ask("Remember: At home, I store my planner on the desk.")
        self.restart()
        both=self.ask("Where is my planner today?")
        self.assertIn("Which situation",both)
        self.assertNotIn("locker",both)
        self.assertNotIn("desk",both)
        home=self.ask("Where is my planner at home right now?")
        self.assertIn("desk",home);self.assertNotIn("locker",home);self.assertIn("can't verify",home)
        school=self.ask("At school, where do I keep my planner today?")
        self.assertIn("locker",school);self.assertNotIn("desk",school)
        missing=self.ask("Where do I keep my planner at work today?")
        self.assertIn("don't have",missing);self.assertNotIn("locker",missing);self.assertNotIn("desk",missing)

    def test_conflict_and_untrusted_foreign_removed_records(self):
        store=self.app.runtime.memory
        self.ask("Remember: At home, I keep my compass on the hook.")
        self.ask("Remember: At home, I keep my compass in the pouch.")
        store.remember("At home, I keep my compass on the roof.",category="note",agent_id="other")
        store.remember("At home, I keep my compass in the garage.",category="note",agent_id=self.owner,trust="untrusted")
        obsolete=store.remember("At home, I keep my compass in the trunk.",category="note",agent_id=self.owner)
        retrieval.erase(store,obsolete["memory_id"],self.owner)
        result=self.ask("Where do I keep my compass at home today?")
        for word in ("hook","pouch","can't verify","won't choose"):self.assertIn(word,result)
        for word in ("garage","trunk","roof"):self.assertNotIn(word,result)
        self.assertIn("don't have",self.ask("Where do I keep my ruler today?"))

    def test_uncertain_hypothetical_and_question_never_auto_saved(self):
        from mochi_model import memory
        for wording in ("At home, I might keep my notebook on the desk.",
                        "At home, I keep my notebook on the desk?",
                        "At home, I keep my notebook on the desk if it rains.",
                        "If I were at home, I keep my notebook on the desk.",
                        "At home, I keep my notebook on the desk today."):
            with self.subTest(wording=wording):self.assertIsNone(memory.natural_note(wording))

    def test_reported_placement_after_restart_is_not_a_habit_or_observation(self):
        self.assertIn("remember",self.ask("I left my keys in a bowl at home.").lower())
        self.restart()
        before=self.app.runtime.memory.export_archive(agent_id=self.owner)
        for q in ("Where did I leave my keys?", "Where are my keys?", "Where did I say I left my keys?",
                  "Where are my keys right now?", "Where did I leave my keys at home?"):
            with self.subTest(q=q):
                result=self.ask(q)
                self.assertIn("in a bowl at home",result)
                self.assertIn("reported past",result)
                self.assertNotIn("work",result)
        self.assertEqual(before,self.app.runtime.memory.export_archive(agent_id=self.owner))
        self.assertNotIn("bowl",self.ask("Where did I leave my keys at work?"))
        self.ask("At work, I keep my keys in the locker.")
        self.assertIn("locker",self.ask("Where do I keep my keys at work?"))
        self.assertIn("bowl",self.ask("Where did I leave my keys?"))
        self.assertNotIn("locker",self.ask("Where did I leave my keys?"))

    def test_placement_reports_are_distinct_and_never_learn_multi_step_examples(self):
        from mochi_model import memory
        for wording in ("I put my keys in the box then moved the box to the kitchen.",
                        "I left my keys in the bowl if I was at home.",
                        "I might have left my keys in the bowl at home.",
                        "I left my keys in the bowl at home?"):
            self.assertIsNone(memory.natural_note(wording))
        self.ask("I left my scarf in a basket at home.")
        self.ask("I left my scarf on the hook at work.")
        both=self.ask("Where did I leave my scarf?")
        self.assertIn("basket",both)
        self.assertIn("hook",both)
        self.assertIn("Which report",both)
        self.assertIn("basket",self.ask("Where did I leave my scarf at home?"))
        self.assertNotIn("hook",self.ask("Where did I leave my scarf at home?"))

    def test_no_consent_bypass(self):
        from mochi_model import memory
        self.ask("Remember: At home, I keep my pen on the desk.")
        with patch.object(self.app.runtime,"consent_ledger",object()):
            self.assertIn("authorized",memory.stored_location(self.app,self.owner,"Where is my pen today?"))

if __name__ == "__main__":
    unittest.main()
