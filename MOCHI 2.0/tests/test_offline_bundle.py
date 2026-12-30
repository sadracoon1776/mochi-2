"""Verify Windows kit boundaries with disposable data and mocked installer."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi_model import bootstrap, offline_bundle


class OfflineBundleTests(unittest.TestCase):
    def fixture(self, root):
        kit = root / "kit"
        kit.mkdir()
        files = {
            "requirements.lock": b"fixture dependency lock\n",
            "wheels/example-1-py3-none-any.whl": b"fixture wheel",
            "assets/reference/fixture.txt": b"fixture reference",
            "assets/voice/vosk-model-small-en-us-0.15/README": b"fixture speech",
        }
        rows=[]
        for name, value in files.items():
            p=kit/name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(value)
            rows.append({"file":name,"bytes":len(value),"sha256":hashlib.sha256(value).hexdigest()})
        manifest=root/"manifest.json"
        manifest.write_text(json.dumps({"format":"mochi-offline-win-amd64-cp313/1","files":rows}))
        return kit,manifest,rows

    def test_install_is_hash_bound_and_no_index(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); kit,manifest,rows=self.fixture(root); data=root/"data"
            with patch.object(offline_bundle,"compatible",return_value=True),patch.object(offline_bundle.subprocess,"run") as run:
                offline_bundle.install(kit,data,manifest=manifest)
                install=run.call_args_list[0].args[0]
                self.assertIn("--no-index",install)
                self.assertIn("--require-hashes",install)
                self.assertIn("--only-binary=:all:",install)
                self.assertNotIn("--index-url",install)
                self.assertEqual(run.call_count,2)
                self.assertEqual((data/"reference/fixture.txt").read_bytes(),b"fixture reference")
                before=(data/"reference/fixture.txt").stat().st_mtime_ns
                offline_bundle.install(kit,data,manifest=manifest)
                self.assertEqual((data/"reference/fixture.txt").stat().st_mtime_ns,before)

    def test_modified_wheel_stops_before_pip_or_copy(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);kit,manifest,rows=self.fixture(root); data=root/"data"
            (kit/"wheels/example-1-py3-none-any.whl").write_bytes(b"tampered wheel")
            with patch.object(offline_bundle,"compatible",return_value=True),patch.object(offline_bundle.subprocess,"run") as run:
                with self.assertRaisesRegex(ValueError,"Missing or modified"):
                    offline_bundle.install(kit,data,manifest=manifest)
                run.assert_not_called()
            self.assertFalse(data.exists())

    def test_personal_conflict_before_install(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);kit,manifest,rows=self.fixture(root);data=root/"data"
            path=data/"reference/fixture.txt";path.parent.mkdir(parents=True);path.write_text("personal")
            with patch.object(offline_bundle,"compatible",return_value=True),patch.object(offline_bundle.subprocess,"run") as run:
                with self.assertRaisesRegex(ValueError,"Existing personal asset differs"):
                    offline_bundle.install(kit,data,manifest=manifest)
                run.assert_not_called()
            self.assertEqual(path.read_text(),"personal")

    def test_path_escape_rejected_even_in_test_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);kit,manifest,rows=self.fixture(root)
            rows[2]["file"]="assets/reference/../../file.txt"
            manifest.write_text(json.dumps({"format":"mochi-offline-win-amd64-cp313/1","files":rows}))
            with self.assertRaisesRegex(ValueError,"Unsafe"):
                offline_bundle.verify(kit,manifest)
            self.assertFalse((root/"file.txt").exists())

    def test_platform_and_mode_validation_before_boot(self):
        with patch.object(offline_bundle,"compatible",return_value=False):
            self.assertEqual(bootstrap.main(["--offline-kit","fixture"]),2)
        with patch.object(offline_bundle,"compatible",return_value=True):
            self.assertEqual(bootstrap.main(["--offline-kit","fixture","--update"]),2)

    def test_shipped_manifest_has_expected_components(self):
        rows=offline_bundle._manifest()
        files={r["file"] for r in rows}
        self.assertIn("assets/reference/MOCHI-Latin-Lewis-Short.sqlite3.xz",files)
        self.assertIn("assets/voice/openvoice/en_US-amy-medium.onnx",files)
        self.assertIn("assets/voice/vosk-model-small-en-us-0.15/am/final.mdl",files)
        self.assertTrue(any(name.startswith("wheels/torch-") and "cp313" in name for name in files))
        self.assertEqual(sum(name.startswith("wheels/") for name in files),30)


if __name__=="__main__":unittest.main()
