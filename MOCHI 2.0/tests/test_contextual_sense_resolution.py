"""Bounded WordNet context checks and injected local provider protocol tests."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, dictionary, panel, talk
from run import build_runtime

class ContextualSenseTests(unittest.TestCase):
    def test_expansion_is_proposal_only(self):
        for word,sentence in (
            ("seal","The seal swam beneath the ice."),
            ("base","A base was established near the mountain."),
            ("bank","I deposited a check at the bank."),
            ("crane","The crane waded in the marsh on its long legs."),
        ):
            native=dictionary.contextual_senses(word,sentence)
            assisted=dictionary.contextual_senses(word,sentence,include_candidates=True)
            self.assertEqual(native,{k:v for k,v in assisted.items() if k!="candidates"})
            if native["status"]=="likely":
                self.assertNotIn("candidates",assisted)
        result=dictionary.contextual_senses("seal","The seal swam beneath the ice.",include_candidates=True)
        self.assertEqual(result["status"],"uncertain")
        self.assertEqual(len(dictionary.lookup("seal")),8)
        self.assertFalse(any("marine mammals" in row["definition"] for row in dictionary.lookup("seal")))
        self.assertTrue(any("marine mammals" in row["definition"] for row in result["candidates"]))
        self.assertNotIn("candidates",dictionary.contextual_senses("seal","The seal swam beneath the ice."))
        with self.assertRaises(ValueError):dictionary.lookup("bank",limit=9)

    def test_selected_local_suggestion_bounded_and_not_proof(self):
        class NoModel:
            def generate(self,**kwargs):raise AssertionError("No tiny model")
        with tempfile.TemporaryDirectory() as td, patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"1","MOCHI_BRAIN":"ollama","MOCHI_OLLAMA_MODEL":"qwen-test"}), patch.object(talk,"STATES",{}):
            app=MochiApplication(build_runtime(Path(td)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            before=app.runtime.memory.records_for_agent("mochi-local")
            prompt="Sense: seal | The seal swam beneath the ice."
            calls=[]
            def provider(path,body=None,timeout=2):
                calls.append((path,body))
                if path=="/api/tags":return {"models":[{"name":"qwen-test","size":123}]}
                self.assertEqual(path,"/api/chat")
                self.assertEqual(body["options"]["num_predict"],32)
                self.assertEqual(body["keep_alive"],"30s")
                self.assertEqual(len(body["messages"]),2)
                data=json.loads(body["messages"][1]["content"])
                self.assertEqual(set(data),{"term","sentence","candidates"})
                self.assertEqual(data["term"],"seal")
                self.assertEqual(data["sentence"],"The seal swam beneath the ice.")
                pick=next(row["id"] for row in data["candidates"] if "marine mammals" in row["definition"])
                return {"done_reason":"stop","message":{"content":json.dumps({"candidate":pick})}}
            with patch.object(brain,"_call",side_effect=provider):
                self.assertIsNone(panel.handle(app,"mochi-local",prompt))
                self.assertEqual(calls,[])
                result=talk.respond(app,"mochi-local",prompt,session_id="sense-test")
                self.assertIn("Possible meanings",result["text"])
                self.assertIn("Local Ollama suggestion (not verified)",result["text"])
                self.assertIn("marine mammals",result["text"])
                self.assertEqual([c[0] for c in calls],["/api/tags","/api/chat"])
                calls.clear()
                result=talk.respond(app,"mochi-local","Sense: bank | We sat by the steep bank of the river.",session_id="sense-likely")
                self.assertIn("Likely sense",result["text"])
                self.assertEqual(calls,[])
            # The actual guarded adapter must reject malformed, out-of-range,
            # tool-bearing, truncated and abstaining responses; no retry.
            candidates=[{"part_of_speech":"noun","definition":"a bounded example"}]
            for response in (
                {"done_reason":"stop","message":{"content":'{"candidate":0}'}},
                {"done_reason":"stop","message":{"content":'{"candidate":99}'}},
                {"done_reason":"stop","message":{"content":'{"candidate":true}'}},
                {"done_reason":"stop","message":{"content":'{"candidate":1,"extra":"invented"}'}},
                {"done_reason":"stop","message":{"content":'{"candidate":1}',"tool_calls":[{}]}},
                {"done_reason":"length","message":{"content":'{"candidate":1}'}},
                {"message":{"content":"not JSON"}},
            ):
                with self.subTest(response=response),patch.object(brain,"_call",side_effect=[{"models":[{"name":"qwen-test","size":123}]},response]) as net:
                    self.assertIsNone(brain.suggest_dictionary_sense(app,"mochi-local","example","Example text.",candidates))
                    self.assertEqual(net.call_count,2)
            with patch.object(brain,"_call",side_effect=[{"models":[{"name":"qwen-test","size":123}]},OSError("transient failure")]) as net:
                self.assertIsNone(brain.suggest_dictionary_sense(app,"mochi-local","example","Example text.",candidates))
                self.assertEqual(net.call_count,2)
            with patch.object(brain,"_call",return_value={"models":[{"name":"qwen-test","remote":True}]}) as net:
                self.assertIsNone(brain.suggest_dictionary_sense(app,"mochi-local","example","Example text.",candidates))
                self.assertEqual(net.call_count,1)
            with patch.dict("os.environ",{"MOCHI_PROVIDER_MAX_CALLS":"0"}),patch.object(brain,"_call",return_value={"models":[{"name":"qwen-test","size":123}]}) as net:
                self.assertIsNone(brain.suggest_dictionary_sense(app,"mochi-local","example","Example text.",candidates))
                self.assertEqual(net.call_count,1)
            adapter=app._adapters["mochi-local"]
            def revoked(path,body=None,timeout=2):
                if path=="/api/tags":return {"models":[{"name":"qwen-test","size":123}]}
                adapter.choice=("tiny",None)
                return {"done_reason":"stop","message":{"content":'{"candidate":1}'}}
            with patch.object(brain,"_call",side_effect=revoked) as net:
                self.assertIsNone(brain.suggest_dictionary_sense(app,"mochi-local","example","Example text.",candidates))
                self.assertEqual(net.call_count,2)
            adapter.choice=None
            with patch.object(brain,"_call",side_effect=AssertionError("Sensitive, disabled or incomplete sense must not contact provider")):
                self.assertIsNone(brain.suggest_dictionary_sense(app,"mochi-local","example","My password",candidates))
                self.assertIsNone(brain.suggest_dictionary_sense(app,"mochi-local","example","La mia chiave API è SYNTH-ITALIAN-SENSE.",candidates))
                self.assertIsNone(brain.suggest_dictionary_sense(app,"mochi-local","example","Example text.",[]))
                with patch.dict("os.environ",{"MOCHI_ALLOW_LOCAL_OLLAMA":"0"}):
                    self.assertIsNone(brain.suggest_dictionary_sense(app,"mochi-local","example","Example text.",candidates))
                    self.assertIsNotNone(panel.handle(app,"mochi-local",prompt))
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),before)
