"""Cold dictionary decode stays on the private stage and verifies exact bytes."""
import hashlib
import errno
import lzma
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from mochi_model import dictionary, latin_reference, reference_cache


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

    def test_latin_uses_same_verified_streaming_stage(self):
        source=Path(self.temp.name)/"source.sqlite3"
        with closing(sqlite3.connect(source)) as con, con:
            con.execute("CREATE TABLE entry(id TEXT, headword TEXT, body TEXT, lemma TEXT)")
            con.execute("INSERT INTO entry VALUES (?, ?, ?, ?)",("a1","amo","Synthetic study excerpt.","amo"))
        raw=source.read_bytes();compressed=lzma.compress(raw)
        reference_dir=Path(self.temp.name)/"profile"/"reference"
        reference_dir.mkdir(parents=True)
        archive=reference_dir/latin_reference.PACK
        archive.write_bytes(compressed)
        latin_reference._unpack.cache_clear()
        self.addCleanup(latin_reference._unpack.cache_clear)
        with patch.multiple(latin_reference,ARCHIVE_BYTES=len(compressed),
                  ARCHIVE_SHA256=hashlib.sha256(compressed).hexdigest(),DB_BYTES=len(raw),
                  DB_SHA256=hashlib.sha256(raw).hexdigest()):
            with patch.object(reference_cache,"write_lzma_sqlite_stage",wraps=reference_cache.write_lzma_sqlite_stage) as build:
                entries=latin_reference.lookup(reference_dir.parent,"amo")
                self.assertEqual(entries[0]["headword"],"amo")
                build.assert_called_once()
                bank=self.root/"latin"/"latin.sqlite3"
                self.assertEqual(bank.read_bytes(),raw)
                before=bank.stat().st_mtime_ns
                self.assertEqual(entries,latin_reference.lookup(reference_dir.parent,"amo"))
                self.assertEqual(before,bank.stat().st_mtime_ns)
                self.assertEqual(archive.read_bytes(),compressed)
                build.assert_called_once()
                self.assertFalse((bank.parent/(bank.name+".stage")).exists())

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
