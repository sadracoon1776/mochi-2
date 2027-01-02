import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from mochi.application import MochiApplication
from mochi_model import brain, packs, talk
from run import build_runtime

MANIFEST = {"format": packs.FORMAT, "id": "bee-book", "title": "Bee Book"}


def entry(text, **extra):
    return {"topic": "Bees", "status": "unchecked_science", "text": text, "source": "ch. 1",
            "keywords": ["bee", "bees", "hive"], **extra}


def pack(manifest=MANIFEST, knowledge=None, speech=None):
    rows = lambda items: "".join(json.dumps(i) + "\n" for i in items)
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as bundle:
        bundle.writestr("manifest.json", json.dumps(manifest))
        bundle.writestr("knowledge.jsonl", rows(knowledge or [
            entry("Bees dance to show where flowers are."),
            entry("Bees cure every illness.", review=True)]))
        bundle.writestr("speech_chunks.jsonl", rows(speech or [
            {"title": "The hive", "text": "Part one about the hive.", "keywords": ["the hive"]},
            {"title": "The dance", "text": "Part two about the dance.", "keywords": []}]))
    return raw.getvalue()


class PackTests(unittest.TestCase):
    def setUp(self):
        off = patch.dict("os.environ", {"MOCHI_BRAIN": "off"})
        off.start()
        self.addCleanup(off.stop)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        talk.STATES.clear()
        self.app = MochiApplication(build_runtime(Path(self.folder.name)))

        class Unknowing:
            def generate(self, **_):
                return talk.UNKNOWN

        self.app.connect_agent(agent_id="mochi-local", identity={"name": "Mochi"}, adapter=Unknowing(),
                               consent=True, operator_authorized=True,
                               declared_capabilities=["text_generation"])

    def say(self, text):
        return talk.respond(self.app, "mochi-local", text, session_id="session-pack-test")["text"]

    def test_a_pack_is_searchable_narrated_and_removable(self):
        self.assertIn("1 held back", packs.install(self.app, pack()))
        answer = self.say("how do bees find flowers?")
        self.assertIn("Bees dance", answer)
        self.assertIn("not independently checked", answer)
        self.assertIn("Part one", self.say("tell me about bee book"))
        self.assertIn("Part two", self.say("next part"))
        self.assertEqual(self.say("next part"), "That was the last part.")
        self.assertIn("Part one", self.say("tell me about the hive"))
        self.assertIn("Removed Bee Book", self.say("remove pack bee book"))
        listing=self.say("packs")
        self.assertNotIn("Bee Book",listing)
        self.assertIn("bundled original; direct study",listing)

    def test_review_entries_never_answer_or_reach_the_model(self):
        packs.install(self.app, pack())
        self.assertNotIn("cure", self.say("do bees cure illness?"))
        lines = "\n".join(brain.teachings(self.app, "mochi-local", "do bees cure illness?"))
        self.assertNotIn("cure every", lines)
        self.assertIn("never present it as proven", lines)
        self.assertIn("cure every", self.say("pack review"))

    def test_diet_health_question_does_not_treat_food_list_as_proof(self):
        packs.install(self.app, pack(manifest={**MANIFEST, "title": "Paleozoic Diet"},
            knowledge=[entry("This diet contains eggs and wild plants.", keywords=["diet", "healthy"])]))
        reply = self.say("Is this diet healthy?")
        self.assertIn("food list", reply.lower())
        self.assertIn("cannot establish", reply.lower())
        self.assertNotIn("contains eggs", reply.lower())

    def test_unrelated_talk_does_not_pull_in_the_pack(self):
        packs.install(self.app, pack())
        self.assertEqual(packs.search(self.app, "what time is the meeting"), [])

    def test_a_cure_question_leads_with_the_authors_own_caveat(self):
        packs.install(self.app, pack(knowledge=[
            entry("Bee stings and allergies are studied."),
            entry("Honey did not cure me.", status="author_account", keywords=["results"])]))
        self.assertIn("did not cure", self.say("can bees cure allergies?"))

    def test_the_published_packs_install_and_match_their_sources(self):
        folder = Path(__file__).resolve().parents[1] / "packs"
        for zipped in folder.glob("*.zip"):
            with self.subTest(zipped.name):
                with zipfile.ZipFile(zipped) as bundle:
                    if zipped.stem=="academy-italian":
                        from mochi_model import reference_preflight as refs
                        self.assertFalse((folder/zipped.stem).exists())
                        self.assertNotIn(zipped.stem,packs.BUNDLED_PACKS)
                        self.assertEqual(refs.verify_italian(),zipped.stat().st_size)
                        self.assertEqual(set(bundle.namelist()),refs.ITALIAN_MEMBERS)
                        self.assertIsNone(bundle.testzip())
                        continue
                    if zipped.stem=="academy-classics":
                        # The companion is read directly by the Academy, not
                        # imported as a knowledge-card pack or unpacked twice.
                        from mochi_model import reference_preflight as refs
                        self.assertFalse((folder/zipped.stem).exists())
                        self.assertNotIn(zipped.stem,packs.BUNDLED_PACKS)
                        self.assertEqual(refs.verify_classics(),zipped.stat().st_size)
                        self.assertEqual(set(bundle.namelist()),refs.CLASSICS_MEMBERS)
                        self.assertIsNone(bundle.testzip())
                        continue
                    if zipped.stem in {"star-trek-data","world-home-cooking","practical-home-trail","history-civics"}:
                        # New owner-directed companion has one canonical ZIP; do not
                        # manufacture an unpacked mirror merely to satisfy this test.
                        from mochi_model import reference_preflight as refs
                        self.assertFalse((folder / zipped.stem).exists())
                        self.assertEqual(({"star-trek-data":refs.verify_data_pack, "world-home-cooking":refs.verify_cookbook_pack, "practical-home-trail":refs.verify_practical_pack, "history-civics":refs.verify_history_civics}[zipped.stem])(), zipped.stat().st_size)
                        self.assertEqual(set(bundle.namelist()), {
                            "manifest.json", "knowledge.jsonl", "speech_chunks.jsonl"})
                        self.assertIsNone(bundle.testzip())
                    else:
                        for name in bundle.namelist():
                            source = (folder / zipped.stem / name).read_bytes().replace(b"\r\n", b"\n")
                            self.assertEqual(bundle.read(name).replace(b"\r\n", b"\n"), source, name)
                self.assertIn("I added the knowledge pack", packs.install(self.app, zipped.read_bytes()))

    def test_the_updater_fetches_pack_zips_only(self):
        import update
        self.assertTrue(update.wanted("packs/paleozoic-diet.zip"))
        for name in ("packs/paleozoic-diet/knowledge.jsonl", "packs/x/y.zip", "packs/../run.zip", "data/packs/x.zip"):
            self.assertFalse(update.wanted(name), name)

    def test_named_pack_is_opt_in_persistent_and_attributed(self):
        manifest={**MANIFEST,"format":packs.NAMED_FORMAT,"retrieval_scope":"named","aliases":["bee study"],"author":"Example author"}
        self.assertIn("Study bee-book", packs.install(self.app,pack(manifest=manifest)))
        self.assertEqual(packs.search(self.app,"Bees dance to show where flowers are?"),[])
        self.assertNotIn("Bees dance"," ".join(brain.teachings(self.app,"mochi-local","Bees dance to show where flowers are?")))
        self.assertIn("Bees dance",self.say("Study bee study: bee dance"))
        self.assertIn("not independently checked",self.say("Study bee-book: how bees find flowers"))
        self.assertIn("Example author",self.say("where did that come from"))
        self.assertNotIn("cure every",self.say("Study bee study: cures for illness"))
        self.assertIn("don't have a usable",self.say("Study bee study: quantum neutrino"))
        self.assertIn("didn't look",self.say("where did that come from"))
        self.assertIn("couldn't identify",self.say("Study unknown: bees"))
        new=MochiApplication(build_runtime(Path(self.folder.name)))
        self.assertEqual(packs.search(new,"Bees dance"),[])
        self.assertIn("Bees dance",packs.handle(new,"mochi-local","Study bee study: bees"))
        self.assertIn("Removed Bee Book",self.say("remove pack bee-book"))
        self.assertIn("couldn't identify",self.say("Study bee study: bees"))

    def test_named_pack_does_not_match_unnamed_narration_or_legacy(self):
        manifest={**MANIFEST,"format":packs.NAMED_FORMAT,"retrieval_scope":"named"}
        packs.install(self.app,pack(manifest=manifest))
        self.assertIsNone(packs.handle(self.app,"mochi-local","tell me about the hive"))
        self.assertIn("Part one",self.say("tell me about bee book"))
        with self.assertRaises(ValueError):
            packs.install(self.app,pack(manifest={**MANIFEST,"retrieval_scope":"named"}))
        with self.assertRaises(ValueError):
            packs.install(self.app,pack(manifest={**MANIFEST,"format":packs.NAMED_FORMAT}))
        self.assertEqual(packs.saved(self.app)[0][1]["retrieval_scope"],"named")

    def test_named_scope_rejects_invalid_or_ambiguous_aliases(self):
        manifest={**MANIFEST,"format":packs.NAMED_FORMAT,"retrieval_scope":"named","aliases":["bee study"]}
        for aliases in (["UPPER"],["same","same"],["bad:alias"],"bee",[" leading"]):
            with self.assertRaises(ValueError):
                packs.install(self.app,pack(manifest={**manifest,"aliases":aliases}))
        packs.install(self.app,pack(manifest=manifest))
        with self.assertRaises(ValueError):
            packs.install(self.app,pack(manifest={**manifest,"id":"other","title":"Other"}))
        with self.assertRaises(ValueError):
            packs.install(self.app,pack(manifest={**MANIFEST,"id":"bee study","title":"Other"}))
        self.assertEqual(len(packs.saved(self.app)),1)

    def test_bad_packs_are_refused_whole(self):
        for raw in (b"not a zip", pack(manifest={"format": "other"}),
                    pack(manifest={**MANIFEST, "id": "../escape"}),
                    pack(knowledge=[entry("x", status="proven_fact")]),
                    pack(knowledge=[entry("x" * 3000)])):
            with self.assertRaises(ValueError):
                packs.install(self.app, raw)
        self.assertEqual(packs.saved(self.app), [])


if __name__ == "__main__":
    unittest.main()
