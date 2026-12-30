"""Direct add-on setup must not bypass the offline chat/launcher gate."""
import unittest
from unittest.mock import patch

from mochi_model import documents


class OfflineOptionalSetupTests(unittest.TestCase):
    @patch.dict("os.environ", {"MOCHI_OFFLINE_LOCK": "1"})
    @patch("mochi_model.documents.subprocess.run")
    def test_pdf_setup_fails_closed_before_pip(self, run):
        with self.assertRaisesRegex(ValueError, "Offline lock"):
            documents.install_pdf()
        run.assert_not_called()
