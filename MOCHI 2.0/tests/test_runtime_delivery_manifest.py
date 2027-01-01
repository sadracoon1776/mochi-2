"""Reject delivery omissions, substitutions and duplicate ZIP entries."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
import warnings
import zipfile

TOOLS=Path(__file__).resolve().parents[2]/"tools"
sys.path.insert(0,str(TOOLS))
try:
    from verify_runtime_delivery import _verify_archive
finally:
    sys.path.remove(str(TOOLS))

SHA="a"*40
TREE="b"*40
REF="MOCHI 2.0/packs/academy-classics.zip"
ORIGINAL=b"pinned source"
START=(SHA+" "+TREE).encode()
def receipt(raw):return (len(raw),hashlib.sha256(raw).hexdigest())


class RuntimeDeliveryTests(unittest.TestCase):
    def check(self,modified=None,*,extra=False,duplicate=False,missing=False):
        with tempfile.TemporaryDirectory() as td,warnings.catch_warnings():
            warnings.simplefilter("ignore",UserWarning)
            archive=Path(td)/"drop.zip"
            data=ORIGINAL if modified is None else modified
            manifest={"format":"mochi-runtime-source-export/1","source_commit":SHA,
              "git_tree":TREE,"contains_owner_data":False,"signed_update":False,
              "files":[{"path":p,"bytes":receipt(r)[0],"sha256":receipt(r)[1]}
                       for p,r in ((REF,data),("START-HERE.txt",START))]}
            with zipfile.ZipFile(archive,"w") as z:
                if not missing:z.writestr("MOCHI-export/"+REF,data)
                if duplicate:z.writestr("MOCHI-export/"+REF,data)
                if extra:z.writestr("MOCHI-export/MOCHI 2.0/data/private.txt",b"synthetic extra")
                z.writestr("MOCHI-export/START-HERE.txt",START)
                z.writestr("MOCHI-export/EXPORT-MANIFEST.json",json.dumps(manifest))
            return _verify_archive(archive,{REF:receipt(ORIGINAL)},SHA,TREE,"verified externally")

    def test_exact_delivery(self):
        self.assertEqual(self.check()["result"],"verified")

    def test_missing_duplicate_extra_and_tampered_refused_even_if_manifest_rewritten(self):
        for kwargs in ({"missing":True},{"duplicate":True},{"extra":True},{"modified":b"rewritten"}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                self.check(**kwargs)


if __name__=="__main__":unittest.main()
