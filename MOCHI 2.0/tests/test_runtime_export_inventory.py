"""Read-only contract for the committed-tree runtime exporter and updater."""
import importlib.util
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
               "background.py","background_launcher.py","offline_bundle.py","compositional_reference.py","ollama_install.py",
               "offline_install_manifest.json")
        for name in names:
            path=f"mochi_model/{name}"
            self.assertIn(exporter.APP+path,exporter.required_paths(),name)
            self.assertTrue(exporter.included(exporter.APP+path),name)
            self.assertTrue(update.wanted(path),name)
        self.assertIn(exporter.APP+exporter.references.DATA_PACK_PATH,exporter.required_paths())
        self.assertTrue(update.wanted(exporter.references.DATA_PACK_PATH))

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
