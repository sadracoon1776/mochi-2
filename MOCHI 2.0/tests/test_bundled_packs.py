"""The shipped references are discoverable and deliberately importable offline."""
import hashlib
import json
import os
import tempfile
import threading
import unittest
import zipfile
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, build_opener, ProxyHandler

from mochi_model import brain, interface, packs, server
from run import build_runtime


class BundledPackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)
        self.env = patch.dict(os.environ, {
            "MOCHI_BRAIN": "off", "MOCHI_OFFLINE_LOCK": "1", "MOCHI_ALLOW_LOCAL_OLLAMA": "0"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.provider = patch.object(brain, "_call", side_effect=AssertionError("No provider call allowed"))
        self.calls = self.provider.start()
        self.addCleanup(self.provider.stop)
        self.factory = patch.object(server, "build_runtime", side_effect=lambda: build_runtime(self.data))
        self.factory.start()
        self.addCleanup(self.factory.stop)
        self._start()
        self.addCleanup(self._stop)

    def _start(self):
        self.app = server.build_application()
        self.http = HTTPServer(("127.0.0.1", 0),
            type("TestHandler", (interface.InterfaceHandler,), {"application": self.app}))
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()

    def _stop(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout=3)

    def ask_payload(self, prompt, *, path="/chat", session="bundled-packs-test"):
        opener = build_opener(ProxyHandler({}))
        req = Request(f"http://127.0.0.1:{self.http.server_port}{path}",
            json.dumps({"prompt": prompt, "session_id": session}).encode("utf-8"),
            {"Content-Type": "application/json"})
        with opener.open(req, timeout=10) as response:
            self.assertEqual(response.status, 200)
            return json.load(response)

    def ask(self, prompt):
        return self.ask_payload(prompt)["text"]

    def test_all_bundles_are_exact_catalog_assets(self):
        count = 0
        present = {p.stem for p in packs.BUNDLED_DIR.glob("*.zip")}
        self.assertEqual(present, set(packs.BUNDLED_PACKS))
        for pack_id, (title, aliases, digest) in packs.BUNDLED_PACKS.items():
            with self.subTest(pack_id=pack_id):
                source = packs.BUNDLED_DIR / (pack_id + ".zip")
                self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), digest)
                with zipfile.ZipFile(source) as archive:
                    manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(manifest["id"], pack_id)
                self.assertEqual(manifest["title"], title)
                self.assertEqual(tuple(manifest.get("aliases", [])), aliases)
                count += 1
        self.assertEqual(count, 10)

    def test_unrelated_dispatch_never_opens_installed_reference_packs(self):
        for pack_id in packs.BUNDLED_PACKS:
            packs.install_bundled(self.app, pack_id)
        ordinary = ("Good afternoon", "What is two plus three?", "Help me plan tomorrow",
                    "What is a tree?", "I don't understand", "Thank you")
        with patch.object(packs, "saved", side_effect=AssertionError("unrelated pack load")):
            for prompt in ordinary:
                self.assertIsNone(packs.handle(self.app, "mochi-local", prompt))
            self.assertIn("Bundled local reference packs", packs.handle(self.app, "mochi-local", "bundled packs"))
        self.assertIn("rhythm", packs.handle(self.app, "mochi-local", "Study musical glossary: rhythm").lower())
        self.assertEqual(len(packs.saved(self.app)), 10)

    def test_fresh_boot_and_explicit_study_install(self):
        self.assertEqual(packs.saved(self.app), [])
        self.assertIn("bundled original; direct study", self.ask("packs"))
        catalog = self.ask("bundled packs")
        self.assertIn("collective-research-supplement", catalog)
        self.assertEqual(catalog.count("direct read; no installed copy"), 10)
        self.assertIn("MOCHI Collective Journey Doctrine",
                      self.ask("Study journey doctrine: reconstitution"))
        self.assertEqual(packs.saved(self.app), [])
        reply = self.ask("Install bundled pack journey doctrine")
        self.assertIn("48 entries I can use", reply)
        self.assertIn("2 held back", reply)
        target = packs.folder(self.app) / "collective-journey-doctrine.json"
        saved = target.read_bytes()
        self.assertIn("already present", self.ask("Install bundled pack collective-journey-doctrine"))
        self.assertEqual(target.read_bytes(), saved)
        self.assertIn("MOCHI Collective Journey Doctrine",
                       self.ask("Study journey doctrine: reconstitution"))
        self.assertIn("MOCHI Collective Journey Doctrine", self.ask("where did that come from"))
        self.assertIn("Held back, never used", self.ask("pack review collective-journey-doctrine"))
        self.assertEqual(packs.search(self.app, "reconstitution with provenance"), [])
        self._stop()
        self._start()
        self.assertIn("MOCHI Collective Journey Doctrine",
                       self.ask("Study journey doctrine: reconstitution"))
        self.assertEqual(target.read_bytes(), saved)
        self.calls.assert_not_called()

    def test_all_ten_import_by_explicit_id_preserving_scope_and_holds(self):
        for pack_id in packs.BUNDLED_PACKS:
            self.assertIn("I added the knowledge pack",
                          self.ask(f"Install bundled pack {pack_id}"), pack_id)
        rows = {p["id"]: p for _, p in packs.saved(self.app)}
        self.assertEqual(set(rows), set(packs.BUNDLED_PACKS))
        self.assertEqual(sum(not e["review"] for p in rows.values() for e in p["knowledge"]), 1115)
        self.assertEqual(sum(e["review"] for p in rows.values() for e in p["knowledge"]), 23)
        self.assertEqual([p_id for p_id, p in rows.items() if p["retrieval_scope"] == "general"], ["paleozoic-diet"])
        self.calls.assert_not_called()

    def test_star_trek_data_is_local_named_fiction_not_training(self):
        data = packs._bundled_pack("star-trek-data")
        self.assertEqual(len(data["knowledge"]), 189)
        self.assertEqual(data["retrieval_scope"], "named")
        self.assertEqual(len({e["text"] for e in data["knowledge"]}), 189)
        self.assertTrue(all("http://" not in e["text"] and "https://" not in e["text"]
                            for e in data["knowledge"]))
        self.assertEqual(sum(e["source"].startswith("TNG S") for e in data["knowledge"]), 176)
        self.assertEqual(sum("reported absent" in e["text"] for e in data["knowledge"]), 1)
        before = self.app.runtime.memory.export_archive(agent_id=server.AGENT_ID)
        for query, expected in (
            ("The Measure of a Man", "proposed disassembly"),
            ("The Quality of Life", "experimental devices"),
            ("Family", "reported absent"),
            ("Datalore", "Lore"),
            ("Nemesis", "backup is not proof"),
            ("Fully Dilated", "alternate-universe"),
            ("These Are the Voyages...", "voice cameo"),
            ("Surrender", "fictional merging"),
            ("S01E02", "Encounter At Farpoint"),
            ("S07E26", "All Good Things"),
        ):
            with self.subTest(query=query):
                result = self.ask_payload("Study star trek data: " + query)
                self.assertIn(expected, result["display_text"])
                self.assertIn("Fictional", result["display_text"])
        for unknown in ("nonexistent episode 9999", "season 12 episode 8", "unknown data adventure"):
            self.assertIn("don't have a usable matching reference", self.ask("Study star trek data: " + unknown))
        self.assertEqual(packs.saved(self.app), [])
        self.assertEqual(self.app.runtime.memory.export_archive(agent_id=server.AGENT_ID), before)
        self.assertEqual(packs.search(self.app, "The Measure of a Man"), [])
        self.assertNotIn("Star Trek Data Study Index", self.ask("What is data?"))
        self.calls.assert_not_called()

    def test_glossary_exact_terms_and_clean_viewer_text(self):
        self.assertIn("415 entries I can use", self.ask("Install bundled pack musical glossary"))
        for term, word in (("p", "softly"), ("D.C.", "Return to the beginning"), ("#", "semitone"),
                           ("rhythm", "pattern of sounds"), ("vibrato", "variation of pitch"),
                           ("tremolo", "Rapid note repetition"), ("BPM", "sixty seconds"), ("<", "widening wedge")):
            with self.subTest(term=term):
                payload = self.ask_payload("Study musical glossary: " + term)
                self.assertIn(word, payload["display_text"])
                self.assertNotIn("MOCHI Musical Glossary", payload["display_text"])
                self.assertIn("MOCHI Musical Glossary", payload["text"])
                self.assertFalse(payload["history_retained"])
        self.assertIn("MOCHI Musical Glossary", self.ask("What passage is this?"))
        self.assertEqual(packs.search(self.app, "what is a tremolo"), [])
        self.assertIn("I added", self.ask("Install bundled pack universal-musical-language"))
        payload = self.ask_payload("Study universal-musical-language: rhythm")
        self.assertIn("Groove is the felt quality", payload["display_text"])
        self.assertNotIn("Owner-curated curriculum", payload["display_text"])
        self.assertIn("UML-12", payload["text"])
        self.assertIn("Universal Musical Language", self.ask("What passage is this?"))
        self.calls.assert_not_called()

    def test_all_local_reference_viewer_paths_keep_source_on_request(self):
        from mochi_model import documents
        cases = [
            ("What does 5-7-5 mean in a haiku?", "five syllables", "Local Academy reference"),
            ("Study: proprioception", "body position", "[From:"),
            ("Book: language-reasoning 1", "Language, Meaning and Reasoning", "Source: "),
            ("Define: meticulous", "marked by", "Princeton WordNet"),
            ("Convert: 250 ml flour to g", "132.1 g", "https://"),
        ]
        session = None
        for prompt, answer, metadata in cases:
            with self.subTest(prompt=prompt):
                r = self.ask_payload(prompt, path="/panel", session=session)
                session = r["session_id"]
                self.assertTrue(session)
                self.assertIn(answer, r["display_text"])
                self.assertNotIn(metadata, r["display_text"])
                self.assertIn(metadata, r["text"])
                self.assertTrue(r["private_turn"])
                source = self.ask_payload("What passage is this?", session=session)
                self.assertIn(metadata.strip("["), source["text"])
                self.assertNotIn(metadata.strip("["), self.ask_payload("What passage is this?", session="other-reference-test")["text"])
        documents.add(self.app, "fixture-note.txt", b"The turquoise pebble is in the red tin.")
        r = self.ask_payload("Search documents: turquoise pebble", session=session)
        self.assertIn("red tin", r["display_text"])
        self.assertNotIn("fixture-note.txt", r["display_text"])
        self.assertIn("fixture-note.txt", self.ask_payload("What passage is this?", session=session)["text"])
        self.ask_payload("Hello", session=session)
        self.assertNotIn("fixture-note.txt", self.ask_payload("What passage is this?", session=session)["text"])
        self.assertTrue(any(row["content"] == "Hello" for row in self.app._sessions[session]["messages"]))
        self.assertFalse(any("fixture-note.txt" in row["content"] or "Local Academy reference" in row["content"] for row in self.app._sessions[session]["messages"]))
        self.calls.assert_not_called()

    def test_custom_or_corrupt_local_copy_is_never_overwritten(self):
        folder = packs.folder(self.app)
        folder.mkdir(parents=True)
        dest = folder / "mochi-academy.json"
        sentinel = b'{"custom":"Owner data; not a valid pack"}'
        dest.write_bytes(sentinel)
        self.assertIn("did not replace", self.ask("Install bundled pack academy"))
        self.assertEqual(dest.read_bytes(), sentinel)
        self.assertIn("did not replace", self.ask("Install bundled pack mochi-academy"))
        self.assertEqual(dest.read_bytes(), sentinel)
        dest.unlink()
        # Simulate a valid owner-customized pack (through the normal upload parser).
        source = packs.BUNDLED_DIR / "mochi-academy.zip"
        with zipfile.ZipFile(source) as original:
            import io
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as modified:
                for name in original.namelist():
                    data = original.read(name)
                    if name == "manifest.json":
                        manifest = json.loads(data)
                        manifest["version"] = "owner-local"
                        data = json.dumps(manifest).encode("utf-8")
                    modified.writestr(name, data)
        packs.install(self.app, buffer.getvalue())
        customized = dest.read_bytes()
        self.assertIn("owner-local", customized.decode("utf-8"))
        self.assertIn("did not replace", self.ask("Install bundled pack mochi-academy"))
        self.assertEqual(dest.read_bytes(), customized)
        self.calls.assert_not_called()

    def test_named_study_and_held_review_stay_out_of_model_history(self):
        self.assertIn("I added", self.ask("Install bundled pack journey doctrine"))
        payload = self.ask_payload("Study journey doctrine: reconstitution")
        study = payload["text"]
        self.assertIn("MOCHI Collective Journey Doctrine", study)
        self.assertFalse(payload["history_retained"])
        self.assertTrue(payload["private_turn"])
        self.assertIn("MOCHI Collective Journey Doctrine", self.ask("where did that come from"))
        held = self.ask("pack review collective-journey-doctrine")
        self.assertIn("Held back, never used", held)
        part1 = self.ask("tell me about MOCHI Collective Journey Doctrine")
        self.assertIn("next part", part1)
        part2 = self.ask("next part")
        self.assertNotEqual(part1, part2)
        self.assertIn("next part", part2)
        history = self.app._sessions["bundled-packs-test"]["messages"]
        for answer in (study, held, part1, part2):
            self.assertFalse(any(answer == row["content"] for row in history),
                             "Explicit reference was retained as ordinary chat")
        captured = []
        adapter = self.app._adapters["mochi-local"]
        original = adapter.generate
        def capture(**kwargs):
            captured.extend(dict(item) for item in adapter.history)
            return original(**kwargs)
        with patch.object(adapter, "generate", side_effect=capture) as spy:
            self.ask("What makes a balanced fictional protagonist?")
            self.assertGreater(spy.call_count, 0)
        for answer in (study, held, part1, part2):
            self.assertFalse(any(answer == row["content"] for row in captured))
        self.calls.assert_not_called()

    def test_missing_or_mutated_zip_is_refused(self):
        fake = self.data / "fake-bundled"
        fake.mkdir()
        with patch.object(packs, "BUNDLED_DIR", fake):
            self.assertIn("couldn't verify", self.ask("Install bundled pack academy"))
            (fake / "mochi-academy.zip").write_bytes(b"not the pinned bytes")
            self.assertIn("couldn't verify", self.ask("Install bundled pack academy"))
        self.assertEqual(packs.saved(self.app), [])
        self.assertIn("couldn't identify", self.ask("Install bundled pack ../../malicious"))
        self.calls.assert_not_called()


if __name__ == "__main__":
    unittest.main()
