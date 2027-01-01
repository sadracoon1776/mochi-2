import tempfile
import unittest
from pathlib import Path
from contextlib import ExitStack
from unittest.mock import patch
from mochi.application import MochiApplication
from mochi_model import brain,talk,intentions,panel,documents,packs,academy,dictionary,memory
from mochi import retrieval,consolidation
from run import build_runtime

class NoModel:
    def generate(self,**kwargs):
        raise AssertionError("Incomplete action must not call a model")

class ActionValencyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.app=MochiApplication(build_runtime(Path(self.tmp.name)))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        talk.STATES.clear();self.addCleanup(talk.STATES.clear)
    def ask(self,q):
        return talk.respond(self.app,"mochi-local",q,session_id="action-frame-fixture")
    def test_missing_roles_no_model_or_source_bank_or_execution(self):
        initial=memory.notes(self.app,"mochi-local")
        proposals=self.app.list_action_proposals("mochi-local")
        with ExitStack() as stack:
            for module,names in ((brain,("_call","_direct_cloud_call")),(documents,("passages","saved","handle")),
                                 (packs,("search","saved","handle")),(academy,("handle","catalog","_text")),
                                 (dictionary,("handle","lookup","_connect","tick_balance")),(retrieval,("rank",)),(consolidation,("ranked",))):
                for name in names:
                    stack.enter_context(patch.object(module,name,side_effect=AssertionError("No dispatch "+name)))
            stack.enter_context(patch("subprocess.run",side_effect=AssertionError("No process")))
            for q,role in (("Run?","object_or_destination"),("Read","source"),("Could you review this?","source"),
                           ("Read chapter 7","book"),("Run tests","project_or_command"),("Translate into Latin","text"),
                           ("Compare copper with","second"),("Write","subject"),("Find","target"),("Book","reference_or_reservation"),
                           ("Study","topic_or_book"),("Test","target"),("Open","target")):
                self.assertIsNone(panel.handle(self.app,"mochi-local",q),q)
                r=self.ask(q)
                self.assertEqual(r["decision"]["code"],"incomplete_action",q)
                self.assertIn(role,r["decision"]["missing"],q)
                self.assertTrue(r["private_turn"]);self.assertFalse(r["history_retained"])
        self.assertEqual(initial,memory.notes(self.app,"mochi-local"))
        self.assertEqual(proposals,self.app.list_action_proposals("mochi-local"))
    def test_casual_style_and_serious_fallback(self):
        self.assertIn("Hehe",self.ask("run")["text"])
        self.assertIn("Ooh",self.ask("read")["text"])
        self.app.temporary_state.observe("mochi-local","I'm worried.")
        self.assertNotIn("Hehe",self.ask("run")["text"])
        self.assertNotIn("Ooh",self.ask("read")["text"])
        self.app.temporary_state.clear("mochi-local")
        profile=self.app.temperament.defaults();profile["traits"]["playfulness_and_imagination"]=0
        self.app.temperament.save(profile)
        self.assertNotIn("Ooh",self.ask("read")["text"])
    def test_no_hijack_of_quotes_actor_negation_explicit_args(self):
        for q in ('"run"',"What does read mean?","I run every morning.","Can I run?","Do not read.",
                  "If I run to the store, what then?","Read chapter 2 of rhetoric","Book: senses 1","Study: rhetoric",
                  "Translate this sentence to Latin: hello","Compare copper and iron","Run to the park and buy milk",
                  "Runaround behind you and then read","Lab self-check","Help","Status","Stop","Save","Review","Review?","Read a book"):
            self.assertIsNone(intentions.action_demand(q),q)
        for q in ("Run to the shop","Run around behind you","Runaround behind you"):
            self.assertIn("physically",self.ask(q)["text"])
    def test_unicode_and_typo_boundaries_no_dynamic_regex_dispatch(self):
        # re.IGNORECASE accepts these non-ASCII equivalents; closed verb
        # canonicalization must not produce a KeyError or corrupt payload.
        for q,verb in [("Wrİte?","write"),("wrıte","write"),("ſtudy!","study"),
                       ("checK","check"),("RunAROUND beſide you?","run")]:
            self.assertEqual(intentions.action_demand(q).verb,verb,q)
        for q in ["runaround behind you and then read", "runaround behind you:","runaround?","runaround  to the store"]:
            self.assertIsNone(intentions.action_demand(q),q)
        with patch.object(intentions.re,"_compile",side_effect=AssertionError("dynamic regex dispatch")):
            for q in ["ordinary chat","Read it","Runaround behind you","Read not this","compare zinc and"]:
                intentions.action_demand(q)
    def test_definite_reference_is_clarification_not_read(self):
        session="action-frame-fixture"
        self.app._session("mochi-local",session)
        ctx=self.app.session_references("mochi-local",session)
        ctx["book_title_selection"]=("original","sonic-architecture")
        r=self.ask("Read chapter 2")
        self.assertIn("sonic-architecture",r["text"])
        self.assertIn("haven't opened",r["text"])
        self.assertEqual(r["decision"]["action"],"clarify_no_execution")

if __name__=="__main__":
    unittest.main()
