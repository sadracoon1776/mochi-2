"""Fixed, explicitly authorized installer handoff; no actual installs."""
import json
import os
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from http.server import HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,MagicMock

from mochi.application import MochiApplication
from mochi_model import bootstrap,brain,interface,ollama_install
from run import build_runtime


class NoModel:
    def generate(self,**kwargs):raise AssertionError("No model dispatch for installation")


class InstallRouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        env=patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off","MOCHI_ALLOW_LOCAL_OLLAMA":"0",
                                   "MOCHI_OLLAMA_MODEL":"","OLLAMA_API_KEY":"fake-local-placeholder","OTHER_API_KEY":"fake-unrelated-placeholder"})
        env.start();self.addCleanup(env.stop)
        self.app=MochiApplication(build_runtime(Path(self.tmp.name)))
        self.adapter=brain.BrainAdapter(NoModel())
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=self.adapter,
            consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        self.server=HTTPServer(("127.0.0.1",0),type("H",(interface.InterfaceHandler,),{"application":self.app}))
        self.server.local_stop_event=threading.Event()
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.url=f"http://127.0.0.1:{self.server.server_port}"
        self.payload={"action":"install_ollama","platform":"windows","cloud_key":False,
                      "confirm":ollama_install.CONFIRM,"session_id":None}
        self.child=MagicMock();self.child.poll.return_value=None
        for patcher in (patch.object(ollama_install,"host_platform",return_value="windows"),
                        patch.object(bootstrap,"_ollama_executable",return_value=None),
                        patch.object(ollama_install.subprocess,"CREATE_NEW_CONSOLE",16,create=True)):
            patcher.start();self.addCleanup(patcher.stop)
        patcher=patch.object(ollama_install.subprocess,"Popen",return_value=self.child)
        self.spawn=patcher.start();self.addCleanup(patcher.stop)

    def request(self,data=None,origin=True):
        headers={"Content-Type":"application/json"}
        if origin:headers["Origin"]=self.url if origin is True else origin
        req=urllib.request.Request(self.url+"/connectors",data=json.dumps(data).encode() if data is not None else None,headers=headers)
        try:
            with urllib.request.urlopen(req,timeout=5) as response:return response.status,json.load(response)
        except urllib.error.HTTPError as response:return response.code,json.load(response)

    def test_owned_background_confirmation_and_fixed_child(self):
        code,status=self.request()
        self.assertEqual(code,200);self.assertTrue(status["ollama_setup"]["setup_supported"])
        self.assertTrue(status["offline_locked"])
        code,result=self.request(self.payload)
        self.assertEqual(code,200);self.assertEqual(result["status"],"setup_started")
        self.assertRegex(result["run"],r"^[0-9a-f]{24}$")
        self.assertTrue(self.server.local_stop_event.wait(timeout=2))
        command=self.spawn.call_args.args[0];env=self.spawn.call_args.kwargs["env"]
        self.assertEqual(command[-4:],["--setup-ollama","--skip-update","--skip-dependencies","--setup-console"])
        self.assertNotIn("MOCHI_OFFLINE_LOCK",env);self.assertNotIn("OLLAMA_API_KEY",env);self.assertNotIn("OTHER_API_KEY",env)
        self.assertEqual(env["MOCHI_OLLAMA_SETUP_RUN"],result["run"])
        self.assertEqual(env["MOCHI_BRAIN"],"off")
        self.assertEqual(os.environ["MOCHI_OFFLINE_LOCK"],"1")
        self.assertIsNone(self.adapter.choice)
        self.assertEqual(self.request(self.payload)[0],400)
        self.spawn.assert_called_once()

    def test_reject_mismatched_or_missing_confirmation_and_failure(self):
        for value in ({**self.payload,"platform":"linux"},{**self.payload,"platform":"android16"},
                      {**self.payload,"confirm":"yes"},{**self.payload,"cloud_key":"yes"},
                      {**self.payload,"command":"echo unsafe"}):
            self.assertIn(self.request(value)[0],(400,403))
        for origin in (False,"https://other.invalid"):
            self.assertEqual(self.request(self.payload,origin=origin)[0],403)
        self.spawn.assert_not_called();self.assertFalse(self.server.local_stop_event.is_set())
        self.spawn.side_effect=OSError("fixture failure")
        self.assertEqual(self.request(self.payload)[0],503)
        self.assertFalse(self.server.local_stop_event.is_set())
        self.assertFalse(getattr(self.server,"ollama_setup_started",False))
        self.assertTrue(brain._locked())

    def test_locked_foreground_not_unlocked_and_cloud_explicit(self):
        del self.server.local_stop_event
        self.assertEqual(self.request(self.payload)[0],403)
        self.spawn.assert_not_called()
        self.server.local_stop_event=threading.Event()
        code,result=self.request({**self.payload,"cloud_key":True})
        self.assertEqual(code,200);self.assertTrue(result["cloud_key_controls_requested"])
        self.assertEqual(self.spawn.call_args.args[0][-1],"--allow-cloud-key")
        self.assertNotIn("OLLAMA_API_KEY",self.spawn.call_args.kwargs["env"])
        self.assertIsNone(self.adapter._api_key)


class InstallBootstrapTests(unittest.TestCase):
    def test_exact_winget_and_only_missing_model(self):
        with patch.object(bootstrap,"_ollama_executable",side_effect=[None,"fixture-ollama"]),             patch.object(bootstrap.os,"name","nt"),patch.object(bootstrap.shutil,"which",return_value="fixture-winget"),             patch.object(bootstrap,"_start_ollama",return_value=None),patch.object(bootstrap,"_http_ready",return_value=True),             patch.object(brain,"_available_local_names",side_effect=[(),(bootstrap.STARTER_MODEL,)]),             patch.object(bootstrap.subprocess,"run") as run:
            bootstrap._setup_ollama()
            calls=run.call_args_list
            self.assertEqual(calls[0].args[0],["fixture-winget","install","--id","Ollama.Ollama","--exact","--source","winget","--scope","user"])
            self.assertEqual(calls[1].args[0],["fixture-ollama","pull",bootstrap.STARTER_MODEL])
            for call in calls:
                self.assertNotIn("OLLAMA_API_KEY",call.kwargs["env"])
                self.assertEqual(call.kwargs["env"]["OLLAMA_NO_CLOUD"],"1")

    def test_probe_and_failure(self):
        good={"model":bootstrap.STARTER_MODEL,"done":True,"message":{"content":"OK"}}
        with patch.object(brain,"_available_local_names",return_value=(bootstrap.STARTER_MODEL,)),             patch.object(brain,"_call",return_value=good) as call:
            bootstrap._check_ollama_inference()
            body=call.call_args.args[1]
            self.assertEqual(body["model"],bootstrap.STARTER_MODEL)
            self.assertEqual(body["messages"],[{"role":"user","content":"Reply with OK."}])
        with patch.object(brain,"_available_local_names",return_value=(bootstrap.STARTER_MODEL,)),             patch.object(brain,"_call",return_value={"model":"other","done":True,"message":{"content":"OK"}}):
            with self.assertRaises(RuntimeError):bootstrap._check_ollama_inference()

    def test_new_session_default_offline_or_explicit_cloud_controls(self):
        for cloud in (False,True):
            process=MagicMock()
            args=SimpleNamespace(allow_cloud_key=cloud,steps=1)
            with self.subTest(cloud=cloud),patch.dict(os.environ,{},clear=True),                 patch.object(bootstrap,"_prepare_ollama_only",return_value=process),                 patch.object(bootstrap,"_stop_owned_process") as stop,                 patch.object(bootstrap.subprocess,"run") as run:
                def launch(*a,**kw):
                    self.assertEqual(os.environ.get("MOCHI_OFFLINE_LOCK"),None if cloud else "1")
                    self.assertEqual(os.environ.get("MOCHI_OLLAMA_SETUP_VERIFIED"),"1")
                    self.assertNotIn("OLLAMA_API_KEY",os.environ)
                    return MagicMock(returncode=0)
                run.side_effect=launch
                self.assertEqual(bootstrap._launch_prepared_ollama(args,8123),0)
                stop.assert_called_once_with(process)

    def test_existing_lock_rejects_direct_setup_before_action(self):
        with patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1"}),patch.object(bootstrap,"_prepare_ollama_only",side_effect=AssertionError("No setup")):
            self.assertEqual(bootstrap.main(["--setup-ollama"]),2)


if __name__=="__main__":unittest.main()
