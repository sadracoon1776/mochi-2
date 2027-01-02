"""Read-only contract for the committed-tree runtime exporter and updater."""
import importlib.util
import io
import json
import hashlib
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
KIT_SPEC=importlib.util.spec_from_file_location("offline_kit_contract",ROOT/"tools"/"build_offline_kit.py")
kit_builder=importlib.util.module_from_spec(KIT_SPEC)
KIT_SPEC.loader.exec_module(kit_builder)

class RuntimeExportInventory(unittest.TestCase):
    def test_launcher_modules_are_required_and_update_allowed(self):
        names=("desktop.js","hud_i18n.js","translation_display.py","translation_provenance.py","passage_translation.py",
               "bilingual.py","latin_reference.py","italian.py","sumerian_reference.py",
               "background.py","background_launcher.py","capabilities.py","offline_bundle.py","compositional_reference.py","library_search.py","ollama_install.py",
               "offline_install_manifest.json")
        for name in names:
            path=f"mochi_model/{name}"
            self.assertIn(exporter.APP+path,exporter.required_paths(),name)
            self.assertTrue(exporter.included(exporter.APP+path),name)
            self.assertTrue(update.wanted(path),name)
        self.assertIn(exporter.APP+exporter.references.DATA_PACK_PATH,exporter.required_paths())
        self.assertTrue(update.wanted(exporter.references.DATA_PACK_PATH))

    def test_training_search_sources_are_required_but_not_overwritten(self):
        for name in ("build/corpus.txt","build/corpus_manifest.json","input.txt",
                     "grammar.txt","mochi_chat.txt","mochi_qa.txt"):
            path="mochi_model/"+name
            self.assertIn(exporter.APP+path,exporter.required_paths())
            self.assertTrue(exporter.included(exporter.APP+path))
            with tempfile.TemporaryDirectory() as td,patch.object(update,"HERE",Path(td)):
                local=Path(td)/path
                local.parent.mkdir(parents=True,exist_ok=True)
                local.write_text("user version",encoding="utf-8")
                self.assertFalse(update.wanted(path))

    def test_prepared_corpus_integrity_and_current_source_edition_receipt(self):
        prefix=exporter.TRAINING_PREFIX
        names=("build/corpus.txt","build/corpus_manifest.json","build/mochi_tiny_v1.json",*exporter.TRAINING_SOURCES)
        files={prefix+name:(ROOT/prefix/name).read_bytes() for name in names}
        result=exporter.training_inventory(files.__getitem__)
        self.assertEqual(result["matched_sources"],4)
        self.assertFalse(result["weight_exposure_verified"])
        metadata_path=prefix+"build/mochi_tiny_v1.json"
        self.assertIn(metadata_path,exporter.required_paths())
        metadata=json.loads(files[metadata_path])
        with self.assertRaisesRegex(ValueError,"checkpoint metadata differs"):
            exporter.training_inventory({**files,metadata_path:json.dumps({**metadata,"corpus_sha256":"a"*64}).encode()}.__getitem__)
        self.assertEqual(result["corpus_sha256"],"c15ad35a5517795a33abe5cbb1ce41d21fb0a0181bd2a07e96ff86aec208a23a")
        corpus=prefix+"build/corpus.txt"
        # A Windows checkout may have CRLF, while the original corpus
        # manifest hashes the canonical LF generated text.
        self.assertEqual(exporter.training_inventory({**files,corpus:files[corpus].replace(b"\r\n",b"\n")}.__getitem__),result)
        with self.assertRaisesRegex(ValueError,"corpus differs"):
            exporter.training_inventory({**files,corpus:files[corpus]+b"tampered"}.__getitem__)
        manifest_path=prefix+"build/corpus_manifest.json"
        manifest=json.loads(files[manifest_path])
        bad={**manifest,"sources":manifest["sources"][:-1]}
        with self.assertRaisesRegex(ValueError,"omits"):
            exporter.training_inventory({**files,manifest_path:json.dumps(bad).encode()}.__getitem__)
        bad={**manifest,"sources":manifest["sources"]+[manifest["sources"][0]]}
        with self.assertRaisesRegex(ValueError,"duplicate"):
            exporter.training_inventory({**files,manifest_path:json.dumps(bad).encode()}.__getitem__)
        changed=exporter.training_inventory({**files,prefix+"input.txt":files[prefix+"input.txt"]+b"new source edition"}.__getitem__)
        self.assertEqual(changed["matched_sources"],3)
        item=next(r for r in changed["sources"] if r["name"]=="input.txt")
        self.assertEqual(item["status"],"current_edition_not_matched")
        self.assertNotEqual(item["sha256"],item["recorded_sha256"])
        self.assertEqual(changed["corpus_sha256"],result["corpus_sha256"])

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


    def test_classics_required_and_pinned_before_runtime_export(self):
        classic=exporter.APP+exporter.references.CLASSICS_PATH
        preflight=exporter.APP+exporter.references.PREFLIGHT_PATH
        self.assertIn(classic,exporter.required_paths())
        self.assertTrue(exporter.included(classic))
        self.assertTrue(update.wanted(exporter.references.CLASSICS_PATH))
        files={path:(ROOT/path).read_bytes() for path in exporter.required_paths()}

        def run_case(changed,pattern):
            blobs={hashlib.sha1(raw).hexdigest():raw for raw in changed.values()}
            def git(*args):
                if args[0]=="rev-parse":return b"f"*40
                if args[0]=="ls-tree":
                    return b"".join(b"100644 blob "+hashlib.sha1(raw).hexdigest().encode()+b"\t"+p.encode()+b"\0"
                                    for p,raw in sorted(changed.items()))
                if args[:2]==("cat-file","-s"):return str(len(blobs[args[2]])).encode()
                if args[:2]==("cat-file","blob"):return blobs[args[2]]
                raise AssertionError(args)
            with tempfile.TemporaryDirectory() as tmp,patch.object(exporter,"git",git):
                target=Path(tmp)/"never.zip"
                with self.assertRaisesRegex(ValueError,pattern):exporter.export("fixture",target,None)
                self.assertFalse(target.exists())
                self.assertFalse(target.with_name("never.zip.partial").exists())

        run_case({k:v for k,v in files.items() if k!=classic},"academy-classics.zip")
        raw=files[classic]
        run_case({**files,classic:raw[:-1]+bytes([raw[-1]^1])},"academy-classics.zip")
        digest=exporter.references.CLASSICS_ROW[1].encode()
        run_case({**files,preflight:files[preflight].replace(digest,b"a"*64)},"classics code pin differs")

    def test_offline_kit_requires_exact_single_classics_archive(self):
        classic=kit_builder.PREFIX+exporter.references.CLASSICS_PATH
        preflight=kit_builder.PREFIX+exporter.references.PREFLIGHT_PATH
        raw=(ROOT/exporter.APP/exporter.references.CLASSICS_PATH).read_bytes()
        code=(ROOT/exporter.APP/exporter.references.PREFLIGHT_PATH).read_bytes()
        digest=exporter.references.CLASSICS_ROW[1].encode()
        cases=((None,code,"Missing"),(raw[:-1]+bytes([raw[-1]^1]),code,"integrity"),
               (raw,code.replace(digest,b"a"*64),"code pin"),(raw,code,None))
        with tempfile.TemporaryDirectory() as d,patch.object(kit_builder.offline_bundle,"verify",return_value=[]):
            root=Path(d)
            for i,(payload,pin,error) in enumerate(cases):
                source=root/f"source{i}.zip";out=root/f"kit{i}.zip"
                with zipfile.ZipFile(source,"w") as z:
                    z.writestr(kit_builder.MANIFEST,kit_builder.offline_bundle.MANIFEST.read_bytes())
                    z.writestr(preflight,pin)
                    italian=kit_builder.PREFIX+exporter.references.ITALIAN_PATH
                    z.writestr(italian,(ROOT/exporter.APP/exporter.references.ITALIAN_PATH).read_bytes())
                    if payload is not None:z.writestr(classic,payload)
                if error:
                    with self.assertRaisesRegex(ValueError,error):kit_builder.build(source,root,out)
                    self.assertFalse(out.exists());self.assertFalse(out.with_name(out.name+".partial").exists())
                else:
                    kit_builder.build(source,root,out)
                    with zipfile.ZipFile(out) as z:
                        self.assertEqual(z.namelist().count(classic),1)
                        self.assertEqual(z.read(classic),raw)
                        self.assertFalse(any("offline-kit/" in name and "classics" in name for name in z.namelist()))
