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

class OwnerRecallWrapperTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        p=patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"});p.start();self.addCleanup(p.stop)
        self.start();self.addCleanup(talk.STATES.clear)
    def start(self):
        talk.STATES.clear()
        self.app=MochiApplication(build_runtime(Path(self.tmp.name)))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoAnswer()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
    def ask(self,q):
        return talk.respond(self.app,"mochi-local",q,session_id="recall-wrapper-test")
    def notes(self):
        return memory.notes(self.app,"mochi-local")
    def test_reuse_owner_slots_without_writes(self):
        for q in ("My name is Ines.","My favorite flower is violet.","My cousin Elara lives in Dover.","I own a clarinet.","I have two dogs, Bolt and Fennel.","I live in Galway.","Remember: I keep my scarf in the wardrobe."):
            self.ask(q)
        self.start()
        before=self.notes()
        for q,expected in (("Could you remind me what my name is?","Ines"),("I wonder what my favorite flower is.","violet"),
            ("Please remind me where my cousin Elara lives.","Dover"),("Would you tell me whether I own a clarinet?","clarinet"),
            ("Do you remember what my dogs are called?","Bolt"),("Could you tell me where I live?","Galway"),
            ("I was wondering where I keep my scarf.","wardrobe")):
            self.assertIn(expected,self.ask(q)["text"],q)
            self.assertEqual(before,self.notes())
        self.ask("Actually, my favorite flower is orchid.")
        r=self.ask("Hey, can you remind me what my favorite flower is?")
        self.assertIn("orchid",r["text"]);self.assertNotIn("violet",r["text"])
    def test_preference_declaration_vs_qualified_or_quoted(self):
        for q in ("I particularly like mint tea.","I am fond of origami.","I really enjoy sourdough."):
            self.ask(q)
        before=self.notes();self.assertEqual(len(before),3)
        r=self.ask("Could you remind me what kind of tea I like?")
        self.assertIn("mint tea",r["text"])
        for q in ("I really like mint tea on weekends.","I quite enjoy knitting tonight.","I am fond of art in a story.","I particularly like you.","If I really like music, what then?","She said I really enjoy sourdough."):
            self.ask(q);self.assertEqual(before,self.notes(),q)
    def test_no_wrapping_past_negation_or_unrelated(self):
        for q in ('Can you tell me what my favorite flower was?','Could you tell me what my favorite flower is not?',
                  'Can you tell me whether I do not own a clarinet?','Please tell me what my favorite flower is and save it.',
                  'She said "Would you remind me what my name is?"','I wonder what the capital of France is.',
                  'I wonder what your name is.','Can you tell me if my cousin lives in Dover?'):
            self.assertIsNone(memory.owner_recall_surface(q),q)
if __name__=="__main__":
    unittest.main()
