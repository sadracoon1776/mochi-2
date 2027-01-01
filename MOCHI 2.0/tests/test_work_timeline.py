"""Owner timeline, temporal precision, and independent assistant history."""
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from mochi_model import memory,server,talk,local_clock
from mochi import consolidation
from run import build_runtime

NOW=datetime(2026,12,31,12,0,tzinfo=timezone.utc)
class WorkTimelineTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        for p in (patch.object(server,"build_runtime",lambda:build_runtime(self.root)),
                  patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1"}),
                  patch.object(local_clock.LocalClock,"local",lambda self,instant=None: NOW if instant is None else instant)):
            p.start();self.addCleanup(p.stop)
        self.owner=server.AGENT_ID
        self.boot()
    def boot(self):
        talk.STATES.clear();self.app=server.build_application()
    def ask(self,q,session="work-time-test"):
        return talk.respond(self.app,self.owner,q,session_id=session)["text"]
    def test_change_remembers_both_values_after_restart(self):
        self.assertIn("remember",self.ask("I worked at a farm, but I changed jobs in 2021 and now I work at a garden center.").lower())
        self.boot()
        self.assertIn("garden center",self.ask("Where do I work now?"))
        self.assertIn("about 5 years",self.ask("For how long?"))
        self.assertIn("2021",self.ask("When did I last change jobs?"))
        self.assertIn("farm",self.ask("Where did I work previously?"))
        self.assertNotIn("farm",self.ask("Where do I work now?"))
        self.assertIn("don't know the start date",self.ask("How long did I work at a farm?"))
        self.assertNotIn("garden center",self.ask("Where do you work?"))
    def test_nominal_workplace_recall_reuses_owner_timeline(self):
        self.ask("I worked at a kiln, but I changed jobs in 2023 and now I work at a seed nursery.")
        self.boot()
        before=self.app.runtime.memory.export_archive(agent_id=self.owner)
        for question in ("What is my current workplace?", "What's my present workplace?",
                         "Can you tell me what my workplace is?", "Remind me what my workplace is now."):
            with self.subTest(question=question):
                self.assertEqual(consolidation.work_question(question),("location",None))
                self.assertEqual(consolidation.demand_signature(question),consolidation.demand_signature("Where do I work?"))
                answer=self.ask(question)
                self.assertIn("seed nursery",answer)
                self.assertNotIn("kiln",answer)
        for question in ("What is your workplace?", "What was my workplace?", "What is my workplace address?",
                         "What is my ideal workplace?", "If I work, what is my workplace?",
                         'Someone said "what is my workplace?"', "What is my workplace? And what is yours?",
                         "What is my\nworkplace?"):
            with self.subTest(question=question):
                self.assertIsNone(consolidation.work_question(question))
                self.assertNotIn("seed nursery",self.ask(question))
        self.assertEqual(before,self.app.runtime.memory.export_archive(agent_id=self.owner))

    def test_exact_dates_and_out_of_order_reports_do_not_use_write_date(self):
        self.ask("I worked at a gallery, but I changed jobs in 2024 and now I work at a museum.")
        self.ask("I used to work at a cafe, but on 2020-06-15 I started working at a gallery and still work there.")
        self.boot()
        self.assertIn("museum",self.ask("Where do I work now?"))
        self.assertIn("2024",self.ask("When did I last change jobs?"))
        self.assertIn("2020-06-15",self.ask("How long did I work at a gallery?"))
        self.assertIn("about 4 years",self.ask("How long did I work at a gallery?"))
        self.assertEqual(len(memory.notes(self.app,self.owner)),2)
    def test_conflicting_or_disconnected_timeline_does_not_pick_one(self):
        self.ask("I worked at a shop, but I changed jobs in 2022 and now I work at a studio.")
        self.ask("I worked at a shop, but I changed jobs in 2022 and now I work at an office.")
        r=self.ask("Where do I work now?")
        self.assertIn("consistent timeline",r)
        self.assertNotIn("now work at a studio",r)
    def test_precision_and_incomplete_or_future_change(self):
        self.assertIsNone(consolidation.work_transition_note("I worked at a cafe until 2020. I now work at a shop."))
        self.assertIsNone(consolidation.work_transition_note("If I worked at a cafe, but I changed jobs in 2020 and now I work at a shop."))
        self.assertIsNone(consolidation.work_transition_note("I worked at a cafe, but I changed jobs on 2020-02-30 and now I work at a shop."))
        self.ask("I worked at a cafe, but I changed jobs in 2030 and now I work at a shop.")
        self.assertIn("future",self.ask("Where do I work now?"))
    def test_saved_assistant_role_is_not_relearned_as_owner_statement(self):
        self.ask("I worked at a cafe, but I changed jobs in 2023 and now I work at a shop.")
        self.assertIn("shop",self.ask("Where do I work now?"))
        self.boot()
        before=self.app.runtime.memory.export_archive(agent_id=self.owner)
        self.assertIn("Earlier in this conversation I said",self.ask("What did you say about the shop?"))
        self.assertIn("not new verification",self.ask("What did you say about the shop?"))
        self.assertEqual(before,self.app.runtime.memory.export_archive(agent_id=self.owner))
        self.assertIn("don't have a matching",self.ask("What did you say about the shop?",session="different-chat"))
    def test_followup_does_not_cross_session(self):
        self.ask("I worked at a store, but I changed jobs in 2022 and now I work at a school.")
        self.ask("Where do I work?")
        self.assertNotIn("4 years",self.ask("For how long?",session="other-conversation"))
        self.assertIn("4 years",self.ask("For how long?"))

if __name__=="__main__":unittest.main()
