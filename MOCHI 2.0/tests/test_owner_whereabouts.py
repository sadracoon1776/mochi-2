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

class OwnerWhereaboutsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        env=patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"})
        env.start();self.addCleanup(env.stop)
        self.app=MochiApplication(build_runtime(Path(self.tmp.name)))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoAnswer()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        talk.STATES.clear();self.addCleanup(talk.STATES.clear)
    def ask(self,q):
        return talk.respond(self.app,"mochi-local",q,session_id="whereabouts-fixture")
    def test_live_location_never_infers_residence_or_reads_store(self):
        self.ask("I live in Tallinn.")
        before=memory.notes(self.app,"mochi-local")
        for q in ("Where am I?","Where am I currently?","What's my present location?","Which city am I in now?","Do you know where I am?"):
            with patch.object(memory,"notes",side_effect=AssertionError("Whereabouts do not need memory access")):
                answer=memory.owner_fact_answer(self.app,"mochi-local",q)
                self.assertIn("can't see",answer)
            r=self.ask(q)
            self.assertIn("can't see",r["text"]);self.assertNotIn("Tallinn",r["text"]);self.assertFalse(r["history_retained"])
        self.assertEqual(before,memory.notes(self.app,"mochi-local"))
        self.assertIn("Tallinn",self.ask("Where is my home?")["text"])
        self.assertIn("Tallinn",self.ask("Where do I live?")["text"])
        self.assertIn("can't verify where you were",self.ask("Where was I last week?")["text"])
    def test_full_clause_and_owner_scope(self):
        for q in ('What does "Where am I?" mean?','Where am I and what is a kite?','If I am at home, where am I?','Where is my cousin?',
                  'Where is my home?','Where did I put my notebook?','Where are you?', 'I was in Rome yesterday. Where am I now?'):
            r=memory.owner_fact_question(q)
            self.assertFalse(r and r[0]=='owner_whereabouts',q)
        self.assertIn("authorized",memory.owner_fact_answer(self.app,"guest","Where am I?"))
    def test_learned_hint_cannot_infer_emotion_from_grammar(self):
        for q in ("Why am I late?","How am I supposed to know that?","I am at the station, where am I now?"):
            r=self.ask(q)
            self.assertNotIn("how you are feeling",r["text"])
        # Actual explicitly reported anxiety stays on the established path.
        r=self.ask("I am worried about the interview.")
        self.assertNotEqual(r["text"],talk.UNKNOWN)
        d=self.ask("What does anxious mean?")
        self.assertIn("Princeton WordNet",d["text"])
if __name__=="__main__":
    unittest.main()
