"""Numbered visitor decisions identify the displayed record, never a moving index."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mochi.application import MochiApplication
from mochi_model import collective, talk
from run import build_runtime


class _Unknown:
    def generate(self, **kw): return talk.UNKNOWN


class CollectiveReviewBinding(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data=Path(self.tmp.name)
        off=patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1"})
        off.start()
        self.addCleanup(off.stop)
        self.app=self.open_application()
        inbox=self.data/"inbox"
        inbox.mkdir()
        (inbox/"fixture.json").write_text(json.dumps({"format":"mochi-visit/1","agent":"Fenn",
            "lessons":[{"question":"Fixture one?","answer":"First observation."},
                       {"question":"Fixture two?","answer":"Second observation."}]}))
        self.assertIn("Fixture one?",self.ask("import fixture.json"))

    def open_application(self):
        app=MochiApplication(build_runtime(self.data))
        for agent in ("mochi-local","reviewer-fixture"):
            app.connect_agent(agent_id=agent,identity={"name":agent},adapter=_Unknown(),
                              consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        return app

    def ask(self, text, sid="session-ownerA", agent="mochi-local"):
        return talk.respond(self.app,agent,text,session_id=sid)["text"]

    def statuses(self):
        return [r["status"] for r in self.app.runtime.lessons.list()]

    def test_stale_number_does_not_review_next_lesson(self):
        self.ask("pending lessons")
        self.ask("pending lessons","session-ownerB")
        self.assertIn("Accepted: Fixture one?",self.ask("accept 1","session-ownerB"))
        self.assertIn("Nothing changed",self.ask("accept 1"))
        self.assertEqual(self.statuses(),["accepted","pending_review"])
        self.assertIn("Nothing changed",self.ask("reject 2","session-ownerB"))
        self.assertIn("1. Fenn: Fixture two?",self.ask("pending lessons"))
        self.assertIn("Rejected: Fixture two?",self.ask("reject 1"))
        self.assertEqual(self.statuses(),["accepted","rejected"])

    def test_no_view_and_restart_and_forget_do_not_authorize(self):
        self.assertIn("Nothing changed",self.ask("accept 1","session-ownerC"))
        self.ask("forget our conversation")
        self.assertIn("Nothing changed",self.ask("accept 1"))
        self.ask("pending lessons")
        self.app=self.open_application()
        self.assertIn("Nothing changed",self.ask("accept 1"))
        self.assertEqual(self.statuses(),["pending_review","pending_review"])

    def test_changed_record_is_refused_in_atomic_ledger_review(self):
        self.ask("pending lessons")
        ledger=self.app.runtime.lessons.path
        rows=json.loads(ledger.read_text())
        rows[0]["lesson"]=json.dumps(["Fixture one?","Altered since display."])
        ledger.write_text(json.dumps(rows))
        self.assertIn("Nothing changed",self.ask("accept 1"))
        self.assertEqual(self.statuses(),["pending_review","pending_review"])

    def test_expired_and_role_denials(self):
        with patch.object(collective.time,"monotonic",return_value=10**12):
            self.assertIn("Nothing changed",self.ask("accept 1"))
        expected=self.app.runtime.lessons.path.read_bytes()
        for command in ("pending lessons","accept 1","reject 2","import fixture.json"):
            self.assertIn("authorized local owner",self.ask(command,"session-reviewer",agent="reviewer-fixture"))
        self.assertEqual(self.app.runtime.lessons.path.read_bytes(),expected)
        with patch.object(self.app.runtime,"require_operator_sessions",True):
            self.assertIn("authorized local owner",self.ask("pending lessons"))
            self.assertIn("authorized local owner",self.ask("accept 1"))
        self.assertEqual(self.app.runtime.lessons.path.read_bytes(),expected)


if __name__=="__main__":
    unittest.main()
