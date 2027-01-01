import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mochi.application import MochiApplication
from mochi_model import brain,memory,talk
from mochi.personality import contextual_positive_reply
from run import build_runtime

class NoAnswer:
    def generate(self,**kwargs):
        return talk.UNKNOWN

class BareIntroductionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        env=patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"})
        env.start();self.addCleanup(env.stop)
        self.addCleanup(talk.STATES.clear)
        self.start()
    def start(self):
        talk.STATES.clear()
        self.app=MochiApplication(build_runtime(Path(self.tmp.name)))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoAnswer()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
    def ask(self,q,sid="intro-fixture"):
        return talk.respond(self.app,"mochi-local",q,session_id=sid)
    def notes(self):
        return memory.notes(self.app,"mochi-local")
    def test_name_report_and_restart(self):
        with patch.object(brain,"_call",side_effect=AssertionError("No provider")):
            self.assertIn("George",self.ask("i am george")["text"])
            self.start()
            self.assertIn("George",self.ask("Who am I?")["text"])
            self.assertEqual([r["content"] for r in self.notes()],["my name is George"])
            r=self.ask("I'm Louis")
            self.assertIn("memory_conflict",r)
            self.assertEqual(len(self.notes()),1)
    def test_ambiguous_statuses_do_not_save(self):
        for q in ("I am tired","I am ready","I am a nurse","I am nurse","I am Hope","I am Vancouver","I am zqzxvv","I am Alice","She said I am George","Pretend I am George","If I am George, then what?"):
            self.ask(q)
            self.assertEqual(self.notes(),[],q)
    def test_roleplay_latch_and_explicit_name(self):
        self.ask("Let's roleplay a character.")
        for q in ("I am George","I am George"):
            self.assertIn("haven't saved",self.ask(q)["text"])
            self.assertEqual(self.notes(),[])
        self.ask("My name is Soraya.")
        self.assertIn("Soraya",self.ask("Who am I?")["text"])
    def test_positive_reply_only_with_context_and_single_clarification(self):
        self.assertIsNone(contextual_positive_reply("wonderful","Define wonderful?"))
        self.assertIsNone(contextual_positive_reply("What does great mean?","How are you?"))
        # Bind to observed assistant wellbeing prompt, not an arbitrary
        # user assertion or fabricated previous turn.
        with patch.object(self.app,"last_public_exchange",return_value=("how are you","All good here. How are you?")):
            self.assertIn("glad",self.ask("wonderful")["text"])
        with patch.object(self.app,"last_public_exchange",return_value=None):
            self.assertIn("glad",self.ask("i am saying wonderful")["text"])
            self.assertNotIn("glad",self.ask("wonderful")["text"])
        self.assertEqual(self.notes(),[])

if __name__=="__main__":
    unittest.main()
