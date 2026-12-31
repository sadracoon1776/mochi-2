"""Acceptance checks for the only two public Windows CMD entry points."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import Request, build_opener, ProxyHandler
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def install_fixture_books(app):
    """Match the clean source export: one archive per original group."""
    from mochi_model import packs
    folder=app/"packs"
    folder.mkdir(parents=True,exist_ok=True)
    for archive_name,records in packs.ORIGINAL_ARCHIVES.items():
        target=folder/archive_name
        if not target.exists():
            with zipfile.ZipFile(target,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                for ident,record in records.items():
                    archive.writestr(record[0],packs._full_book_bytes(ident,ROOT))
        packs.verify_original_archive(target.read_bytes(),archive_name)


class EntrypointContractTests(unittest.TestCase):
    def test_standalone_fixture_includes_verified_full_books(self):
        from mochi_model import packs
        with tempfile.TemporaryDirectory() as temp:
            app=Path(temp)/"MOCHI 2.0"
            install_fixture_books(app)
            self.assertEqual(packs.report_full_books(app)[0],2)
            self.assertEqual(packs.report_academy_originals(app)[0],4)
            self.assertEqual(set(p.name for p in (app/"packs").glob("*.zip")),set(packs.ORIGINAL_ARCHIVES))

    def test_only_two_public_batch_files_and_preserved_status(self):
        self.assertEqual({p.name for p in ROOT.glob("*.bat")}, {"MOCHI.bat", "UPDATE.bat"})
        for name in ("MOCHI.bat", "UPDATE.bat"):
            text = (ROOT / name).read_text(encoding="ascii")
            self.assertIn('set "MOCHI_EXIT=%errorlevel%"', text)
            self.assertIn('if not "%MOCHI_NO_PAUSE%"=="1" pause', text)
            self.assertIn("endlocal & exit /b %MOCHI_EXIT%", text)
            self.assertIn('cd /d "%~dp0"', text)


@unittest.skipUnless(os.name == "nt", "actual Windows CMD acceptance requires Windows")
class WindowsCmdAcceptanceTests(unittest.TestCase):
    def test_launch_update_relaunch_and_failure_codes(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        import update

        with tempfile.TemporaryDirectory(prefix="MOCHI CMD ") as work:
            root = Path(work)
            app = root / "MOCHI 2.0"
            shutil.copytree(ROOT, app, ignore=shutil.ignore_patterns(
                ".venv", "__pycache__", "data", "tests", "offline-kit", "backups"))
            shutil.copyfile(ROOT.parent / "Mochi-2 Interface.html", root / "Mochi-2 Interface.html")
            install_fixture_books(app)
            subprocess.run([sys.executable, "-m", "venv", "--system-site-packages", str(app / ".venv")],
                           check=True, timeout=90)
            proc = None
            env = {k:v for k,v in os.environ.items() if not k.startswith("MOCHI_")}
            env.update(MOCHI_NO_PAUSE="1", MOCHI_NO_BROWSER="1", MOCHI_OFFLINE_LOCK="1",
                       MOCHI_BRAIN="off", OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", PYTHONUTF8="1")
            with socket.socket() as available:
                available.bind(("127.0.0.1", 0))
                port = available.getsockname()[1]
            env["MOCHI_LOCAL_PORT"] = str(port)
            base = f"http://127.0.0.1:{port}"
            opener = build_opener(ProxyHandler({}))
            cmd = env.get("COMSPEC", "cmd.exe")

            def stop_tree(p):
                if p is not None and p.poll() is None:
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
                    p.wait(timeout=20)

            def run_batch(command, *, extra=None, timeout=90):
                runenv = {**env, **(extra or {})}
                p = subprocess.Popen([cmd, "/d", "/c", f"call {command}"], cwd=app, env=runenv,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
                try:
                    output, _ = p.communicate(timeout=timeout)
                    return p.returncode, output
                finally:
                    stop_tree(p)

            def request(path, payload=None):
                raw = None if payload is None else json.dumps(payload).encode()
                with opener.open(Request(base + path, data=raw, headers={"Content-Type":"application/json"}),
                                 timeout=10) as response:
                    if path.startswith("/?"):
                        return response.read().decode("utf-8")
                    return json.load(response)

            def chat(text, session="cmd-acceptance"):
                body = {"prompt":text,"session_id":session}
                result = request("/panel",body)
                return result if result.get("text") else request("/chat",body)

            def start(log):
                nonlocal proc
                proc = subprocess.Popen([cmd,"/d","/c","call MOCHI.bat --offline --skip-dependencies"],
                     cwd=app,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
                for _ in range(240):
                    if proc.poll() is not None:
                        log.flush()
                        details=Path(log.name).read_text(encoding="utf-8",errors="replace")[-2000:]
                        self.fail(f"MOCHI.bat stopped prematurely: {proc.returncode}\n{details}")
                    try:
                        health=request("/health")
                        if health.get("status")=="ready":
                            self.assertTrue(health["offline_locked"]); self.assertEqual(health["provider"],"local")
                            return
                    except (OSError,ValueError):
                        pass
                    time.sleep(.25)
                self.fail("MOCHI.bat did not become ready in 60 seconds")

            # Invalid launch and rejected update must preserve nonzero CMD exit
            # status, not have PAUSE overwrite it.
            result=run_batch("MOCHI.bat --offline --skip-dependencies",extra={"MOCHI_LOCAL_PORT":"invalid"})
            self.assertEqual(result[0],2,result)
            key=Ed25519PrivateKey.generate()
            (app/update.PUBLIC_KEY_NAME).write_bytes(key.public_key().public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
            probe=app/"mochi_model"/"entrypoint_probe.py"
            probe.write_bytes(b"# original\n")
            archive=app/"fixture.zip"
            with zipfile.ZipFile(archive,"w") as z:
                z.writestr("fixture/MOCHI 2.0/mochi_model/entrypoint_probe.py",b"# verified change\n")
                z.writestr("fixture/MOCHI 2.0/data/memory.json",b'{"not":"owner memory"}')
            sig=app/"fixture.zip.sig"
            sig.write_bytes(b"X"*64)
            result=run_batch("UPDATE.bat --archive fixture.zip --yes")
            self.assertEqual(result[0],2,result)
            self.assertEqual(probe.read_bytes(),b"# original\n")
            sig.write_bytes(key.sign(update.signing_message(archive.read_bytes())))
            try:
                with (root/"launch.log").open("wb") as log:
                    start(log)
                    first=chat("My weekend routine is to visit the pond.")
                    self.assertIn("remember",first["text"].casefold())
                    self.assertIn("pond",chat("What did I tell you my weekend routine is?")["text"].casefold())
                    self.assertIn("frustrated",chat("I feel frustrated today.")["text"].casefold())
                    for outfit in ("original","cozy","elegant"):
                        page=request("/?outfit="+outfit)
                        self.assertIn("MochiSpeech",page);self.assertIn("mochiOutfit",page);self.assertIn("mochiLip",page)
                    self.assertEqual(run_batch("MOCHI.bat --offline --skip-dependencies",timeout=20)[0],0)
                    blocked=run_batch("UPDATE.bat --archive fixture.zip --yes")
                    self.assertEqual(blocked[0],2,blocked)
                    self.assertIn("already running or being updated",blocked[1])
                    self.assertEqual(probe.read_bytes(),b"# original\n")
                    stop_tree(proc);proc=None
                anchor=(app/update.PUBLIC_KEY_NAME).read_bytes()
                before={str(p.relative_to(app/"data")):hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in (app/"data").rglob("*") if p.is_file()}
                result=run_batch("UPDATE.bat --archive fixture.zip --yes")
                self.assertEqual(result[0],0,result)
                self.assertIn("Update installed",result[1])
                self.assertEqual(probe.read_bytes(),b"# verified change\n")
                self.assertEqual(before,{str(p.relative_to(app/"data")):hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in (app/"data").rglob("*") if p.is_file()})
                self.assertEqual((app/update.PUBLIC_KEY_NAME).read_bytes(),anchor)
                self.assertIn("already up to date",run_batch("UPDATE.bat --archive fixture.zip --yes")[1])
                with (root/"relaunch.log").open("wb") as log:
                    start(log)
                    self.assertIn("pond",chat("What did I tell you my weekend routine is?","cmd-after-update")["text"].casefold())
                    self.assertIn("frustrated",chat("I feel frustrated today.","cmd-after-update")["text"].casefold())
                    self.assertEqual(request("/voice/status")["clear_identity"]["engine"],"piper")
            finally:
                stop_tree(proc)
