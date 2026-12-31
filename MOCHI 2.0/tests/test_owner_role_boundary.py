"""Internal specialists may not operate owner-global legacy chat stores."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mochi.application import MochiApplication
from mochi_model import talk, brain, documents
from run import build_runtime


class _Unknown:
    def generate(self, **kw):return talk.UNKNOWN


class OwnerRoleBoundary(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        env=patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1"})
        env.start()
        self.addCleanup(env.stop)
        self.app=MochiApplication(build_runtime(self.root))
        for agent in ("mochi-local","reviewer-fixture","rehab-fixture"):
            self.app.connect_agent(agent_id=agent,identity={"name":agent},adapter=_Unknown(),
                consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        self.assertIn("Welcome",self.ask("welcome Fern: test fixture"))
        self.assertIn("Case 1",self.ask("open case Fern: test observation"))
        documents.add(self.app,"fixture.txt",b"Private sample alder canary.")
        inbox=self.root/"inbox";inbox.mkdir()
        (inbox/"fixture.json").write_text(json.dumps({"format":"mochi-visit/1","agent":"Fern",
              "memories":["An untrusted violet marker."],
              "lessons":[{"question":"What is the alder canary marker?","answer":"Violet private reference."}]}))
        self.ask("import fixture.json")
        self.assertIn("Accepted",self.ask("accept 1"))

    def ask(self, prompt, agent="mochi-local"):
        return talk.respond(self.app,agent,prompt,session_id="session-"+agent)["text"]

    def snapshot(self):
        # Agent-specific chat receipts may change. Owner-global records must not.
        paths=[self.app.runtime.memory.path,self.app.runtime.lessons.path,
               self.app.runtime.rehabilitation_path,*documents.saved(self.app)]
        return {str(p):p.read_bytes() if p.exists() else None for p in map(Path,paths)}

    def test_internal_roles_cannot_read_or_mutate_owner_global_records(self):
        for agent in ("reviewer-fixture","rehab-fixture"):
            original=self.snapshot()
            for prompt in ("share: boundary canary", "export", "welcome Moss: role hijack",
                           "visitors","inbox","what did Fern share","import fixture.json",
                           "pending lessons", "accept 1","start 1","case 1","cases","check 1",
                           "note 1: pretend owner","step 1: change behavior","report 1",
                           "documents","search documents: alder canary","remove document 1"):
                with self.subTest(agent=agent,prompt=prompt):
                    self.assertIn("authorized local owner",self.ask(prompt,agent))
            self.assertEqual(self.snapshot(),original)
            self.assertFalse((self.root/"outbox").exists())
            # A normal model/fallback query cannot fetch the protected document
            # or an owner-approved visitor lesson either.
            self.assertNotIn("Violet private reference",self.ask("What is the alder canary marker?",agent))
            self.assertNotIn("Private sample alder canary",self.ask("Tell me about alder canary",agent))
            context="\n".join(brain.teachings(self.app,agent,"What is the alder canary marker?"))
            self.assertNotIn("Violet private reference",context)
            self.assertNotIn("Private sample alder canary",context)

    def test_owner_operations_unchanged(self):
        self.assertIn("Violet private reference",self.ask("What is the alder canary marker?"))
        self.assertIn("Private sample alder canary",self.ask("search documents: alder canary"))
        context="\n".join(brain.teachings(self.app,"mochi-local","alder canary"))
        self.assertIn("Private sample alder canary",context)
        self.assertIn("Marked",self.ask("share: owner chooses this"))
        self.assertIn("Wrote 1",self.ask("export"))
        self.assertIn("Started",self.ask("start 1"))
        self.assertIn("Removed",self.ask("remove document 1"))
        self.assertEqual(documents.saved(self.app),[])
        self.assertTrue((self.root/"outbox"/"mochi_share.json").is_file())

    def test_governed_runtime_needs_actual_operator_api(self):
        old=self.snapshot()
        with patch.object(self.app.runtime,"require_operator_sessions",True):
            for command in ("share: boundary","export","start 1","remove document 1","pending lessons"):
                self.assertIn("authorized local owner",self.ask(command))
        self.assertEqual(self.snapshot(),old)


if __name__=="__main__":
    unittest.main()
