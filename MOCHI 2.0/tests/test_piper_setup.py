"""Explicit pinned Piper-only setup, actual local WAV smoke and restart policy."""
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import wave
from http.server import HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock,patch

from mochi import core
from mochi.application import MochiApplication
from mochi_model import bootstrap,brain,interface,neural_voice,ollama_install
from run import build_runtime


class NoModel:
    def generate(self,**kwargs):raise AssertionError("Voice setup must not dispatch chat")


class PiperSetupTests(unittest.TestCase):
    def test_pinned_setup_and_speech_smoke(self):
        audio=io.BytesIO()
        with wave.open(audio,"wb") as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(neural_voice.SAMPLE_RATE);w.writeframes(b"\x00\x01"*2048)
        with tempfile.TemporaryDirectory() as td,patch.object(bootstrap,"ROOT",Path(td)),patch.object(core,"DATA_DIR",Path(td)/"data"),             patch.object(neural_voice,"setup",return_value={"piper_ready":True}) as setup,             patch.object(neural_voice,"synthesize",return_value=audio.getvalue()) as speak:
            bootstrap._prepare_piper_only(SimpleNamespace())
            setup.assert_called_once_with(Path(td)/"data"/"voice"/"openvoice",piper_only=True)
            speak.assert_called_once_with(Path(td)/"data"/"voice"/"openvoice","Hello, I'm Mochi.",engine="piper")
        with tempfile.TemporaryDirectory() as td,patch.object(bootstrap,"ROOT",Path(td)),             patch.object(neural_voice,"setup",return_value={"piper_ready":True}),patch.object(neural_voice,"synthesize",return_value=b"bad"):
            with self.assertRaises(RuntimeError):bootstrap._prepare_piper_only(SimpleNamespace())

    def test_restore_native_background_and_local_locked(self):
        args=SimpleNamespace(steps=1,skip_dependencies=True)
        with patch.dict(os.environ,{"MOCHI_PIPER_RESTORE_LOCKED":"1","MOCHI_PIPER_RESTORE_BACKGROUND":"1","OLLAMA_API_KEY":"fake-key-fixture"},clear=True),             patch.object(bootstrap,"_prepare_piper_only"),patch.object(bootstrap,"_background_prepared",return_value=0) as launch:
            self.assertEqual(bootstrap._launch_prepared_piper(args,8123),0)
            self.assertTrue(brain._native_only());self.assertNotIn("OLLAMA_API_KEY",os.environ)
            self.assertEqual(os.environ["MOCHI_PIPER_SETUP_VERIFIED"],"1")
            launch.assert_called_once_with(args,8123)
        with patch.dict(os.environ,{"MOCHI_PIPER_RESTORE_LOCKED":"1","MOCHI_PIPER_RESTORE_MODEL":"local-example:1b"},clear=True),             patch.object(bootstrap,"_prepare_piper_only"),patch.object(bootstrap,"_start_ollama",return_value=None) as start,             patch.object(brain,"_choose",return_value=("local-example:1b",None)),             patch.object(bootstrap.subprocess,"run",return_value=MagicMock(returncode=0)):
            self.assertEqual(bootstrap._launch_prepared_piper(args,8123),0)
            self.assertTrue(brain._local_ollama_allowed())
            self.assertEqual(brain._environment_choice(),("local","local-example:1b"))
            start.assert_called_once()

    def test_failed_voice_setup_never_launches_ready(self):
        args=SimpleNamespace(steps=1)
        with patch.dict(os.environ,{},clear=True),patch.object(bootstrap,"_prepare_piper_only",side_effect=RuntimeError("fixture failure")),             patch.object(bootstrap.subprocess,"run",side_effect=AssertionError("No chat launch")):
            self.assertEqual(bootstrap._launch_prepared_piper(args,8123),2)
            self.assertNotIn("MOCHI_PIPER_SETUP_VERIFIED",os.environ)


class PiperRouteTests(unittest.TestCase):
    def test_owner_confirmed_handoff_and_no_secret(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off",
                "MOCHI_ALLOW_LOCAL_OLLAMA":"0","OLLAMA_API_KEY":"fake-fixture-key"}),             patch.object(ollama_install,"host_platform",return_value="windows"),             patch.object(bootstrap,"_ollama_executable",return_value=None),             patch.object(ollama_install.subprocess,"CREATE_NEW_CONSOLE",16,create=True),             patch.object(ollama_install,"_spawn_setup") as spawn:
            spawn.return_value.poll.return_value=None
            app=MochiApplication(build_runtime(Path(tmp)));adapter=brain.BrainAdapter(NoModel())
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=adapter,
                              consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            server=HTTPServer(("127.0.0.1",0),type("PiperHandler",(interface.InterfaceHandler,),{"application":app}))
            server.local_stop_event=threading.Event()
            threading.Thread(target=server.serve_forever,daemon=True).start()
            url=f"http://127.0.0.1:{server.server_port}"
            body={"action":"install_piper","confirm":ollama_install.PIPER_CONFIRM,"session_id":None}
            def request(data,origin=True):
                headers={"Content-Type":"application/json"}
                if origin:headers["Origin"]=url
                try:
                    with urllib.request.urlopen(urllib.request.Request(url+"/connectors",data=json.dumps(data).encode(),headers=headers),timeout=5) as response:
                        return response.status,json.load(response)
                except urllib.error.HTTPError as response:return response.code,json.load(response)
            try:
                self.assertEqual(request({**body,"confirm":"yes"})[0],400)
                self.assertEqual(request(body,origin=False)[0],403)
                spawn.assert_not_called()
                code,result=request(body)
                self.assertEqual(code,200);self.assertEqual(result["status"],"piper_setup_started")
                self.assertTrue(server.local_stop_event.wait(timeout=2));self.assertTrue(brain._locked())
                self.assertEqual(spawn.call_args.args[0][-4:],["--setup-piper-session","--skip-update","--skip-dependencies","--setup-console"])
                env=spawn.call_args.kwargs["env"]
                self.assertNotIn("OLLAMA_API_KEY",env);self.assertNotIn("MOCHI_OFFLINE_LOCK",env)
                self.assertEqual(env["MOCHI_PIPER_RESTORE_LOCKED"],"1")
                self.assertEqual(env["MOCHI_PIPER_RESTORE_BACKGROUND"],"1")
                self.assertEqual(env["MOCHI_PIPER_SETUP_RUN"],result["run"])
                self.assertEqual(request(body)[0],400)
                spawn.assert_called_once()
            finally:server.shutdown();server.server_close()


if __name__=="__main__":unittest.main()
