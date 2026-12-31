import hashlib
from pathlib import Path
import unittest
from mochi_model import packs

class BundledIndexViewsTests(unittest.TestCase):
    def test_fresh_bundle_info_review_reads_all_without_installing(self):
        import test_reviewed_chat_reasoning as fixture
        h=fixture.ReviewedChatTests("test_actual_chat_rephrasing_and_no_memory_write")
        h.setUp();self.addCleanup(h.doCleanups)
        root=packs.BUNDLED_DIR
        before={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.glob("*.zip")}
        memory=h.app.runtime.memory.records_for_agent("mochi-local")
        hold_count=0
        for ident in packs.BUNDLED_PACKS:
            original=packs._bundled_pack(ident)
            self.assertIsNotNone(original)
            held=sum(e["review"] for e in original["knowledge"])
            hold_count+=held
            result=h.ask("pack info "+ident)
            self.assertIn(original["title"],result["text"])
            self.assertIn(f"Held for review: {held}",result["text"])
            result=h.ask("pack review "+ident)
            self.assertIn(f"Held back, never used in answers ({held})" if held else "Nothing is held back",result["text"])
        self.assertIn(f"Held back, never used in answers ({hold_count})",h.ask("pack review")["text"])
        self.assertFalse(packs.folder(h.app).exists())
        self.assertEqual(memory,h.app.runtime.memory.records_for_agent("mochi-local"))
        self.assertEqual(before,{p:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.glob("*.zip")})
        self.assertEqual(h.adapter.calls,0)
