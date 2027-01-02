"""The signed updater must deliver precisely the original palette and font."""
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from mochi_model import cuneiform_lookup as lookup
import update

ROOT=Path(__file__).resolve().parents[1]
PREFIX="repo/MOCHI 2.0/"

def payload(assets):
    b=io.BytesIO()
    with zipfile.ZipFile(b,"w",compression=zipfile.ZIP_DEFLATED) as z:
        for name,raw in assets.items():z.writestr(PREFIX+name,raw)
    return b.getvalue()

class CuneiformUpdateDelivery(unittest.TestCase):
    def setUp(self):
        self.assets={name:(ROOT/name).read_bytes() for name in update.CUNEIFORM_ASSETS}
        self.assets[update.CUNEIFORM_LOOKUP]=(ROOT/update.CUNEIFORM_LOOKUP).read_bytes()
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.patch=patch.object(update,"HERE",self.root);self.patch.start();self.addCleanup(self.patch.stop)

    def test_actual_signed_update_to_existing_install_and_offline_lookup(self):
        private=Ed25519PrivateKey.generate()
        (self.root/update.PUBLIC_KEY_NAME).write_bytes(private.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        (self.root/"data").mkdir();owner=self.root/"data/memory.json";owner.write_bytes(b"owner")
        archive=self.root/"release.zip";raw=payload({**self.assets,"data/memory.json":b"replace","mochi_model/unapproved.otf":b"ignore"})
        archive.write_bytes(raw)
        archive.with_suffix(".zip.sig").write_bytes(private.sign(update.signing_message(raw)))
        with patch.object(update,"_download",side_effect=AssertionError("no download")):
            self.assertEqual(update.main(["--archive",str(archive),"--yes"]),0)
        self.assertEqual(owner.read_bytes(),b"owner")
        self.assertFalse((self.root/"mochi_model/unapproved.otf").exists())
        for name,content in self.assets.items():self.assertEqual((self.root/name).read_bytes(),content)
        self.assertIsNotNone(lookup._read_pack(self.root/"mochi_model/palette.json.zlib")["entries"])
        self.assertEqual(update.newer_files(raw),{})

    def test_missing_tampered_case_variant_and_owner_modified_rejected(self):
        for path in update.CUNEIFORM_ASSETS:
            with self.subTest(path=path):
                with self.assertRaisesRegex(ValueError,"missing pinned cuneiform"):
                    update.newer_files(payload({k:v for k,v in self.assets.items() if k!=path}))
                raw=self.assets[path]
                with self.assertRaises(ValueError):
                    update.newer_files(payload({**self.assets,path:raw[:-1]+bytes([raw[-1]^1])}))
                with self.assertRaisesRegex(ValueError,"noncanonical"):
                    update.newer_files(payload({**self.assets,path.upper():raw}))
                self.assertFalse((self.root/path).exists())
        with self.assertRaisesRegex(ValueError,"noncanonical"):
            update.newer_files(payload({**self.assets,update.CUNEIFORM_LOOKUP.upper():self.assets[update.CUNEIFORM_LOOKUP]}))
        update.install_files(update.newer_files(payload(self.assets)))
        modified=self.root/"mochi_model/palette.json.zlib";modified.write_bytes(b"owner")
        with self.assertRaisesRegex(ValueError,"differs"):update.newer_files(payload(self.assets))
        self.assertEqual(modified.read_bytes(),b"owner")
        for path in ("mochi_model/other.otf","mochi_model/other.zlib","mochi_model/other.md"):
            self.assertFalse(update.wanted(path))
