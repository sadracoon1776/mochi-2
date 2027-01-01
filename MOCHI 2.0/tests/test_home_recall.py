import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mochi.application import MochiApplication
from mochi_model import brain,memory,talk
from run import build_runtime

class NoAnswer:
    def generate(self,**kwargs):
        return talk.UNKNOWN

class HomeRecallTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.app=MochiApplication(build_runtime(Path(self.tmp.name)))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoAnswer()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        talk.STATES.clear();self.addCleanup(talk.STATES.clear)
    def ask(self,q,sid="home-trial"):
        return talk.respond(self.app,"mochi-local",q,session_id=sid)
    def test_unknown_known_corrected_and_read_only(self):
        r=self.ask("wheres my home")
        self.assertIn("don't have a saved home",r["text"]);self.assertFalse(r["history_retained"])
        self.assertEqual(memory.notes(self.app,"mochi-local"),[])
        self.ask("I live near Norwich.")
        before=memory.notes(self.app,"mochi-local")
        for q in ("Where's my home?","Where is my home located?","Could you remind me where my home is?","Where is home for me?"):
            r=self.ask(q,"home-other-session")
            self.assertIn("near Norwich",r["text"]);self.assertIn("not a check",r["text"])
            self.assertFalse(r["history_retained"])
        self.assertEqual(before,memory.notes(self.app,"mochi-local"))
        self.assertIn("Norwich",self.ask("Where do I live?")["text"])
        self.ask("Actually, I live in Exeter.")
        self.assertIn("Exeter",self.ask("Where is my home?")["text"])
        self.assertNotIn("Norwich",self.ask("Where is my home?")["text"])
    def test_playfulness_respects_serious_context(self):
        self.assertIn("this computer",self.ask("wheres my home")["text"])
        self.app.temporary_state.observe("mochi-local","I am worried.")
        reply=self.ask("wheres my home")["text"]
        self.assertIn("don't have a saved home",reply)
        self.assertNotIn("little home",reply)
        self.app.temporary_state.clear("mochi-local")
        self.assertNotIn("little home",self.ask("Where is my home located?")["text"])
        profile=self.app.temperament.defaults()
        profile["traits"]["playfulness_and_imagination"]=0
        self.app.temperament.save(profile)
        self.assertNotIn("little home",self.ask("wheres my home")["text"])

    def test_no_inferred_or_other_owner_location(self):
        self.app.runtime.memory.remember("I live in York",agent_id="guest",category="note",source="chat_command",trust="local")
        self.ask("Remember: My cousin Nila lives in Bath.")
        self.ask("Remember: I live in Cardiff on weekends.")
        self.assertIn("don't have a saved home",self.ask("Where's my home?")["text"])
        self.assertIn("authorized",memory.owner_fact_answer(self.app,"guest","Where is my home?"))
        self.assertEqual(memory.owner_fact_question("Where am I now?")[0],"owner_whereabouts")
        for q in ("What is a home?","Where is my home key?","Where is my sister's home?","Where is your home?","Where is my home screen?"):
            self.assertIsNone(memory.owner_fact_question(q))
    def test_address_and_conflicting_active_notes(self):
        store=self.app.runtime.memory
        store.remember("I live at 33 Fixture Street",agent_id="mochi-local",category="note",source="chat_command",trust="local")
        r=self.ask("Where is my home?")
        self.assertIn("private address",r["text"]);self.assertNotIn("33",r["text"])
        store.remember("I live in Perth",agent_id="mochi-local",category="note",source="chat_command",trust="local")
        store.remember("My home is in Dundee",agent_id="mochi-local",category="note",source="chat_command",trust="local")
        self.assertIn("more than one",self.ask("Where's my home?")["text"])
        with patch.object(self.app.runtime,"consent_ledger",object()):
            self.assertIn("authorized",memory.owner_fact_answer(self.app,"mochi-local","Where is my home?"))
if __name__=="__main__":
    unittest.main()
