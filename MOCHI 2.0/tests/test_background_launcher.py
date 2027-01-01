"""No privileged setup, provider or arbitrary process control in background mode."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from mochi_model import background_launcher as bg, bootstrap, offline_bundle
from mochi_model.runtime_guard import installation_lease,RuntimeBusyError

RUN="a"*48
OTHER="b"*48

class BackgroundLifecycleTests(unittest.TestCase):
    def test_run_bound_stop_state_and_unsafe_paths(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            bg._set_state(root,RUN,8123,"starting")
            self.assertEqual(bg.status(root),{"run":RUN,"port":8123,"phase":"starting"})
            bg._request_stop(root,RUN)
            self.assertTrue(bg._stopped(root,RUN))
            self.assertFalse(bg._stopped(root,OTHER))
            bg._set_state(root,OTHER,8123,"starting")
            self.assertFalse(bg._set_state(root,RUN,8123,"failed",owned=True))
            self.assertEqual(bg.status(root)["run"],OTHER)
            bg._request_stop(root,RUN)
            self.assertFalse(bg._stopped(root,OTHER))
            self.assertTrue(bg._set_state(root,OTHER,8123,"ready",owned=True))
            if os.name!="nt":
                # No redirected write/overwrite of another file.
                target=root/"untouched";target.write_text("keep")
                link=root/bg.NAME/"startup.log";link.symlink_to(target)
                with self.assertRaises(ValueError):bg._write(root,"startup.log",b"x")
                self.assertEqual(target.read_text(),"keep")

    def test_background_log_limit_and_no_runtime_content(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);log=bg._StartupLog()
            log.write("x"*30_000)
            log.finish(root)
            log.write("private runtime content")
            value=(root/bg.NAME/"startup.log").read_bytes()
            self.assertLessEqual(len(value),bg.MAX_LOG)
            self.assertNotIn(b"private runtime",value)

    def test_background_launch_requires_exact_ready_handshake(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);process=MagicMock();process.poll.return_value=None
            def spawn(*args,**kwargs):
                self.assertEqual(args[0][-3:],["--worker",RUN,"8123"])
                self.assertEqual(kwargs["env"]["MOCHI_BRAIN"],"off")
                self.assertEqual(kwargs["env"]["MOCHI_OFFLINE_LOCK"],"1")
                self.assertNotIn("OLLAMA_API_KEY",kwargs["env"])
                bg._set_state(root,RUN,8123,"ready",owned=True)
                return process
            with patch.object(bg.secrets,"token_hex",return_value=RUN),patch.object(bg.subprocess,"Popen",side_effect=spawn),patch.object(bg,"_health",return_value=True),patch.object(bg.webbrowser,"open",return_value=True) as browser:
                self.assertEqual(bg.launch_background(root,8123),0)
                browser.assert_called_once_with("http://127.0.0.1:8123")

    def test_launch_failure_does_not_open_browser(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);process=MagicMock();process.poll.return_value=2
            with patch.object(bg.subprocess,"Popen",return_value=process),patch.object(bg.webbrowser,"open") as browser:
                self.assertEqual(bg.launch_background(root,8123),2)
                browser.assert_not_called()

    def test_guard_against_double_preparation(self):
        with tempfile.TemporaryDirectory() as td:
            with installation_lease(td,purpose="startup"):
                with self.assertRaises(RuntimeBusyError):
                    with installation_lease(td,purpose="startup"):pass
                # Does not overlap the worker/updater lease.
                with installation_lease(td):pass

    def test_background_mode_rejects_online_and_provider_modes(self):
        for args in [["--background","--setup-all"],["--background","--local-ollama"],["--background","--update"],["--stop-background","--offline"]]:
            with patch.object(bootstrap,"_existing_mochi",side_effect=AssertionError("probe forbidden")):
                self.assertEqual(bootstrap.main(args),2)



    def test_explicit_setup_speech_prepares_only_piper_vosk_then_locks(self):
        from mochi_model import neural_voice,voice
        with tempfile.TemporaryDirectory() as td,patch.object(bootstrap,"ROOT",Path(td)),patch.dict(os.environ,{},clear=True):
            args=type("Args",(),{"offline":False,"skip_dependencies":False})()
            with patch.object(offline_bundle,"installed_speech_missing",return_value={"piper":[],"vosk":[]}),patch.object(bootstrap,"_ensure_dependencies") as deps,patch.object(neural_voice,"setup") as piper,patch.object(voice,"setup") as vosk,patch.object(bootstrap,"_setup_ollama",side_effect=AssertionError("no Ollama")),patch.object(bootstrap,"_background_prepared",return_value=0) as launch:
                self.assertEqual(bootstrap._prepare_speech(args,8123),0)
                deps.assert_called_once_with(offline=False)
                self.assertTrue(piper.call_args.kwargs["piper_only"])
                vosk.assert_called_once()
                self.assertEqual(os.environ["MOCHI_BRAIN"],"off")
                self.assertEqual(os.environ["MOCHI_OFFLINE_LOCK"],"1")
                self.assertTrue(args.offline)
                self.assertTrue(args.skip_dependencies)
                launch.assert_called_once_with(args,8123)
        # An offline or provider mode must fail before probing or any download.
        for flags in (["--offline"],["--local-ollama"],["--background"],["--setup-all"]):
            with patch.dict(os.environ,{},clear=True),patch.object(bootstrap,"_existing_mochi",side_effect=AssertionError("no probe")):
                self.assertEqual(bootstrap.main(["--setup-speech",*flags]),2)
    def test_explicit_setup_speech_does_not_overwrite_voice(self):
        with tempfile.TemporaryDirectory() as td,patch.object(bootstrap,"ROOT",Path(td)):
            path=Path(td)/"data/voice/openvoice/en_US-amy-medium.onnx";path.parent.mkdir(parents=True);path.write_text("different voice")
            args=type("Args",(),{})()
            with patch.object(offline_bundle,"installed_speech_missing",return_value={"piper":["voice/openvoice/en_US-amy-medium.onnx"],"vosk":[]}),patch.object(bootstrap,"_ensure_dependencies",side_effect=AssertionError("no download")):
                with self.assertRaisesRegex(RuntimeError,"no overwrite"):
                    bootstrap._prepare_speech(args,8123)
            self.assertEqual(path.read_text(),"different voice")

    def test_real_pins_require_exact_version_and_existing_files(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);file=root/"example.py";file.write_text("fixture")
            dist=MagicMock(version="1.0",files=["example.py"])
            dist.locate_file.side_effect=lambda name:root/name
            rows=[{"file":"wheels/example-1.0-py3-none-any.whl"}]
            with patch.object(offline_bundle.sys,"prefix",str(root)),patch.object(offline_bundle.importlib.metadata,"distribution",return_value=dist):
                self.assertTrue(offline_bundle._pinned_distributions_ready(rows))
                dist.version="2.0"
                self.assertFalse(offline_bundle._pinned_distributions_ready(rows))
                dist.version="1.0";file.unlink()
                self.assertFalse(offline_bundle._pinned_distributions_ready(rows))

    def test_source_only_speech_verification_refuses_wrong_file(self):
        import hashlib
        with tempfile.TemporaryDirectory() as td:
            data=Path(td)/"data";a=data/"voice/openvoice/en_US-amy-medium.onnx";a.parent.mkdir(parents=True)
            good=b"verified fixture";a.write_bytes(good)
            rows=[{"file":"assets/voice/openvoice/en_US-amy-medium.onnx","bytes":len(good),"sha256":hashlib.sha256(good).hexdigest()}]
            with patch.object(offline_bundle,"_manifest",return_value=rows):
                self.assertEqual(offline_bundle.installed_speech_missing(data),{"piper":[],"vosk":[]})
                a.write_bytes(b"changed fixture!")
                self.assertEqual(offline_bundle.installed_speech_missing(data)["piper"],["voice/openvoice/en_US-amy-medium.onnx"])
                self.assertEqual(a.read_bytes(),b"changed fixture!")

    def test_readiness_opts_out_before_first_piper_import(self):
        import builtins
        import sys
        import types
        from mochi_model import neural_voice,voice
        ort=types.SimpleNamespace(disable_telemetry_events=MagicMock())
        original_import=builtins.__import__
        seen=[]
        def checked_import(name,*args,**kwargs):
            if name in {"onnxruntime","piper_tts"}:
                self.assertEqual(os.environ.get("ORT_DISABLE_TELEMETRY"),"1")
                seen.append(name)
                if name=="piper_tts":
                    ort.disable_telemetry_events.assert_called_once()
                    return object()
                return ort
            return original_import(name,*args,**kwargs)
        with tempfile.TemporaryDirectory() as td,patch.object(bootstrap,"ROOT",Path(td)),patch.dict(os.environ,{"ORT_DISABLE_TELEMETRY":"0"}),patch.dict(sys.modules):
            sys.modules.pop("onnxruntime",None)
            args=types.SimpleNamespace(offline_kit=None,skip_dependencies=True,wheelhouse=None,setup_speech=False)
            with patch.object(bootstrap,"_existing_mochi",return_value=False),patch.object(offline_bundle,"installed_speech_missing",return_value={"piper":[],"vosk":[]}),patch.object(neural_voice,"status",return_value={"piper_missing":[]}),patch.object(voice,"ready",return_value=True),patch.object(bg,"launch_background",return_value=0),patch("builtins.__import__",side_effect=checked_import):
                self.assertEqual(bootstrap._background_prepared(args,8123),0)
                self.assertEqual(seen,["onnxruntime","piper_tts"])
                # No native readiness import at all when prepared assets are missing.
                seen.clear()
                with patch.object(offline_bundle,"installed_speech_missing",return_value={"piper":["missing model"],"vosk":[]}):
                    self.assertEqual(bootstrap._background_prepared(args,8123),0)
                    self.assertEqual(seen,[])

    def test_pinned_prepared_kit_skips_redundant_install_but_checks_pip(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            with patch.object(offline_bundle,"compatible",return_value=True),patch.object(offline_bundle,"verify",return_value=[]),patch.object(offline_bundle,"destinations",return_value=[]),patch.object(offline_bundle,"_pinned_distributions_ready",return_value=True),patch.object(offline_bundle,"install_assets"),patch.object(offline_bundle.subprocess,"run",return_value=MagicMock(returncode=0)) as proc:
                offline_bundle.install(root,root/"data")
                self.assertEqual(proc.call_count,1)
                self.assertEqual(proc.call_args.args[0][-1],"check")
            with patch.object(offline_bundle,"compatible",return_value=True),patch.object(offline_bundle,"verify",return_value=[]),patch.object(offline_bundle,"destinations",return_value=[]),patch.object(offline_bundle,"_pinned_distributions_ready",return_value=True),patch.object(offline_bundle,"install_assets"),patch.object(offline_bundle.subprocess,"run",return_value=MagicMock(returncode=1)) as proc:
                offline_bundle.install(root,root/"data")
                self.assertEqual(proc.call_count,3)
                self.assertIn("--require-hashes",proc.call_args_list[1].args[0])
                self.assertIn("--no-index",proc.call_args_list[1].args[0])


@unittest.skipUnless(os.name=="nt","actual Windows CMD background acceptance requires Windows")
class WindowsBackgroundAcceptanceTests(unittest.TestCase):
    def test_cmd_returns_while_native_worker_remains_then_quits(self):
        import hashlib, shutil, socket, subprocess, sys, time
        from urllib.request import Request,build_opener,ProxyHandler
        from urllib.error import HTTPError
        from test_windows_entrypoints import install_fixture_books
        source=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix="MOCHI background CMD ") as td:
            root=Path(td); app=root/"MOCHI 2.0"
            shutil.copytree(source,app,ignore=shutil.ignore_patterns(
                ".venv","__pycache__","data","tests","offline-kit","backups",".mochi-*"))
            shutil.copyfile(source.parent/"Mochi-2 Interface.html",root/"Mochi-2 Interface.html")
            install_fixture_books(app)
            subprocess.run([sys.executable,"-m","venv","--system-site-packages",str(app/".venv")],
                           check=True,timeout=90)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
            base=f"http://127.0.0.1:{port}"
            env={k:v for k,v in os.environ.items() if not k.startswith("MOCHI_")}
            env.update(MOCHI_NO_BROWSER="1",MOCHI_NO_PAUSE="1",MOCHI_LOCAL_PORT=str(port))
            def run(args):
                return subprocess.run(["cmd.exe","/d","/c","MOCHI.bat",*args],cwd=app,
                    env=env,capture_output=True,text=True,timeout=120)
            op=build_opener(ProxyHandler({}))
            def health():
                try:
                    with op.open(base+"/health",timeout=1) as r:return json.load(r)
                except (OSError,ValueError):return None
            def post(path,body,origin=base):
                headers={"Content-Type":"application/json"}
                if origin is not None:headers["Origin"]=origin
                try:
                    with op.open(Request(base+path,json.dumps(body).encode(),headers),timeout=20) as r:
                        return r.status,json.load(r)
                except HTTPError as error:return error.code,json.load(error)
            args=["--offline","--background","--skip-dependencies"]
            try:
                first=run(args)
                self.assertEqual(first.returncode,0,first.stdout+first.stderr)
                self.assertTrue(health()["background_shutdown_available"])
                self.assertTrue(health()["offline_locked"])
                self.assertEqual(post("/chat",{"prompt":"What is 7 plus 8?","session_id":"background-test-session"})[1]["text"],"15")
                post("/chat",{"prompt":"Remember that my favorite color is emerald.","session_id":"background-test-session"})
                memory=app/"data/memory.json"; before=hashlib.sha256(memory.read_bytes()).hexdigest()
                old=bg.status(app)["run"]
                duplicate=run(args)
                self.assertEqual(duplicate.returncode,0,duplicate.stdout+duplicate.stderr)
                self.assertEqual(bg.status(app)["run"],old)
                with self.assertRaises(RuntimeBusyError):
                    with installation_lease(app):pass
                self.assertEqual(post("/runtime/quit",{"confirm":"quit_mochi","session_id":None},None)[0],403)
                self.assertEqual(post("/runtime/quit",{"confirm":True,"session_id":None})[0],400)
                self.assertEqual(post("/runtime/quit",{"confirm":"quit_mochi","session_id":None,"pid":1})[0],400)
                self.assertEqual(post("/runtime/quit",{"confirm":"quit_mochi","session_id":"background-test-session"})[0],200)
                deadline=time.monotonic()+15
                while time.monotonic()<deadline and bg.status(app)["phase"]!="stopped":time.sleep(.1)
                self.assertEqual(bg.status(app)["phase"],"stopped")
                self.assertIsNone(health())
                self.assertEqual(hashlib.sha256(memory.read_bytes()).hexdigest(),before)
                with installation_lease(app):pass
                second=run(args)
                self.assertEqual(second.returncode,0,second.stdout+second.stderr)
                self.assertIn("emerald",post("/chat",{"prompt":"What is my favorite color?","session_id":"background-test-session"})[1]["text"])
                stopped=run(["--stop-background"])
                self.assertEqual(stopped.returncode,0,stopped.stdout+stopped.stderr)
                self.assertIsNone(health())
            finally:
                if (bg.status(app) or {}).get("phase") in {"ready","starting"}:
                    run(["--stop-background"])

if __name__=="__main__":unittest.main()
