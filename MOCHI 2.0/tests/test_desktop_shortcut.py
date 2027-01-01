"""Desktop convenience entry point stays in existing offline launch path."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from mochi_model import background_launcher as bg

class DesktopShortcutTests(unittest.TestCase):
    def test_exact_command_and_optional_kit(self):
        with tempfile.TemporaryDirectory(prefix="MOCHI space ") as td:
            # _desktop_command resolves the path, including Windows 8.3 aliases.
            root=Path(td).resolve()
            command=bg._desktop_command(root)
            self.assertEqual(command,[str(root/".venv"/"Scripts"/"python.exe"),str(root/"mochi_model"/"bootstrap.py"),"--background","--offline"])
            (root/"offline-kit").mkdir()
            (root/"offline-kit"/"requirements.lock").touch()
            self.assertEqual(bg._desktop_command(root),command+["--offline-kit",str(root/"offline-kit")])
    def test_non_windows_or_headless_does_not_create_shortcut(self):
        with patch.dict(os.environ,{"MOCHI_NO_BROWSER":"1"}),patch.object(bg.subprocess,"run",side_effect=AssertionError("desktop writes forbidden")):
            self.assertFalse(bg.create_desktop_shortcut(Path.cwd()))
        with patch.dict(os.environ,{"MOCHI_DESKTOP_LAUNCH":"1"}),patch.object(bg.subprocess,"run",side_effect=AssertionError("repeat desktop writes forbidden")):
            self.assertFalse(bg.create_desktop_shortcut(Path.cwd()))
        if os.name!="nt":
            self.assertEqual(bg.desktop_launch(Path.cwd()),2)
    def test_desktop_entry_goes_to_local_command_and_worker_is_unchanged(self):
        with patch.object(bg,"desktop_launch",return_value=0) as desktop,patch.object(bg,"worker",return_value=0) as worker:
            self.assertEqual(bg.main(["--desktop"]),0)
            desktop.assert_called_once_with(bg.ROOT)
            self.assertEqual(bg.main(["--worker","a"*48,"8123"]),0)
            worker.assert_called_once_with(bg.ROOT,"a"*48,8123)
            self.assertEqual(bg.main(["--desktop","extra"]),2)

    @unittest.skipUnless(os.name=="nt","actual Windows shortcut COM API required")
    def test_actual_windows_shortcut_without_touching_desktop(self):
        with tempfile.TemporaryDirectory(prefix="MOCHI shortcut test ") as td:
            root=Path(td)
            # Use the exact production command except the Desktop location,
            # which is intentionally redirected ONLY inside this test.
            script=bg._SHORTCUT_PS.replace("$desktop = $shell.SpecialFolders.Item('Desktop')","$desktop = $env:MOCHI_TEST_DESKTOP")
            e=dict(os.environ,MOCHI_SHORTCUT_PYTHON=str(root/"pythonw.exe"),MOCHI_SHORTCUT_ROOT=str(root),MOCHI_TEST_DESKTOP=str(root))
            powershell=Path(os.environ["SystemRoot"])/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
            args=[str(powershell),"-NoProfile","-NonInteractive","-Command"]
            subprocess.run(args+[script],env=e,check=True,capture_output=True,timeout=15)
            link=root/"MOCHI.lnk"
            first=link.read_bytes()
            check=r"""$shell=New-Object -ComObject WScript.Shell; $l=$shell.CreateShortcut([IO.Path]::Combine($env:MOCHI_TEST_DESKTOP,'MOCHI.lnk')); @{target=$l.TargetPath;args=$l.Arguments;cwd=$l.WorkingDirectory}|ConvertTo-Json -Compress"""
            info=json.loads(subprocess.check_output(args+[check],env=e,text=True,timeout=15))
            self.assertEqual(Path(info["target"]),root/"pythonw.exe")
            self.assertEqual(info["args"],"-m mochi_model.background_launcher --desktop")
            self.assertEqual(Path(info["cwd"]),root)
            e["MOCHI_SHORTCUT_ROOT"]=str(root/"different")
            subprocess.run(args+[script],env=e,check=True,capture_output=True,timeout=15)
            self.assertEqual(first,link.read_bytes(),"existing shortcut was replaced")
            self.assertEqual(list(root.glob("*.lnk")),[link])
