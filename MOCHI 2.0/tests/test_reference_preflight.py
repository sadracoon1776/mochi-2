import hashlib
import io
import json
import os
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import update
from mochi_model import academy, packs, reference_preflight as references


@contextmanager
def isolated_bootstrap_process():
    """Bootstrap deliberately sets offline flags and cwd; never leak them to other tests."""
    cwd = Path.cwd()
    environment = dict(os.environ)
    with patch.dict(os.environ):
        try:
            yield
        finally:
            os.chdir(cwd)
    assert Path.cwd() == cwd and dict(os.environ) == environment


class OpeningReferencesTests(unittest.TestCase):
    def test_inventory_covers_all_current_shipped_references(self):
        root = references.ROOT
        count, size = references.verify(root)
        self.assertEqual(count, 45)
        self.assertGreater(size, 8_000_000)
        self.assertEqual(set(references.PACK_IDS) | {"star-trek-data","world-home-cooking","practical-home-trail","history-civics"}, set(packs.BUNDLED_PACKS))
        self.assertEqual({row["file"] for row in academy.catalog().values() if "archive" not in row} |
                         {"catalog.json", "lessons.json", "training_qa.txt"},
                         set(references.ACADEMY_NAMES))
        self.assertEqual(references.verify_data_pack(root), references.DATA_PACK_ROW[0])
        self.assertEqual(references.verify_cookbook_pack(root), references.COOKBOOK_PACK_ROW[0])
        self.assertTrue(update.wanted(references.COOKBOOK_PACK_PATH))
        self.assertEqual(references.verify_practical_pack(root),references.PRACTICAL_PACK_ROW[0])
        self.assertTrue(update.wanted(references.PRACTICAL_PACK_PATH))
        self.assertEqual(references.verify_history_civics(root),references.HISTORY_CIVICS_ROW[0])
        self.assertTrue(update.wanted(references.HISTORY_CIVICS_PATH))
        self.assertEqual(references.verify_classics(root),references.CLASSICS_ROW[0])
        self.assertTrue(update.wanted(references.CLASSICS_PATH))
        self.assertEqual(references.verify_italian(root),references.ITALIAN_ROW[0])
        self.assertTrue(update.wanted(references.ITALIAN_PATH))
        for name in references.PATHS:
            self.assertTrue(update.wanted(name), name)

    def archive(self, *, omit=None, tamper=None, revised=None):
        root = references.ROOT
        rows = json.loads((root / references.MANIFEST).read_bytes())
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for row in rows["files"]:
                name = row["path"]
                if name == omit:
                    continue
                raw = (root / name).read_bytes()
                if name == revised:
                    raw += b"updated shipped archive"
                    row.update(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
                if name == tamper:
                    raw += b"tampering"
                z.writestr("repo/MOCHI 2.0/" + name, raw)
            for archive_name, records in packs.ORIGINAL_ARCHIVES.items():
                if omit == "packs/"+archive_name:
                    continue
                full=io.BytesIO()
                with zipfile.ZipFile(full,"w",compression=zipfile.ZIP_DEFLATED) as books:
                    for ident in records:
                        books.writestr(records[ident][0],packs._full_book_bytes(ident))
                z.writestr("repo/MOCHI 2.0/packs/"+archive_name,full.getvalue())
            if omit != references.TAXONOMY_PATH:
                raw = (root / references.TAXONOMY_PATH).read_bytes()
                if tamper == references.TAXONOMY_PATH:
                    raw += b"tampering"
                z.writestr("repo/MOCHI 2.0/" + references.TAXONOMY_PATH, raw)
            if omit != references.DATA_PACK_PATH:
                raw = (root / references.DATA_PACK_PATH).read_bytes()
                if tamper == references.DATA_PACK_PATH:
                    raw += b"tampering"
                z.writestr("repo/MOCHI 2.0/" + references.DATA_PACK_PATH, raw)
            if omit != references.COOKBOOK_PACK_PATH:
                raw = (root / references.COOKBOOK_PACK_PATH).read_bytes()
                if tamper == references.COOKBOOK_PACK_PATH:
                    raw += b"tampering"
                z.writestr("repo/MOCHI 2.0/" + references.COOKBOOK_PACK_PATH, raw)
            for companion in (references.FOUNDATIONS_FILES | {references.GEOGRAPHY_PATH, references.PRACTICAL_PACK_PATH, references.HISTORY_CIVICS_PATH, references.CLASSICS_PATH, references.ITALIAN_PATH}) - {omit}:
                raw = (root / companion).read_bytes()
                if tamper == companion:
                    raw += b"tampering"
                z.writestr("repo/MOCHI 2.0/" + companion, raw)
            z.writestr("repo/MOCHI 2.0/" + references.MANIFEST, json.dumps(rows))
            z.writestr("repo/MOCHI 2.0/data/memory.json", b"do not install")
            z.writestr("repo/MOCHI 2.0/packs/custom.zip", b"new custom")
        return buf.getvalue()

    def test_clean_update_restores_every_asset_without_network_or_owner_changes(self):
        with tempfile.TemporaryDirectory() as d, patch.object(update, "HERE", Path(d)):
            root = Path(d)
            (root / "packs").mkdir()
            (root / "packs/custom.zip").write_bytes(b"owner custom")
            (root / "data").mkdir()
            (root / "data/memory.json").write_bytes(b"owner memory")
            archive = self.archive()
            changed = update.newer_files(archive)
            self.assertEqual(set(changed), references.PATHS | {references.MANIFEST, references.TAXONOMY_PATH, references.DATA_PACK_PATH, references.COOKBOOK_PACK_PATH, references.GEOGRAPHY_PATH, references.PRACTICAL_PACK_PATH, references.HISTORY_CIVICS_PATH, references.CLASSICS_PATH, references.ITALIAN_PATH} | references.FOUNDATIONS_FILES | {"packs/"+name for name in packs.ORIGINAL_ARCHIVES})
            update.install_files(changed)
            self.assertEqual(references.verify(root)[0], 45)
            self.assertEqual(references.verify_geography(root), references.GEOGRAPHY_ROW[0])
            self.assertEqual(update.newer_files(archive), {})
            self.assertEqual((root / "data/memory.json").read_bytes(), b"owner memory")
            self.assertEqual((root / "packs/custom.zip").read_bytes(), b"owner custom")
            with patch.object(update, "_download", side_effect=AssertionError("network")):
                self.assertEqual(update.main(["--verify-references"]), 0)
            missing = root / "mochi_model/academy_data/fables.txt.gz"
            missing.unlink()
            self.assertEqual(update.main(["--verify-references"]), 2)
            update.install_files(update.newer_files(archive))
            self.assertEqual(references.verify(root)[0], 45)

    def test_missing_and_tampered_signed_inventory_refused_before_any_write(self):
        name = "mochi_model/academy_data/fables.txt.gz"
        with tempfile.TemporaryDirectory() as d, patch.object(update, "HERE", Path(d)):
            for archive in (self.archive(omit=name), self.archive(tamper=name),
                            self.archive(omit="packs/"+packs.ACADEMY_ORIGINAL_ARCHIVE),
                            self.archive(omit=references.TAXONOMY_PATH),
                            self.archive(tamper=references.TAXONOMY_PATH),
                            self.archive(omit=references.DATA_PACK_PATH),
                            self.archive(tamper=references.DATA_PACK_PATH),
                            self.archive(omit=references.COOKBOOK_PACK_PATH),
                            self.archive(tamper=references.COOKBOOK_PACK_PATH),
                            self.archive(omit=references.PRACTICAL_PACK_PATH),
                            self.archive(tamper=references.PRACTICAL_PACK_PATH),
                            self.archive(omit=references.HISTORY_CIVICS_PATH),
                            self.archive(tamper=references.HISTORY_CIVICS_PATH),
                            self.archive(omit=references.CLASSICS_PATH),
                            self.archive(tamper=references.CLASSICS_PATH),
                            self.archive(omit=references.ITALIAN_PATH),
                            self.archive(tamper=references.ITALIAN_PATH),
                            self.archive(omit=references.FOUNDATIONS_PATH),
                            self.archive(tamper=references.FOUNDATIONS_PATH),
                            self.archive(omit=references.FOUNDATIONS_MANIFEST),
                            self.archive(tamper=references.FOUNDATIONS_MANIFEST)):
                with self.assertRaises(ValueError):
                    update.newer_files(archive)
                self.assertEqual(list(Path(d).iterdir()), [])

    def test_pinned_companion_case_variant_refused_before_any_write(self):
        raw=(references.ROOT / references.TAXONOMY_PATH).read_bytes()
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w") as z:
            z.writestr("repo/MOCHI 2.0/" + references.TAXONOMY_PATH.replace("noun-hypernyms","Noun-Hypernyms"),raw)
        with tempfile.TemporaryDirectory() as d, patch.object(update,"HERE",Path(d)):
            with self.assertRaisesRegex(ValueError,"noncanonical case"):
                update.newer_files(buf.getvalue())
            self.assertEqual(list(Path(d).iterdir()),[])

    def test_shipped_zip_refreshes_but_owner_modified_zip_is_preserved(self):
        name = "packs/musical-glossary.zip"
        with tempfile.TemporaryDirectory() as d, patch.object(update, "HERE", Path(d)):
            root = Path(d)
            update.install_files(update.newer_files(self.archive()))
            revised = self.archive(revised=name)
            changed = update.newer_files(revised)
            self.assertIn(name, changed)
            original = (root / name).read_bytes()
            backup = update.install_files(changed)
            self.assertEqual((backup / name).read_bytes(), original)
            self.assertEqual(references.verify(root)[0], 45)
            (root / name).write_bytes(b"owner customized")
            with self.assertRaisesRegex(ValueError, "differs from the shipped version"):
                update.newer_files(self.archive())
            self.assertEqual((root / name).read_bytes(), b"owner customized")

    def test_cookbook_opening_preflight_before_dependencies(self):
        from mochi_model import bootstrap
        with tempfile.TemporaryDirectory() as d, patch.object(update, "HERE", Path(d)), isolated_bootstrap_process():
            root = Path(d)
            update.install_files(update.newer_files(self.archive()))
            with patch.object(bootstrap, "ROOT", root), patch.object(bootstrap, "_existing_mochi", return_value=False), patch.object(bootstrap, "_enter_venv", return_value=0) as venv, patch.object(update, "_download", side_effect=AssertionError("network")):
                self.assertEqual(bootstrap.main(["--offline", "--skip-dependencies", "--no-ollama"]), 0)
                venv.assert_called_once()
                venv.reset_mock()
                cookbook = root / references.COOKBOOK_PACK_PATH
                original = cookbook.read_bytes()
                for bad in (None, b"tampered"):
                    if bad is None:
                        cookbook.unlink()
                    else:
                        cookbook.write_bytes(bad)
                    self.assertEqual(bootstrap.main(["--offline", "--skip-dependencies", "--no-ollama"]), 2)
                    self.assertEqual(update.main(["--verify-references"]), 2)
                    venv.assert_not_called()
                self.assertEqual(cookbook.read_bytes(), b"tampered")
                self.assertRaisesRegex(ValueError, "differs from the shipped", update.newer_files, self.archive())
                self.assertEqual(cookbook.read_bytes(), b"tampered")
                cookbook.unlink()
                update.install_files(update.newer_files(self.archive()))
                self.assertEqual(cookbook.read_bytes(), original)
                self.assertEqual(update.main(["--verify-references"]), 0)
                self.assertFalse((root / "data").exists())

    def test_cookbook_candidate_code_pin_and_downgrade(self):
        code = (references.ROOT / references.PREFLIGHT_PATH).read_bytes()
        old = (references.ROOT / references.COOKBOOK_PACK_PATH).read_bytes()
        new = old + b"test fixture revision"
        pin = (len(new), hashlib.sha256(new).hexdigest())
        revised = code.replace(
            f'COOKBOOK_PACK_ROW = ({references.COOKBOOK_PACK_ROW[0]}, "{references.COOKBOOK_PACK_ROW[1]}")'.encode(),
            f'COOKBOOK_PACK_ROW = ({pin[0]}, "{pin[1]}")'.encode())
        no_pin = code.replace(b"COOKBOOK_PACK_ROW =", b"REMOVED_COOKBOOK_ROW =")
        def archive(files):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf,"w") as z:
                for path, raw in files.items():
                    z.writestr("repo/MOCHI 2.0/"+path,raw)
            return buf.getvalue()
        with tempfile.TemporaryDirectory() as d, patch.object(update,"HERE",Path(d)):
            root = Path(d)
            target = root / references.COOKBOOK_PACK_PATH
            target.parent.mkdir()
            target.write_bytes(old)
            for bad in ({references.PREFLIGHT_PATH:no_pin},
                        {references.PREFLIGHT_PATH:revised},
                        {references.PREFLIGHT_PATH:revised,references.COOKBOOK_PACK_PATH:old},
                        {references.COOKBOOK_PACK_PATH.upper():old}):
                with self.assertRaises(ValueError):
                    update.newer_files(archive(bad))
                self.assertEqual(target.read_bytes(),old)
            good={references.PREFLIGHT_PATH:revised,references.COOKBOOK_PACK_PATH:new}
            changed=update.newer_files(archive(good))
            self.assertEqual(changed,good)
            backup=update.install_files(changed)
            self.assertEqual(target.read_bytes(),new)
            self.assertEqual((backup/references.COOKBOOK_PACK_PATH).read_bytes(),old)

    def test_practical_opening_and_owner_archive_preservation(self):
        from mochi_model import bootstrap
        with tempfile.TemporaryDirectory() as d, patch.object(update, "HERE", Path(d)), isolated_bootstrap_process():
            root=Path(d); archive=self.archive()
            update.install_files(update.newer_files(archive))
            target=root/references.PRACTICAL_PACK_PATH
            original=target.read_bytes()
            with patch.object(bootstrap,"ROOT",root), patch.object(bootstrap,"_existing_mochi",return_value=False), patch.object(bootstrap,"_enter_venv",return_value=0) as venv, patch.object(update,"_download",side_effect=AssertionError("network")):
                for bad in (None,b"custom local archive"):
                    if bad is None: target.unlink()
                    else: target.write_bytes(bad)
                    self.assertEqual(bootstrap.main(["--offline","--skip-dependencies","--no-ollama"]),2)
                    self.assertEqual(update.main(["--verify-references"]),2)
                    venv.assert_not_called()
                self.assertRaisesRegex(ValueError,"Existing practical archive differs",update.newer_files,archive)
                self.assertEqual(target.read_bytes(),b"custom local archive")
                target.unlink()
                update.install_files(update.newer_files(archive))
                self.assertEqual(target.read_bytes(),original)
                self.assertEqual(update.main(["--verify-references"]),0)
                self.assertEqual(bootstrap.main(["--offline","--skip-dependencies","--no-ollama"]),0)
                venv.assert_called_once()

    def test_cookbook_legacy_pin_migration_only_to_exact_current_row(self):
        # Synthetic previous bytes exercise the transition independently of
        # retained unpublished/old source archives. Exact stage3 original is
        # additionally checked by the release signed migration evidence.
        archive=self.archive()
        prior=b"synthetic prior archive"
        prior_row=(len(prior),hashlib.sha256(prior).hexdigest())
        with tempfile.TemporaryDirectory() as d, patch.object(update,"HERE",Path(d)), patch.object(references,"COOKBOOK_PREVIOUS_ROW",prior_row):
            root=Path(d); target=root/references.COOKBOOK_PACK_PATH
            target.parent.mkdir();target.write_bytes(prior)
            changed=update.newer_files(archive)
            self.assertIn(references.COOKBOOK_PACK_PATH,changed)
            backup=update.install_files(changed)
            self.assertEqual((backup/references.COOKBOOK_PACK_PATH).read_bytes(),prior)
            self.assertEqual(update.newer_files(archive),{})
            target.write_bytes(prior+b"tamper")
            self.assertRaisesRegex(ValueError,"Existing cookbook archive differs",update.newer_files,archive)
            self.assertEqual(target.read_bytes(),prior+b"tamper")
