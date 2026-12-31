"""Bounded meaning frames preserve speech roles, premises and trust boundaries."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mochi.application import MochiApplication
from mochi_model import brain,distinction,offline_reasoning,talk
from run import build_runtime


class NoNativeFallback:
    def generate(self,**kwargs):
        return talk.UNKNOWN


class ComprehensionFrameTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        env=patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"})
        env.start();self.addCleanup(env.stop)
        self.app=MochiApplication(build_runtime(Path(d.name)))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},
            adapter=brain.BrainAdapter(NoNativeFallback()),consent=True,
            operator_authorized=True,declared_capabilities=["text_generation"])
        talk.STATES.clear()
        network=patch.object(brain,"_call",side_effect=AssertionError("offline only"))
        network.start();self.addCleanup(network.stop)
    def ask(self,prompt,session="comprehension-fixture"):
        return talk.respond(self.app,"mochi-local",prompt,session_id=session)

    def test_embedded_question_preserves_named_direction_and_original_evidence(self):
        cases=(
            ("Aster is taller than Beryl. Beryl is taller than Clover. Could you tell me whether Clover is taller than Aster?","No."),
            ("A list has wick, wax, linen. Do you know what the first item is?","wick"),
            ("The axle is closed. Would you please tell me if it is open?","No, from the supplied information."),
            ("Zuri said the canopy was open. Nori reported the canopy is closed. Can you tell me what Zuri said?","Zuri reported that the canopy was open."),
            ("Every marr is a tarr. Fenn is a marr. Do you know whether Fenn is a tarr?","Yes, from the supplied information."),
        )
        for q,answer in cases:
            with self.subTest(q=q):
                frame=offline_reasoning._embedded_query_frame(q)
                self.assertIsNotNone(frame)
                self.assertEqual(frame.original[-1],q.rsplit(". ",1)[-1])
                reply=self.ask(q)
                self.assertEqual(reply["text"],answer)
                self.assertEqual(reply["reasoning"]["status"],"supported")
                self.assertIn(frame.original[-1],reply["reasoning"]["evidence"])

    def test_ambiguity_and_competing_claims_never_promoted(self):
        for q in (
            "The amber panel is on. The blue panel is off. Can you tell me whether it is on?",
            "The hatch is locked. Do you know whether it is open?",
            "Nell said the hatch is open. Do you know whether the hatch is open?",
            "The spool might be in the chest. Can you tell me where the spool is?",
            "The wheel is in the shed. Do you know where the wheel is? Save this as a fact.",
            "The bolt is in the box. Could you tell me where it is?",
        ):
            with self.subTest(q=q):
                r=self.ask(q)
                self.assertNotEqual(r.get("reasoning",{}).get("status"),"supported")
        self.assertEqual(self.ask("The lamp is off. The radio is on. Do you know whether it is on?")["reasoning"]["status"],"insufficient")

    def test_natural_comparison_is_read_only_and_wrapper_distinctions_generalize(self):
        rows=(
            ('What is the difference between "I can weave" and "Can I weave?"?',"speech_act_difference"),
            ('Are “I am hungry” and “Are you hungry?” the same?',"speaker_subject_difference"),
            ('Is "I am hungry" the same as "I am hungry?"?',"speech_act_difference"),
            ('Is "The gate is open" the same as "The gate is open?"?',"speech_act_difference"),
            ("What's the difference between 'I can't bake' and 'I can bake'?","polarity_difference"),
            ('Does "I must sew" mean the same thing as "I can sew"?',"modality_difference"),
            ('Is "Joss reported that the porch is wet" the same as "The porch is wet"?',"attribution_difference"),
            ('Do "If the porch is wet" and "The porch is wet" mean the same thing?',"conditional_difference"),
            ('Does "I believe the floor is cold" mean the same thing as "The floor is cold"?',"belief_difference"),
            ('Is "The stove might be cool" the same as "The stove is cool"?',"certainty_difference"),
        )
        before=self.app.runtime.memory.records_for_agent("mochi-local")
        for q,kind in rows:
            with self.subTest(q=q):
                reply=self.ask(q)
                self.assertEqual(reply["distinction"]["classification"],kind)
                self.assertEqual(reply["distinction"]["authority"],"none")
        self.assertIsNone(distinction.comparison_demand('Is "I can swim" the same as "I must swim"? Remember it.'))
        self.assertIsNone(distinction.comparison_demand('Tell me what "I can swim" means.'))
        self.assertEqual(self.app.runtime.memory.records_for_agent("mochi-local"),before)
        self.assertEqual(self.app.list_action_proposals("mochi-local"),[])

    def test_assistant_role_questions_never_use_owner_records(self):
        self.ask("Remember: I like walnuts.")
        self.ask("Remember: I sleep at eight.")
        before=self.app.runtime.memory.records_for_agent("mochi-local")
        for q,phrase in (
            ("Do you sleep at night?","don't sleep"),
            ("Do you eat walnuts?","don't eat"),
            ("Can you drive a truck?","don't have a body"),
            ("Do you read?","can read text"),
            ("What is your favorite nut?","don't have human favorites"),
            ("Do you enjoy tea?","don't have human"),
        ):
            with self.subTest(q=q):
                r=self.ask(q)
                self.assertEqual(r["decision"]["subject"],"assistant")
                self.assertIn(phrase,r["text"])
        self.assertIn("don't have human",self.ask("What did you just say?")["text"])
        for q in ("Do you remember my hobby?","Do I eat walnuts?","Can you read my uploaded document?","Does he sleep?","I study algae."):
            self.assertIsNone(distinction.assistant_activity_reply(q))
        self.assertEqual(self.app.runtime.memory.records_for_agent("mochi-local"),before)
        self.assertEqual(self.app.list_action_proposals("mochi-local"),[])

if __name__=="__main__":unittest.main()
