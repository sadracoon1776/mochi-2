"""Optional local specialist asset import: fixture-only, no downloads."""
import hashlib
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
import zipfile
from mochi_model import italian_mt

def pin(raw):return len(raw),hashlib.sha256(raw).hexdigest()

class SpecialistTests(unittest.TestCase):
    def test_exact_import_no_stanza_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=root/"fixture.argosmodel";data=root/"data"
            files={"sentencepiece.model":b"synthetic tokens","model/model.bin":b"synthetic model",
                   "model/shared_vocabulary.txt":b"synthetic words","metadata.json":b"{}","README.md":b"fixture"}
            with zipfile.ZipFile(archive,"w") as z:
                for name,raw in files.items():z.writestr("en_it/"+name,raw)
                z.writestr("en_it/stanza/unused.pt",b"not imported")
                z.writestr("en_it/../../escaped.txt",b"not imported")
            with patch.dict(italian_mt.PACKAGES,{"en-it":pin(archive.read_bytes())}),patch.dict(italian_mt.MEMBERS,{"en-it":{name:pin(raw) for name,raw in files.items()}}):
                self.assertTrue(italian_mt.import_model(archive,"en-it",data))
                self.assertFalse(italian_mt.import_model(archive,"en-it",data))
                with patch.object(italian_mt.importlib.metadata,"version",side_effect=lambda name:italian_mt.VERSIONS[name]):
                    self.assertEqual(italian_mt.available(data),{"en-it":True,"it-en":False})
                path=data/"translation/argos/en-it"
                self.assertEqual({p.relative_to(path).as_posix() for p in path.rglob("*") if p.is_file()},set(files))
                for name,raw in files.items():self.assertEqual((path/name).read_bytes(),raw)
                (path/"model/model.bin").write_bytes(b"owner changed")
                with self.assertRaises(ValueError):italian_mt.import_model(archive,"en-it",data)
                self.assertEqual((path/"model/model.bin").read_bytes(),b"owner changed")
                self.assertFalse((root/"escaped.txt").exists())

    def test_missing_or_modified_model_never_imports_optional_runtime(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(italian_mt.importlib.metadata,"version",side_effect=AssertionError("optional dependency loaded")):
            data=Path(temp)
            self.assertIsNone(italian_mt.translate("Unseen sentence.","en","it",data))
            self.assertIsNone(italian_mt.translate("Two sentences. Another sentence.","en","it",data))
            self.assertIsNone(italian_mt.translate("English","en","la",data))
