import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from mochi_model import bootstrap


class BootstrapTests(unittest.TestCase):
    @patch.dict("os.environ", {"MOCHI_BRAIN": "off"}, clear=False)
    @patch("mochi_model.bootstrap._http_ready")
    @patch("mochi_model.bootstrap.shutil.which")
    @patch("mochi_model.bootstrap.subprocess.Popen")
    def test_disabled_ollama_is_not_started(self, popen, which, ready):
        self.assertIsNone(bootstrap._start_ollama())
        ready.assert_not_called()
        which.assert_not_called()
        popen.assert_not_called()

    @patch.dict("os.environ", {"MOCHI_MODEL_PROVIDER": "remote"}, clear=False)
    @patch("mochi_model.bootstrap._http_ready")
    @patch("mochi_model.bootstrap.shutil.which")
    @patch("mochi_model.bootstrap.subprocess.Popen")
    def test_remote_provider_does_not_start_ollama(self, popen, which, ready):
        self.assertIsNone(bootstrap._start_ollama())
        ready.assert_not_called()
        which.assert_not_called()
        popen.assert_not_called()

    @patch.dict("os.environ", {"MOCHI_BRAIN": "ollama"})
    @patch("mochi_model.bootstrap._http_ready", return_value=True)
    @patch("mochi_model.bootstrap.shutil.which", return_value="ollama")
    @patch("mochi_model.bootstrap.subprocess.Popen")
    def test_existing_ollama_is_not_duplicated(self, popen, which, ready):
        self.assertIsNone(bootstrap._start_ollama())
        popen.assert_not_called()

    @patch.dict("os.environ", {"MOCHI_BRAIN": "", "MOCHI_OLLAMA_MODEL": "", "MOCHI_OFFLINE_LOCK": ""})
    @patch("mochi_model.bootstrap._http_ready")
    @patch("mochi_model.bootstrap.subprocess.Popen")
    def test_default_does_not_start_or_probe_ollama(self, popen, ready):
        self.assertIsNone(bootstrap._start_ollama())
        ready.assert_not_called()
        popen.assert_not_called()

    @patch("mochi_model.bootstrap.subprocess.run")
    def test_offline_dependency_check_does_not_fall_back_to_network(self, run):
        run.return_value.returncode = 1
        with self.assertRaisesRegex(RuntimeError, "Offline dependency"):
            bootstrap._ensure_dependencies(offline=True)
        run.assert_called_once()
        self.assertIn("--no-index", run.call_args.args[0])

    @patch("mochi_model.bootstrap.subprocess.run")
    def test_wheelhouse_never_falls_back_to_online_install(self, run):
        with tempfile.TemporaryDirectory() as directory:
            run.return_value.returncode = 1
            with self.assertRaisesRegex(RuntimeError, "Offline dependency"):
                bootstrap._ensure_dependencies(wheelhouse=Path(directory))
            run.assert_called_once()
            command = run.call_args.args[0]
            self.assertIn("--no-index", command)
            self.assertIn("--only-binary=:all:", command)
            self.assertEqual(command[command.index("--find-links") + 1], str(Path(directory).resolve()))
            self.assertIn("--isolated", command)

    @patch("mochi_model.bootstrap.webbrowser.open")
    @patch("mochi_model.bootstrap.urllib.request.build_opener")
    def test_existing_mochi_opens_only_a_ready_instance(self, build_opener, open_browser):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = json.dumps({"status": "ready", "agent": "mochi-local", "protocol": "MOCHI/1.0"}).encode()
        build_opener.return_value.open.return_value = response

        self.assertTrue(bootstrap._existing_mochi(8123))
        build_opener.return_value.open.assert_called_once_with(
            "http://127.0.0.1:8123/health", timeout=0.6
        )
        open_browser.assert_called_once_with("http://127.0.0.1:8123")

    @patch("mochi_model.bootstrap.webbrowser.open")
    @patch("mochi_model.bootstrap.urllib.request.build_opener")
    def test_unready_service_is_not_mistaken_for_mochi(self, build_opener, open_browser):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.read.return_value = json.dumps({"status": "starting"}).encode()
        build_opener.return_value.open.return_value = response

        self.assertFalse(bootstrap._existing_mochi(8123))
        open_browser.assert_not_called()

    @patch("mochi_model.bootstrap.webbrowser.open")
    @patch("mochi_model.bootstrap.urllib.request.build_opener")
    def test_unrelated_ready_service_is_not_mochi(self, build_opener, open_browser):
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b'{"status": "ready"}'
        build_opener.return_value.open.return_value = response
        self.assertFalse(bootstrap._existing_mochi(8123))
        open_browser.assert_not_called()

    @patch("mochi_model.bootstrap.subprocess.run")
    def test_installed_dependencies_do_not_need_a_network_index(self, run):
        run.return_value.returncode = 0
        bootstrap._ensure_dependencies()
        run.assert_called_once()
        self.assertIn("--no-index", run.call_args.args[0])

    def test_invalid_port_is_rejected_before_startup(self):
        with patch.dict("os.environ", {"MOCHI_LOCAL_PORT": "not-a-port"}):
            self.assertEqual(bootstrap.main(["--skip-update", "--skip-dependencies", "--no-ollama"]), 2)

    @patch("mochi_model.bootstrap._existing_mochi", return_value=False)
    @patch("update.main", return_value=1)
    @patch("mochi_model.bootstrap._enter_venv")
    def test_failed_update_stops_before_runtime_start(self, enter_venv, update_main, existing):
        with patch("mochi_model.bootstrap._venv_python", return_value=Path("missing-venv-python")):
            self.assertEqual(bootstrap.main(["--update"]), 2)
        update_main.assert_called_once_with([])
        enter_venv.assert_not_called()

    @patch("mochi_model.bootstrap._existing_mochi", return_value=False)
    @patch("mochi_model.bootstrap._inside_venv", return_value=False)
    @patch("mochi_model.bootstrap._enter_venv")
    @patch("mochi_model.bootstrap.subprocess.run")
    def test_updater_prefers_existing_venv(self, run, enter_venv, inside, existing):
        python = MagicMock()
        python.is_file.return_value = True
        python.__str__.return_value = "venv-python"
        run.return_value.returncode = 1
        with patch("mochi_model.bootstrap._venv_python", return_value=python):
            self.assertEqual(bootstrap.main(["--update"]), 2)
        run.assert_called_once_with(["venv-python", str(bootstrap.ROOT / "update.py")], cwd=bootstrap.ROOT, check=False)
        enter_venv.assert_not_called()


    @patch("mochi_model.bootstrap.subprocess.run")
    @patch("mochi_model.bootstrap.shutil.which", return_value=None)
    @patch.dict("os.environ", {"MOCHI_TORCH_VARIANT": ""}, clear=False)
    def test_default_dependency_install_uses_cpu_wheels(self, which, run):
        bootstrap._ensure_dependencies()
        command = run.call_args.args[0]
        self.assertIn("https://download.pytorch.org/whl/cpu", command)
        self.assertIn("torch>=2.6,<3.0", command)
        self.assertIn(str(bootstrap.ROOT / "requirements.txt"), command)

    @patch("mochi_model.bootstrap.subprocess.run")
    @patch("mochi_model.bootstrap.shutil.which")
    @patch.dict("os.environ", {"MOCHI_TORCH_VARIANT": "gpu"}, clear=False)
    def test_gpu_dependency_install_uses_standard_index(self, which, run):
        bootstrap._ensure_dependencies()
        command = run.call_args.args[0]
        self.assertNotIn("https://download.pytorch.org/whl/cpu", command)
        self.assertIn("torch>=2.6,<3.0", command)
        which.assert_not_called()


if __name__ == "__main__":
    unittest.main()
