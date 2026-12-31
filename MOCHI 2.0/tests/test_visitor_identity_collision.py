"""Visitor slug collisions cannot import or read another agent's identity."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mochi.application import MochiApplication
from mochi_model import collective,talk
from run import build_runtime

class Unknown:
    def generate(self,**kw):return talk.UNKNOWN

class VisitorIdentityCollision(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        off=patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1"})
        off.start();self.addCleanup(off.stop)
        self.app=MochiApplication(build_runtime(self.root))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=Unknown(),
            consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        self.inbox=self.root/"inbox";self.inbox.mkdir()

    def package(self,label,name,observation):
        p=self.inbox/(label+".json")
        p.write_text(json.dumps({"format":"mochi-visit/1","agent":name,"purpose":label,
            "memories":[observation],"lessons":[{"question":label+" question","answer":label+" answer"}],
            "problems":[label+" problem"]}))
        return p

    def ask(self,prompt):
        return talk.respond(self.app,"mochi-local",prompt,session_id="session-visitor-test")["text"]

    def snapshot(self):
        runtime=self.app.runtime
        paths=map(Path,(runtime.registry_path,runtime.memory.path,runtime.lessons.path,
                        runtime.rehabilitation_path,runtime.audit_path))
        return {str(p):p.read_bytes() if p.exists() else None for p in paths}

    def test_distinct_punctuation_names_cannot_merge_or_retarget(self):
        self.package("one","Ash-Blue","First marker.")
        self.package("two","Ash Blue","Conflicting identity marker.")
        self.assertIn("1 new memories",self.ask("import one.json"))
        before=self.snapshot()
        for q in ("import two.json","welcome Ash Blue: wrong identity",
                  "what did Ash Blue share","open case Ash Blue: wrong identity"):
            self.assertIn("collides",self.ask(q))
        self.assertEqual(self.snapshot(),before)
        self.assertIn("First marker",self.ask("what did Ash-Blue share"))
        self.assertNotIn("Conflicting identity marker",self.ask("what did Ash-Blue share"))
        self.assertEqual(len(collective._visitors(self.app)),1)

    def test_case_and_multiple_spaces_preserve_existing_identity_without_duplicate(self):
        p=self.package("one","Blue Moon","First report.")
        self.ask("import one.json")
        identity_before=collective._visitors(self.app)["visitor-blue-moon"]["identity"]
        data=json.loads(p.read_text());data["agent"]="BLUE  MOON";p.write_text(json.dumps(data))
        before=self.snapshot()
        self.assertIn("0 new memories and 0 new lessons",self.ask("import one.json"))
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(collective._visitors(self.app)["visitor-blue-moon"]["identity"],identity_before)
        self.assertIn("First report",self.ask("what did blue moon share"))

    def test_noncolliding_agents_keep_separate_records(self):
        self.package("one","Moss-Blue","First report.")
        self.package("two","Moss-Green","Second report.")
        self.ask("import one.json");self.ask("import two.json")
        self.assertEqual(len(collective._visitors(self.app)),2)
        self.assertIn("First report",self.ask("what did Moss-Blue share"))
        self.assertNotIn("Second report",self.ask("what did Moss-Blue share"))

if __name__=="__main__":unittest.main()
