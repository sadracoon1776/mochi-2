"""Explicit owner facts reuse the ordinary consent, conflict and lineage gates."""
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


class OwnerFactTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.addCleanup(talk.STATES.clear)
        env=patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"})
        env.start();self.addCleanup(env.stop)
        provider=patch.object(brain,"_call",side_effect=AssertionError("No remote provider"))
        provider.start();self.addCleanup(provider.stop)
        self.open()

    def open(self):
        talk.STATES.clear()
        self.app=MochiApplication(build_runtime(self.root))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoAnswer()),
                               consent=True,operator_authorized=True,declared_capabilities=["text_generation"])

    def ask(self,q):
        return talk.respond(self.app,"mochi-local",q,session_id="explicit-owner-fixture")

    def rows(self):
        return self.app.runtime.memory.records_for_agent("mochi-local")

    def test_owner_role_and_residence_disambiguated_and_restart(self):
        for wording in ("I have a nephew named Bram.", "Bram is my cousin.", "My nephew Bram resides in Exeter.",
                        "My cousin Bram lives in Oxford."):
            self.ask(wording)
        records=self.rows()
        r=self.ask("How is Bram related to me?")
        self.assertIn("Which person",r["text"])
        self.assertFalse(r["history_retained"])
        self.assertEqual(records,self.rows())
        self.open()
        self.assertIn("Exeter",self.ask("Where does my nephew Bram reside?")["text"])
        self.assertIn("Oxford",self.ask("Which city does my cousin Bram live in?")["text"])
        self.assertNotIn("Oxford",self.ask("Where does my nephew Bram live?")["text"])
        self.assertIn("don't have",self.ask("Where does my brother Bram live?")["text"])
        self.assertEqual(records,self.rows())

    def test_owned_location_and_prior_distinctions(self):
        self.ask("I own a clock.")
        self.ask("I used to own a lantern.")
        self.assertIn("own the clock",self.ask("Do I own a clock?")["text"])
        self.assertIn("location",self.ask("Where is my clock?")["text"])
        self.assertIn("don't have",self.ask("Do I own a lantern?")["text"])
        self.assertIn("used to own",self.ask("Did I own a lantern?")["text"])
        self.ask("Remember: I keep my clock on the mantel.")
        self.assertIn("mantel",self.ask("Where is my clock?")["text"])
        self.ask("I no longer own a clock.")
        before=self.rows()
        self.assertIn("do not own",self.ask("Do I still own a clock?")["text"])
        old=self.ask("Did I own a clock?")["text"]
        self.assertIn("superseded",old)
        self.assertIn("does not establish",old)
        self.assertEqual(before,self.rows())
        self.open()
        self.assertIn("do not own",self.ask("Do I own a clock?")["text"])
        self.assertEqual(before,self.rows())

    def test_conflict_confirmation_preserves_old_notes(self):
        self.ask("The easel belongs to me.")
        r=self.ask("I do not own an easel.")
        self.assertIn("memory_conflict",r)
        token=r["memory_conflict"]["code"]
        active=memory.notes(self.app,"mochi-local")
        self.assertEqual([x["content"] for x in active],["The easel belongs to me"])
        self.ask(f"Memory conflict {token} no")
        self.assertEqual([x["content"] for x in memory.notes(self.app,"mochi-local")],["I do not own an easel"])
        self.assertIn("do not own",self.ask("Do I own an easel?")["text"])
        self.assertTrue(any(r["category"]=="superseded" and r["content"]=="The easel belongs to me" for r in self.rows()))

    def test_no_false_saves_and_sensitive_gate(self):
        for wording in ("I have a borrowed flute.", "If I own a flute, could I sell it?", "Suppose I own a farm.",
                        "She said I own a cello.", "I own a violin in a story.", "I own up to that error.",
                        "Someone is my uncle.", "I have a niece named Faye in my novel.",
                        "My aunt Faye might reside in Dover.", "My password is fake-value."):
            self.ask(wording)
            self.assertEqual(memory.notes(self.app,"mochi-local"),[],wording)
        self.assertIn("haven't saved",self.ask("I own a bank account.")["text"])
        self.assertEqual(memory.notes(self.app,"mochi-local"),[])
        self.ask("no")
        self.assertEqual(memory.notes(self.app,"mochi-local"),[])

    def test_owner_only_read_and_no_inference_from_storage(self):
        self.ask("Remember: I keep my sewing machine in the attic.")
        self.assertIn("don't have",self.ask("Do I own a sewing machine?")["text"])
        self.assertIn("authorized",memory.owner_fact_answer(self.app,"guest","Do I own a sewing machine?"))
        with patch.object(self.app.runtime,"consent_ledger",object()):
            self.assertIn("authorized",memory.owner_fact_answer(self.app,"mochi-local","Do I own a sewing machine?"))

if __name__=="__main__":
    unittest.main()
