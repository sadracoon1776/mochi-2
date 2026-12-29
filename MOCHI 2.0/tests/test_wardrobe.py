from pathlib import Path
import re
import unittest
from unittest.mock import patch

from mochi_model import portrait, wardrobe
from mochi_model.interface import wire_avatar_voice

HTML = Path(__file__).resolve().parents[2] / "Mochi-2 Interface.html"


class WardrobeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = portrait.wire_avatar_frames(wire_avatar_voice(HTML.read_bytes()))
        assert b"const CEL_STACKS" in cls.page

    def test_whitelisted_query(self):
        self.assertEqual(wardrobe.outfit_from_path("/?outfit=cozy"), "cozy")
        self.assertEqual(wardrobe.outfit_from_path("/?outfit=../../secret"), "original")
        self.assertEqual(wardrobe.outfit_from_path("/"), "original")

    def test_original_preserves_all_artwork(self):
        page = wardrobe.wire_wardrobe(self.page)
        pattern = rb'<img\b[^>]*\bdata-pose="[^"]+"[^>]*\bsrc="([^"]+)"'
        self.assertEqual(re.findall(pattern, self.page), re.findall(pattern, page))
        self.assertIn(b'id="mochiOutfit"', page)

    def test_alternate_every_node_is_wardrobe_local(self):
        for outfit in ("cozy", "elegant"):
            with self.subTest(outfit=outfit):
                data = wardrobe._bundle(outfit)
                self.assertEqual(len(data), 16)
                page = wardrobe.wire_wardrobe(self.page, outfit)
                self.assertIn(f'value="{outfit}" selected'.encode(), page)
                for pose in portrait.POSES:
                    for name in [pose] + [x for x in portrait.EXPECTED[pose] if x not in portrait.FIXED]:
                        source = pose if name == pose else pose + "_mid"
                        rx = rb'<img\b[^>]*\bdata-pose="' + name.encode() + rb'"[^>]*\bsrc="([^"]+)"'
                        found = re.findall(rx, page)
                        self.assertEqual(found, [b'data:image/webp;base64,' + data[source]["data"].encode()])
                    self.assertNotEqual(data[pose]["data"], data[pose + "_mid"]["data"])

    def test_missing_bundle_fails_closed(self):
        with patch.object(wardrobe, "_bundle", side_effect=ValueError("bad")):
            self.assertEqual(wardrobe.wire_wardrobe(self.page, "cozy"),
                             wardrobe.wire_wardrobe(self.page, "original"))


if __name__ == "__main__":
    unittest.main()
