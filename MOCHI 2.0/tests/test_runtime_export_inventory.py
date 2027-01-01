"""Read-only contract for the committed-tree runtime exporter and updater."""
import importlib.util
import io
import zipfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import update

ROOT=Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location("runtime_export_contract",ROOT/"tools"/"export_runtime.py")
exporter=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(exporter)

class RuntimeExportInventory(unittest.TestCase):
    def test_launcher_modules_are_required_and_update_allowed(self):
        names=("desktop.js","hud_i18n.js","translation_display.py","translation_provenance.py",
               "bilingual.py","latin_reference.py","italian.py","sumerian_reference.py",
               "background.py","background_launcher.py","capabilities.py","offline_bundle.py","compositional_reference.py","ollama_install.py",
               "offline_install_manifest.json")
        for name in names:
            path=f"mochi_model/{name}"
            self.assertIn(exporter.APP+path,exporter.required_paths(),name)
            self.assertTrue(exporter.included(exporter.APP+path),name)
            self.assertTrue(update.wanted(path),name)
        self.assertIn(exporter.APP+exporter.references.DATA_PACK_PATH,exporter.required_paths())
        self.assertTrue(update.wanted(exporter.references.DATA_PACK_PATH))

    def test_only_curated_shortcut_icons_export_and_update(self):
        expected={"icons/mochi.ico","icons/run.ico","icons/updater.ico"}
        self.assertEqual(set(exporter.SHORTCUT_ICONS),expected)
        self.assertEqual(set(update.SHORTCUT_ICONS),expected)
        for path in expected:
            self.assertIn(exporter.APP+path,exporter.required_paths())
            self.assertTrue(exporter.included(exporter.APP+path))
            self.assertTrue(update.wanted(path))
        for path in ("icons/custom.ico","mochi_model/unknown.ico","icons/../icons/run.ico",
                     "icons/updater.ICO","icons/setup.exe","data/icon.ico","icons/user.lnk"):
            self.assertFalse(exporter.included(exporter.APP+path),path)
            self.assertFalse(update.wanted(path),path)

    def test_signed_update_inventory_changes_only_shipped_icon_paths(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(update,"HERE",Path(folder)):
            root=Path(folder)
            (root/"icons").mkdir()
            custom=root/"icons"/"custom.ico"
            custom.write_bytes(b"owner icon")
            assets={path:(ROOT/"MOCHI 2.0"/path).read_bytes() for path in update.SHORTCUT_ICONS}
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,"w") as archive:
                for path,raw in assets.items():
                    archive.writestr("repo/MOCHI 2.0/"+path,raw)
                archive.writestr("repo/MOCHI 2.0/icons/custom.ico",b"overwrite")
                archive.writestr("repo/MOCHI 2.0/icons/extra.ico",b"ignore")
            changed=update.newer_files(buf.getvalue())
            self.assertEqual(changed,assets)
            update.install_files(changed)
            self.assertEqual(custom.read_bytes(),b"owner icon")
            self.assertFalse((root/"icons"/"extra.ico").exists())
            for path,raw in assets.items():
                self.assertEqual((root/path).read_bytes(),raw)

    def test_runtime_data_and_generated_originals_stay_separate(self):
        for path in ("data/memory.json","data/private_sources/MOCHI-private-compositional-facts-50000.zip","offline-kit/requirements.lock",
                     ".mochi-background/startup.log",
                     "mochi_model/.mochi-private/state.json","mochi_model/Data/owner.json",
                     "mochi_model/tests/private.json","mochi_model/build/mochi_tiny_v2.pt",
                     "mochi_model/extension/manifest.json","tests/test_runtime_export_inventory.py"):
            self.assertFalse(exporter.included(exporter.APP+path),path)
        for name in exporter.packs.ORIGINAL_ARCHIVES:
            self.assertNotIn(exporter.APP+"packs/"+name,exporter.required_paths())
        for ident in exporter.packs.ORIGINAL_BOOKS:
            self.assertFalse(exporter.included(exporter.packs.original_source_path(ident).as_posix()))
        for path in ("data/memory.json","data/private_sources/MOCHI-private-compositional-facts-50000.zip","offline-kit/requirements.lock",
                     ".mochi-background/startup.log","tests/example.py","mochi_model/build/mochi_tiny_v1.pt"):
            self.assertFalse(update.wanted(path),path)

    def test_missing_runtime_module_refuses_before_opening_zip(self):
        paths=sorted(exporter.required_paths()-{exporter.APP+"mochi_model/desktop.js"})
        def fake_git(*args):
            if args[0]=="rev-parse":return b"f"*40
            if args[0]=="ls-tree":
                return b"\0".join(b"100644 blob "+b"a"*40+b"\t"+p.encode() for p in paths)+b"\0"
            if args[:2]==("cat-file","-s"):return b"1"
            raise AssertionError(args)
        with tempfile.TemporaryDirectory() as tmp,patch.object(exporter,"git",fake_git):
            target=Path(tmp)/"never.zip"
            with self.assertRaisesRegex(ValueError,"desktop.js"):
                exporter.export("fixture",target,None)
            self.assertFalse(target.exists())
            self.assertFalse(target.with_name("never.zip.partial").exists())
