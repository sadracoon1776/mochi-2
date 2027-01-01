"""Pinned standalone Italian Piper voice; no real asset download or cloud."""
import io
import json
import os
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
import wave
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import MagicMock,patch

from mochi import core
from mochi.application import MochiApplication
from mochi_model import bootstrap,brain,interface,neural_voice as nv,ollama_install
from run import build_runtime


def synthetic_wav():
    data=io.BytesIO()
    with wave.open(data,"wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(nv.SAMPLE_RATE);w.writeframes(b"\x01\x01"*2048)
    return data.getvalue()


class ItalianVoiceTests(unittest.TestCase):
    def test_italian_setup_only_pinned_distinct_files(self):
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":""}),             patch.object(nv,"_installed",return_value=True),patch.object(nv,"_download") as download,             patch.object(nv,"_verified",return_value=True),patch.object(nv,"status",return_value={"piper_italian_ready":True}),             patch.object(nv,"sample_paths",side_effect=AssertionError("English reference samples")),             patch.object(nv,"vendor_root",side_effect=AssertionError("OpenVoice")):
            self.assertTrue(nv.setup(Path(td),piper_only=True,locale="it")["piper_italian_ready"])
            self.assertEqual([call.args[1] for call in download.call_args_list],list(nv.ITALIAN_ASSETS))
            self.assertTrue(all(asset.file not in {e.file for e in nv.ASSETS} for asset in nv.ITALIAN_ASSETS))
        with patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1"}),patch.object(nv,"_download",side_effect=AssertionError("network")):
            with self.assertRaisesRegex(ValueError,"Offline lock"):nv.setup(Path("unused"),piper_only=True,locale="it")

    def test_italian_availability_and_no_english_fallback(self):
        with tempfile.TemporaryDirectory() as td,patch.object(nv,"_installed",return_value=True),             patch.object(nv.importlib.util,"find_spec",return_value=True),             patch.object(nv,"_size_ok",side_effect=lambda path,asset:asset in nv.ITALIAN_ASSETS):
            status=nv.status(Path(td))
            self.assertTrue(status["piper_italian_ready"]);self.assertFalse(status["piper_ready"])
        with patch.object(nv,"status",return_value={"piper_italian_ready":False,"piper_ready":True}),             patch.object(nv,"LocalPiper",side_effect=AssertionError("must not load English model")):
            with self.assertRaisesRegex(ValueError,"No English voice was substituted"):
                nv.synthesize(Path("unused"),"Ciao",engine="piper",locale="it")
        with patch.object(nv,"_piper_engine") as engine:
            engine.return_value.synthesize.return_value=b"italian"
            self.assertEqual(nv.synthesize(Path("unused"),"Ciao",engine="piper",locale="it"),b"italian")
            engine.assert_called_once_with(Path("unused"),locale="it")
            engine.return_value.synthesize.assert_called_once_with("Ciao",.95)
        for locale,engine_name in (("la","piper"),("sux","piper"),("it","openvoice"),("it","formant")):
            with self.assertRaises(ValueError):nv.synthesize(Path("unused"),"Ciao",engine=engine_name,locale=locale)

    def test_config_uses_italian_espeak_and_cpu(self):
        ort=types.SimpleNamespace(SessionOptions=MagicMock(),InferenceSession=MagicMock())
        # Constructor only retains NumPy; synthesis is tested separately.
        numpy=types.ModuleType("numpy")
        piper=types.SimpleNamespace(PiperConfig=MagicMock(),PiperVoice=MagicMock(),SynthesisConfig=MagicMock())
        config={"phoneme_type":"espeak","audio":{"sample_rate":22050},"espeak":{"voice":"it"},"language":{"code":"it_IT"}}
        with tempfile.TemporaryDirectory() as td,patch.object(nv,"_verified",return_value=True),             patch.object(nv,"load_local_onnx_runtime",return_value=ort),patch.dict("sys.modules",{"numpy":numpy,"piper_tts":piper}):
            directory=Path(td);path=directory/"it_IT-paola-medium.onnx.json";path.write_text(json.dumps(config))
            voice=nv.LocalPiper(directory,locale="it")
            self.assertIs(voice.np,numpy)
            piper.PiperConfig.from_dict.assert_called_once_with(config)
            self.assertEqual(ort.InferenceSession.call_args.args[0],str(directory/"it_IT-paola-medium.onnx"))
            self.assertEqual(ort.InferenceSession.call_args.kwargs["providers"],["CPUExecutionProvider"])
            config["espeak"]["voice"]="en-us";path.write_text(json.dumps(config))
            with self.assertRaisesRegex(ValueError,"Unsupported local Piper"):nv.LocalPiper(directory,locale="it")
            self.assertEqual(ort.InferenceSession.call_count,1)
            self.assertEqual(piper.PiperConfig.from_dict.call_count,1)

    def test_italian_setup_verifies_actual_voice_wav_fixture(self):
        with tempfile.TemporaryDirectory() as td,patch.object(bootstrap,"ROOT",Path(td)),patch.object(core,"DATA_DIR",Path(td)/"data"),             patch.object(nv,"setup",return_value={"piper_italian_ready":True}) as setup,             patch.object(nv,"synthesize",return_value=synthetic_wav()) as speak:
            bootstrap._prepare_piper_only(types.SimpleNamespace(piper_locale="it"))
            setup.assert_called_once_with(Path(td)/"data"/"voice"/"openvoice",piper_only=True,locale="it")
            speak.assert_called_once_with(Path(td)/"data"/"voice"/"openvoice","Ciao, sono Mochi.",engine="piper",locale="it")


class ItalianVoiceRouteTests(unittest.TestCase):
    def test_speak_and_install_explicit_italian_locale(self):
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off","MOCHI_ALLOW_LOCAL_OLLAMA":"0"}),             patch.object(nv,"synthesize",return_value=synthetic_wav()) as synth,             patch.object(ollama_install,"host_platform",return_value="windows"),             patch.object(ollama_install.subprocess,"CREATE_NEW_CONSOLE",16,create=True),             patch.object(ollama_install,"_spawn_setup") as launch:
            launch.return_value.poll.return_value=None
            app=MochiApplication(build_runtime(Path(td)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(MagicMock()),
                              consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            server=HTTPServer(("127.0.0.1",0),type("VoiceHandler",(interface.InterfaceHandler,),{"application":app}))
            server.local_stop_event=threading.Event()
            threading.Thread(target=server.serve_forever,daemon=True).start()
            url=f"http://127.0.0.1:{server.server_port}"
            def post(path,body):
                try:
                    request=urllib.request.Request(url+path,data=json.dumps(body).encode(),headers={"Content-Type":"application/json","Origin":url})
                    with urllib.request.urlopen(request,timeout=5) as reply:return reply.status,reply.read()
                except urllib.error.HTTPError as reply:return reply.code,reply.read()
            try:
                status,audio=post("/speak",{"text":"Ciao","engine":"piper","locale":"it"})
                self.assertEqual(status,200);self.assertTrue(audio.startswith(b"RIFF"))
                self.assertEqual(synth.call_args.kwargs["locale"],"it")
                for locale,engine in (("la","piper"),("sux","piper"),("it","formant"),("it","openvoice")):
                    self.assertEqual(post("/speak",{"text":"Ciao","engine":engine,"locale":locale})[0],400)
                synth.assert_called_once()
                body={"action":"install_piper","confirm":ollama_install.PIPER_CONFIRM,"session_id":None,"locale":"it"}
                self.assertEqual(post("/connectors",{**body,"locale":"la"})[0],400)
                launch.assert_not_called()
                status,payload=post("/connectors",body)
                self.assertEqual(status,200);self.assertEqual(json.loads(payload)["locale"],"it")
                self.assertEqual(launch.call_args.args[0][-2:],["--piper-locale","it"])
                self.assertTrue(server.local_stop_event.wait(timeout=2));self.assertTrue(brain._locked())
            finally:server.shutdown();server.server_close()


if __name__=="__main__":unittest.main()
