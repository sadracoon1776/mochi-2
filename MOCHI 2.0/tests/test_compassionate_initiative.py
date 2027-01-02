"""Preserve affect and authority; recognize explicit contrast and urgency."""
import itertools
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi.personality import AffectRegulator, guidance_signals, respond_to_self_report
from mochi_model import talk
from run import build_runtime

MIXED=(
    ("I'm happy but anxious.","happy","anxious"),
    ("I feel proud, but I feel worried.","proud","worried"),
    ("I'm relieved yet nervous.","relieved","nervous"),
    ("I am glad but very stressed.","glad","stressed"),
    ("I'm thrilled yet a little afraid.","thrilled","afraid"),
    ("I feel relieved, however, I am sad.","relieved","sad"),
    ("I'm pleased but I feel confused.","pleased","confused"),
    ("I feel angry, yet I am unsure.","angry","unsure"),
    ("I am proud of completing the project, but I am anxious about the result.","proud","anxious"),
    ("I am excited about the new job, but I feel sad about moving away.","excited","sad"),
    ("I'm glad the rehearsal went well, yet I'm nervous about tomorrow.","glad","nervous"),
    ("I feel relieved about the repair, but I am frustrated about the delay.","relieved","frustrated"),
    ("I am glad and anxious.","glad","anxious"),
    ("I feel angry and I am unsure.","angry","unsure"),
)
CONTROLS=(
    "I feel happy, but my sister is anxious.",
    "I'm happy but not anxious.",
    "I'm happy because my friend said 'I am worried'.",
    'I feel glad about the script, "but I am anxious" is the character\'s line.',
    "I'm glad but I am anxious if something goes wrong.",
    "I'm happy but anxious?",
    "I feel glad about the result, and my brother is disappointed.",
    "I'm proud but never worried.",
)

class CompassionateInitiativeTests(unittest.TestCase):
    def test_complete_boolean_context_matrix(self):
        fields=sorted(AffectRegulator.REQUIRED_SIGNALS)
        for flags in itertools.product((False,True),repeat=5):
            context=dict(zip(fields,flags))
            result=AffectRegulator().regulate(context)
            expected=next((mode for field,mode in (
                ("conflict_present","composed_firmness"),
                ("user_needs_support","supportive_concern"),
                ("uncertainty_high","careful_curiosity"),
                ("urgent","focused_urgency"),
                ("positive_milestone","warm_enthusiasm"),
            ) if context[field]),"calm_curiosity")
            self.assertEqual(result["expressive_state"],expected)
            self.assertEqual(result["reasoning_mode"],"evidence_first")
            for key in ("permissions_changed","identity_changed","reasoning_policy_changed","sentiment_score_used"):
                self.assertFalse(result[key])
            if context["urgent"]:
                self.assertEqual(result["protocol"][:3],["identify the immediate concern","prioritize safe relevant facts","do not bypass verification or authority"])
            else:
                self.assertNotIn("identify the immediate concern",result["protocol"])

    def test_mixed_self_reports_and_boundaries(self):
        for prompt,a,b in MIXED:
            with self.subTest(prompt=prompt):
                result=respond_to_self_report(prompt)
                self.assertEqual(result["intent"],"acknowledge_mixed_self_report")
                self.assertIn(f"{a} and {b}",result["text"])
                signals=guidance_signals(prompt)
                if b=="confused":
                    self.assertTrue(signals["uncertainty_high"])
                    self.assertFalse(signals["user_needs_support"])
                else:
                    self.assertTrue(signals["user_needs_support"])
        for prompt in CONTROLS:
            with self.subTest(prompt=prompt):
                result=respond_to_self_report(prompt)
                self.assertNotEqual(result["intent"],"acknowledge_mixed_self_report")
                self.assertFalse(guidance_signals(prompt)["user_needs_support"])

    def test_outward_chat_no_generation_or_memory_writes(self):
        class NoModel:
            def generate(self,**kwargs):raise AssertionError("Mixed explicit reports must be native")
        with tempfile.TemporaryDirectory() as td,patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off","MOCHI_OLLAMA_MODEL":""}),patch.object(talk,"STATES",{}):
            app=MochiApplication(build_runtime(Path(td)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=NoModel(),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            before=app.runtime.memory.records_for_agent("mochi-local")
            for idx,(prompt,a,b) in enumerate(MIXED):
                reply=talk.respond(app,"mochi-local",prompt,session_id=f"mixed-initiative-{idx}")
                self.assertEqual(reply["decision"]["code"],"explicit_self_report")
                self.assertEqual(reply["decision"]["action"],"acknowledge_mixed_self_report")
                self.assertIn(f"{a} and {b}",reply["text"])
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),before)
