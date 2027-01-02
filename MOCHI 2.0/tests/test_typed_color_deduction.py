"""Fresh matched color-property deck, including actual outward local chat."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, offline_reasoning, talk
from run import build_runtime

COLORS = "blue violet turquoise beige indigo lavender crimson amber navy olive lime coral".split()
NONCOLORS = "loud tall circular square mammal edible fast heavy wooden warm hollow fragile not true false invisible metal clock book running".split()
TEMPLATES = (
    "If every vorn is {} and this is a vorn, what color is it?",
    "If each drov is {} and this is a drov, what colour is it?",
)

def deck():
    for properties, expected in ((COLORS, "supported"), (NONCOLORS, "insufficient")):
        for value in properties:
            for template in TEMPLATES:
                yield template.format(value), expected, value if expected=="supported" else ""

def ambiguous_deck():
    for word,article in (("orange","an"),("peach","a"),("plum","a"),("lime","a"),("olive","an")):
        for given, category, status in (
            (word,"color","supported"),(article+" "+word,"color","insufficient"),
            (word,"fruit","insufficient"),(article+" "+word,"fruit","supported"),
            (word,"shape","insufficient"),
        ):
            yield f"If each vorn is {given} and this is a vorn, what {category} is it?",status,word if status=="supported" else ""
    yield "If every vorn is square and this is a vorn, what shape is it?","supported","square"
    yield "If every vorn is a mammal and this is a vorn, what fruit is it?","insufficient",""
    yield "If every vorn is a banana and this is a vorn, what color is it?","insufficient",""
    yield "If every vorn is a banana and this is a vorn, what fruit is it?","supported","banana"

class TypedColorTests(unittest.TestCase):
    def test_matched_typed_properties(self):
        for prompt, status, answer in (*deck(), *ambiguous_deck()):
            with self.subTest(prompt=prompt):
                proof=offline_reasoning.solve(prompt)
                self.assertEqual((proof.operation,proof.status,proof.answer),("deduction",status,answer))
                self.assertTrue(proof.evidence)
        # An unknown symbolic property is not declared a color by the premise.
        for prompt in (
            "If every vrim is zork and this is a vrim, what color is it?",
            "If every vrim is yellow and this is a glim, what color is it?",
        ):
            self.assertEqual(offline_reasoning.solve(prompt).status,"insufficient")
        self.assertEqual(offline_reasoning.solve("Each vrim is turquoise. Nia is a vrim. What color is Nia?").answer,"turquoise")
        self.assertEqual(offline_reasoning.solve("Each vrim is square. Nia is a vrim. What shape is Nia?").answer,"square")

    def test_outward_chat_no_provider_or_memory_writes(self):
        class NoModel:
            def generate(self,**kwargs):
                raise AssertionError("Typed deduction must not call a model")
        with tempfile.TemporaryDirectory() as td, patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_OLLAMA_MODEL":""}):
            app=MochiApplication(build_runtime(Path(td)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            talk.STATES.clear()
            self.addCleanup(talk.STATES.clear)
            before=app.runtime.memory.records_for_agent("mochi-local")
            for idx,(prompt,status,answer) in enumerate((*deck(), *ambiguous_deck())):
                with self.subTest(prompt=prompt):
                    proof=offline_reasoning.solve(prompt)
                    reply=talk.respond(app,"mochi-local",prompt,session_id=f"typed-property-{idx}")
                    self.assertEqual(reply["text"],proof.render())
                    self.assertEqual(reply["reasoning"]["status"],status)
                    self.assertEqual(reply["reasoning"]["source"],"local_deterministic")
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),before)
