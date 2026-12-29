import base64
import unittest
from io import BytesIO
from unittest.mock import patch

from mochi_model import interface, portrait


class PortraitTests(unittest.TestCase):
    def test_all_cels_are_complete_and_locally_bundled(self):
        frames = portrait._bundle()
        self.assertEqual(len(frames), 20)
        for name, frame in frames.items():
            with self.subTest(name=name):
                raw = base64.b64decode(frame["data"], validate=True)
                self.assertEqual(raw[:4], b"RIFF")
                self.assertEqual(raw[8:12], b"WEBP")
                rig = frame["rig"]
                for x, y in [rig["mouth"], rig["neck"], *rig["ears"]]:
                    self.assertTrue(0 <= x < 307 and 0 <= y < 621)

    def test_hooked_page_preserves_original_and_voice(self):
        if not interface.PLACES[0].exists():
            self.skipTest("Canonical artwork unavailable")
        original = interface.PLACES[0].read_bytes()
        voice = interface.wire_avatar_voice(original)
        page = portrait.wire_avatar_frames(voice)
        self.assertIn(b"getCurrentCel:actualCel", page)
        self.assertIn(b"speechFrame.shape", page)
        self.assertIn(b"data-pose=\"resting_blink\"", page)
        self.assertEqual(page.count(b'data-cel="true"'), 18)
        self.assertNotIn(b"const BROKEN_POSES=", page)
        self.assertEqual(interface.PLACES[0].read_bytes(), original)
        with patch.object(portrait, "_bundle", side_effect=OSError):
            self.assertEqual(portrait.wire_avatar_frames(voice), voice)
        self.assertEqual(portrait.wire_avatar_frames(b"<html>custom</html>"), b"<html>custom</html>")


    def test_sakura_is_local_and_motion_is_optional(self):
        original=interface.PLACES[0].read_bytes()
        page=portrait.wire_sakura(original)
        self.assertIn(b'id="mochiSakura"',page)
        self.assertIn(b'id="sakuraToggle"',page)
        self.assertIn(b'prefers-reduced-motion:reduce',page)
        self.assertEqual(portrait.wire_sakura(b"<html>custom</html>"),b"<html>custom</html>")
