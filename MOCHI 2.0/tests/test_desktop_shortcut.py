"""Desktop convenience entry point stays in existing offline launch path."""
import json
import os
from pathlib import Path
import subprocess
import shutil
import struct
import zlib
import tempfile
import unittest
from unittest.mock import patch

from mochi_model import background_launcher as bg

ASSETS=bg.ROOT/"icons"
SIZES={16,24,32,48,64,128,256}

def fixture(root):
    scripts=root/".venv"/"Scripts"
    scripts.mkdir(parents=True)
    (scripts/"pythonw.exe").touch()
    (root/"MOCHI.bat").touch()
    (root/"UPDATE.bat").touch()
    shutil.copytree(ASSETS,root/"icons")


class DesktopShortcutTests(unittest.TestCase):
    def test_ico_files_have_distinct_windows_sizes_and_valid_png_frames(self):
        data=[]
        for name in ("mochi","run","updater"):
            blob=(ASSETS/(name+".ico")).read_bytes()
            data.append(blob)
            self.assertLess(len(blob),100_000)
            reserved,kind,count=struct.unpack_from("<HHH",blob)
            self.assertEqual((reserved,kind,count),(0,1,len(SIZES)))
            observed=set()
            last=6+16*count
            for i in range(count):
                w,h,colors,reserved,planes,bits,length,offset=struct.unpack_from("<BBBBHHII",blob,6+16*i)
                width,height=w or 256,h or 256
                self.assertEqual(width,height)
                self.assertEqual((colors,reserved,bits),(0,0,32))
                self.assertTrue(0<=planes<=1)
                self.assertGreaterEqual(offset,last)
                self.assertLessEqual(offset+length,len(blob))
                frame=blob[offset:offset+length]
                self.assertEqual(frame[:8],b"\x89PNG\r\n\x1a\n")
                self.assertEqual(struct.unpack_from(">II",frame,16),(width,height))
                cursor=8
                final=False
                while cursor<len(frame):
                    n=struct.unpack_from(">I",frame,cursor)[0]
                    self.assertLessEqual(cursor+12+n,len(frame))
                    chunk=frame[cursor+4:cursor+8+n]
                    checksum=struct.unpack_from(">I",frame,cursor+8+n)[0]
                    self.assertEqual(zlib.crc32(chunk),checksum)
                    cursor+=12+n
                    if chunk==b"IEND":
                        final=True
                        break
                self.assertTrue(final)
                self.assertEqual(cursor,len(frame))
                observed.add(width)
                last=offset+length
            self.assertEqual(observed,SIZES)
            self.assertEqual(last,len(blob))
        self.assertEqual(len(set(data)),3)

    def test_fixed_shortcut_plan_and_missing_or_bad_icons(self):
        with tempfile.TemporaryDirectory(prefix="MOCHI owner & space ") as td:
            root=Path(td).resolve()
            self.assertEqual(bg._shortcut_plan(root),[])
            fixture(root)
            plan=bg._shortcut_plan(root)
            self.assertEqual([(p["name"],p["target"],p["arguments"],p["icon"]) for p in plan],[
                ("MOCHI.lnk",str(root/".venv"/"Scripts"/"pythonw.exe"),"-m mochi_model.background_launcher --desktop",str(root/"icons"/"mochi.ico")),
                ("MOCHI Run.lnk",str(root/"MOCHI.bat"),"--offline",str(root/"icons"/"run.ico")),
                ("MOCHI Updater.lnk",str(root/"UPDATE.bat"),"",str(root/"icons"/"updater.ico")),
            ])
            self.assertTrue(all(p["cwd"]==str(root) for p in plan))
            self.assertIn("confirmation required",plan[2]["description"])
            (root/"icons"/"run.ico").write_bytes(b"bad")
            (root/"UPDATE.bat").unlink()
            (root/"icons"/"mochi.ico").unlink()
            plan=bg._shortcut_plan(root)
            self.assertEqual([p["name"] for p in plan],["MOCHI.lnk"])
            self.assertIsNone(plan[0]["icon"])

    def test_only_verified_local_profile_selects_ollama_run(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve()
            fixture(root)
            for receipt,expected in [
                ({"version":1,"profile":"ollama"},"--local-ollama"),
                ({"version":1,"profile":"complete"},"--local-ollama"),
                ({"version":1,"profile":"native"},"--offline"),
                ({"version":1,"profile":"speech"},"--offline"),
                ({"version":2,"profile":"ollama"},"--offline"),
                ({"version":True,"profile":"ollama"},"--offline"),
                ({"version":1,"profile":"ollama","extra":"unrecognized"},"--offline"),
                ({"profile":"complete"},"--offline"),
                ({"version":1,"profile":"--yes"},"--offline"),
            ]:
                bg._write(root,"first-run.json",json.dumps(receipt).encode())
                plan=bg._shortcut_plan(root)
                self.assertEqual(plan[0]["arguments"],"-m mochi_model.background_launcher --desktop")
                self.assertEqual(plan[1]["arguments"],expected)
                self.assertEqual(plan[2]["arguments"],"")
            (root/bg.NAME/"first-run.json").write_text("not valid JSON")
            self.assertEqual(bg._shortcut_plan(root)[1]["arguments"],"--offline")

    def test_external_symlink_assets_not_used(self):
        with tempfile.TemporaryDirectory() as td,tempfile.TemporaryDirectory() as outside:
            root=Path(td).resolve()
            fixture(root)
            target=Path(outside)/"run.ico"
            shutil.copyfile(ASSETS/"run.ico",target)
            link=root/"icons"/"run.ico"
            link.unlink()
            try:link.symlink_to(target)
            except (OSError,NotImplementedError):self.skipTest("symlinks not available")
            self.assertEqual([p["name"] for p in bg._shortcut_plan(root)],
                ["MOCHI.lnk","MOCHI Updater.lnk"])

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
            root=Path(td).resolve()
            fixture(root)
            desktop=root/"desktop"
            desktop.mkdir()
            # Redirect only the destination in the production script.
            script=bg._SHORTCUT_PS.replace("$desktop = $shell.SpecialFolders.Item('Desktop')","$desktop = $env:MOCHI_TEST_DESKTOP")
            plan=bg._shortcut_plan(root)
            e=dict(os.environ,MOCHI_SHORTCUT_PLAN=json.dumps(plan),MOCHI_TEST_DESKTOP=str(desktop))
            powershell=Path(os.environ["SystemRoot"])/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
            args=[str(powershell),"-NoProfile","-NonInteractive","-Command"]
            subprocess.run(args+[script],env=e,check=True,capture_output=True,timeout=15)
            names={p["name"] for p in plan}
            self.assertEqual({p.name for p in desktop.glob("*.lnk")},names)
            first={name:(desktop/name).read_bytes() for name in names}
            check=r"""$shell=New-Object -ComObject WScript.Shell; $l=$shell.CreateShortcut([IO.Path]::Combine($env:MOCHI_TEST_DESKTOP,$env:MOCHI_TEST_LINK)); @{target=$l.TargetPath;args=$l.Arguments;cwd=$l.WorkingDirectory;icon=$l.IconLocation;description=$l.Description}|ConvertTo-Json -Compress"""
            for item in plan:
                info=json.loads(subprocess.check_output(args+[check],env=dict(e,MOCHI_TEST_LINK=item["name"]),text=True,timeout=15))
                self.assertEqual(Path(info["target"]),Path(item["target"]))
                self.assertEqual(info["args"],item["arguments"])
                self.assertEqual(Path(info["cwd"]),root)
                icon,index=info["icon"].rsplit(",",1)
                self.assertEqual(Path(icon),Path(item["icon"]))
                self.assertEqual(index.strip(),"0")
                self.assertEqual(info["description"],item["description"])
            e["MOCHI_SHORTCUT_PLAN"]=json.dumps([dict(p,cwd=str(root/"different")) for p in plan])
            subprocess.run(args+[script],env=e,check=True,capture_output=True,timeout=15)
            self.assertEqual(first,{name:(desktop/name).read_bytes() for name in names},"existing shortcuts were replaced")
            self.assertEqual({p.name for p in desktop.glob("*.lnk")},names)
