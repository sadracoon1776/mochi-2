import unittest
from mochi_model import interface

class LayoutTests(unittest.TestCase):
    def test_layout_preserves_primary_form_and_is_local(self):
        js=(interface.PACKAGE/"layout.js").read_text(encoding="utf-8")
        self.assertIn("rail.appendChild(quick)",js)
        self.assertIn("mobile.appendChild(quick)",js)
        self.assertIn("No game control is",js)
        self.assertNotIn("fetch(",js)
