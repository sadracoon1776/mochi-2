"""Explicit full setup and local-only provider mode; no network in the tests."""
import io
import json
import hashlib
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch
from mochi_model import bootstrap, brain, voice, offline_bundle, neural_voice


class OneLauncherTests(unittest.TestCase):
    def test_full_setup_and_lock_after_success(self):
        process = MagicMock()
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(bootstrap, "_existing_mochi", return_value=False), \
             patch.object(bootstrap, "_enter_venv", return_value=None), \
             patch.object(bootstrap, "_ensure_dependencies") as deps, \
             patch.object(neural_voice, "setup") as speak, \
             patch.object(voice, "setup") as listen, \
             patch.object(bootstrap, "_setup_ollama", return_value=process) as setup, \
             patch.object(bootstrap, "_start_ollama", side_effect=AssertionError("duplicate provider")), \
             patch.object(bootstrap, "_stop_owned_process") as stop, \
             patch.object(bootstrap.subprocess, "run", return_value=MagicMock(returncode=0)):
            self.assertEqual(bootstrap.main(["--setup-all"]), 0)
            deps.assert_called_once_with(offline=False, wheelhouse=None)
            self.assertTrue(speak.call_args.kwargs["piper_only"])
            listen.assert_called_once()
            setup.assert_called_once()
            stop.assert_called_once_with(process)
            self.assertEqual(os.environ["MOCHI_OFFLINE_LOCK"], "1")
            self.assertTrue(brain._local_ollama_allowed())
            self.assertEqual(brain._environment_choice(), ("local", bootstrap.STARTER_MODEL))

    def test_offline_setup_rejected_before_any_action(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(bootstrap, "_existing_mochi", side_effect=AssertionError("should not probe")):
            self.assertEqual(bootstrap.main(["--setup-all", "--offline"]), 2)
            self.assertEqual(bootstrap.main(["--local-ollama", "--update"]), 2)

    def test_local_ollama_mode_no_download_and_cloud_locked(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(bootstrap, "_existing_mochi", return_value=False), \
             patch.object(bootstrap, "_enter_venv", return_value=None), \
             patch.object(bootstrap, "_ensure_dependencies") as deps, \
             patch.object(bootstrap, "_setup_ollama", side_effect=AssertionError("unexpected download")), \
             patch.object(bootstrap, "_start_ollama", return_value=None) as start, \
             patch.object(bootstrap.subprocess, "run", return_value=MagicMock(returncode=0)):
            self.assertEqual(bootstrap.main(["--local-ollama"]), 0)
            deps.assert_called_once_with(offline=True, wheelhouse=None)
            start.assert_called_once_with(False)
            self.assertTrue(brain._locked())
            self.assertFalse(brain._native_only())
            with patch.object(brain, "_available_local_names", return_value=(bootstrap.STARTER_MODEL,)):
                self.assertEqual(brain._choose(), (bootstrap.STARTER_MODEL, None))
            with patch.object(brain, "_call", side_effect=AssertionError("network")):
                with self.assertRaises(PermissionError):
                    brain.ask_cloud_once("qwen:cloud", "hello")
                with self.assertRaises(PermissionError):
                    brain.ask_cloud_once("qwen:cloud", "hello", route="direct", api_key="fixture-only")
            self.assertEqual(bootstrap.main(["--offline"]), 0)
            self.assertTrue(brain._native_only())

    def test_setup_pull_only_if_model_absent(self):
        with patch.object(bootstrap, "_ollama_executable", return_value="/fixture/ollama"), \
             patch.object(bootstrap, "_start_ollama", return_value=None), \
             patch.object(bootstrap, "_http_ready", return_value=True), \
             patch.object(brain, "_available_local_names", side_effect=[(), (bootstrap.STARTER_MODEL,)]), \
             patch.object(bootstrap.subprocess, "run") as run:
            bootstrap._setup_ollama()
            self.assertEqual(run.call_args.args[0], ["/fixture/ollama", "pull", bootstrap.STARTER_MODEL])
            self.assertEqual(run.call_args.kwargs["env"]["OLLAMA_NO_CLOUD"], "1")
            self.assertEqual(run.call_args.kwargs["env"]["OLLAMA_HOST"], "127.0.0.1:11434")
            self.assertNotIn("OLLAMA_API_KEY", run.call_args.kwargs["env"])
        with patch.object(bootstrap, "_ollama_executable", return_value="/fixture/ollama"), \
             patch.object(bootstrap, "_start_ollama", return_value=None), \
             patch.object(bootstrap, "_http_ready", return_value=True), \
             patch.object(brain, "_available_local_names", return_value=(bootstrap.STARTER_MODEL,)), \
             patch.object(bootstrap.subprocess, "run", side_effect=AssertionError("already installed")):
            bootstrap._setup_ollama()

    def test_setup_fails_closed_on_missing_or_corrupt_voice_files(self):
        payload = b"fixture Vosk model"
        file = voice.NAME + "/am/final.mdl"
        manifest = [{"file": "assets/voice/" + file, "bytes": len(payload),
                     "sha256": hashlib.sha256(payload).hexdigest()}]
        def archive(data, extra=False):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr(file, data)
                if extra:
                    z.writestr("../escape", b"bad")
            buf.seek(0)
            return buf
        for data,extra,success in [(payload,False,True),(b"x"*len(payload),False,False),(payload,True,False)]:
            with self.subTest(success=success, extra=extra), tempfile.TemporaryDirectory() as tmp, \
                 patch.dict(os.environ, {}, clear=True), patch.object(voice, "ready", return_value=False), \
                 patch.object(voice.subprocess, "run"), patch.object(offline_bundle, "_manifest", return_value=manifest), \
                 patch.object(voice.urllib.request, "urlopen", return_value=archive(data,extra)):
                if success:
                    voice.setup(Path(tmp))
                    self.assertEqual((Path(tmp)/file).read_bytes(),payload)
                else:
                    with self.assertRaises(ValueError):
                        voice.setup(Path(tmp))
                    self.assertFalse((Path(tmp)/voice.NAME).exists())
                self.assertFalse((Path(tmp)/"escape").exists())


if __name__ == "__main__":
    unittest.main()
