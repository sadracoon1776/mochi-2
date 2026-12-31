"""A cached document passage remains usable only while source text is current."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mochi.application import MochiApplication
from mochi_model import documents,brain,talk
from run import build_runtime


class _Unknown:
    def generate(self,**kw):return talk.UNKNOWN


class CurrentDocumentCache(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.app=MochiApplication(build_runtime(self.root))
        for agent in ("mochi-local","reviewer-test"):
            self.app.connect_agent(agent_id=agent,identity={"name":agent},adapter=_Unknown(),consent=True,
                                   operator_authorized=True,declared_capabilities=["text_generation"])
        self.session,_=self.app._session("mochi-local","session-doc-one")
        documents.add(self.app,"a.txt",b"Albatross canary: source originally says violet.")
        documents.add(self.app,"b.txt",b"Albatross canary: second independent passage.")

    def follow(self,text):
        return documents.follow(self.app,"mochi-local",text,session_id=self.session)

    def test_reuse_revalidates_source_and_drops_only_changed_passages(self):
        entries=self.follow("albatross canary")
        self.assertEqual(len(entries),2)
        self.assertEqual(self.follow("tell me more"),entries)
        a=self.root/"documents"/"a.txt.txt"
        b=self.root/"documents"/"b.txt.txt"
        # Same-length change, timestamp restored: cached freshness must not
        # depend on size or mtime alone.
        info=a.stat()
        a.write_text("Albatross canary: source originally says orange.")
        import os
        os.utime(a,ns=(info.st_atime_ns,info.st_mtime_ns))
        before={p:p.read_bytes() for p in (a,b)}
        self.assertEqual(self.follow("tell me more"),[x for x in entries if x[0]=="b.txt"])
        self.assertEqual({p:p.read_bytes() for p in (a,b)},before)
        b.unlink()
        self.assertEqual(self.follow("tell me more"),[])
        self.assertNotIn("documents",self.app.session_references("mochi-local",self.session))
        self.assertEqual(self.follow("albatross canary"),[("a.txt","Albatross canary: source originally says orange.")])

    def test_unreadable_or_replaced_symlink_clears_cache_without_reading_target(self):
        self.follow("albatross canary")
        a=self.root/"documents"/"a.txt.txt"; b=self.root/"documents"/"b.txt.txt"
        a.write_bytes(b"\xff\xfe")
        b.unlink()
        target=self.root/"private.txt"; target.write_text("Albatross canary: second independent passage.")
        try:b.symlink_to(target)
        except (OSError,NotImplementedError):pass
        self.assertEqual(self.follow("tell me more"),[])
        self.assertEqual(target.read_text(),"Albatross canary: second independent passage.")

    def test_role_and_session_cannot_adopt_cache(self):
        self.follow("albatross canary")
        other,_=self.app._session("mochi-local","session-doc-two")
        self.assertEqual(documents.follow(self.app,"mochi-local","tell me more",session_id=other),[])
        self.assertEqual(documents.follow(self.app,"reviewer-test","albatross canary",session_id=self.session),[])
        self.assertEqual(len(self.follow("tell me more")),2)


if __name__=="__main__":
    unittest.main()
