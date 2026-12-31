"""Private candidate: prove the chain before expressions; preserve ordinary routes."""
import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from mochi_model import brain,offline_reasoning,talk
from mochi.application import MochiApplication
from run import build_runtime

class Fallback:
    def generate(self,**kwargs):return "I don't know that yet."

class ChainExpression(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.app=MochiApplication(build_runtime(Path(self.tmp.name)))
        self.adapter=brain.BrainAdapter(Fallback())
        self.adapter.reference_expression=lambda q,a:brain._reference_expression(self.app,"mochi-local",q,a)
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=self.adapter,
                               consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        self.app.review_context_source=lambda owner,q,h,b:brain.select_review_context(self.app,q,h,b)
        self.env=patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1","MOCHI_REVIEWED_REASONING":"on"});self.env.start();self.addCleanup(self.env.stop)
        talk.STATES.clear()
        self.add("The golden scrolls are stored at the Plum Archive.","root")
        self.add("The Plum Archive is in the Greenvale district.","leaf")

    def add(self,statement,slug):
        self.app.knowledge_ledger.ingest(source_url="https://"+slug+".fixture.example/ref",content=statement)
        n=len(self.app.knowledge_ledger.list_observations())
        self.assertIn("Trusted",talk.respond(self.app,"mochi-local",f"trust source {n}",session_id="test-setup")["text"])
        self.assertIn("Fact saved",talk.respond(self.app,"mochi-local",f"fact from {n} = {statement}",session_id="test-setup")["text"])

    def test_native_two_roots_no_provider_or_memory_write(self):
        q="Which district contains the archive storing the golden scrolls?"
        before=self.app.runtime.memory.records_for_agent("mochi-local")
        fp=self.app.knowledge_confidence.archive_fingerprint()
        with patch.object(brain,"_choose",return_value=(None,"offline")),patch.object(brain,"ask",side_effect=AssertionError("provider not allowed")):
            out=talk.respond(self.app,"mochi-local",q,session_id="test-native")["text"]
        self.assertIn("Greenvale",out);self.assertIn("root.fixture",out);self.assertIn("leaf.fixture",out)
        counters=self.app.runtime.telemetry.performance_snapshot("mochi-local")
        self.assertEqual(counters["reference_chain_supported"],1)
        self.assertEqual(counters["reference_expression_native"],1)
        self.assertEqual(counters["reference_expression_accepted"],0)
        self.assertEqual(before,self.app.runtime.memory.records_for_agent("mochi-local"))
        self.assertEqual(fp,self.app.knowledge_confidence.archive_fingerprint())
        p=offline_reasoning.reviewed_chain(self.app,"mochi-local",q)
        self.assertEqual(p.basis_size,2)

    def test_selected_local_model_receives_only_value_and_wrong_output_rejected(self):
        q="Which district contains the archive storing the golden scrolls?"
        with patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"0"}),patch.object(brain,"_choose",return_value=("fixture-local",None)),patch.object(brain,"ask",return_value="The district is Greenvale, on Mars.") as ask:
            out=talk.respond(self.app,"mochi-local",q,session_id="test-provider")["text"]
        self.assertIn("greenvale",out.casefold());self.assertNotIn("Mars",out)
        ask.assert_called_once()
        self.assertNotIn("golden scrolls",str(ask.call_args));self.assertNotIn("fixture.example",str(ask.call_args))
        self.assertEqual(ask.call_args.kwargs["max_tokens"],64)

    def test_exact_expression_and_native_foreground_gate(self):
        self.assertTrue(brain._reference_phrase("My reviewed references indicate the district is Greenvale.","district","greenvale"))
        self.assertFalse(brain._reference_phrase("The district is greenvale, in a palace.","district","greenvale"))
        with brain.provider_turn(native_only=True),patch.object(brain,"_choose",side_effect=AssertionError("native foreground")):
            out=brain._reference_expression(self.app,"mochi-local","Which district contains the archive storing the golden scrolls?",self.adapter)
        self.assertIn("greenvale",out.casefold())

    def test_conflict_outside_positive_grammar_stops_before_provider(self):
        self.add("The golden scrolls are not stored at the Plum Archive.","negative")
        with patch.object(brain,"ask",side_effect=AssertionError("conflicted")):
            out=talk.respond(self.app,"mochi-local","Which district contains the archive storing the golden scrolls?",session_id="test-conflict")["text"]
        self.assertIn("competing values",out);self.assertNotIn("Greenvale",out)

    def test_source_revision_changes_during_expression(self):
        def mutate(*args,**kwargs):
            self.app.knowledge_ledger.ingest(source_url="https://leaf.fixture.example/ref",content="The Plum Archive is in the Silvervale district.")
            return "My reviewed references indicate the district is Greenvale."
        with patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"0"}),patch.object(brain,"_choose",return_value=("fixture-local",None)),patch.object(brain,"ask",side_effect=mutate):
            out=brain._reference_expression(self.app,"mochi-local","Which district contains the archive storing the golden scrolls?",self.adapter)
        self.assertIn("changed",out);self.assertNotIn("Greenvale",out)

    def test_foreign_owner_or_non_chain_unaffected(self):
        q="Which district contains the archive storing the golden scrolls?"
        self.assertIsNone(offline_reasoning.reviewed_chain(self.app,"foreign",q))
        self.assertIsNone(offline_reasoning.reviewed_chain(self.app,"mochi-local","What is 15% of 80?"))
        with patch.dict(os.environ,{"MOCHI_REVIEWED_REASONING":"off"}):
            self.assertIsNone(offline_reasoning.reviewed_chain(self.app,"mochi-local",q))

class PoeticCheck(unittest.TestCase):
    def test_demand_scoped_dictionary_same_pronunciation_without_full_cache(self):
        from mochi_model import formant
        from random import Random
        formant.lexicon.cache_clear()
        formant._pronunciation_index.cache_clear()
        words={"quiet","snow","whispers","secrets","unknownfixtureword","sepulture","stilted"}
        subset=formant.pronunciation_subset(words)
        self.assertEqual(formant.lexicon.cache_info().currsize,0)
        self.assertNotIn("unknownfixtureword",subset)
        raw,offsets=formant._pronunciation_index()
        self.assertEqual(offsets.typecode,"I")
        self.assertLess(len(raw)+len(offsets)*offsets.itemsize,5*1024*1024)
        expected={w:formant.lexicon()[w] for w in words if w in formant.lexicon()}
        self.assertEqual(subset,expected)
        self.assertEqual(formant._pronunciation_index.cache_info().currsize,0)
        # Independent fixed sample; compare exact phones rather than just syllables.
        full=formant.lexicon()
        sample=[w for w in Random(972).sample(list(full),2000) if __import__("re").fullmatch(r"[a-z]+(?:'[a-z]+)?",w)]
        expected={w:full[w] for w in sample}
        formant.lexicon.cache_clear()
        observed={}
        for i in range(0,len(sample),512):
            observed.update(formant.pronunciation_subset(sample[i:i+512]))
        self.assertEqual(observed,expected)
        self.assertEqual(formant.lexicon.cache_info().currsize,0)

    def test_syllables_and_rhymes(self):
        self.assertFalse(brain.check_poetic_form("In the quiet pond\nSnow whispers secrets\nSilent still serene",("haiku",3))[0])
        self.assertTrue(brain.check_poetic_form("In the quiet pond\nSoft snow whispers its secrets\nSilent still serene",("haiku",3))[0])
        self.assertTrue(brain.check_poetic_form("A quiet bird rests on the bough.\nThe wind is gentle here and now.\nNo footprints mark the silver snow.\nThe river hums a song below.",("aabb",4))[0])
        self.assertFalse(brain.check_poetic_form("A quiet bird rests on the bough.\nThe wind is gentle here and now.\nNo footprints mark the silver snow.\nThe river hums a song today.",("aabb",4))[0])
        self.assertIsNone(brain.check_poetic_form("In the quiet pond\nGlorpnork whispers its secrets\nSilent still serene",("haiku",3))[0])
        self.assertFalse(brain.check_poetic_form("The moon rises with light.\nThe owl takes silent flight.\nA star is burning bright.\nThe fox waits through the night.",("aabb",4))[0])
        self.assertIsNone(brain.poetic_form("a historical book about haiku"))
        self.assertEqual(brain.writing_demand("Write a haiku about a pond.")["verse_form"],("haiku",3))
        self.assertIsNone(brain.writing_demand("Write a Japanese haiku about a pond."))
        self.assertIsNone(brain.writing_demand("Write a haiku about a pond, in Japanese."))
        self.assertEqual(brain.poetic_form("a fox, English haiku, 5-7-5"),("haiku",3))

    def test_form_assessment_no_unproductive_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=MochiApplication(build_runtime(Path(tmp)))
            draft="In the quiet pond\nSnow whispers secrets\nSilent still serene"
            demand=brain.writing_demand("Write a poem about snow on a pond, in English haiku form, 5-7-5 syllables.")
            with patch.object(brain,"draft_with_selected_writer",return_value=draft),patch.object(brain,"ask",side_effect=AssertionError("unproductive retry")):
                rt=brain.compose_draft(app,"mochi-local",demand)
            self.assertEqual(rt["form"]["status"],"not_met");self.assertEqual(rt["text"],draft)
            self.assertIn("5–5–5",rt["form"]["detail"])
            good="In the quiet pond\nSoft snow whispers its secrets\nSilent still serene"
            with patch.object(brain,"draft_with_selected_writer",return_value=good),patch.object(brain,"ask",side_effect=AssertionError("extra provider call")):
                rt=brain.compose_draft(app,"mochi-local",demand)
            self.assertEqual(rt["form"]["status"],"checked")
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),[])

    def test_offline_haiku_count_command_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=MochiApplication(build_runtime(Path(tmp)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(Fallback()),
                               consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            with patch.object(brain,"ask",side_effect=AssertionError("offline meter")):
                result=talk.respond(app,"mochi-local","Check haiku: In the quiet pond\nSnow whispers secrets\nSilent still serene",session_id="haiku-count")
            self.assertIn("5–5–5",result["text"])
            self.assertEqual(result["writing"]["form"]["status"],"not_met")
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),[])


if __name__=="__main__":unittest.main()
