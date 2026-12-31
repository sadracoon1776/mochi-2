import hashlib
import importlib.util
import io
import zipfile
import update
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mochi_model import reference_preflight as refs, taxonomy, talk, brain, memory
from mochi.application import MochiApplication
from run import build_runtime


class NoProvider:
    def generate(self, **kwargs):
        raise AssertionError("Saved list classification may not call a model")


class SavedListTaxonomyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.open()
        self.addCleanup(talk.STATES.clear)

    def open(self):
        talk.STATES.clear()
        self.app=MochiApplication(build_runtime(self.root))
        self.app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=brain.BrainAdapter(NoProvider()),
                               consent=True,operator_authorized=True,declared_capabilities=["text_generation"])

    def chat(self,text):
        with patch.object(brain,"_call",side_effect=AssertionError("offline only")):
            return talk.respond(self.app,"mochi-local",text,session_id="saved-list-fixture")

    def notes(self):
        return memory.notes(self.app,"mochi-local")

    def test_current_note_pointer_and_restart(self):
        self.chat("Remember list quarry: basalt, obsidian")
        notes=self.notes()
        self.assertEqual(len(notes),1)
        self.assertEqual(notes[0]["content"],"list quarry: basalt, obsidian")
        result=self.chat("Classify saved list quarry")["taxonomy"]
        self.assertEqual(result["status"],"supported")
        self.assertEqual(result["note_pointer"],{"memory_id":notes[0]["memory_id"],"content_sha256":hashlib.sha256(notes[0]["content"].encode()).hexdigest()})
        self.assertFalse(result["memory_write"])
        self.assertEqual(self.notes(),notes)
        self.open()
        self.assertEqual(self.chat("Classify saved list quarry")["taxonomy"],result)
        self.assertEqual(self.notes(),notes)
        self.chat("Correct note 1: list quarry: oak, maple within tree")
        changed=self.chat("Classify saved list quarry")["taxonomy"]
        self.assertNotEqual(changed.get("note_pointer"),result["note_pointer"])
        self.chat("Forget note 1")
        self.assertIsNone(self.chat("Classify saved list quarry")["taxonomy"])

    def test_ambiguous_and_negative_lists_never_create_pointer(self):
        self.chat("Remember list creatures: bat, crane")
        r=self.chat("Classify saved list creatures")["taxonomy"]
        self.assertEqual(r["status"],"ambiguous")
        self.assertNotIn("note_pointer",r)
        self.chat("Remember list creatures: sparrow, robin")
        self.assertIsNone(self.chat("Classify saved list creatures")["taxonomy"])
        self.chat("Remember list negatives: not a cat, not a dog")
        r=self.chat("Classify saved list negatives")["taxonomy"]
        self.assertNotIn("note_pointer",r)
        self.assertEqual(len(self.notes()),3)

    def test_scoped_list_and_duplicate_uses_original_memory(self):
        self.chat("Remember list flyers: bat, crane within animals")
        first=self.notes()
        self.chat("Remember list flyers: bat, crane within animals")
        self.assertEqual(first,self.notes())
        r=self.chat("Classify saved list flyers")["taxonomy"]
        self.assertEqual(r["status"],"supported")
        self.assertEqual(r["note_pointer"]["memory_id"],first[0]["memory_id"])
        self.assertEqual(first,self.notes())

    def test_owner_consent_held(self):
        with patch.object(self.app.runtime,"consent_ledger",object()):
            self.assertIsNone(taxonomy.saved_list(self.app,"mochi-local","flyers")[0])
        self.assertEqual(taxonomy.saved_list(self.app,"guest","flyers")[0],None)

    def test_export_selection_and_legacy_update_migration(self):
        exporter = refs.ROOT.parent / "tools" / "export_runtime.py"
        spec = importlib.util.spec_from_file_location("legacy_export_runtime", exporter)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertTrue(module.included("MOCHI 2.0/" + refs.TAXONOMY_PATH))
        self.assertTrue(update.wanted(refs.TAXONOMY_PATH))
        client=self.root/"legacy"
        (client/"data").mkdir(parents=True)
        owner=client/"data/memory.json"
        owner.write_bytes(b"owner unchanged")
        old=io.BytesIO()
        with zipfile.ZipFile(old,"w") as archive:
            archive.writestr("repo/MOCHI 2.0/"+refs.TAXONOMY_PATH,taxonomy.ASSET.read_bytes())
            archive.writestr("repo/MOCHI 2.0/data/memory.json",b"replacement")
        with patch.object(update,"HERE",client):
            changed=update.newer_files(old.getvalue())
            self.assertEqual(set(changed),{refs.TAXONOMY_PATH})
            update.install_files(changed)
        self.assertEqual(owner.read_bytes(),b"owner unchanged")
        self.assertEqual(refs.verify_taxonomy(client),270310)
        self.assertEqual(len(refs.PATHS),45)

    def test_preflight_no_loading_and_missing_tampered(self):
        with patch.object(taxonomy,"_load_graph",side_effect=AssertionError("no graph at boot")), patch.object(taxonomy.dictionary,"_connect",side_effect=AssertionError("no dictionary at boot")):
            self.assertEqual(refs.verify_taxonomy(),270310)
        self.assertEqual(refs.verify()[0],45)
        copy=self.root/refs.TAXONOMY_PATH
        copy.parent.mkdir(parents=True)
        with self.assertRaises(ValueError):
            refs.verify_taxonomy(self.root)
        copy.write_bytes(taxonomy.ASSET.read_bytes())
        self.assertEqual(refs.verify_taxonomy(self.root),270310)
        copy.write_bytes(b"x"+copy.read_bytes()[1:])
        with self.assertRaises(ValueError):
            refs.verify_taxonomy(self.root)
        copy.unlink()
        copy.symlink_to(taxonomy.ASSET)
        with self.assertRaises(ValueError):
            refs.verify_taxonomy(self.root)

if __name__=="__main__":
    unittest.main()
