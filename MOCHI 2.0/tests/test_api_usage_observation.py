import json,io,os,tempfile,unittest,urllib.error
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout
import argparse
from mochi.model_provider import OpenAICompatibleAdapter,ModelProviderError
from mochi.runtime_telemetry import (RuntimeTelemetryCollector,performance_turn,validate_api_usage_snapshot)
from mochi_model import brain
import run
class Response:
    def __init__(self,body):self.body=json.dumps(body).encode()
    def __enter__(self):return self
    def __exit__(self,*a):return False
    def read(self,*a):return self.body
def payload(usage=None,stop="stop"):
    data={"choices":[{"message":{"content":"SYNTHETIC PRIVATE RESPONSE"},"finish_reason":stop}],"api_key":"PRIVATE_FIXTURE_KEY"}
    if usage is not None:data["usage"]=usage
    return data
class UsageTests(unittest.TestCase):
    def adapter(self):return OpenAICompatibleAdapter(base_url="https://provider.example.test/v1",model="fixture",api_key="PRIVATE_FIXTURE_KEY")
    def test_cached_tokens_distinct_and_cap_blocked_before_transport(self):
        a=self.adapter()
        with patch("urllib.request.urlopen",return_value=Response(payload({"prompt_tokens":200,"completion_tokens":20,"prompt_tokens_details":{"cached_tokens":150}}))) as call:
            self.assertEqual(a.generate(system_prompt="PRIVATE SYSTEM",message="PRIVATE QUERY"),"SYNTHETIC PRIVATE RESPONSE")
            with patch.dict(os.environ,{"MOCHI_API_MAX_INPUT_BYTES":"1"}):
                with self.assertRaises(ModelProviderError):a.generate(system_prompt="abc",message="xyz")
            self.assertEqual(call.call_count,1)
        m=a.usage_summary();self.assertEqual(m["totals"]["input_tokens"],200);self.assertEqual(m["totals"]["cached_input_tokens"],150);self.assertEqual(m["totals"]["output_tokens"],20);self.assertEqual(m["totals"]["budget_blocked"],1)
        self.assertEqual(m["totals"]["attempts"],1);self.assertGreaterEqual(m["totals"]["wall_us"],0)
        for secret in ("PRIVATE SYSTEM","PRIVATE QUERY","SYNTHETIC PRIVATE RESPONSE","PRIVATE_FIXTURE_KEY","provider.example"):
            self.assertNotIn(secret,json.dumps(m))
        self.assertEqual(validate_api_usage_snapshot(m),m)
    def test_missing_or_malformed_usage_not_invented_and_length_counted(self):
        a=self.adapter()
        samples=[payload(),payload({"prompt_tokens":True,"completion_tokens":-1,"prompt_tokens_details":{"cached_tokens":4}}),payload({"prompt_tokens":10,"completion_tokens":8,"prompt_tokens_details":{"cached_tokens":99}},"length")]
        for index,p in enumerate(samples):
            with patch("urllib.request.urlopen",return_value=Response(p)):
                if index==2:
                    with self.assertRaises(ModelProviderError):a.generate(system_prompt="system",message="query")
                else:a.generate(system_prompt="system",message="query")
        with patch("urllib.request.urlopen",side_effect=urllib.error.URLError("secret error")):
            with self.assertRaises(ModelProviderError):a.generate(system_prompt="system",message="query")
        m=a.usage_summary();t=m["totals"];self.assertEqual(t["attempts"],4);self.assertEqual(t["usage_missing"],3);self.assertEqual(t["cached_reported"],0);self.assertEqual(t["input_tokens"],10);self.assertEqual(t["output_tokens"],8);self.assertEqual(t["length_rejected"],1);self.assertEqual(t["transport_failures"],1)
        self.assertNotIn("secret error",json.dumps(m));self.assertIsNone(m["recent_calls"][-1]["input_tokens"])
    def test_bounded_receipts(self):
        a=self.adapter()
        with patch("urllib.request.urlopen",return_value=Response(payload({"prompt_tokens":5,"completion_tokens":3,"prompt_tokens_details":{"cached_tokens":0}}))):
            for _ in range(50):a.generate(system_prompt="sys",message="ask")
        m=a.usage_summary();self.assertEqual(m["totals"]["attempts"],50);self.assertEqual(len(m["recent_calls"]),32);self.assertEqual(m["totals"]["cached_reported"],50)
        m["recent_calls"][0]["danger"]="private text"
        with self.assertRaises(ValueError):validate_api_usage_snapshot(m)
    def test_existing_wake_report_includes_only_safe_numeric_usage(self):
        a=self.adapter();buf=io.StringIO()
        with tempfile.TemporaryDirectory() as d, patch("run.OpenAICompatibleAdapter.from_environment",return_value=a),patch("urllib.request.urlopen",return_value=Response(payload({"prompt_tokens":50,"completion_tokens":8,"prompt_tokens_details":{"cached_tokens":24}}))),patch.dict(os.environ,{"MOCHI_WAKE_REPORT_PATH":str(Path(d)/"report.json")}),redirect_stdout(buf):
            result=run.command_wake(argparse.Namespace(cycles=1,task="PRIVATE WAKE TASK"))
            self.assertEqual(result,0);report=json.loads((Path(d)/"report.json").read_text())
            self.assertEqual(report["provider_usage"]["totals"]["input_tokens"],50)
            self.assertNotIn("PRIVATE WAKE TASK",json.dumps(report))
    def test_local_budget_denial_and_length_are_distinct(self):
        with tempfile.TemporaryDirectory() as d:
            c=RuntimeTelemetryCollector(Path(d)/"telemetry.json")
            with performance_turn(c,"mochi-local") as sample,patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"0","MOCHI_PROVIDER_MAX_CALLS":"0"}),brain.provider_turn(),patch.object(brain,"_call") as call:
                self.assertIsNone(brain.ask("fixture","system","question"))
                call.assert_not_called();sample["lane"]="local_other"
            with performance_turn(c,"mochi-local") as sample,patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"0"}),brain.provider_turn(),patch.object(brain,"_call",return_value={"done_reason":"length","prompt_eval_count":11,"eval_count":5,"message":{"content":"cut off"}}):
                self.assertIsNone(brain.ask("fixture","system","question"));sample["lane"]="local_other"
            r=c.performance_snapshot("mochi-local");self.assertEqual(r["provider_budget_denials"],1);self.assertEqual(r["provider_length_refusals"],1);self.assertEqual(r["provider_attempts"],1)
