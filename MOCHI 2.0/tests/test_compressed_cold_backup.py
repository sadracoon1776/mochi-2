"""Optional compression must preserve the stable copy, not mutate live state."""
import hashlib
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mochi_model import backup

class CompressedColdBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.data=self.root/"data"
        self.data.mkdir()
        self.snapshot=self.root/"backups"/"data-20261231-142001-111111"
        self.snapshot.mkdir(parents=True)
        self.app=SimpleNamespace(runtime=SimpleNamespace(registry_path=self.data/"agents.json"))
        (self.data/"memory.json").write_bytes(b"live owner bytes")
        (self.snapshot/"memory.json").write_bytes(b"reviewed original snapshot record\n"*16000)
        (self.snapshot/"records").mkdir()
        (self.snapshot/"records"/"notes.txt").write_bytes(b"original text\n"*2000)
        (self.snapshot/"records"/"empty").mkdir()
        self.target=self.snapshot.with_suffix(".zip")

    def snapshot_bytes(self,path):
        return {p.relative_to(path).as_posix():(hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mtime_ns)
                for p in path.rglob("*") if p.is_file()}

    def test_exact_restore_and_idempotent_read_only_reuse(self):
        source_before=self.snapshot_bytes(self.snapshot)
        live_before=self.snapshot_bytes(self.data)
        target,n,size,digest,reused=backup.compress_snapshot(self.snapshot)
        self.assertEqual(target,self.target);self.assertFalse(reused)
        self.assertLess(size,n*.75)
        manifest,total,archive_size,verified=backup.verify_archive(target,self.snapshot.name)
        self.assertEqual((total,archive_size,verified),(n,size,digest))
        # Verification precedes any extraction into a fresh disposable folder.
        dest=self.root/"restored";dest.mkdir()
        with zipfile.ZipFile(target) as archive:
            for name in archive.namelist():
                if name.startswith("data/"):archive.extract(name,dest)
        for row in manifest["files"]:
            self.assertEqual((dest/"data"/row["path"]).read_bytes(),(self.snapshot/row["path"]).read_bytes())
        self.assertTrue((dest/"data"/"records"/"empty").is_dir())
        before=(target.read_bytes(),target.stat().st_mtime_ns)
        info=backup.compress_snapshot(self.snapshot)
        self.assertTrue(info[-1]);self.assertEqual(before,(target.read_bytes(),target.stat().st_mtime_ns))
        self.assertEqual(self.snapshot_bytes(self.snapshot),source_before)
        self.assertEqual(self.snapshot_bytes(self.data),live_before)

    def test_incompressible_control_never_publishes_archive(self):
        (self.snapshot/"memory.json").write_bytes(os.urandom(512*1024))
        (self.snapshot/"records"/"notes.txt").write_bytes(os.urandom(512*1024))
        before=self.snapshot_bytes(self.snapshot)
        with self.assertRaises(backup.NotWorthCompressing):backup.compress_snapshot(self.snapshot)
        self.assertFalse(self.target.exists())
        self.assertFalse((self.snapshot.parent/".mochi-atomic.stage").exists())
        self.assertEqual(self.snapshot_bytes(self.snapshot),before)

    def test_existing_archive_changed_copy_and_corruption_fail_closed(self):
        backup.compress_snapshot(self.snapshot)
        raw=self.target.read_bytes();stamp=self.target.stat().st_mtime_ns
        (self.snapshot/"memory.json").write_bytes(b"changed snapshot")
        with self.assertRaises(ValueError):backup.compress_snapshot(self.snapshot)
        self.assertEqual((self.target.read_bytes(),self.target.stat().st_mtime_ns),(raw,stamp))
        # Flip compressed payload bytes, not the central directory.
        corrupt=bytearray(raw);corrupt[len(raw)//3]^=0x80
        self.target.write_bytes(corrupt)
        with self.assertRaises((ValueError,zipfile.BadZipFile,RuntimeError,EOFError,OSError)):
            backup.verify_archive(self.target)

    def test_forged_manifest_digest_with_valid_zip_crc_is_rejected(self):
        backup.compress_snapshot(self.snapshot)
        modified = self.root / "modified.zip"
        with zipfile.ZipFile(self.target) as original, zipfile.ZipFile(modified, "w", compression=zipfile.ZIP_DEFLATED) as result:
            for entry in original.infolist():
                data = original.read(entry)
                if entry.filename == backup._MANIFEST:
                    manifest = json.loads(data)
                    manifest["files"][0]["sha256"] = "0"*64
                    data = json.dumps(manifest).encode("utf-8")
                result.writestr(entry, data)
        with zipfile.ZipFile(modified) as archive:
            self.assertIsNone(archive.testzip())  # built-in CRC alone is insufficient
        with self.assertRaisesRegex(ValueError, "failed its content hash"):
            backup.verify_archive(modified, self.snapshot.name)
        self.assertTrue(backup.verify_archive(self.target, self.snapshot.name))

    def test_reject_unsafe_manifest_extra_links_and_path_traversal(self):
        backup.compress_snapshot(self.snapshot)
        with zipfile.ZipFile(self.target,"a") as archive:
            archive.writestr("../outside","untrusted")
        with self.assertRaises(ValueError):backup.verify_archive(self.target)
        self.assertFalse((self.root/"outside").exists())
        self.target.unlink()
        link=self.snapshot/"escape.txt"
        try:link.symlink_to(self.data/"memory.json")
        except (OSError,NotImplementedError):self.skipTest("Symlinks unavailable")
        with self.assertRaises(ValueError):backup.compress_snapshot(self.snapshot)
        self.assertFalse(self.target.exists())

    def test_mutation_and_interrupted_stage_preserve_committed_copy(self):
        original=backup._read_file
        changed=False
        def mutate(folder,relative,expected,output=None):
            nonlocal changed
            row=original(folder,relative,expected,output)
            if not changed:
                changed=True
                (self.snapshot/relative).write_bytes(b"external simulated mutation")
            return row
        with patch.object(backup,"_read_file",side_effect=mutate):
            with self.assertRaises(ValueError):backup.compress_snapshot(self.snapshot)
        self.assertFalse(self.target.exists())
        self.assertFalse((self.snapshot.parent/".mochi-atomic.stage").exists())
        (self.snapshot/"memory.json").write_bytes(b"stable restored fixture\n"*16000)
        with patch.object(backup,"verify_archive",side_effect=ValueError("simulated verification interruption")):
            with self.assertRaises(ValueError):backup.compress_snapshot(self.snapshot)
        self.assertFalse(self.target.exists())
        self.assertFalse((self.snapshot.parent/".mochi-atomic.stage").exists())
        backup.compress_snapshot(self.snapshot)
        self.assertTrue(self.target.exists())

    def test_explicit_owner_commands_do_not_change_live_data(self):
        before=self.snapshot_bytes(self.data)
        self.assertIsNone(backup.handle(self.app,"what is compressed backup?"))
        result=backup.handle(self.app,"Compress backup "+backup.backup_code(self.snapshot.name))
        self.assertIn("Saved a compact verified backup",result)
        self.assertIn("later-forgotten",result)
        self.assertIn("Archive SHA-256",result)
        verified=backup.handle(self.app,"Verify compressed backup "+backup.backup_code(self.snapshot.name))
        self.assertIn("Verified compressed backup",verified)
        self.assertIn("No data was restored",verified)
        self.assertEqual(self.snapshot_bytes(self.data),before)
        self.app.runtime.require_operator_sessions=True
        self.assertIn("unavailable",backup.handle(self.app,"Verify compressed backup "+backup.backup_code(self.snapshot.name)))

    def test_central_directory_bounds_precede_zip_parser(self):
        import struct
        backup.compress_snapshot(self.snapshot)
        raw=bytearray(self.target.read_bytes());end=raw.rfind(b"PK\x05\x06")
        # Number of central records, intentionally impossible for this format.
        struct.pack_into("<H",raw,end+8,65000)
        struct.pack_into("<H",raw,end+10,65000)
        self.target.write_bytes(raw)
        with patch.object(backup.zipfile,"ZipFile",side_effect=AssertionError("Should not allocate central directory")):
            with self.assertRaises(ValueError):backup.verify_archive(self.target)

    def test_backup_code_collision_refuses_ambiguous_selection(self):
        other=self.snapshot.with_name("data-20261231-142001-222222")
        other.mkdir()
        (other/"memory.json").write_bytes(b"other record\n"*1000)
        with patch.object(backup,"backup_code",return_value="abcdefghijkl"):
            output=backup.handle(self.app,"Compress backup abcdefghijkl")
            self.assertIn("could not be verified",output)
        self.assertFalse(self.target.exists())
        self.assertFalse(other.with_suffix(".zip").exists())

    def test_panel_read_only_catalogue_and_verification_do_not_bind_session(self):
        import threading
        from http.server import HTTPServer
        from urllib.request import Request, build_opener, ProxyHandler
        from urllib.error import HTTPError
        from mochi.application import MochiApplication
        from mochi_model import interface, brain, talk
        from run import build_runtime
        self.app=MochiApplication(build_runtime(self.data))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},
            adapter=brain.BrainAdapter(object()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        self.app._session("visitor-fixture","session-visitor-backup")
        backup.compress_snapshot(self.snapshot)
        before=self.snapshot_bytes(self.data)
        handler=type("BackupProbeHandler",(interface.InterfaceHandler,),{"application":self.app})
        server=HTTPServer(("127.0.0.1",0),handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(thread.join,2);self.addCleanup(server.shutdown)
        opener=build_opener(ProxyHandler({}));url=f"http://127.0.0.1:{server.server_port}/panel"
        def post(prompt,session):
            body=json.dumps({"prompt":prompt,"session_id":session}).encode()
            with opener.open(Request(url,body,{"Content-Type":"application/json"}),timeout=5) as r:
                return json.load(r)["text"]
        code=backup.backup_code(self.snapshot.name)
        for i in range(4):
            self.assertIn(code,post("List cold backups",f"session-new-catalogue-{i}"))
            self.assertIn("Verified compressed backup",post("Verify compressed backup "+code,f"session-new-verify-{i}"))
        with self.assertRaises(HTTPError) as e:
            post("Verify compressed backup "+code,"session-visitor-backup")
        self.assertEqual(e.exception.code,400)
        self.assertEqual(self.snapshot_bytes(self.data),before)
