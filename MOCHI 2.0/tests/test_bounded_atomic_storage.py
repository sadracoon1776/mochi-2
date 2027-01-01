"""Regression checks for bounded, owner-safe staging and deduplicated intake."""
import errno
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mochi import core
from mochi.temporary_state import TemporaryState
from mochi_model import documents


class BoundedAtomicStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.app = SimpleNamespace(runtime=SimpleNamespace(registry_path=self.root/"registry.json"),
                                   clear_session_references=lambda *args: None)

    def test_abrupt_writes_share_one_stage_and_never_remove_original(self):
        target = self.root/"memory.json"
        original = {"original": "known good"}
        core.atomic_json_write(target, original)
        first = hashlib.sha256(target.read_bytes()).digest()
        code = """import os,sys
from pathlib import Path
from mochi.core import atomic_json_write
original=os.fsync
def abort(fd):
 original(fd)
 os._exit(23)
os.fsync=abort
atomic_json_write(Path(sys.argv[1]), {'sample':'x'*4096})
"""
        for idx in range(6):
            path = target if idx % 2 else self.root/f"uncommitted-{idx}.json"
            result = subprocess.run([sys.executable, "-c", code, str(path)], timeout=10)
            self.assertEqual(result.returncode, 23)
            self.assertEqual(hashlib.sha256(target.read_bytes()).digest(), first)
            self.assertEqual(len(list(self.root.glob("*.stage"))), 1)
        self.assertEqual(list(self.root.glob("uncommitted-*.json")), [])
        core.atomic_json_write(self.root/"new.json", {"completed": True})
        self.assertFalse((self.root/core._ATOMIC_STAGE).exists())
        self.assertEqual(core.read_json(target, None), original)
        self.assertEqual(core.read_json(self.root/"new.json", None), {"completed":True})

    def test_reserved_stage_symlink_refused_without_touching_target(self):
        if os.name == "nt":
            self.skipTest("Windows symlink creation may require elevation")
        target = self.root/"target.json"
        core.atomic_json_write(target, {"old": True})
        outside = self.root/"original.txt"
        outside.write_text("protected")
        (self.root/core._ATOMIC_STAGE).symlink_to(outside)
        with self.assertRaises(OSError):
            core.atomic_json_write(target, {"new": True})
        self.assertEqual(outside.read_text(), "protected")
        self.assertEqual(core.read_json(target,None), {"old": True})

    def test_document_duplicate_before_write_and_distinct_content_preserved(self):
        text = b"The notebook is on the shelf."
        documents.add(self.app, "one.txt", text)
        original = documents.saved(self.app)[0]
        stamp = original.stat().st_mtime_ns
        for index in range(30):
            answer = documents.add(self.app, f"copy-{index}.txt", text)
            self.assertIn("Nothing was rewritten", answer)
        self.assertIn("Nothing was rewritten", documents.add(self.app, "one.txt", text))
        self.assertEqual(documents.saved(self.app), [original])
        self.assertEqual(original.stat().st_mtime_ns, stamp)
        documents.add(self.app, "different.txt", b"The notebook is in the drawer.")
        self.assertEqual(len(documents.saved(self.app)), 2)
        self.assertEqual(original.read_bytes(), text)

    def test_competing_memory_writers_do_not_lose_acknowledged_notes(self):
        target = self.root / "memory.json"
        core.atomic_json_write(target, [])
        code = """from pathlib import Path
from mochi.core import MemoryStore
import sys
store=MemoryStore(Path(sys.argv[1]))
for n in range(10):
    store.remember(f'writer-{sys.argv[2]}-{n}',agent_id='synthetic')
"""
        workers=[subprocess.Popen([sys.executable,"-c",code,str(target),str(i)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for i in range(4)]
        try:
            for worker in workers:
                out, err = worker.communicate(timeout=30)
                self.assertEqual(worker.returncode, 0, err)
        finally:
            for worker in workers:
                if worker.poll() is None:
                    worker.kill()
                    worker.wait()
        actual={row["content"] for row in core.MemoryStore(target).records_for_agent("synthetic")}
        self.assertEqual(actual,{f"writer-{i}-{n}" for i in range(4) for n in range(10)})

    def test_windows_waiters_take_directory_turn_in_arrival_order(self):
        parent = self.root.resolve()
        acquired = []
        failures = []
        workers = []
        def enter(number):
            try:
                with core._windows_atomic_turn(parent, time.monotonic()+5):
                    acquired.append(number)
            except BaseException as error:
                failures.append(error)
        def wait_for_queue(size):
            deadline = time.monotonic()+2
            while time.monotonic()<deadline:
                with core._ATOMIC_WINDOWS_CONDITION:
                    if len(core._ATOMIC_WINDOWS_QUEUE.get(parent, ())) == size:
                        return
                time.sleep(.001)
            self.fail("Waiting writer did not enter the directory queue.")
        with core._windows_atomic_turn(parent, time.monotonic()+5):
            for number in range(3):
                worker = threading.Thread(target=enter, args=(number,))
                workers.append(worker)
                worker.start()
                wait_for_queue(number+2)
            self.assertEqual(acquired, [])
        for worker in workers:
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
        self.assertFalse(failures)
        self.assertEqual(acquired, [0,1,2])
        self.assertNotIn(parent, core._ATOMIC_WINDOWS_QUEUE)

    def test_windows_contended_waiter_expires_and_does_not_block_next_turn(self):
        parent=self.root.resolve()
        failed=[]
        def expire():
            try:
                with core._windows_atomic_turn(parent, time.monotonic()+.05):
                    failed.append("unexpectedly admitted")
            except OSError as error:
                failed.append(str(error))
        with core._windows_atomic_turn(parent,time.monotonic()+2):
            worker=threading.Thread(target=expire)
            worker.start()
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(failed,["Atomic write directory is busy."])
            self.assertEqual(len(core._ATOMIC_WINDOWS_QUEUE[parent]),1)
        with core._windows_atomic_turn(parent,time.monotonic()+2):
            self.assertEqual(len(core._ATOMIC_WINDOWS_QUEUE[parent]),1)
        self.assertNotIn(parent,core._ATOMIC_WINDOWS_QUEUE)

    def test_windows_os_contention_retries_with_one_deadline(self):
        ticks=[0.0]
        delays=[]
        def sleep(seconds):
            delays.append(seconds)
            ticks[0]+=seconds
        contention=PermissionError(errno.EACCES,"locked")
        # Retry only genuine contention and do not extend the deadline.
        with patch.object(core,"_try_windows_atomic_lock",side_effect=[contention,contention,None]) as lock, \
                patch.object(core.time,"monotonic",side_effect=lambda:ticks[0]), \
                patch.object(core.time,"sleep",side_effect=sleep), \
                patch.object(core.random,"uniform",return_value=.015):
            core._acquire_windows_atomic_lock(7,.05)
            self.assertEqual(lock.call_count,3)
            self.assertEqual(delays,[.015,.015])
        ticks[0]=0; delays.clear()
        with patch.object(core,"_try_windows_atomic_lock",side_effect=contention) as lock, \
                patch.object(core.time,"monotonic",side_effect=lambda:ticks[0]), \
                patch.object(core.time,"sleep",side_effect=sleep), \
                patch.object(core.random,"uniform",return_value=.019):
            with self.assertRaisesRegex(OSError,"Atomic write directory is busy"):
                core._acquire_windows_atomic_lock(7,.05)
            self.assertAlmostEqual(ticks[0],.05)
            self.assertEqual(lock.call_count,3)
            self.assertTrue(all(0<delay<=.025 for delay in delays))
        with patch.object(core,"_try_windows_atomic_lock",side_effect=OSError(errno.EBADF,"bad descriptor")) as lock, \
                patch.object(core.time,"sleep") as sleep_mock:
            with self.assertRaisesRegex(OSError,"Atomic write lock unavailable"):
                core._acquire_windows_atomic_lock(7,time.monotonic()+1)
            self.assertEqual(lock.call_count,1)
            sleep_mock.assert_not_called()

    def test_windows_staggered_poll_can_avoid_fixed_period_lock_starvation(self):
        # Synthetic schedule, not a claim about Windows timing. A 25ms
        # polling clock misses every release window in this schedule.
        ticks=[0]
        def try_lock(_descriptor):
            if 18<=ticks[0]%25<24:
                return
            raise PermissionError(errno.EACCES,"locked")
        for index in range(80):
            ticks[0]=index*25
            with self.assertRaises(PermissionError):
                try_lock(7)
        ticks[0]=0
        def sleep(seconds):
            ticks[0]+=round(seconds*1000)
        with patch.object(core,"_try_windows_atomic_lock",side_effect=try_lock) as lock, \
                patch.object(core.time,"monotonic",side_effect=lambda:ticks[0]/1000), \
                patch.object(core.time,"sleep",side_effect=sleep), \
                patch.object(core.random,"uniform",return_value=.009):
            core._acquire_windows_atomic_lock(7,2)
            self.assertEqual(lock.call_count,3)
            self.assertEqual(ticks[0],18)

    def test_windows_turn_integration_keeps_nested_memory_writes_atomic(self):
        from concurrent.futures import ThreadPoolExecutor
        target=self.root/"memory.json"
        parent=self.root.resolve()
        def lock(descriptor):
            if os.name=="nt":
                import msvcrt
                os.lseek(descriptor,0,os.SEEK_SET)
                msvcrt.locking(descriptor,msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with patch.object(core,"_ATOMIC_WINDOWS",True), \
                patch.object(core,"_try_windows_atomic_lock",side_effect=lock):
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(lambda i:core.MemoryStore(target).remember(
                    f"synthetic-{i}",agent_id="synthetic"),range(40)))
        actual={row["content"] for row in core.MemoryStore(target).records_for_agent("synthetic")}
        self.assertEqual(actual,{f"synthetic-{i}" for i in range(40)})
        self.assertFalse((parent/core._ATOMIC_STAGE).exists())
        self.assertNotIn(parent,core._ATOMIC_WINDOWS_QUEUE)

    def test_windows_lease_failure_never_modifies_canonical_or_stage(self):
        target=self.root/"memory.json"
        core.atomic_json_write(target,{"old":True})
        original=target.read_bytes()
        with patch.object(core,"_ATOMIC_WINDOWS",True), \
                patch.object(core,"_acquire_windows_atomic_lock",side_effect=OSError("busy")):
            with self.assertRaises(OSError):
                core.atomic_json_write(target,{"new":True})
        self.assertEqual(target.read_bytes(),original)
        self.assertFalse((self.root/core._ATOMIC_STAGE).exists())
        self.assertNotIn(self.root.resolve(),core._ATOMIC_WINDOWS_QUEUE)

    def test_exclusive_asset_stage_after_link_does_not_erase_committed_asset(self):
        target=self.root/"asset.bin"
        code="""import os,sys
from pathlib import Path
from mochi.core import atomic_binary_write
real=os.link
def abort(src,dst):
    real(src,dst)
    os._exit(25)
os.link=abort
atomic_binary_write(Path(sys.argv[1]),lambda f:f.write(b'pinned'),exclusive=True)
"""
        result=subprocess.run([sys.executable,"-c",code,str(target)],timeout=10)
        self.assertEqual(result.returncode,25)
        self.assertEqual(target.read_bytes(),b"pinned")
        stage=self.root/core._ATOMIC_STAGE
        self.assertTrue(stage.exists())
        core.atomic_binary_write(target,lambda f:f.write(b"cannot overwrite"),
                                 exclusive=True,before=lambda: True)
        self.assertEqual(target.read_bytes(),b"pinned")
        self.assertFalse(stage.exists())

    def test_competing_source_and_review_writers_keep_hash_chain(self):
        from concurrent.futures import ThreadPoolExecutor
        from mochi.ingestion import KnowledgeLedger
        from mochi.evidence_review import EvidenceReviewQueue
        source=KnowledgeLedger(self.root/"knowledge.json")
        reviews=EvidenceReviewQueue(source,self.root/"reviews.json")
        def ingest(n):
            return source.ingest(source_url=f"https://example.invalid/{n}",
                                 content=f"synthetic source {n}")["observation"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows=list(pool.map(ingest,range(40)))
            list(pool.map(lambda row: reviews.review(row["observation_id"],"accept_for_reference",
                reason="synthetic review",operator_authorized=True), rows))
        self.assertEqual(len(source.list_observations()),40)
        self.assertTrue(all(row["trust"]=="untrusted" for row in source.list_observations()))
        self.assertEqual(reviews.verify(reviews._load())["entries"],40)
        self.assertTrue(all(not row["learning_eligible"] for row in reviews._load()["reviews"]))

    def test_rehab_ledger_can_recover_abrupt_write_without_clearing_legacy_marker(self):
        from mochi.rehabilitation import RehabilitationManager
        path=self.root/"rehabilitation.json"
        manager=RehabilitationManager(path)
        manager.open_case("fixture-one",source="synthetic")
        original=path.read_bytes()
        code="""import os,sys
from pathlib import Path
from mochi.rehabilitation import RehabilitationManager
real=os.fsync
def abort(fd):
    real(fd)
    os._exit(26)
os.fsync=abort
RehabilitationManager(Path(sys.argv[1])).open_case("uncommitted",source="synthetic")
"""
        result=subprocess.run([sys.executable,"-c",code,str(path)],timeout=10)
        self.assertEqual(result.returncode,26)
        self.assertEqual(path.read_bytes(),original)
        manager.open_case("fixture-two",source="synthetic")
        self.assertEqual(len(manager.list_cases()),2)
        legacy=path.with_name(path.name+".lock")
        legacy.write_text("old write marker")
        with self.assertRaises(PermissionError):
            manager.open_case("blocked",source="synthetic")
        self.assertEqual(legacy.read_text(),"old write marker")

    def test_neutral_tone_does_not_rewrite_or_remove_personality(self):
        clock=[0.0]
        state=TemporaryState(SimpleNamespace(path=self.root/"memory.json"), clock=lambda:clock[0])
        with patch("mochi.temporary_state.atomic_json_write", wraps=core.atomic_json_write) as writes:
            for _ in range(300):
                self.assertEqual(state.observe("a","The lamp is on."), {})
            self.assertEqual(writes.call_count,0)
            self.assertEqual(state.observe("a","I'm curious.")["curiosity"],.5)
            clock[0]=600
            self.assertEqual(state.observe("a","The lamp is on.")["curiosity"],.25)
            self.assertEqual(writes.call_count,1)
            clock[0]=1800
            self.assertEqual(state.read("a"), {})
            self.assertEqual(writes.call_count,1)
