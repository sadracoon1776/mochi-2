"""Scoped owner report changes and crash recovery without losing history."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from mochi import core, claim_exchange
from mochi_model import memory

class AtomicPetRevisionTests(unittest.TestCase):
    def test_interrupted_revision_and_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"memory.json"
            store=core.MemoryStore(path)
            other=store.remember("My dog is yellow",category="note",agent_id="other")
            old=store.remember("My dog is white",category="note",agent_id="mochi-local")
            original=path.read_bytes()
            code="""import os,sys
from pathlib import Path
from mochi.core import MemoryStore
real=os.fsync
def abort(fd):
    real(fd)
    os._exit(23)
os.fsync=abort
MemoryStore(Path(sys.argv[1])).remember("My dog is black", category="note",agent_id="mochi-local",supersede_ids=[sys.argv[2]])
"""
            for _ in range(30):
                p=subprocess.run([sys.executable,"-c",code,str(path),old["memory_id"]],timeout=10)
                self.assertEqual(p.returncode,23)
                self.assertEqual(path.read_bytes(),original)
                self.assertEqual(len(list(Path(d).glob("*.stage"))),1)
            current=store.remember("My dog is black",category="note",agent_id="mochi-local",supersede_ids=[old["memory_id"]])
            self.assertFalse((Path(d)/core._ATOMIC_STAGE).exists())
            data=core.MemoryStore(path).records_for_agent("mochi-local")
            self.assertEqual([(r["content"],r["category"]) for r in data],[("My dog is white","superseded"),("My dog is black","note")])
            self.assertEqual(current["replaces_ids"],[old["memory_id"]])
            self.assertEqual(store.records_for_agent("other"),[other])
            with self.assertRaises(KeyError):
                store.remember("My dog is green",category="note",agent_id="mochi-local",supersede_ids=[other["memory_id"]])

    def test_household_journal_is_scoped_and_preserves_old_values(self):
        a=claim_exchange.household_color("The dog is white.")
        b=claim_exchange.household_color("Actually, the dog is black.")
        draft=claim_exchange.transition(claim_exchange.empty(),None,"latest-household-report",a)
        updated=claim_exchange.transition(draft,None,"latest-household-report",b)
        self.assertEqual(claim_exchange.active_values(draft["topics"][0]),{"white"})
        self.assertEqual(claim_exchange.active_values(updated["topics"][0]),{"black"})
        self.assertEqual(updated["topics"][0]["events"],[["asserted","white"],["retracted","white"],["asserted","black"]])
        self.assertIsNone(claim_exchange.household_color("Bananas are orange."))
        self.assertIsNone(claim_exchange.household_color("Is the dog black?"))
        self.assertIsNone(claim_exchange.household_color("The dog is Black."))
        self.assertIsNone(memory.pet_color("My dog is Orange."))
        self.assertTrue(memory.ambiguous_pet_color(["I have two dogs, Rex and Spot"],"dog",""))
        self.assertFalse(memory.ambiguous_pet_color(["I have two dogs, Rex and Spot"],"dog","rex"))

class AtomicPetHTTPTests(unittest.TestCase):
    def test_reports_do_not_override_reviewed_source_or_generic_claim(self):
        import test_reviewed_chat_reasoning as fixture
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.admit("The dog is white.","https://fixture.example/color")
        fingerprint=h.app.knowledge_confidence.archive_fingerprint()
        self.assertEqual(h.ask("What color is the dog?")["reasoning"]["relation_values"],["white"])
        h.ask("Claim: the dog is brown.")
        self.assertEqual(h.ask("What color is the dog?")["claim_review"]["active_unverified"],["brown"])
        reply=h.ask("The dog is black.")
        self.assertIn("latest report",reply["text"])
        self.assertIn("black",h.ask("What color is the dog?")["text"])
        self.assertEqual(h.ask("According to my reviewed sources, what color is the dog?")["claim_review"]["reference_values"],["white"])
        self.assertEqual(h.app.knowledge_confidence.archive_fingerprint(),fingerprint)


if __name__=="__main__":unittest.main()
