import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import update


class UpdaterTests(unittest.TestCase):
    def test_allowed_files_and_protected_paths(self):
        for name in ("requirements.txt", "bootstrap.py", "MOCHI.bat", "Mochi-2 Interface.html", "mochi_model/bootstrap.py",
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
            (root / "packs").mkdir()
            (root / "mochi_model" / "my_notes.txt").write_text("keep me", encoding="utf-8")
            (root / "packs" / "custom.zip").write_bytes(b"my pack")
            with patch.object(update, "HERE", root):
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, "w") as archive:
                    archive.writestr("repo/MOCHI 2.0/requirements.txt", "cryptography==45.0.7\ntorch>=2.6,<3.0\n")
                    archive.writestr("repo/MOCHI 2.0/mochi_model/my_notes.txt", "replace me")
                    archive.writestr("repo/MOCHI 2.0/packs/custom.zip", b"replace my pack")
                    archive.writestr("repo/MOCHI 2.0/packs/new.zip", b"new pack")
                    archive.writestr("repo/MOCHI 2.0/mochi_model/launch.py", "print('new')")
                    archive.writestr("repo/Mochi-2 Interface.html", "<html></html>")
                changed = update.newer_files(buffer.getvalue())
            self.assertEqual(set(changed), {"requirements.txt", "mochi_model/launch.py", "Mochi-2 Interface.html", "packs/new.zip"})

    def test_newer_files_rejects_archive_symbolic_links(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            entry = zipfile.ZipInfo("repo/MOCHI 2.0/mochi_model/launch.py")
            entry.create_system = 3
            entry.external_attr = (0o120777 << 16)
            archive.writestr(entry, "outside-target")
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            update.newer_files(buffer.getvalue())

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

    def test_failed_install_restores_every_replaced_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "mochi_model").mkdir()
            first = root / "mochi_model" / "launch.py"
            second = root / "mochi_model" / "server.py"
            first.write_bytes(b"old launcher")
            second.write_bytes(b"old server")
            real_replace = update.os.replace
            failed = False

            def replace_once(source, destination):
                nonlocal failed
                if Path(destination) == second and not failed:
                    failed = True
                    raise OSError("simulated disk failure")
                return real_replace(source, destination)

            with patch.object(update, "HERE", root), patch.object(update.os, "replace", side_effect=replace_once):
                with self.assertRaises(OSError):
                    update.install_files({
                        "mochi_model/launch.py": b"new launcher",
                        "mochi_model/server.py": b"new server",
                    })
            self.assertEqual(first.read_bytes(), b"old launcher")
            self.assertEqual(second.read_bytes(), b"old server")


if __name__ == "__main__":
    unittest.main()
