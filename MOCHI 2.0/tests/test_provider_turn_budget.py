"""Provider spending boundary: synthetic loopback only; no model quality claims."""
import json, os, unittest, urllib.error
from unittest.mock import patch
from mochi_model import brain
from mochi.model_provider import OpenAICompatibleAdapter, ModelProviderError

class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.sent=[]
        self.env=patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"1",
            "MOCHI_PROVIDER_MAX_CALLS":"2","MOCHI_PROVIDER_MAX_INPUT_BYTES":"1000","MOCHI_PROVIDER_MAX_OUTPUT_TOKENS":"1500"})
        self.env.start(); self.addCleanup(self.env.stop)
    def fake(self,path,body,timeout=0):
        self.sent.append(body.copy())
        return {"message":{"content":"a valid response"}}
    def ask(self, *args, **kwargs):
        return brain.ask("qwen2.5:0.5b",*args,**kwargs)
    def test_one_initial_and_one_review_then_stop(self):
        with patch.object(brain,"_call",self.fake),brain.provider_turn():
            self.assertEqual(self.ask("system","question"),"a valid response")
            self.assertEqual(self.ask("system","question",review=True),"a valid response")
            self.assertIsNone(self.ask("system","question"))
        self.assertEqual([r["options"]["num_predict"] for r in self.sent],[500,1000])
    def test_smaller_output_limit_preserves_review_ratio(self):
        with patch.object(brain,"_call",self.fake),patch.dict(os.environ,{"MOCHI_PROVIDER_CHAT_MAX_TOKENS":"128","MOCHI_PROVIDER_MAX_OUTPUT_TOKENS":"384"}),brain.provider_turn():
            self.assertIsNotNone(self.ask("system","question"))
            self.assertIsNotNone(self.ask("system","question",review=True))
        self.assertEqual([r["options"]["num_predict"] for r in self.sent],[128,256])
    def test_zero_generation_never_calls_model(self):
        with patch.object(brain,"_call",self.fake),patch.dict(os.environ,{"MOCHI_PROVIDER_CHAT_MAX_TOKENS":"0"}),brain.provider_turn():
            self.assertIsNone(self.ask("system","question"))
        self.assertEqual(self.sent,[])
    def test_budget_reset_next_turn(self):
        with patch.object(brain,"_call",self.fake),patch.dict(os.environ,{"MOCHI_PROVIDER_MAX_CALLS":"1"}):
            with brain.provider_turn():
                self.assertIsNotNone(self.ask("system","question"))
                self.assertIsNone(self.ask("system","question"))
            with brain.provider_turn():
                self.assertIsNotNone(self.ask("system","question"))
        self.assertEqual(len(self.sent),2)
    def test_unicode_counted_and_not_truncated(self):
        with patch.object(brain,"_call",self.fake),patch.dict(os.environ,{"MOCHI_PROVIDER_MAX_INPUT_BYTES":"12"}),brain.provider_turn():
            self.assertIsNone(self.ask("system","é"*4))
            self.assertIsNotNone(self.ask("system","okay"))
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.sent[0]["messages"][-1]["content"],"okay")
    def test_retry_cannot_escape_call_limit(self):
        def fail(path,body,timeout=0):
            self.sent.append(body.copy())
            raise urllib.error.HTTPError("http://127.0.0.1",400,"fixture",None,None)
        with patch.object(brain,"_call",fail),patch.dict(os.environ,{"MOCHI_PROVIDER_MAX_CALLS":"1"}),brain.provider_turn():
            self.assertIsNone(self.ask("system","question"))
        self.assertEqual(len(self.sent),1)
    def test_review_budget_denied_without_downgrading_evidence(self):
        with patch.object(brain,"_call",self.fake),patch.dict(os.environ,{"MOCHI_PROVIDER_MAX_OUTPUT_TOKENS":"1200"}),brain.provider_turn():
            self.assertIsNotNone(self.ask("system","question"))
            self.assertIsNone(self.ask("system","question",review=True))
        self.assertEqual(len(self.sent),1)
    def test_invalid_limit_fails_closed(self):
        with patch.object(brain,"_call",self.fake),patch.dict(os.environ,{"MOCHI_PROVIDER_MAX_CALLS":"broken"}),brain.provider_turn():
            self.assertIsNone(self.ask("system","question"))
        self.assertEqual(self.sent,[])
    def test_cloud_path_uses_same_reservation_before_transport(self):
        with patch.object(brain,"_call",self.fake),patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"0","MOCHI_PROVIDER_MAX_CALLS":"0"}),brain.provider_turn():
            with self.assertRaises(brain.ProviderBudgetExceeded):
                brain.ask_cloud_once("qwen3-cloud","question")
        self.assertEqual(self.sent,[])
    def test_openai_style_cap_and_input_block(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self,*args): return b'{"choices":[{"message":{"content":"ok"}}]}'
        adapter=OpenAICompatibleAdapter(base_url="https://example.test/v1",model="fixture",api_key="fake")
        with patch("urllib.request.urlopen",return_value=Response()) as call,patch.dict(os.environ,{"MOCHI_API_MAX_OUTPUT_TOKENS":"200","MOCHI_API_MAX_INPUT_BYTES":"10"}):
            self.assertEqual(adapter.generate(system_prompt="sys",message="hello"),"ok")
            self.assertEqual(json.loads(call.call_args.args[0].data)["max_tokens"],200)
            with self.assertRaises(ModelProviderError): adapter.generate(system_prompt="sys",message="é"*4)
            self.assertEqual(call.call_count,1)
