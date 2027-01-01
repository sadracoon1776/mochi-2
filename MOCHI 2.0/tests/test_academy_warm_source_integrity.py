import unittest
import tempfile
import shutil
from pathlib import Path
from unittest.mock import patch
from mochi_model import academy

class WarmSourceIntegrityTests(unittest.TestCase):
    def test_warm_reader_refuses_changed_same_length_source(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);original=academy.ROOT
            shutil.copy2(original/"catalog.json",root/"catalog.json")
            shutil.copy2(original/"breads-pizza.txt",root/"breads-pizza.txt")
            with patch.object(academy,"ROOT",root):
                academy._text.cache_clear();academy._pages.cache_clear()
                self.addCleanup(academy._text.cache_clear);self.addCleanup(academy._pages.cache_clear)
                first=academy.read("breads-pizza",1)
                self.assertEqual(first,academy.read("breads-pizza",1))
                self.assertLessEqual(len(academy._TEXT_CACHE),3)
                file=root/"breads-pizza.txt";raw=file.read_bytes()
                file.write_bytes(bytes([raw[0]^1])+raw[1:])
                with self.assertRaisesRegex(ValueError,"integrity"):
                    academy.read("breads-pizza",1)
                self.assertIn("could not open",academy.handle("Book: breads-pizza 1"))
                file.write_bytes(raw)
                self.assertEqual(first,academy.read("breads-pizza",1))
