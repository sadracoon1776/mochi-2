import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import update


class UpdaterTests(unittest.TestCase):
    def test_allowed_files_and_protected_paths(self):
        for name in ("requirements.txt", "bootstrap.py", "MOCHI.bat", "Mochi-2 Interface.html",
                     "mochi/core.py", "mochi_model/launch.py", "packs/basic.zip"):
            with self.subTest(name=name):
                self.assertTrue(update.wanted(name))
        for name in ("data/memory.json", "mochi/data/private.json",
                     "mochi_model/build/model.pt", "../outside.py",
                     "mochi_model/../run.py", "secrets.env"):
            with self.subTest(name=name):
                self.assertFalse(update.wanted(name))

    def test_newer_files_preserves_existing_user_text(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "mochi_model").mkdir()
            (root / "mochi_model" / "my_notes.txt").write_text("keep me", encoding="utf-8")
            with patch.object(update, "HERE", root):
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, "w") as archive:
                    archive.writestr("repo/MOCHI 2.0/requirements.txt", "cryptography==45.0.7\ntorch>=2.6,<3.0\n")
                    archive.writestr("repo/MOCHI 2.0/mochi_model/my_notes.txt", "replace me")
                    archive.writestr("repo/MOCHI 2.0/mochi_model/launch.py", "print('new')")
                    archive.writestr("repo/Mochi-2 Interface.html", "<html></html>")
                changed = update.newer_files(buffer.getvalue())
            self.assertEqual(set(changed), {"requirements.txt", "mochi_model/launch.py", "Mochi-2 Interface.html"})

    def test_install_creates_backup_and_replaces_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "mochi_model").mkdir()
            target = root / "mochi_model" / "launch.py"
            target.write_bytes(b"old")
            with patch.object(update, "HERE", root):
                backup = update.install_files({"mochi_model/launch.py": b"new"})
            self.assertEqual(target.read_bytes(), b"new")
            self.assertIsNotNone(backup)
            self.assertEqual((backup / "mochi_model" / "launch.py").read_bytes(), b"old")

    def test_install_rejects_unapproved_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(update, "HERE", Path(folder)):
                with self.assertRaises(ValueError):
                    update.install_files({"data/memory.json": b"do not touch"})

    def test_install_refuses_symlink_parent_directories(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as outside:
            root = Path(folder)
            external = Path(outside)
            try:
                (root / "mochi_model").symlink_to(external, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("Directory symlinks are unavailable on this system.")
            with patch.object(update, "HERE", root):
                with self.assertRaises(ValueError):
                    update.install_files({"mochi_model/launch.py": b"outside"})
            self.assertFalse((external / "launch.py").exists())

    def test_install_refuses_symlink_target_files(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as outside:
            root = Path(folder)
            external = Path(outside) / "launch.py"
            external.write_bytes(b"keep outside")
            (root / "mochi_model").mkdir()
            try:
                (root / "mochi_model" / "launch.py").symlink_to(external)
            except (OSError, NotImplementedError):
                self.skipTest("File symlinks are unavailable on this system.")
            with patch.object(update, "HERE", root):
                with self.assertRaises(ValueError):
                    update.install_files({"mochi_model/launch.py": b"outside"})
            self.assertEqual(external.read_bytes(), b"keep outside")


if __name__ == "__main__":
    unittest.main()
