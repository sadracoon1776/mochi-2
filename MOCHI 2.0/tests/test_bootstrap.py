import unittest
from pathlib import Path
from unittest.mock import patch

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

    @patch("mochi_model.bootstrap._http_ready", return_value=True)
    @patch("mochi_model.bootstrap.shutil.which", return_value="ollama")
    @patch("mochi_model.bootstrap.subprocess.Popen")
    def test_existing_ollama_is_not_duplicated(self, popen, which, ready):
        self.assertIsNone(bootstrap._start_ollama())
        popen.assert_not_called()

    def test_invalid_port_is_rejected_before_startup(self):
        with patch.dict("os.environ", {"MOCHI_LOCAL_PORT": "not-a-port"}):
            self.assertEqual(bootstrap.main(["--skip-update", "--skip-dependencies", "--no-ollama"]), 2)

    @patch("mochi_model.bootstrap._existing_mochi", return_value=False)
    @patch("update.main", return_value=1)
    @patch("mochi_model.bootstrap._enter_venv")
    def test_failed_update_stops_before_runtime_start(self, enter_venv, update_main, existing):
        self.assertEqual(bootstrap.main([]), 2)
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
