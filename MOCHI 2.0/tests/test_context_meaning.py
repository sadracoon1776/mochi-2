"""Bounded hypothetical context reasoning using existing proof kernel."""
from unittest import TestCase
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mochi.knowledge_confidence import HypotheticalPremise, Justification, hypothetical_snapshot
from mochi_model import offline_reasoning, brain, talk
from mochi.application import MochiApplication
from run import build_runtime

class NoModel:
    def generate(self, **kwargs):
        raise AssertionError("Hypothetical reasoning must stay local and deterministic")

class ContextMeaningTests(TestCase):
    def test_graph_isolates_assumptions_and_conflict(self):
        scope="hypothetical-turn"
        p=HypotheticalPremise("a","A is asserted.")
        rows=(p,p,HypotheticalPremise("not-a","A is denied."),HypotheticalPremise("b","B is asserted."))
        rules=(Justification(scope,"result",("a",)),Justification(scope,"result",("b",)))
        r=hypothetical_snapshot(rows,rules,(("a","not-a"),),("result",))
        self.assertEqual(r.status("result"),"supported")
        self.assertEqual(r.status("a"),"conflict")
        self.assertEqual(len(r.support["result"]),1)
        self.assertTrue(r.support["result"][0][0][0].startswith("assumption:"))
        with self.assertRaises(ValueError):
            hypothetical_snapshot(rows,(Justification("other-scope","x",("a",)),),(),("x",))

    def test_real_entry_point_and_no_memory_write(self):
        cases=[
            ("In the library, the lamp is off. In the hall, the lamp is on. Is the lamp on in the hall?","Yes"),
            ("The latch is open. Is it closed?","No"),
            ("Every caribou is a mammal. Every mammal is an animal. Wren is a caribou. Is Wren an animal?","Yes"),
            ("Every robin is a bird. Every crow is a bird. Tavi is a robin. Tavi is not a robin. Tavi is a crow. Is Tavi a bird?","Yes"),
            ("The lantern needs a bulb and power. It has power but no bulb. Is it ready?","No"),
            ("The stand supports a statue. The shelf supports a vase. In the second relationship, what corresponds to the statue?","vase"),
        ]
        with TemporaryDirectory() as tmp, patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"}):
            app=MochiApplication(build_runtime(Path(tmp)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            old=app.runtime.memory.records_for_agent("mochi-local")
            for i,(question,expected) in enumerate(cases):
                with self.subTest(question=question):
                    r=talk.respond(app,"mochi-local",question,session_id=f"context-meaning-{i}")
                    self.assertEqual(r["reasoning"]["status"],"supported")
                    self.assertTrue(r["text"].startswith(expected))
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),old)

    def test_uncertainty_and_scope(self):
        for text in (
            "In the hall, the gate is closed. Is the gate locked in the hall?",
            "In Turn, the door is open. Is the door open?",
            "The door is closed. The door is open. Is the door closed?",
            "Every fir is a tree. Una is a tree. Is Una a fir?",
            "Every fir is a tree. Una is a fir. Una is not a fir. Is Una a tree?",
            "The kit needs two batteries. It has a battery. Is the kit ready?",
            "The kit needs a battery and a bulb. It has a battery and a bulb. Is the kit ready?",
            "The kit needs a battery and a bulb. It lacks a battery and a bulb. Is the kit ready?",
            "The kit needs a battery and a bulb. It has a battery and a bulb. It lacks a battery. Does the kit meet its stated requirements?",
            "The kit needs a battery. The other kit lacks a battery. Is the kit ready?",
            "The basket contains the bead. The shelf supports the vase. In the second relationship, what corresponds to the basket?",
        ):
            with self.subTest(text=text):
                result=offline_reasoning.solve(text)
                self.assertTrue(result is None or result.status!="supported")
