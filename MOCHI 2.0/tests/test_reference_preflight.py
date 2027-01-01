import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import update
from mochi_model import academy, packs, reference_preflight as references


class OpeningReferencesTests(unittest.TestCase):
    def test_inventory_covers_all_current_shipped_references(self):
        root = references.ROOT
        count, size = references.verify(root)
        self.assertEqual(count, 45)
        self.assertGreater(size, 8_000_000)
        self.assertEqual(set(references.PACK_IDS) | {"star-trek-data","world-home-cooking"}, set(packs.BUNDLED_PACKS))
        self.assertEqual({row["file"] for row in academy.catalog().values()} |
                         {"catalog.json", "lessons.json", "training_qa.txt"},
                         set(references.ACADEMY_NAMES))
        self.assertEqual(references.verify_data_pack(root), references.DATA_PACK_ROW[0])
        self.assertEqual(references.verify_cookbook_pack(root), references.COOKBOOK_PACK_ROW[0])
        self.assertTrue(update.wanted(references.COOKBOOK_PACK_PATH))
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
            for companion in references.FOUNDATIONS_FILES - {omit}:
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
            self.assertEqual(set(changed), references.PATHS | {references.MANIFEST, references.TAXONOMY_PATH, references.DATA_PACK_PATH} | references.FOUNDATIONS_FILES | {"packs/"+name for name in packs.ORIGINAL_ARCHIVES})
            update.install_files(changed)
            self.assertEqual(references.verify(root)[0], 45)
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
