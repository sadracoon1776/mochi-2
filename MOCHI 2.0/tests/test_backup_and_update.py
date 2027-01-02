import errno
import io
import shutil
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

    def test_interrupted_backup_is_not_selectable_and_retry_preserves_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "data"
            data.mkdir()
            memories = b"owner memory " * 5000
            identity = b"approved identity " * 5000
            (data / "memory.json").write_bytes(memories)
            (data / "identity.json").write_bytes(identity)
            app = SimpleNamespace(runtime=SimpleNamespace(registry_path=data / "agents.json"))
            copytree = shutil.copytree

            def interrupted_copy(src, dst, *args, **kwargs):
                def fault(source, destination):
                    if Path(source).name == "identity.json":
                        raise OSError(errno.ENOSPC, "simulated disk full")
                    return shutil.copy2(source, destination)
                kwargs["copy_function"] = fault
                return copytree(src, dst, *args, **kwargs)

            backups = data.parent / "backups"
            with patch.object(backup.shutil, "copytree", side_effect=interrupted_copy):
                response = backup.handle(app, "back up")
            self.assertIn("No new dated backup was published", response)
            self.assertEqual(list(backups.iterdir()), [])
            self.assertEqual(backup.handle(app, "list cold backups"), "No dated backups yet.")

            # If the failed stage cannot be cleaned up, it stays invisible to
            # dated-copy selection; the response identifies the leftover.
            with patch.object(backup.shutil, "copytree", side_effect=interrupted_copy), \
                 patch.object(backup.shutil, "rmtree", side_effect=OSError("simulated cleanup failure")):
                response = backup.handle(app, "back up")
            stage, = backups.iterdir()
            # Windows may spell the same temp directory with an 8.3 alias
            # or a resolved long name. Verify the reported directory identity,
            # not its platform-dependent spelling.
            marker = "An incomplete staging copy remains outside the backup catalogue: "
            self.assertIn(marker, response)
            self.assertTrue(Path(response.split(marker, 1)[1]).samefile(stage))
            self.assertTrue(stage.name.startswith(".mochi-incomplete-backup-"))
            self.assertEqual((stage / "memory.json").read_bytes(), memories)
            self.assertFalse((stage / "identity.json").exists())
            self.assertEqual(backup.handle(app, "list cold backups"), "No dated backups yet.")
            self.assertIn("could not be verified or completed",
                          backup.handle(app, "compress backup " + "a" * 12))
            self.assertFalse(any(backups.glob("*.zip")))

            self.assertIn("Saved a copy", backup.handle(app, "back up"))
            dated, = [path for path in backups.iterdir() if path != stage]
            self.assertEqual((dated / "memory.json").read_bytes(), memories)
            self.assertEqual((dated / "identity.json").read_bytes(), identity)
            code = backup.backup_code(dated.name)
            self.assertIn("Saved a compact verified backup", backup.handle(app, "compress backup " + code))
            self.assertIn("2 exact file hashes", backup.handle(app, "verify compressed backup " + code))
            self.assertEqual((data / "memory.json").read_bytes(), memories)
            self.assertEqual((data / "identity.json").read_bytes(), identity)

    def test_update_fetches_the_interface_and_nothing_else_outside_the_folder(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("mochi-2-main/Mochi-2 Interface.html", "page")
            archive.writestr("mochi-2-main/README.md", "readme")
            archive.writestr("mochi-2-main/MOCHI 2.0/run.py", "code")
        with tempfile.TemporaryDirectory() as folder, patch.object(update, "HERE", Path(folder)):
            self.assertEqual(sorted(update.newer_files(buffer.getvalue())), ["Mochi-2 Interface.html", "run.py"])
