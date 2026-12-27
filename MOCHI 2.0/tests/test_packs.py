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
        self.assertIn("No knowledge packs", self.say("packs"))

    def test_review_entries_never_answer_or_reach_the_model(self):
        packs.install(self.app, pack())
        self.assertNotIn("cure", self.say("do bees cure illness?"))
        lines = "\n".join(brain.teachings(self.app, "mochi-local", "do bees cure illness?"))
        self.assertNotIn("cure every", lines)
        self.assertIn("never present it as proven", lines)
        self.assertIn("cure every", self.say("pack review"))

    def test_unrelated_talk_does_not_pull_in_the_pack(self):
        packs.install(self.app, pack())
        self.assertEqual(packs.search(self.app, "what time is the meeting"), [])

    def test_a_cure_question_leads_with_the_authors_own_caveat(self):
        packs.install(self.app, pack(knowledge=[
            entry("Bee stings and allergies are studied."),
            entry("Honey did not cure me.", status="author_account", keywords=["results"])]))
        self.assertIn("did not cure", self.say("can bees cure allergies?"))

    def test_the_shipped_pack_installs_and_matches_its_files(self):
        folder = Path(__file__).resolve().parents[1] / "packs"
        with zipfile.ZipFile(folder / "paleozoic-diet-public.zip") as bundle:
            for name in bundle.namelist():
                shipped = (folder / "paleozoic-diet-public" / name).read_text("utf-8").splitlines()
                self.assertEqual(bundle.read(name).decode("utf-8").splitlines(), shipped, name)
        self.assertIn("I added", packs.install(self.app, (folder / "paleozoic-diet-public.zip").read_bytes()))
        self.assertIn("not a cure", self.say("tell me about paleozoic diet"))
        self.assertIn("not a cure", self.say("does the paleozoic diet cure celiac disease?"))

    def test_the_published_packs_install_and_match_their_sources(self):
        folder = Path(__file__).resolve().parents[1] / "packs"
        for zipped in folder.glob("*.zip"):
            with self.subTest(zipped.name):
                with zipfile.ZipFile(zipped) as bundle:
                    for name in bundle.namelist():
                        source = (folder / zipped.stem / name).read_bytes().replace(b"\r\n", b"\n")
                        self.assertEqual(bundle.read(name).replace(b"\r\n", b"\n"), source, name)
                self.assertIn("I added the knowledge pack", packs.install(self.app, zipped.read_bytes()))

    def test_the_updater_fetches_pack_zips_only(self):
        import update
        self.assertTrue(update.wanted("packs/paleozoic-diet.zip"))
        for name in ("packs/paleozoic-diet/knowledge.jsonl", "packs/x/y.zip", "packs/../run.zip", "data/packs/x.zip"):
            self.assertFalse(update.wanted(name), name)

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
