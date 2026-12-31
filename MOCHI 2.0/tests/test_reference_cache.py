"""Crash-safe reference staging. Original assets and owner state are never targets."""
import errno
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from mochi_model import reference_cache


class ReferenceCacheTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"banks"
        self.root.mkdir(mode=0o700)
        fixture=patch.object(reference_cache,"_root",return_value=self.root)
        fixture.start()
        self.addCleanup(fixture.stop)
        self.raw=b"synthetic verified reference"
        self.digest=hashlib.sha256(self.raw).hexdigest()
        self.built=0

    def build(self,p):
        self.built+=1
        p.write_bytes(self.raw)

    def get(self,available=lambda:2**30):
        return reference_cache.materialize("english",size=len(self.raw),digest=self.digest,
            build=self.build,available=available)

    def test_warm_reuse_without_writes_even_under_pressure(self):
        path=self.get()
        stamp=reference_cache.file_stamp(path)
        self.assertEqual(self.get(lambda:0),path)
        self.assertEqual(reference_cache.file_stamp(path),stamp)
        self.assertEqual(self.built,1)

    def test_abandoned_stage_does_not_accumulate(self):
        path=self.get()
        stage=path.with_name(path.name+".stage")
        stage.write_bytes(b"interrupted")
        if os.name!="nt":stage.chmod(0o600)
        path.unlink()
        self.assertEqual(self.get().read_bytes(),self.raw)
        self.assertFalse(stage.exists())
        self.assertEqual(self.built,2)

    def test_cold_pressure_does_not_build(self):
        with self.assertRaises(OSError) as e:self.get(lambda:0)
        self.assertEqual(e.exception.errno,errno.ENOSPC)
        self.assertEqual(self.built,0)
        self.assertFalse((self.root/"english"/"wordnet.sqlite3").exists())

    def test_never_follow_symlink(self):
        path=self.get()
        outside=Path(self.temp.name)/"private.txt"
        outside.write_bytes(b"private")
        path.unlink()
        try:path.symlink_to(outside)
        except OSError:self.skipTest("Symlink not permitted on this platform")
        with self.assertRaises(OSError):self.get()
        self.assertEqual(outside.read_bytes(),b"private")
        self.assertTrue(path.is_symlink())

    def test_distinct_families_only(self):
        english=self.get()
        latin=reference_cache.materialize("latin",size=len(self.raw),digest=self.digest,build=self.build)
        self.assertNotEqual(english,latin)
        with self.assertRaises(ValueError):
            reference_cache.materialize("../data",size=len(self.raw),digest=self.digest,build=self.build)
