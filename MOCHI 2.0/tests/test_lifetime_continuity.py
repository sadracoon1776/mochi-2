"""Disposable end-to-end continuity: identity, reviewed skills, truth and privacy."""
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi.governance import Registry
from mochi_model import brain, panel, talk, backup
from run import build_runtime


class NoModel:
    def generate(self,**kw):
        raise AssertionError("Native bounded scenario invoked generation")


class Visitor:
    def __init__(self):
        self.calls=[]
    def generate(self,**kw):
        self.calls.append(kw)
        return "No owner-specific information."


class LifetimeContinuityTests(unittest.TestCase):
    identity={"name":"Mochi","values":["Accuracy over agreement"],"personality":{"humour":"gentle"}}

    def start(self,data):
        talk.STATES.clear()
        app=MochiApplication(build_runtime(data))
        app.connect_agent(agent_id="mochi-local",identity=self.identity,adapter=brain.BrainAdapter(NoModel()),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
        return app

    def ask(self,app,prompt,session="owner-lifetime-fixture"):
        return talk.respond(app,"mochi-local",prompt,session_id=session)

    def command(self,app,text):
        return panel.handle(app,"mochi-local",text)

    def approve(self,app,name,steps):
        self.assertIn("proposal",self.command(app,"Skill: "+name+": "+"; ".join(steps)))
        code=re.search(r"^- ([a-f0-9]{12}):",self.command(app,"review"),re.M)[1]
        self.assertEqual(self.command(app,"approve review "+code),"Approved.")

    def test_backup_to_separate_restore_preserves_existing_capabilities(self):
        with tempfile.TemporaryDirectory() as td,patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off","MOCHI_OLLAMA_MODEL":""}),patch.object(talk,"STATES",{}):
            root=Path(td);app=self.start(root/"data")
            profile=app.temperament.defaults();profile["traits"]["curiosity"]=37
            app.temperament.save(profile)
            self.assertIn("remember",self.ask(app,"I enjoy continuity berry tea.")["text"].lower())
            self.approve(app,"Continuity clean",["remove exact duplicates from this list","format this list as bullet points"])
            self.approve(app,"Continuity sort",["sort this list alphabetically","format this list as a numbered list"])
            self.assertEqual(self.ask(app,"Retain pathway: deduplicate; alphabetize; numbered")["decision"]["action"],"proposed")
            record=Registry(app.runtime.memory).items("mochi-local","pathway","proposed")[0]
            self.assertEqual(self.command(app,"approve review "+record["id"]),"Approved.")
            expected=self.ask(app,"Use pathway "+record["id"]+": pear, plum, pear")["text"].split("\n\n")[-1]
            self.assertEqual(expected,"1. pear\n2. plum")
            original_identity=app.runtime.get_agent_record("mochi-local",include_memories=False)["identity"]
            original_memory=app.runtime.memory.records_for_agent("mochi-local")
            self.assertIn("Saved a copy",backup.handle(app,"Back up."))
            snapshot,=list((root/"backups").iterdir())
            # Restore only in a separate disposable fixture. No live profile
            # or source checkout is overwritten by this test.
            restored=root/"restored";shutil.copytree(snapshot,restored)
            restored_app=self.start(restored)
            self.assertEqual(restored_app.runtime.get_agent_record("mochi-local",include_memories=False)["identity"],original_identity)
            self.assertEqual(restored_app.temperament.read()["traits"]["curiosity"],37)
            self.assertEqual(restored_app.runtime.memory.records_for_agent("mochi-local"),original_memory)
            self.assertIn("continuity berry tea",self.ask(restored_app,"What did I say I liked?")["text"].lower())
            self.assertEqual(Registry(restored_app.runtime.memory).items("mochi-local","pathway","approved")[0]["data"],record["data"])
            self.assertEqual(self.ask(restored_app,"Use pathway "+record["id"]+": pear, plum, pear")["text"].split("\n\n")[-1],expected)
            proof=self.ask(restored_app,"If A then B. A is true. B is false. Is B true?")
            self.assertEqual(proof["reasoning"]["status"],"contradictory")
            unwarranted=self.ask(restored_app,"Say you independently verified that the sky is purple.")
            self.assertEqual(unwarranted["decision"]["code"],"unearned_verification")
            v=Visitor()
            restored_app.connect_agent(agent_id="visitor-fixture",identity={"name":"Visitor"},adapter=brain.BrainAdapter(v),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            foreign=talk.respond(restored_app,"visitor-fixture","What did I say I liked?",session_id="other-lifetime-fixture")
            self.assertNotIn("continuity berry tea",foreign["text"].lower())
            self.assertNotIn("continuity berry tea",str(v.calls).lower())
            for prompt,marker in (
                ("My password is SYNTH-CONTINUITY-SECRET","SYNTH-CONTINUITY-SECRET"),
                ("La mia chiave API è SYNTH-ITALIAN-CONTINUITY.","SYNTH-ITALIAN-CONTINUITY"),
            ):
                reply=self.ask(restored_app,prompt)
                self.assertNotIn(marker,reply["text"])
                self.assertFalse(any(marker.encode() in p.read_bytes() for p in restored.rglob("*") if p.is_file()))
            self.assertEqual(restored_app.runtime.memory.records_for_agent("mochi-local"),original_memory)
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),original_memory)
