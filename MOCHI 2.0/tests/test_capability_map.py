"""Capability map evidence, isolation and existing interface integration."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import HTTPServer
from urllib.request import urlopen,Request
from urllib.error import HTTPError
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, capabilities, interface
from run import build_runtime


class NoModel:
    def generate(self, **kwargs):
        raise AssertionError("status must not generate")


class CapabilityMapTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data=Path(self.tmp.name)
        self.app=MochiApplication(build_runtime(self.data))
        self.adapter=brain.BrainAdapter(NoModel())
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=self.adapter,
                               consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        self.app.model_info={"model":"fixture","provider":"local"}
        self.server=HTTPServer(("127.0.0.1",0),type("CapabilityHandler",(interface.InterfaceHandler,),{
            "application":self.app,"extension_id":"a"*32}))
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.url=f"http://127.0.0.1:{self.server.server_port}"
        self.env=patch.dict(os.environ,{"MOCHI_BRAIN":"off","MOCHI_OLLAMA_MODEL":"","MOCHI_OFFLINE_LOCK":"1",
                                      "MOCHI_ALLOW_LOCAL_OLLAMA":"0","OLLAMA_API_KEY":"secret-never-return"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def get(self,path,headers=None):
        with urlopen(Request(self.url+path,headers=headers or {}),timeout=10) as response:
            return json.load(response),response.headers

    def capture(self):
        return {p.relative_to(self.data).as_posix():p.read_bytes() for p in self.data.rglob("*") if p.is_file()}

    def test_readonly_actual_endpoint_no_probe_or_state_write(self):
        before=self.capture()
        with patch.object(brain,"_call",side_effect=AssertionError("no provider probe")),patch.object(
            brain,"_direct_cloud_call",side_effect=AssertionError("no cloud probe")),patch.object(
            capabilities.neural_voice,"status",return_value={"ready":False,"piper_ready":True,"piper_italian_ready":False}) as voice:
            value,headers=self.get("/capabilities")
            connector,_=self.get("/connectors")
        self.assertEqual(voice.call_count,1,"connector view must not duplicate voice status")
        self.assertEqual(before,self.capture())
        self.assertEqual(headers["Cache-Control"],"no-store")
        self.assertEqual(value["schema"],capabilities.SCHEMA)
        self.assertEqual(connector["capability_schema"],capabilities.SCHEMA)
        self.assertTrue(value["offline_locked"])
        self.assertFalse(value["background_shutdown_available"])
        self.assertNotIn("secret-never-return",json.dumps(value))
        rows=value["capabilities"]
        expected={"command_runner":"ready","native_brain":"available","local_ollama":"disabled",
                  "cloud_api":"disabled","piper_en":"available","piper_it":"unavailable","openvoice":"unavailable",
                  "translation":"limited","dictionary":"available","reference_library":"available"}
        for name,state in expected.items():
            self.assertEqual(rows[name]["state"],state,name)
            self.assertTrue(rows[name]["reason"])
        for key,row in connector["capabilities"].items():
            self.assertEqual(row,rows[key],key)
        self.assertLess(len(json.dumps(value)),5000)
        self.assertEqual(self.get("/health")[0]["status"],"ready","legacy health remains")

    def test_connection_receipts_and_policy(self):
        with patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"","MOCHI_BRAIN":"off"}),patch.object(
            brain,"_call",side_effect=AssertionError("no probe")):
            self.adapter.choice=("local","fixture-model")
            self.adapter._api_key="fixture-secret"
            self.adapter._api_key_verified=False
            def states():
                caps=self.get("/connectors")[0]["capabilities"]
                return caps["local_ollama"]["state"],caps["cloud_api"]["state"]
            self.assertEqual(states(),("unknown","limited"))
            self.adapter._local_connection=("fixture-model",False)
            self.assertEqual(states(),("unavailable","limited"))
            self.adapter._local_connection=("fixture-model",True)
            self.adapter._api_key_verified=True
            self.assertEqual(states(),("ready","ready"))
            with patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"1"}):
                self.assertEqual(states(),("ready","disabled"))
            with patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1","MOCHI_ALLOW_LOCAL_OLLAMA":"0"}):
                self.assertEqual(states(),("disabled","disabled"))
            self.adapter.choice=("local","other-model")
            self.assertEqual(states(),("unknown","ready"),"stale local receipt must not transfer")

    def test_independent_failure_and_unknown_voice_scope(self):
        with patch.object(capabilities.neural_voice,"status",side_effect=OSError("private/path")),patch.object(
            capabilities.ollama_install,"setup_status",side_effect=OSError("private/setup")),patch.object(
            brain,"connector_status",side_effect=ValueError("private/key")):
            value,_=self.get("/capabilities")
        rows=value["capabilities"]
        self.assertEqual(rows["command_runner"]["state"],"ready")
        for key in ("local_ollama","cloud_api","ollama_setup","piper_setup","piper_en","piper_it","openvoice"):
            self.assertEqual(rows[key]["state"],"unknown")
        self.assertNotIn("private/",json.dumps(value))
        self.server.local_stop_event=threading.Event()
        self.assertTrue(self.get("/capabilities")[0]["background_shutdown_available"])
        self.assertFalse(self.server.local_stop_event.is_set())

    def test_mic_presence_is_not_hardware_or_recognition_proof(self):
        with patch.object(capabilities.neural_voice,"status",return_value={}),patch.object(
            capabilities.importlib.util,"find_spec",return_value=object()):
            row=capabilities._voice_rows(self.data)["microphone"]
            self.assertEqual(row["state"],"unavailable")
            self.assertIn("--setup-speech",row["action"])
            (self.data/"voice"/capabilities.voice.NAME).mkdir(parents=True)
            row=capabilities._voice_rows(self.data)["microphone"]
            self.assertEqual(row["state"],"available")
            self.assertIn("not tested",row["reason"])
        with patch.object(capabilities.neural_voice,"status",return_value={}),patch.object(
            capabilities.importlib.util,"find_spec",side_effect=ValueError("no spec")):
            self.assertEqual(capabilities._voice_rows(self.data)["microphone"]["state"],"unknown")

    def test_origin_boundary_and_methods(self):
        for headers in ({"Origin":"https://example.invalid"},{"Origin":"chrome-extension://"+"a"*32},
                        {"Host":"example.invalid"}):
            with self.assertRaises(HTTPError) as result:
                self.get("/capabilities",headers)
            self.assertEqual(result.exception.code,403)
        with self.assertRaises(HTTPError) as result:
            urlopen(Request(self.url+"/capabilities",data=b"{}",headers={"Content-Type":"application/json"},method="POST"),timeout=10)
        self.assertEqual(result.exception.code,404)


if __name__=="__main__":unittest.main()
