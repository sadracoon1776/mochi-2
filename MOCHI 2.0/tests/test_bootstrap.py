import unittest
from unittest.mock import patch

import bootstrap


class BootstrapTests(unittest.TestCase):
    @patch.dict("os.environ", {"MOCHI_BRAIN": "off"}, clear=False)
    @patch("bootstrap._http_ready")
    @patch("bootstrap.shutil.which")
    @patch("bootstrap.subprocess.Popen")
    def test_disabled_ollama_is_not_started(self, popen, which, ready):
        self.assertIsNone(bootstrap._start_ollama())
        ready.assert_not_called()
        which.assert_not_called()
        popen.assert_not_called()

    @patch.dict("os.environ", {"MOCHI_MODEL_PROVIDER": "remote"}, clear=False)
    @patch("bootstrap._http_ready")
    @patch("bootstrap.shutil.which")
    @patch("bootstrap.subprocess.Popen")
    def test_remote_provider_does_not_start_ollama(self, popen, which, ready):
        self.assertIsNone(bootstrap._start_ollama())
        ready.assert_not_called()
        which.assert_not_called()
        popen.assert_not_called()

    @patch("bootstrap._http_ready", return_value=True)
    @patch("bootstrap.shutil.which", return_value="ollama")
    @patch("bootstrap.subprocess.Popen")
    def test_existing_ollama_is_not_duplicated(self, popen, which, ready):
        self.assertIsNone(bootstrap._start_ollama())
        popen.assert_not_called()

    def test_invalid_port_is_rejected_before_startup(self):
        with patch.dict("os.environ", {"MOCHI_LOCAL_PORT": "not-a-port"}):
            self.assertEqual(bootstrap.main(["--skip-update", "--skip-dependencies", "--no-ollama"]), 2)


if __name__ == "__main__":
    unittest.main()
