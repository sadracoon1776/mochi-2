"""First-run routing and setup gate, with synthetic installers and native handshake."""
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch,MagicMock

from mochi_model import bootstrap,background_launcher as bg,neural_voice,offline_bundle,voice


class FirstRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.addCleanup(patch.stopall)
        patch.object(bootstrap,"ROOT",self.root).start()
        patch.dict(os.environ,{},clear=True).start()
        patch.object(bootstrap.sys.stdin,"isatty",return_value=True).start()

    def test_choice_is_one_explicit_profile(self):
        for choice,profile in [("","recommended"),("1","recommended"),("2","italian"),("3","ollama"),("4","complete")]:
            with patch("builtins.input",return_value=choice) as ask,patch.object(bootstrap,"main",return_value=0) as main:
                self.assertEqual(bootstrap._first_run(),0)
                ask.assert_called_once()
                main.assert_called_once_with(["--first-run-selected",profile])
        for choice in ("0","wrong","5"):
            with patch("builtins.input",return_value=choice),patch.object(bootstrap,"main",return_value=0) as main:
                self.assertEqual(bootstrap._first_run(),2 if choice=="wrong" else 0)
                if choice=="5":main.assert_called_once_with(["--offline","--background"])
                else:main.assert_not_called()
        self.assertEqual(bootstrap._first_run_record()["profile"],"offline")

    def test_noninteractive_cancel_and_offline_kit_no_setup(self):
        for error in (EOFError,KeyboardInterrupt):
            with patch("builtins.input",side_effect=error),patch.object(bootstrap,"main") as main:
                self.assertEqual(bootstrap._first_run(),0)
                main.assert_not_called()
        with patch.object(bootstrap.sys.stdin,"isatty",return_value=False),patch("builtins.input") as ask:
            self.assertEqual(bootstrap._first_run(),2);ask.assert_not_called()
        with patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1"}),patch("builtins.input") as ask,patch.object(bootstrap,"main",return_value=0) as main:
            self.assertEqual(bootstrap._first_run(),0)
            ask.assert_not_called();main.assert_called_once_with(["--offline","--background"])
        kit=self.root/"offline-kit";kit.mkdir();(kit/"requirements.lock").touch()
        with patch("builtins.input") as ask,patch.object(bootstrap,"main",return_value=0) as main:
            self.assertEqual(bootstrap._first_run(),0)
            ask.assert_not_called();main.assert_called_once_with(["--offline-kit",str(kit),"--background"])

    def test_second_launch_never_prompts_or_downloads(self):
        bootstrap._record_first_run("complete")
        self.assertEqual(bootstrap._first_run_record(),{"version":1,"profile":"complete"})
        with patch("builtins.input") as ask,patch.object(bootstrap,"main",return_value=0) as main:
            self.assertEqual(bootstrap._first_run(),0)
            ask.assert_not_called();main.assert_called_once_with(["--offline","--background"])

    def test_hidden_selected_mode_rejects_offline_or_conflicting_flags(self):
        with patch.object(bootstrap,"_existing_mochi",side_effect=AssertionError("No probing")):
            for flags in (["--offline"],["--background"],["--setup-all"],["--update"],["--skip-dependencies"]):
                self.assertEqual(bootstrap.main(["--first-run-selected","complete",*flags]),2)
            with patch.dict(os.environ,{"MOCHI_OFFLINE_LOCK":"1"}):
                self.assertEqual(bootstrap.main(["--first-run-selected","complete"]),2)

    def test_each_profile_prepares_only_selected_components_and_locks_before_launch(self):
        for profile in bootstrap.FIRST_RUN_PROFILES:
            args=SimpleNamespace(first_run_selected=profile,offline=False,skip_dependencies=False,background=False,setup_speech=False)
            with patch.dict(os.environ,{"OLLAMA_API_KEY":"secret-fixture"},clear=True),patch.object(bootstrap,"_prepare_english_speech_assets") as english,patch.object(bootstrap,"_smoke_piper") as smoke,patch.object(bootstrap,"_setup_and_smoke_piper") as italian,patch.object(voice,"ready",return_value=True),patch.object(bootstrap,"_smoke_vosk") as vosk,patch.object(bootstrap,"_setup_ollama",return_value=None) as ollama,patch.object(bootstrap,"_check_ollama_inference") as model,patch.object(bootstrap,"_background_prepared",return_value=0) as launch:
                self.assertEqual(bootstrap._prepare_first_run(args,8123),0)
                english.assert_called_once_with(self.root/"data")
                smoke.assert_called_once()
                vosk.assert_called_once_with(self.root/"data/voice")
                self.assertEqual(italian.call_count,int(profile in {"italian","complete"}))
                self.assertEqual(ollama.call_count,int(profile in {"ollama","complete"}))
                self.assertEqual(model.call_count,ollama.call_count)
                launch.assert_called_once_with(args,8123)
                self.assertEqual(os.environ["MOCHI_OFFLINE_LOCK"],"1")
                self.assertEqual(os.environ["MOCHI_BRAIN"],"off")
                self.assertNotIn("OLLAMA_API_KEY",os.environ)
                self.assertTrue(args.setup_speech)

    def test_failure_never_marks_or_launches_and_preserves_voice(self):
        args=SimpleNamespace(first_run_selected="complete")
        with patch.object(bootstrap,"_prepare_english_speech_assets"),patch.object(bootstrap,"_smoke_piper"),patch.object(bootstrap,"_setup_and_smoke_piper",side_effect=RuntimeError("fixture")),patch.object(bootstrap,"_background_prepared") as launch,patch.object(bootstrap,"_setup_ollama") as ollama:
            with self.assertRaises(RuntimeError):bootstrap._prepare_first_run(args,8123)
            launch.assert_not_called();ollama.assert_not_called()
        self.assertIsNone(bootstrap._first_run_record())
        paola=self.root/"data/voice/openvoice/it_IT-paola-medium.onnx";paola.parent.mkdir(parents=True);paola.write_bytes(b"personal voice")
        with patch.object(bootstrap,"_prepare_english_speech_assets") as setup:
            with self.assertRaisesRegex(RuntimeError,"no overwrite"):bootstrap._prepare_first_run(args,8123)
            setup.assert_not_called()
        self.assertEqual(paola.read_bytes(),b"personal voice")

    def test_marker_and_shortcut_only_after_native_health(self):
        args=SimpleNamespace(first_run_selected="complete",offline_kit=None,skip_dependencies=True,wheelhouse=None,setup_speech=True)
        with patch.object(bootstrap,"_existing_mochi",return_value=False),patch.object(offline_bundle,"installed_speech_missing",return_value={"piper":[],"vosk":[]}),patch.object(neural_voice,"status",return_value={"piper_missing":[]}),patch.object(neural_voice,"load_local_onnx_runtime"),patch.object(voice,"ready",return_value=True),patch.dict(bootstrap.sys.modules,{"piper_tts":MagicMock()}),patch.object(bg,"launch_background",side_effect=[2,0]) as launch,patch.object(bg,"create_desktop_shortcut") as shortcut:
            self.assertEqual(bootstrap._background_prepared(args,8123),2)
            self.assertIsNone(bootstrap._first_run_record());shortcut.assert_not_called()
            shortcut.side_effect=lambda root:self.assertEqual(bootstrap._first_run_record()["profile"],"complete")
            self.assertEqual(bootstrap._background_prepared(args,8123),0)
            shortcut.assert_called_once_with(self.root)
            self.assertEqual(launch.call_count,2)

    def test_shortcut_failure_can_retry_on_healthy_running_worker(self):
        args=SimpleNamespace(first_run_selected="complete",offline_kit=None,
            skip_dependencies=True,wheelhouse=None,setup_speech=True)
        with patch.object(bootstrap,"_existing_mochi",side_effect=[False,True]),patch.object(offline_bundle,"installed_speech_missing",return_value={"piper":[],"vosk":[]}),patch.object(neural_voice,"status",return_value={"piper_missing":[]}),patch.object(neural_voice,"load_local_onnx_runtime"),patch.object(voice,"ready",return_value=True),patch.dict(bootstrap.sys.modules,{"piper_tts":MagicMock()}),patch.object(bg,"launch_background",return_value=0) as launch,patch.object(bg,"create_desktop_shortcut",side_effect=[False,True]) as shortcut,patch.object(bootstrap,"_ensure_dependencies") as deps:
            self.assertEqual(bootstrap._background_prepared(args,8123),0)
            self.assertEqual(bootstrap._first_run_record()["profile"],"complete")
            self.assertEqual(bootstrap._background_prepared(args,8123),0)
            self.assertEqual(shortcut.call_count,2)
            launch.assert_called_once()
            deps.assert_not_called()
            self.assertEqual(bootstrap._first_run_record()["profile"],"complete")

    def test_first_run_completed_profile_retries_shortcut_on_main_early_return(self):
        bootstrap._record_first_run("complete")
        cwd=Path.cwd()
        try:
            with patch.object(bootstrap,"_existing_mochi",return_value=True),patch.object(bg,"create_desktop_shortcut",return_value=True) as shortcut,patch.object(bootstrap,"_enter_venv") as install,patch.object(bootstrap,"_prepare_first_run") as setup,patch("builtins.input") as ask:
                self.assertEqual(bootstrap._first_run(),0)
                shortcut.assert_called_once_with(self.root)
                install.assert_not_called()
                setup.assert_not_called()
                ask.assert_not_called()
        finally:
            os.chdir(cwd)

    def test_bat_prerequisite_path_is_explicit_and_isolated_from_offline_modes(self):
        bat=(Path(__file__).resolve().parents[1]/"MOCHI.bat").read_text()
        self.assertIn('if "%~1"=="" if exist "offline-kit\\requirements.lock" goto offline_kit',bat)
        online=bat.split(":missing_python\n",1)[1].split(":missing_python_offline",1)[0]
        self.assertIn('if "%MOCHI_OFFLINE_LOCK%"=="1" goto missing_python_offline',online)
        self.assertIn('if exist ".mochi-background\\first-run.json" goto missing_python_offline',online)
        self.assertLess(online.index('choice.exe'),online.index('install --id Python.Python.3.13'))
        self.assertIn('--scope user --architecture x64',online)
        self.assertEqual(bat.count("install --id Python.Python.3.13"),1)


if __name__=="__main__":unittest.main()
