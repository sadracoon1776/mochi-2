"""Question equivalence groups only query identity; no cached facts."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest, json
from mochi import consolidation
from mochi_model import server,talk,deferred_recall,distinction
from run import build_runtime

GAP={"text":"I don't know that yet.","decision":{"code":"information_gap"}}

class DemandConvergenceTests(unittest.TestCase):
    def test_explicit_question_equivalence_and_non_equivalence(self):
        key=consolidation.demand_signature
        self.assertEqual(key("Where do I work now?"),key("Where do I currently work?"))
        self.assertEqual(key("Where do I work?"),key("Do you remember where I work?"))
        self.assertEqual(key("How long have I worked at my current job?"),key("How long have I been in my current job?"))
        for different in ("Where do you work?","Where did I work previously?","Where did I say I work?","For how long?"):
            self.assertNotEqual(key("Where do I work now?"),key(different))
        self.assertNotEqual(key("Where do I keep my hat at home?"),key("Where do I keep my hat at work?"))
        self.assertNotEqual(key("Where do I keep my hat today?"),key("Where do I keep my hat tomorrow?"))
        self.assertNotEqual(key("Do I work at a shop?"),key("Do I not work at a shop?"))
        self.assertEqual(distinction.compare("Where do I work now?","Where do I currently work?")["classification"],"same_question_intent")

    def test_receipts_converge_without_invalidating_old_ids(self):
        with TemporaryDirectory() as d, patch.object(server,"build_runtime",lambda:build_runtime(Path(d))),patch.dict("os.environ",{"MOCHI_BRAIN":"off","MOCHI_OFFLINE_LOCK":"1"}):
            app=server.build_application()
            owner=server.AGENT_ID
            old="Where do I work now?"
            alias="Where do I currently work?"
            self.assertNotEqual(consolidation.question_signature(old),consolidation.question_signature(alias))
            deferred_recall.observe(app,owner,old,GAP)
            row=deferred_recall._records(app,owner)["records"][0]
            original_id=row["id"]
            self.assertTrue(original_id)
            deferred_recall.observe(app,owner,alias,GAP)
            rows=deferred_recall._records(app,owner)["records"]
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]["id"],original_id)
            self.assertEqual(rows[0]["question"],old)
            self.assertEqual(rows[0]["attempts"],2)
            talk._missed(app,owner,old)
            talk._missed(app,owner,alias)
            self.assertEqual(talk._missed(app,owner),[old])
            deferred_recall.observe(app,owner,"Where did I work previously?",GAP)
            self.assertEqual(len(deferred_recall._records(app,owner)["records"]),2)
            # An old live-location receipt was keyed literally. It must still
            # open after the added live context route and retain its ID.
            q="Where is my radio today?"
            legacy=["question","literal",consolidation.normalized(q)]
            data=deferred_recall._records(app,owner)
            original=deferred_recall._digest(legacy)[:12]
            data["records"].append({"id":original,"key":legacy,"question":q,"attempts":1,
                "fingerprint":deferred_recall._gap_fingerprint(GAP),"history":[],"state":"observed"})
            deferred_recall._write(app,owner,data)
            self.assertEqual(deferred_recall._records(app,owner)["records"][-1]["id"],original)
            deferred_recall.observe(app,owner,q,GAP)
            rows=deferred_recall._records(app,owner)["records"]
            self.assertEqual(len(rows),3)
            self.assertEqual(rows[-1]["id"],original)
            self.assertEqual(rows[-1]["attempts"],2)

if __name__=="__main__":unittest.main()
