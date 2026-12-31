"""Explicit owner alias routes: useful notes, not fabricated conclusions."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from mochi import links,retrieval
from mochi.application import MochiApplication
from mochi.governance import Registry
from mochi_model import brain,offline_reasoning,talk
from run import build_runtime

class Fixture:
    def __init__(self): self.calls=0
    def generate(self,**kwargs):
        self.calls+=1
        return "Unverified generated answer."

class ScopedAliasRecallTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name); self.owner="mochi-local"
        p=patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1"});p.start();self.addCleanup(p.stop)
        talk.STATES.clear()
        self.app=self.open_app()
        self.store=self.app.runtime.memory
        self.registry=Registry(self.store)
    def open_app(self):
        app=MochiApplication(build_runtime(self.root));self.adapter=Fixture()
        app.model_info={"provider":"local","model":"fixture"}
        for owner in (self.owner,"guest-example"):
            app.connect_agent(agent_id=owner,identity={"name":owner},adapter=brain.BrainAdapter(self.adapter),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        return app
    def note(self,text,owner=None):
        return self.store.remember(text,agent_id=owner or self.owner,category="note",source="fixture")
    def link(self,a,b,kind="depends_on",approved=True):
        x=links.add(self.store,self.owner,a["memory_id"],b["memory_id"],kind,by="owner",why="fixture")
        if approved:self.registry.set_status(self.owner,x["id"],"approved")
        return x
    def ask(self,prompt,owner=None):
        return talk.respond(self.app,owner or self.owner,prompt,"fixture-guest" if owner else "fixture-alias")
    def test_exact_alias_preserves_qualifier_and_excludes_lookalikes(self):
        alias=self.note("Flint is an alias for the Meadow calibration procedure.")
        target=self.note("Meadow calibration procedure: usual sample limit is five; damp sample limit is two.")
        self.link(alias,target)
        distractor=self.note("Ridge calibration procedure: damp sample limit is eight.")
        self.link(alias,distractor,"related_to")
        bad=self.note("Meadow calibration procedure: damp sample limit is ten.")
        self.link(alias,bad,approved=False)
        before=self.store.records_for_agent(self.owner)
        answer=self.ask("Using the Flint alias, what is the damp sample limit?")
        self.assertIn("damp sample limit is two",answer["text"])
        self.assertIn("usual sample limit is five",answer["text"])
        self.assertNotIn("eight",answer["text"]);self.assertNotIn("ten",answer["text"])
        self.assertEqual(target["memory_id"],answer["alias_recall"]["memory_ids"][0])
        self.assertEqual(self.store.records_for_agent(self.owner),before)
        self.assertEqual(self.adapter.calls,0)
    def test_real_conflict_and_bounded_scope_no_guess(self):
        alias=self.note("Rook is a current alias for the Canyon inventory workflow.")
        a=self.note("Canyon inventory workflow: visitor count is twelve.")
        b=self.note("Canyon inventory workflow: visitor count is fifteen.")
        self.link(alias,a);self.link(a,b,"contradicts")
        result=self.ask("Under the Rook alias, what is the visitor count?")
        self.assertEqual(result["alias_recall"]["status"],"conflicting")
        self.assertIn("twelve",result["text"]);self.assertIn("fifteen",result["text"])
        self.assertIn("can't choose",result["text"])
        self.assertEqual(self.adapter.calls,0)
    def test_retire_and_restart_does_not_erase_original(self):
        alias=self.note("Fern is a current alias for the Hill archive project.")
        old=self.note("Hill archive project: document color was red.")
        new=self.note("Hill archive project: document color is teal.")
        self.link(alias,old)
        retrieval.supersede(self.store,old,new)
        active=self.link(alias,new)
        q="Using Fern alias, which document color is recorded?"
        self.assertIn("teal",self.ask(q)["text"])
        self.registry.set_status(self.owner,active["id"],"retired")
        self.app=self.open_app();self.store=self.app.runtime.memory
        self.assertIn("no active linked",self.ask(q)["text"])
        self.assertTrue(any(r["memory_id"]==new["memory_id"] for r in self.store.records_for_agent(self.owner)))
        self.assertEqual(self.adapter.calls,0)
    def test_year_and_source_protection(self):
        alias=self.note("Quartz is an alias for River lab workflow.")
        prior=self.note("River lab workflow 2022: batch tag was blue.")
        newer=self.note("River lab workflow 2025: batch tag was gold.")
        hidden=self.note("River lab workflow 2022: API key is SYNTH-NEVER-DISPLAY-DO-NOT-USE.")
        self.link(alias,prior);self.link(alias,newer);self.link(alias,hidden)
        result=self.ask("Using Quartz alias, what was the batch tag in 2022?")
        self.assertIn("blue",result["text"]);self.assertNotIn("gold",result["text"])
        self.assertNotIn("NEVER-DISPLAY",result["text"])
        self.assertEqual(self.adapter.calls,0)
    def test_unknown_ambiguous_no_cross_owner_or_unbounded_guess(self):
        self.note("Ash is an alias for Vale project.")
        self.note("Ash is an alias for Marsh project.")
        self.note("Secret is an alias for Foreign project.","guest-example")
        res=self.ask("Using Ash alias, which tool is recorded?")
        self.assertIn("conflicting current mappings",res["text"])
        res=self.ask("Using Secret alias, which tool is recorded?")
        self.assertIn("don't have an authorized current mapping",res["text"])
        res=self.ask("Using Ash alias, which tool is recorded?","guest-example")
        self.assertIn("authorized local owner",res["text"])
        self.assertEqual(self.adapter.calls,0)
    def test_non_alias_questions_not_intercepted_and_strict_gate(self):
        self.assertIsNone(offline_reasoning.scoped_alias_answer(self.app,self.owner,"What does alias mean?"))
        self.assertIsNone(offline_reasoning.scoped_alias_answer(self.app,self.owner,"Write a story using the Flint alias."))
        with patch.object(self.app.runtime,"consent_ledger",object()):
            result=offline_reasoning.scoped_alias_answer(self.app,self.owner,"Using Flint alias, what is the rule?")
            self.assertEqual(result["decision"]["code"],"alias_access_unavailable")

if __name__=="__main__":unittest.main()
