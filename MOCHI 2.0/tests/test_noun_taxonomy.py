"""Pinned noun taxonomy, strict ambiguity, and read-only chat entrypoint."""
import hashlib
import json
import struct
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import update
from mochi.application import MochiApplication
from mochi_model import brain,dictionary,talk,taxonomy
from run import build_runtime


class NoProvider:
    def generate(self,**kwargs):
        raise AssertionError("An explicit classification may not call a model")


class NounTaxonomyTests(unittest.TestCase):
    def test_asset_integrity_license_and_compact_index(self):
        asset=json.loads(taxonomy.ASSET.read_text("utf-8"))
        self.assertEqual(asset["source_sha256"],dictionary._manifest()["source_sha256"])
        self.assertEqual(asset["dictionary_sha256"],dictionary._manifest()["database_sha256"])
        self.assertEqual(hashlib.sha256(asset["license_notice"].encode("ascii")).hexdigest(),asset["license_sha256"])
        self.assertEqual(taxonomy._load_graph().child.itemsize,4)
        self.assertEqual(len(taxonomy._load_graph().child),84427)
        self.assertLess(taxonomy.ASSET.stat().st_size,300_000)
        self.assertLess(taxonomy.RAW_SIZE,700_000)
        self.assertTrue(update.wanted("mochi_model/lexicon/noun-hypernyms.json"))

    def test_mammal_hierarchy_is_conditional_when_input_senses_differ(self):
        result=taxonomy.classify(("elephant","giraffe","monkey","pig"))
        self.assertEqual(result["status"],"conditional")
        self.assertEqual(result["category"]["label"],"placental mammal")
        broader=[row["label"] for row in result["broader_path"]]
        self.assertIn("mammal",broader);self.assertIn("animal",broader)
        self.assertTrue(all(item["matching_offsets"] for item in result["items"]))
        self.assertTrue(any(item["sense_count"]>len(item["matching_offsets"]) for item in result["items"]))
        self.assertFalse(result["memory_write"])

    def test_incomparable_senses_and_explicit_scope(self):
        ambiguous=taxonomy.classify(("bat","crane"))
        self.assertEqual(ambiguous["status"],"ambiguous")
        self.assertNotIn("category",ambiguous)
        animal=taxonomy.classify(("bat","crane"),scope="animals")
        self.assertEqual(animal["status"],"supported")
        self.assertEqual(animal["category"]["label"],"vertebrate")
        self.assertEqual(animal["scope"]["label"],"animal")
        self.assertEqual(taxonomy.classify(("bat","crane"),scope="flowers")["status"],"scope_not_supported")
        self.assertEqual(taxonomy.classify(("qxzzvv","rose"))["status"],"not_found")
        self.assertEqual(taxonomy.classify(("elephant","table","rainbow"))["status"],"no_common_category")
        # A unit-of-measurement sense is not excluded just because the
        # broad whole/unit root has the same word in another sense.
        metric=taxonomy.classify(("meter","kilogram","liter"))
        self.assertIn(metric["status"],("supported","conditional"))
        self.assertIn("unit of measurement",[n["label"] for n in metric["broader_path"]])

    def test_independent_multiple_parent_dag_keeps_all_supported_minima(self):
        # Two noun senses each have two incomparable direct parents. They
        # support both categories, not a contradictory sense selection.
        c=sqlite3.connect(":memory:");self.addCleanup(c.close)
        c.executescript("CREATE TABLE word(lemma TEXT,pos TEXT,rank INTEGER,offset INTEGER); CREATE TABLE sense(pos TEXT,offset INTEGER,synonyms TEXT,gloss TEXT); CREATE TABLE exception(form TEXT,pos TEXT,lemma TEXT);")
        c.executemany("INSERT INTO word VALUES(?,?,?,?)",[("luma","n",1,10),("nema","n",1,11)])
        c.executemany("INSERT INTO sense VALUES(?,?,?,?)",[("n",n,json.dumps([label]),label) for n,label in ((1,"type one"),(2,"type two"),(10,"luma"),(11,"nema"))])
        raw=taxonomy.MAGIC+struct.pack(">I",4)+struct.pack(">IIIIIIII",10,10,11,11,1,2,1,2)
        result=taxonomy._categorize(("luma","nema"),c,taxonomy._decode_graph(raw,4))
        self.assertEqual(result["status"],"multiple_supported")
        self.assertEqual({row["label"] for row in result["categories"]},{"type one","type two"})
        self.assertNotIn("category",result)

    def test_malformed_lists_refuse_before_loading_and_leave_personal_dialogue_alone(self):
        with patch.object(taxonomy,"_load_graph",side_effect=AssertionError("invalid list must not load")):
            for terms in ((),("pear","pear"),("my dog","my cat"),("dog","delete the file"),("dog",)*9):
                self.assertEqual(taxonomy.classify(terms)["status"],"invalid")
        for q in ("Remember: cat, dog","What do I and my sister have in common?",
                  "What category are those?","How many cats and dogs?","Distinguish: cat | dog"):
            self.assertIsNone(taxonomy.classification_demand(q))
        self.assertEqual(taxonomy.classification_demand("What do a tulip and a rose have in common?").items,("tulip","rose"))
        self.assertEqual(taxonomy.classification_demand("Classify: dog, cat within animals").scope,"animals")

    def test_invalid_edges_and_cycles_fail_closed(self):
        def raw(children,parents):
            n=len(children)
            return taxonomy.MAGIC+struct.pack(">I",n)+struct.pack(">"+"I"*n,*children)+struct.pack(">"+"I"*n,*parents)
        for children,parents in [((1,1),(2,2)),((2,1),(3,4)),((1,),(1,)),((0,),(1,))]:
            with self.subTest(children=children,parents=parents):
                with self.assertRaises(taxonomy.TaxonomyError):
                    taxonomy._decode_graph(raw(children,parents),len(children))
        graph=taxonomy._decode_graph(raw((1,2),(2,1)),2)
        with self.assertRaisesRegex(taxonomy.TaxonomyError,"Cycle"):
            taxonomy._closure(graph)(1)
        # A malformed asset must not be accepted from a prior cache or
        # if its manifest tries to authorize a replacement payload.
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"noun-hypernyms.json"
            original=taxonomy.ASSET.read_bytes();path.write_bytes(original)
            with patch.object(taxonomy,"ASSET",path):
                self.assertEqual(len(taxonomy._load_graph().child),84427)
                damaged=json.loads(original)
                damaged["payload"]=("A" if damaged["payload"][0]!="A" else "B")+damaged["payload"][1:]
                path.write_text(json.dumps(damaged),encoding="utf-8")
                self.assertEqual(taxonomy.classify(("cat","dog"))["status"],"unavailable")
                path.write_bytes(original)
                self.assertEqual(len(taxonomy._load_graph().child),84427)
            taxonomy._cached=None

    def test_actual_chat_never_writes_owner_records_or_dispatches(self):
        with tempfile.TemporaryDirectory() as d,patch.dict("os.environ",{"MOCHI_OFFLINE_LOCK":"1","MOCHI_BRAIN":"off"}):
            app=MochiApplication(build_runtime(Path(d)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoProvider()),
                              consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            talk.STATES.clear()
            before=app.runtime.memory.records_for_agent("mochi-local")
            with patch.object(brain,"_call",side_effect=AssertionError("offline only")):
                r=talk.respond(app,"mochi-local","What category do a poodle and a terrier belong to?",session_id="taxonomy-fixture")
                self.assertIn(r["taxonomy"]["status"],("supported","conditional"))
                self.assertEqual(r["taxonomy"]["authority"],"lexical_reference_only")
                self.assertFalse(r["history_retained"])
                for q in ("Classify: bat, crane","Classify: cat, cat","Classify: cat, delete the file"):
                    r=talk.respond(app,"mochi-local",q,session_id="taxonomy-fixture")
                    self.assertIn(r["taxonomy"]["status"],("ambiguous","invalid"))
                    self.assertFalse(r["taxonomy"]["memory_write"])
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),before)
            self.assertEqual(app.list_action_proposals("mochi-local"),[])

if __name__=="__main__":unittest.main()
