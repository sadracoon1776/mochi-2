import unittest
import unicodedata
from mochi_model import consent
class AsciiProjectionEquivalence(unittest.TestCase):
    def test_every_ascii_character_and_unicode_projection(self):
        def original(s):
            return "".join(c for c in unicodedata.normalize("NFKC",s) if unicodedata.category(c)!="Cf")
        for text in [chr(c) for c in range(128)]+["".join(chr(c) for c in range(128)), "ＳＫ－abc123", "a\u200db", "Ｍｏｃｈｉ", "café", "I don't know", "１２３４５６７８９０１２３"]:
            self.assertEqual(consent._boundary_text(text),original(text))
