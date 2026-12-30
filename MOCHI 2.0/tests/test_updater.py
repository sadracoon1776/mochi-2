import importlib.util
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

import update


class UpdaterTests(unittest.TestCase):
    def test_allowed_files_and_protected_paths(self):
        for name in ("requirements.txt", "bootstrap.py", "MOCHI.bat", "Mochi-2 Interface.html", "mochi_model/bootstrap.py",
                     "mochi/core.py", "mochi_model/launch.py", "packs/basic.zip"):
            with self.subTest(name=name):
                self.assertTrue(update.wanted(name))
        for name in ("data/memory.json", "data/provider_references.json", "mochi/data/private.json",
                     "mochi_model/build/model.pt", "../outside.py",
                     "mochi_model/../run.py", "secrets.env", update.PUBLIC_KEY_NAME):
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

    def test_bundled_glossary_refreshes_with_catalog_and_training_export(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(update, "HERE", Path(folder)):
            root = Path(folder)
            data = root / "mochi_model" / "academy_data"
            data.mkdir(parents=True)
            files = {"catalog.json": b"new catalog", "lessons.json": b"new lessons",
                     "language-reasoning.txt": b"new glossary", "training_qa.txt": b"new export",
                     "breads-pizza.txt": b"new bread recipes", "stews-pantry.txt": b"new stew recipes"}
            for name in files:
                (data / name).write_bytes(b"old bundled")
            (data / "my_notes.txt").write_bytes(b"owner notes")
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                for name, raw in files.items():
                    archive.writestr("repo/MOCHI 2.0/mochi_model/academy_data/" + name, raw)
                archive.writestr("repo/MOCHI 2.0/mochi_model/academy_data/my_notes.txt", b"replace")
            changed = update.newer_files(buffer.getvalue())
            self.assertEqual(set(changed), {"mochi_model/academy_data/" + name for name in files})
            backup = update.install_files(changed)
            for name, content in files.items():
                self.assertEqual((data / name).read_bytes(), content)
                self.assertEqual((backup / "mochi_model/academy_data" / name).read_bytes(), b"old bundled")
            self.assertEqual((data / "my_notes.txt").read_bytes(), b"owner notes")

    def test_openvoice_runtime_and_missing_reference_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            app = root / update.FOLDER
            app.mkdir()
            (root / "MOCHI Voice Sample 1.mp4").write_bytes(b"owner")
            with patch.object(update, "HERE", app):
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, "w") as archive:
                    archive.writestr("repo/OpenVoice-main/LICENSE", "MIT")
                    archive.writestr("repo/OpenVoice-main/openvoice/models.py", "reviewed")
                    archive.writestr("repo/OpenVoice-main/demo.py", "ignored")
                    archive.writestr("repo/OpenVoice-main/checkpoints/model.pth", "ignored")
                    archive.writestr("repo/MOCHI Voice Sample 1.mp4", b"default")
                    archive.writestr("repo/MOCHI Voice Sample 2.mp4", b"default")
                changed = update.newer_files(buffer.getvalue())
                self.assertEqual(set(changed), {"OpenVoice-main/LICENSE", "OpenVoice-main/openvoice/models.py", "MOCHI Voice Sample 2.mp4"})
                update.install_files(changed)
                self.assertEqual((root / "MOCHI Voice Sample 1.mp4").read_bytes(), b"owner")
                self.assertEqual((app / "MOCHI Voice Sample 2.mp4").read_bytes(), b"default")

    def test_newer_files_rejects_archive_symbolic_links(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            entry = zipfile.ZipInfo("repo/MOCHI 2.0/mochi_model/launch.py")
            entry.create_system = 3
            entry.external_attr = (0o120777 << 16)
            archive.writestr(entry, "outside-target")
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            update.newer_files(buffer.getvalue())

    def test_windows_alias_paths_rejected_and_case_collisions_detected(self):
        for name in ("mochi_model/data./memory.json", "mochi_model/NUL.py",
                     "mochi_model//launch.py", "mochi_model/./launch.py"):
            self.assertFalse(update.wanted(name))
        with tempfile.TemporaryDirectory() as directory, patch.object(update, "HERE", Path(directory)):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                archive.writestr("repo/MOCHI 2.0/mochi_model/launch.py", "a")
                archive.writestr("repo/MOCHI 2.0/mochi_model/LAUNCH.py", "b")
            with self.assertRaisesRegex(ValueError, "duplicate path"):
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

    def test_repository_interface_is_updated_in_place(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            app = root / update.FOLDER
            app.mkdir()
            primary = root / update.INTERFACE
            primary.write_bytes(b"old interface")
            with patch.object(update, "HERE", app):
                backup = update.install_files({update.INTERFACE: b"new interface"})
            self.assertEqual(primary.read_bytes(), b"new interface")
            self.assertFalse((app / update.INTERFACE).exists())
            self.assertEqual((backup / update.INTERFACE).read_bytes(), b"old interface")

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

    def test_nonregular_destination_rejected_before_any_write(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "run.py").write_bytes(b"old")
            (root / "update.py").mkdir()
            with patch.object(update, "HERE", root):
                with self.assertRaisesRegex(ValueError, "non-regular"):
                    update.install_files({"run.py": b"new", "update.py": b"new"})
            self.assertEqual((root / "run.py").read_bytes(), b"old")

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


    def test_failed_rollback_restores_other_files_and_blocks_relaunch(self):
        from mochi_model.runtime_guard import INCOMPLETE_UPDATE_NAME
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first, second, third = (root / name for name in ("run.py", "update.py", "bootstrap.py"))
            for target in (first, second, third):
                target.write_bytes(b"old")
            real = update._atomic_write
            def unreliable(target, content):
                if target == third and content == b"new":
                    raise OSError("installation failed")
                if target == second and content == b"old":
                    raise OSError("restore failed")
                return real(target, content)
            with patch.object(update, "HERE", root), patch.object(update, "_atomic_write", side_effect=unreliable):
                with self.assertRaisesRegex(OSError, "Rollback incomplete"):
                    update.install_files({name.name: b"new" for name in (first, second, third)})
                self.assertEqual(first.read_bytes(), b"old")
                self.assertEqual(third.read_bytes(), b"old")
                self.assertEqual(second.read_bytes(), b"new")
                self.assertTrue((root / INCOMPLETE_UPDATE_NAME).is_file())
                with patch.object(update, "_download") as download:
                    self.assertEqual(update.main(["--yes"]), 2)
                    download.assert_not_called()

    def test_archive_limits_checked_before_decompression(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("repo/MOCHI 2.0/run.py", b"a" * 10000)
        with patch.object(update, "MAX_TOTAL_UNPACKED", 100), patch.object(zipfile.ZipFile, "testzip") as testzip:
            with self.assertRaisesRegex(ValueError, "expands"):
                update.newer_files(buffer.getvalue())
            testzip.assert_not_called()
        with patch.object(update, "MAX_COMPRESSION_RATIO", 2), patch.object(zipfile.ZipFile, "testzip") as testzip:
            with self.assertRaisesRegex(ValueError, "compression ratio"):
                update.newer_files(buffer.getvalue())
            testzip.assert_not_called()


class SignedUpdateTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.private_key = Ed25519PrivateKey.generate()
        self.public_key = self.private_key.public_key()
        self.key_path = self.root / update.PUBLIC_KEY_NAME
        self.key_path.write_bytes(self.public_key.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
        root_patch = patch.object(update, "HERE", self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        self.target = self.root / "run.py"
        self.target.write_bytes(b"old")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("repo/MOCHI 2.0/run.py", b"new")
            archive.writestr("repo/MOCHI 2.0/" + update.PUBLIC_KEY_NAME, b"untrusted key")
            archive.writestr("repo/MOCHI 2.0/data/memory.json", b"not allowed")
        self.data = buffer.getvalue()
        self.signature = self.private_key.sign(update.signing_message(self.data))

    def test_valid_release_installs_only_allowed_files(self):
        trusted_before = self.key_path.read_bytes()
        with patch.object(update, "_download", side_effect=[self.signature, self.data]) as download:
            self.assertEqual(update.main(["--yes"]), 0)
        self.assertEqual(self.target.read_bytes(), b"new")
        self.assertEqual(self.key_path.read_bytes(), trusted_before)
        self.assertFalse((self.root / "data").exists())
        self.assertEqual(download.call_args_list[0].args, (update.SIGNATURE_SOURCE, 64))

    def test_signed_local_release_restores_real_language_assets_offline(self):
        from mochi_model import dictionary, formant
        app = Path(update.__file__).resolve().parent
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(update.LANGUAGE_ASSETS):
                archive.writestr("repo/MOCHI 2.0/" + path, (app / path).read_bytes())
            archive.writestr("repo/MOCHI 2.0/mochi_model/lexicon/unapproved.xzpart", b"ignored")
            archive.writestr("repo/MOCHI 2.0/mochi_model/build/model.pt", b"ignored")
            archive.writestr("repo/MOCHI 2.0/data/memory.json", b"overwrite attempt")
        data = buffer.getvalue()
        local = self.root / "release.zip"
        local.write_bytes(data)
        Path(str(local) + ".sig").write_bytes(self.private_key.sign(update.signing_message(data)))
        memory = self.root / "data/memory.json"
        memory.parent.mkdir()
        memory.write_bytes(b"owner memory")
        before = self.key_path.read_bytes()
        with patch.object(update, "_download", side_effect=AssertionError("network accessed")):
            self.assertEqual(update.main(["--archive", str(local), "--yes"]), 0)
            self.assertEqual(update.main(["--archive", str(local), "--yes"]), 0)
        for path in update.LANGUAGE_ASSETS:
            self.assertEqual((self.root / path).read_bytes(), (app / path).read_bytes())
        self.assertEqual(memory.read_bytes(), b"owner memory")
        self.assertEqual(self.key_path.read_bytes(), before)
        self.assertFalse((self.root / "mochi_model/lexicon/unapproved.xzpart").exists())
        self.assertFalse((self.root / "mochi_model/build/model.pt").exists())
        dictionary._database.cache_clear()
        formant.lexicon.cache_clear()
        try:
            with patch.object(dictionary, "ROOT", self.root / "mochi_model/lexicon"), patch.object(
                    formant, "DATA", self.root / "mochi_model/pronunciation"):
                answer = dictionary.handle("Sense: distinction | earned an honor")
                self.assertIn("high status", answer.lower())
                self.assertIn("Princeton WordNet", answer)
                self.assertIn("because", formant.lexicon())
                audio = formant.synthesize("Because learning matters.")
                self.assertTrue(audio.startswith(b"RIFF"))
                self.assertGreater(len(audio), 1000)
        finally:
            dictionary._database.cache_clear()
            formant.lexicon.cache_clear()

    def test_local_archive_rejects_tampering_and_does_not_fall_back_online(self):
        local = self.root / "release.zip"
        local.write_bytes(self.data + b"tampered")
        Path(str(local) + ".sig").write_bytes(self.signature)
        with patch.object(update, "_download", side_effect=AssertionError("network accessed")):
            self.assertEqual(update.main(["--archive", str(local), "--yes"]), 2)
        self.assertEqual(self.target.read_bytes(), b"old")

    def test_missing_local_archive_is_not_reported_as_success(self):
        with patch.object(update, "_download", side_effect=AssertionError("network accessed")):
            self.assertEqual(update.main(["--archive", str(self.root / "missing.zip"), "--yes"]), 2)
        self.assertEqual(self.target.read_bytes(), b"old")

    def test_tampered_archive_and_wrong_key_are_rejected_before_zip_processing(self):
        wrong_signature = Ed25519PrivateKey.generate().sign(update.signing_message(self.data))
        for signature, data in [(self.signature, self.data + b"tamper"), (wrong_signature, self.data)]:
            with self.subTest(signature=signature == self.signature):
                with patch.object(update, "_download", side_effect=[signature, data]), patch.object(update, "newer_files") as stage:
                    self.assertEqual(update.main(["--yes"]), 0)
                    stage.assert_not_called()
                self.assertEqual(self.target.read_bytes(), b"old")

    def test_missing_or_invalid_key_never_downloads(self):
        self.key_path.unlink()
        with patch.object(update, "_download") as download:
            self.assertEqual(update.main(["--yes"]), 0)
            download.assert_not_called()
        self.key_path.write_text("invalid PEM")
        with patch.object(update, "_download") as download:
            self.assertEqual(update.main(["--yes"]), 0)
            download.assert_not_called()
        self.assertEqual(self.target.read_bytes(), b"old")

    def test_missing_or_malformed_signature_never_downloads_archive(self):
        for result in (OSError("release not found"), b"short"):
            with self.subTest(result=result):
                with patch.object(update, "_download", side_effect=[result]) as download, patch.object(update, "newer_files") as stage:
                    self.assertEqual(update.main(["--yes"]), 0)
                    stage.assert_not_called()
                    download.assert_called_once_with(update.SIGNATURE_SOURCE, 64)
                self.assertEqual(self.target.read_bytes(), b"old")

    def test_owner_signing_tool_matches_updater(self):
        tool = Path(__file__).resolve().parents[2] / "tools" / "sign_update.py"
        spec = importlib.util.spec_from_file_location("sign_update", tool)
        signer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(signer)
        archive = self.root / "mochi-update.zip"
        archive.write_bytes(self.data)
        private = self.root / "signing.private.pem"
        public = self.root / "signing-public.pem"
        with patch.object(signer.getpass, "getpass", return_value="ephemeral-test-password"):
            signer.generate(private, public)
            signature_file = signer.sign(private, archive)
        self.key_path.write_bytes(public.read_bytes())
        update.verify_update(self.data, signature_file.read_bytes(), update._trusted_public_key())
        self.assertIn(b"ENCRYPTED PRIVATE KEY", private.read_bytes())
        with self.assertRaises(ValueError):
            signer.sign(private, archive)

    def test_download_limit_rejects_oversized_asset(self):
        with patch.object(update.urllib.request, "urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b"x" * 65
            with self.assertRaisesRegex(ValueError, "size limit"):
                update._download(update.SIGNATURE_SOURCE, 64)


if __name__ == "__main__":
    unittest.main()
