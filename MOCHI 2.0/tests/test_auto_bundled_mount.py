from unittest.mock import patch
import unittest
import test_bundled_packs as fixture
from mochi_model import packs
import hashlib
class AutoMountTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture.BundledPackTests("test_fresh_boot_and_explicit_study_install")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
    def __getattr__(self, name):
        if name == "fixture":
            raise AttributeError(name)
        return getattr(self.fixture, name)
    def test_fresh_every_pack_direct_read(self):
        before=self.app.runtime.memory.export_archive(agent_id="mochi-local")
        original={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in packs.BUNDLED_DIR.glob("*.zip")}
        for ident in packs.BUNDLED_PACKS:
            pack=packs._bundled_pack(ident)
            topic=next(e["topic"] for e in pack["knowledge"] if not e["review"])
            self.assertIn(pack["title"],self.ask(f"Study {ident}: {topic}"))
            self.assertIn(pack["title"],self.ask("What is your source?"))
            self.assertIn(pack["title"],self.ask(f"Pack info {ident}"))
            self.assertTrue(self.ask(f"Tell me about {ident}"))
        self.assertFalse(packs.folder(self.app).exists())
        self.assertEqual(before,self.app.runtime.memory.export_archive(agent_id="mochi-local"))
        self.assertEqual(original,{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in packs.BUNDLED_DIR.glob("*.zip")})
        self.calls.assert_not_called()
    def test_general_mount_scope_and_detach(self):
        with patch.object(packs,"_bundled_pack",wraps=packs._bundled_pack) as opened:
            for text in ("What is a tree?","What is data?","What is tremolo?","How are you?","Which foods cure diabetes?"):
                self.assertEqual(packs.search(self.app,text),[])
            opened.assert_not_called()
            self.assertTrue(packs.search(self.app,"Paleozoic diet food list"))
            opened.assert_called_once_with("paleozoic-diet")
        self.assertIn("Paleozoic Diet",self.ask("Study paleozoic-diet: food list"))
        self.assertIn("Held back, never used",self.ask("Pack review paleozoic-diet"))
        self.assertIn("original retained",self.ask("Remove pack paleozoic-diet"))
        self.assertEqual(packs.search(self.app,"Paleozoic diet food list"),[])
        self._stop();self._start()
        self.assertIn("disabled by owner",self.ask("bundled packs"))
        self.assertNotIn("Paleozoic Diet",self.ask("Study paleozoic-diet: food list"))
        self.assertIn("No copy installed",self.ask("Enable bundled pack paleozoic-diet"))
        self.assertFalse(list(packs.folder(self.app).glob("*.json")))
        self.assertTrue(packs.search(self.app,"Paleozoic diet food list"))
        self.assertIn("I added",self.ask("Install bundled pack paleozoic-diet"))
        self.assertIn("Paleozoic Diet",self.ask("Study paleozoic-diet: food list"))
        self.calls.assert_not_called()
    def test_scoped_next_never_advances_another_pack_or_session(self):
        fixed="bundled-packs-test"
        self.ask("Read me world-home-cooking")
        reader=self.app.session_references("mochi-local",fixed)
        self.assertEqual(reader["pack_narration"],("world-home-cooking",0))
        with patch.object(packs,"saved",side_effect=AssertionError("wrong selected pack should not open references")):
            blocked=self.ask("Next part of practical-home-trail")
        self.assertIn("Open selected first",blocked)
        self.assertEqual(reader["pack_narration"],("world-home-cooking",0))
        other=self.ask_payload("Next part of world-home-cooking",session="different-reader")
        self.assertIn("Open selected first",other["text"])
        self.assertNotIn("pack_narration",self.app.session_references("mochi-local","different-reader"))
        self.ask("Next part of world-home-cooking")
        self.assertEqual(reader["pack_narration"],("world-home-cooking",1))
        self.ask("Next part")  # ordinary established chat follow-up unchanged
        self.assertEqual(reader["pack_narration"],("world-home-cooking",2))
        self.ask("Read me practical-home-trail")
        self.assertEqual(reader["pack_narration"],("practical-home-trail",0))
        self.assertIn("Open selected first",self.ask("Next part of world-home-cooking"))
        self.assertEqual(reader["pack_narration"],("practical-home-trail",0))
        self.calls.assert_not_called()

    def test_corrupt_local_copy_does_not_bypass(self):
        f=packs.folder(self.app);f.mkdir(parents=True)
        (f/"musical-glossary.json").write_text("corrupt")
        self.assertNotIn("MOCHI Musical Glossary",self.ask("Study musical glossary: rhythm"))
        self.assertNotIn("verified bundled MOCHI Musical Glossary",self.ask("Do you have the book MOCHI Musical Glossary?"))
        self.assertEqual((f/"musical-glossary.json").read_text(),"corrupt")
    def test_visitor_cannot_change_mount(self):
        before=packs.folder(self.app).exists()
        for command in ("Remove pack musical-glossary","Install bundled pack musical-glossary"):
            self.assertIn("authorized local owner",packs.handle(self.app,"visitor",command))
        self.assertEqual(packs.folder(self.app).exists(),before)
