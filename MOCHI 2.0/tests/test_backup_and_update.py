import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import update
from mochi_model import backup


class BackupAndUpdateTests(unittest.TestCase):
    def test_backup_copies_data_but_not_voice_models(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "data"
            (data / "voice").mkdir(parents=True)
            (data / "voice" / "model.bin").write_bytes(b"big")
            (data / "learning.json").write_text("mine", encoding="utf-8")
            app = SimpleNamespace(runtime=SimpleNamespace(registry_path=data / "agents.json"))
            self.assertIsNone(backup.handle(app, "what is a backup"))
            self.assertIn("Saved a copy", backup.handle(app, "Back up."))
            copy, = (Path(folder) / "backups").iterdir()
            self.assertEqual((copy / "learning.json").read_text(encoding="utf-8"), "mine")
            self.assertFalse((copy / "voice").exists())

    def test_update_fetches_the_interface_and_nothing_else_outside_the_folder(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("mochi-2-main/Mochi-2 Interface.html", "page")
            archive.writestr("mochi-2-main/README.md", "readme")
            archive.writestr("mochi-2-main/MOCHI 2.0/run.py", "code")
        with tempfile.TemporaryDirectory() as folder, patch.object(update, "HERE", Path(folder)):
            self.assertEqual(sorted(update.newer_files(buffer.getvalue())), ["Mochi-2 Interface.html", "run.py"])
