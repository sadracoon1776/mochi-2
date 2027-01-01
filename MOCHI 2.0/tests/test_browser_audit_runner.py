"""The observation harness must preserve direct-script imports and state."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace,ModuleType
from unittest.mock import patch

from tools import browser_button_audit as audit


class BrowserAuditRunnerTests(unittest.TestCase):
    def test_sibling_import_and_path_restoration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            sibling=root/"audit_fixture_helper.py";sibling.write_text("VALUE=42\n",encoding="utf-8")
            script=root/"browser_fixture.py"
            script.write_text("from audit_fixture_helper import VALUE\nassert VALUE==42\n",encoding="utf-8")
            def new_page(*args,**kwargs):raise AssertionError("Fixture needs no browser")
            browser=SimpleNamespace(new_page=new_page)
            sync=ModuleType("playwright.sync_api");sync.Browser=browser
            saved_path=sys.path[:];saved_argv=sys.argv
            try:
                with patch.dict(sys.modules,{"playwright.sync_api":sync}):
                    audit.run_script(script,root/"result.json")
                result=json.loads((root/"result.json").read_text())
                self.assertTrue(result["passed"])
                self.assertEqual(sys.path,saved_path)
                self.assertIs(sys.argv,saved_argv)
                self.assertIs(browser.new_page,new_page)
            finally:sys.modules.pop("audit_fixture_helper",None)


if __name__=="__main__":unittest.main()
