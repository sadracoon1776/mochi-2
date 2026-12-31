"""Cold dictionary decode stays on the private stage and verifies exact bytes."""
import hashlib
import errno
import lzma
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mochi_model import dictionary, reference_cache


class StreamedReferenceCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"private-cache"
        self.root.mkdir(mode=0o700)
        fixture=patch.object(reference_cache,"_root",return_value=self.root)
        fixture.start()
        self.addCleanup(fixture.stop)
        dictionary._database.cache_clear()
        self.addCleanup(dictionary._database.cache_clear)

    def test_real_cold_bank_verified_once_and_reused_without_write(self):
        with patch.object(dictionary,"_verified_compressed",wraps=dictionary._verified_compressed) as verify:
            expected=dictionary.lookup("meticulous")
            verify.assert_called_once()
            _,path=dictionary._database()
            digest=hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda:stream.read(1024*1024),b""):digest.update(block)
            self.assertEqual(digest.hexdigest(),dictionary._manifest()["database_sha256"])
            stamp=path.stat().st_mtime_ns
            self.assertEqual(expected,dictionary.lookup("meticulous"))
            self.assertEqual(path.stat().st_mtime_ns,stamp)
            verify.assert_called_once()
            self.assertFalse((path.parent/(path.name+".stage")).exists())

    def test_stream_handles_multiple_output_chunks_and_exact_digest(self):
        raw=b"SQLite format 3\x00"+b"synthetic fixture"*(1024*36)
        compressed=lzma.compress(raw)
        manifest={"database_bytes":len(raw),"database_sha256":hashlib.sha256(raw).hexdigest()}
        stage=self.root/"fixture.stage"
        dictionary._write_verified_stage(manifest,compressed,stage)
        self.assertEqual(stage.read_bytes(),raw)

    def test_trailing_truncated_wrong_digest_and_expansion_are_rejected(self):
        raw=b"SQLite format 3\x00"+b"synthetic fixture"*(1024*36)
        compressed=lzma.compress(raw)
        manifest={"database_bytes":len(raw),"database_sha256":hashlib.sha256(raw).hexdigest()}
        stage=self.root/"fixture.stage"
        for payload,record in ((compressed+b"extra",manifest),(compressed[:-8],manifest),
            (compressed,{**manifest,"database_sha256":"0"*64}),
            (compressed,{**manifest,"database_bytes":32})):
            with self.subTest(size=record["database_bytes"],hash=record["database_sha256"]):
                with self.assertRaises((dictionary.DictionaryError,lzma.LZMAError)):
                    dictionary._write_verified_stage(record,payload,stage)
                self.assertLessEqual(stage.stat().st_size,record["database_bytes"])

    def test_partial_decode_failure_never_publishes_a_bank(self):
        def interrupted(manifest,compressed,path):
            path.write_bytes(b"partial fixture")
            raise OSError(errno.ENOSPC,"simulated disk full")
        with patch.object(dictionary,"_write_verified_stage",side_effect=interrupted):
            self.assertIn("Not enough temporary storage",dictionary.handle("Define: meticulous"))
        bank=self.root/"english"
        self.assertFalse((bank/"wordnet.sqlite3").exists())
        self.assertFalse((bank/"wordnet.sqlite3.stage").exists())
        self.assertTrue(dictionary.lookup("meticulous"))
        self.assertTrue((bank/"wordnet.sqlite3").exists())
