"""Optional source checkout data must be intact, not silently trained."""
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT=Path(__file__).resolve().parents[2]
TOOLS=ROOT/"tools"
DATA=ROOT/"learning-materials"/"training-candidates"/"context-expression-v1"
sys.path.insert(0,str(TOOLS))
try:
    import reassemble_training_curriculum as curriculum
finally:
    sys.path.remove(str(TOOLS))


@unittest.skipUnless((DATA/"manifest.json").is_file(),"optional source curriculum, not runtime data")
class TrainingCandidateTests(unittest.TestCase):
    def test_verified_reassembly_and_split_counts(self):
        manifest=json.loads((DATA/"manifest.json").read_text(encoding="utf-8"))
        self.assertFalse(manifest["training_performed"])
        self.assertFalse(manifest["runtime_bundled"])
        cases=(
            ("preference/preference-train.jsonl.gz",50000,"train"),
            ("preference/preference-holdout.jsonl.gz",1000,"holdout"),
            ("definition/train.jsonl.gz",50000,"train"),
            ("definition/eval.jsonl.gz",2000,"eval"),
            ("expression/expression-practice.jsonl.gz",72,"expression_practice"),
            ("expression/expression-evaluation.jsonl",24,"evaluation_only"),
        )
        with tempfile.TemporaryDirectory() as td:
            target=Path(td)/"verified.zip"
            result=curriculum.reassemble(DATA,target)
            self.assertEqual(result["archive_sha256"],manifest["archive_sha256"])
            self.assertFalse(result["training_performed"])
            with zipfile.ZipFile(target) as archive:
                for path,expected,split in cases:
                    with self.subTest(path=path),archive.open(path) as stream:
                        source=gzip.GzipFile(fileobj=stream) if path.endswith(".gz") else stream
                        seen=set()
                        try:
                            for line in source:
                                row=json.loads(line)
                                self.assertEqual(row["split"],split)
                                self.assertNotIn(row["id"],seen)
                                seen.add(row["id"])
                        finally:
                            if source is not stream:source.close()
                        self.assertEqual(len(seen),expected)
            with self.assertRaises(FileExistsError):
                curriculum.reassemble(DATA,target)

    def test_altered_shard_does_not_create_output(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"source";root.mkdir();target=Path(td)/"not-written.zip"
            m=(DATA/"manifest.json").read_bytes()
            (root/"manifest.json").write_bytes(m)
            first=(DATA/"curriculum-000.zip.part").read_bytes()
            (root/"curriculum-000.zip.part").write_bytes(first[:-1]+bytes([first[-1]^1]))
            with self.assertRaisesRegex(ValueError,"integrity mismatch"):
                curriculum.reassemble(root,target)
            self.assertFalse(target.exists())
            self.assertFalse(target.with_name(target.name+".partial").exists())


if __name__=="__main__":unittest.main()
