"""Disposable hosted Windows source-export smoke; no fixtures replace runtime services.

Run only in the Windows hosted Actions job. The explicit selected-profile
argument is the actual onboarding branch reached after choosing option 2.
This deliberately does not claim to automate a human's console/WinGet consent,
or to test a machine missing Python/VC++ or the optional Ollama profile.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
import zipfile

import verify_runtime_delivery as delivery

LINKS = ("MOCHI.lnk", "MOCHI Run.lnk", "MOCHI Updater.lnk")
BASE = "http://127.0.0.1:8000"
SHELL = "cmd.exe"
POWERSHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def power(command, **kwargs):
    return subprocess.check_output([str(POWERSHELL), "-NoProfile", "-NonInteractive",
                                    "-Command", command], timeout=30, encoding="utf-8", **kwargs).strip()


def desktop():
    return Path(power("$s=New-Object -ComObject WScript.Shell; $s.SpecialFolders.Item('Desktop')"))


def shortcut_receipt():
    # Inspect the actual shell-link files via Windows COM, not the intended
    # Python shortcut plan. Never accept a link to a different installation.
    return json.loads(power(r"""
$ErrorActionPreference='Stop'
$s=New-Object -ComObject WScript.Shell
$d=$s.SpecialFolders.Item('Desktop')
$rows=@(foreach ($n in @('MOCHI.lnk','MOCHI Run.lnk','MOCHI Updater.lnk')) {
  $p=Join-Path $d $n
  if (!(Test-Path -LiteralPath $p -PathType Leaf)) { throw "Missing link $n" }
  $l=$s.CreateShortcut($p)
  [PSCustomObject]@{name=$n;target=$l.TargetPath;args=$l.Arguments;cwd=$l.WorkingDirectory;icon=$l.IconLocation}
})
ConvertTo-Json -InputObject $rows -Compress
"""))


def normalized(path):
    return os.path.normcase(os.path.normpath(path))


def check_links(rows, root):
    expected = [
        (LINKS[0], root / ".venv/Scripts/pythonw.exe", "-m mochi_model.background_launcher --desktop", "mochi.ico"),
        (LINKS[1], root / "MOCHI.bat", "--offline", "run.ico"),
        (LINKS[2], root / "UPDATE.bat", "", "updater.ico"),
    ]
    require(len(rows) == 3, "Expected three actual Windows shortcuts")
    for row, (name, target, args, icon) in zip(rows, expected):
        require(row["name"] == name and target.is_file(), "Missing expected shortcut target")
        require(normalized(row["target"]) == normalized(target), f"Wrong shortcut target: {name}")
        require(row["args"] == args, f"Wrong shortcut arguments: {name}")
        require(normalized(row["cwd"]) == normalized(root), f"Wrong shortcut working directory: {name}")
        location, sep, index = row["icon"].rpartition(",")
        require(sep and index.strip() == "0" and normalized(location) == normalized(root / "icons" / icon),
                f"Wrong shortcut icon: {name}")


class Smoke:
    def __init__(self, root, logs):
        self.root = root
        self.logs = logs
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("MOCHI_") and k not in ("OLLAMA_API_KEY", "PYTHONPATH", "PYTHONHOME")}
        self.env.update(MOCHI_NO_PAUSE="1", MOCHI_TORCH_VARIANT="cpu", OLLAMA_NO_CLOUD="1",
                        PYTHONUTF8="1", PY_PYTHON3="3.13", PIP_NO_CACHE_DIR="1")
        self.env.pop("MOCHI_LOCAL_PORT", None)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.events = []

    def record(self, name, **details):
        self.events.append({"checkpoint": name, **details})
        (self.logs / "checkpoints.json").write_text(json.dumps(self.events, indent=2), encoding="utf-8")

    def run(self, name, *args, timeout=180, offline=False, expected=(0,), batch="MOCHI.bat", nul=False):
        env = dict(self.env)
        if offline:
            # Deliberately do not set MOCHI_OFFLINE_LOCK: ordinary restart
            # must derive that lock from the recorded first-run profile.
            env.update(PIP_NO_INDEX="1", HTTP_PROXY="http://127.0.0.1:1",
                       HTTPS_PROXY="http://127.0.0.1:1", ALL_PROXY="http://127.0.0.1:1",
                       NO_PROXY="127.0.0.1,localhost")
        path = self.logs / (name + ".log")
        # Windows NUL can report isatty() true even though it only returns
        # EOF. Use a genuine empty anonymous pipe to exercise non-TTY
        # refusal; separately exercise safe EOF cancellation from NUL.
        stdin = {"stdin": subprocess.DEVNULL} if nul else {"input": b""}
        with path.open("wb") as output:
            proc = subprocess.run([SHELL, "/d", "/c", batch, *args], cwd=self.root,
                                  env=env, stdout=output,
                                  stderr=subprocess.STDOUT, timeout=timeout, check=False, **stdin)
        require(proc.returncode in expected, f"{name} exited {proc.returncode}; see {path.name}")
        return path.read_text(encoding="utf-8", errors="replace")

    def request(self, path, data=None, content_type="application/json"):
        headers = {}
        if data is not None:
            headers["Content-Type"] = content_type
        req = urllib.request.Request(BASE + path, data=data, headers=headers)
        with self.opener.open(req, timeout=60) as response:
            raw = response.read(4 * 1024 * 1024 + 1)
            require(len(raw) <= 4 * 1024 * 1024, "Oversized test response")
            return raw, response.headers.get_content_type()

    def obj(self, path, body=None):
        return json.loads(self.request(path, None if body is None else json.dumps(body).encode())[0])

    def state(self):
        try:
            return json.loads((self.root / ".mochi-background/state.json").read_text(encoding="ascii"))
        except (OSError, ValueError):
            return {}

    def wait_ready(self, previous=None):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            try:
                state = self.state()
                if state.get("phase") == "ready" and state.get("run") != previous:
                    health = self.obj("/health")
                    require(health["protocol"] == "MOCHI/1.0" and health["provider"] == "local"
                            and health["status"] == "ready" and health["agent"] == "mochi-local"
                            and health["offline_locked"] is True and health["local_ollama_allowed"] is False
                            and health["background_shutdown_available"] is True, "Worker is not ready native-only")
                    connectors = self.obj("/connectors")
                    require(connectors["ordinary_mode"] == "tiny" and connectors["local_model"] is None
                            and connectors["api_enabled"] is False and connectors["api_verified"] is False
                            and connectors["environment_key_available"] is False
                            and connectors["api_credentials_persisted"] is False,
                            "Unexpected external model or cloud configuration")
                    return state["run"]
            except (OSError, ValueError):
                pass
            time.sleep(.2)
        raise RuntimeError("Timed out waiting for this installation's offline worker")

    def chat(self, prompt):
        return self.obj("/chat", {"prompt": prompt, "session_id": "fresh-windows-ci"})["text"]

    def speak(self, text, locale):
        raw, content_type = self.request("/speak", json.dumps(
            {"text": text, "engine": "piper", "locale": locale}).encode())
        require(content_type == "audio/wav", "Actual Piper endpoint did not produce WAV")
        with wave.open(io.BytesIO(raw)) as audio:
            frames = audio.readframes(audio.getnframes())
            require(audio.getnframes() > 1000 and any(frames), f"Empty {locale} voice waveform")
            return {"locale": locale, "frames": audio.getnframes(), "sample_rate": audio.getframerate()}

    def stop(self, name):
        self.run(name, "--stop-background", timeout=40, offline=True)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", 8000), timeout=.2):
                    pass
            except OSError:
                if self.state().get("phase") in ("stopped", "failed"):
                    return
            time.sleep(.1)
        raise RuntimeError("Owned offline worker failed to stop")

    def speech_hashes(self):
        directory = self.root / "data/voice"
        files = sorted(directory.rglob("*"))
        return {p.relative_to(directory).as_posix(): digest(p) for p in files if p.is_file()}



def cleanup_installation(temp, *, wait_seconds=45):
    """A state/port stop can precede final native DLL unload on Windows.

    Retry deletion only of the exact disposable test directory on transient
    Windows access/sharing/lock violations. Never kill processes, ignore a
    persistent lock, or turn a failed cleanup into a passing gate.
    """
    deadline = time.monotonic() + wait_seconds
    attempts = 0
    while True:
        attempts += 1
        try:
            temp.cleanup()
            require(not Path(temp.name).exists(), "Disposable installation still exists after cleanup")
            return attempts
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32, 33) or time.monotonic() >= deadline:
                raise
            time.sleep(min(.5, max(0, deadline - time.monotonic())))


@contextmanager
def disposable_installation(results):
    temp = tempfile.TemporaryDirectory(prefix="mochi-ci-", dir=os.environ["RUNNER_TEMP"])
    original = None
    try:
        yield temp.name
    except BaseException as error:
        original = error
        raise
    finally:
        try:
            attempts = cleanup_installation(temp)
            (results / "cleanup.json").write_text(json.dumps({
                "removed": True, "attempts": attempts,
            }, indent=2), encoding="utf-8")
        except Exception as error:
            # Preserve a primary functional failure (including interruption)
            # while still reporting cleanup as a separate failure.
            if original is not None:
                original.add_note("Disposable installation cleanup also failed: " + repr(error))
            try:
                (results / "cleanup.json").write_text(json.dumps({
                    "removed": not Path(temp.name).exists(),
                    "error": type(error).__name__, "winerror": getattr(error, "winerror", None),
                }, indent=2), encoding="utf-8")
            except OSError as receipt_error:
                if original is not None:
                    original.add_note("Could not write cleanup failure receipt: " + repr(receipt_error))
            if original is None:
                raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    require(os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("RUNNER_OS") == "Windows"
            and sys.version_info[:2] == (3, 13) and sys.maxsize > 2**32,
            "This test requires the disposable Windows x64 hosted Actions job")
    args.results.mkdir(parents=True, exist_ok=True)
    receipt = delivery.verify(args.archive.resolve(), ref="HEAD")
    desktop_dir = desktop()
    require(desktop_dir.is_absolute(), "Windows desktop special folder unavailable")
    # Hosted image's account may not yet have a real Desktop directory.
    desktop_dir.mkdir(parents=True, exist_ok=True)
    links = [desktop_dir / name for name in LINKS]
    require(not any(p.exists() or p.is_symlink() for p in links), "Refusing to replace existing desktop links")
    # Default port deliberately used: a ShellExecute'ed shortcut can inherit
    # Explorer's environment, not the test process's custom port.
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind(("127.0.0.1", 8000))
    with disposable_installation(args.results) as temp:
        with zipfile.ZipFile(args.archive) as archive:
            # The independent verifier above checked exact names, every
            # member's type, digest and size against this committed tree.
            archive.extractall(temp)
        root = Path(temp) / "MOCHI-export/MOCHI 2.0"
        require(not any((root / name).exists() for name in ("data", ".venv", ".mochi-background")),
                "Export wasn't fresh")
        smoke = Smoke(root, args.results)
        smoke.record("verified-fresh-export", receipt=receipt)
        try:
            # A non-interactive no-argument launch must not auto-consent to
            # downloads. This actual exit exercises the batch menu gate.
            refusal = smoke.run("no-implicit-consent", expected=(2,))
            require("Interactive first launch needs your approval" in refusal,
                    "No-argument fresh launch didn't refuse redirected stdin")
            require(not any((root / name).exists() for name in ("data", ".venv", ".mochi-background")),
                    "Fresh refusal created runtime state")
            # Windows NUL is a character device and CPython can treat it as
            # interactive. Menu + EOF cancellation (0), or direct refusal
            # (2), are both safe; neither may create installation state.
            eof = smoke.run("no-implicit-consent-nul", expected=(0, 2), nul=True)
            require("Setup cancelled." in eof or "Interactive first launch needs your approval" in eof,
                    "NUL EOF neither cancelled nor refused setup")
            require(not any((root / name).exists() for name in ("data", ".venv", ".mochi-background")),
                    "Fresh NUL EOF created runtime state")
            smoke.record("fresh-no-implicit-consent", pipe_refused=True, nul_cancelled_or_refused=True)
            first = smoke.run("selected-italian-profile", "--first-run-selected", "italian", timeout=1250)
            require("Pinned Vosk model loaded" in first and "MOCHI ready offline" in first,
                    "First launch missed pinned speech or native readiness")
            run = smoke.wait_ready()
            interpreter = subprocess.check_output([str(root / ".venv/Scripts/python.exe"), "-c",
                "import sys,struct;print(str(sys.version_info[0])+'.'+str(sys.version_info[1]),struct.calcsize('P'))"],
                text=True, timeout=20).strip()
            require(interpreter == "3.13 8", "The real launcher did not prepare x64 Python 3.13")
            marker = root / ".mochi-background/first-run.json"
            require(json.loads(marker.read_bytes()) == {"version": 1, "profile": "italian"},
                    "First-run receipt missing or wrong")
            smoke.record("actual-first-launch-ready")
            speech = smoke.obj("/voice/status")
            require(speech["piper_ready"] is True and speech["piper_italian_ready"] is True,
                    "Italian/English voice not ready")
            wavs = [smoke.speak("Hello, I am Mochi.", "en"), smoke.speak("Ciao, sono Mochi.", "it")]
            buf = io.BytesIO()
            with wave.open(buf, "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(16000)
                audio.writeframes(b"\0" * 32000)
            require(isinstance(json.loads(smoke.request("/listen", buf.getvalue(), "audio/wav")[0])["text"], str),
                    "Actual Vosk endpoint failed")
            require(smoke.chat("What is 7 plus 8?") == "15", "Native arithmetic failed")
            smoke.chat("Remember that my favorite color is emerald.")
            require("emerald" in smoke.chat("What is my favorite color?").lower(), "Memory save/recall failed")
            smoke.record("actual-native-chat-and-speech", waves=wavs)
            rows = shortcut_receipt()
            check_links(rows, root)
            smoke.record("actual-windows-shortcuts", links=rows)
            before_links = [digest(p) for p in links]
            before_speech = smoke.speech_hashes()
            before_marker = digest(marker)
            require(before_speech, "No pinned speech files found")
            smoke.stop("stop-first-run")
            references = smoke.run("updater-offline-reference-verification", "--verify-references",
                                   offline=True, batch="UPDATE.bat")
            require("Opening Academy classics verified" in references, "Updater did not verify local references")
            smoke.record("actual-updater-offline-reference-verification")
            # Real launcher with no arguments and disconnected download
            # configuration; does not use a prepared-fixture bypass.
            restart = smoke.run("ordinary-offline-restart", offline=True)
            require("Select 0-5" not in restart and "Explicit online speech setup" not in restart,
                    "Ordinary restart attempted onboarding")
            second = smoke.wait_ready(run)
            require("emerald" in smoke.chat("What is my favorite color?").lower(), "Saved memory lost on restart")
            require(before_marker == digest(marker) and before_speech == smoke.speech_hashes()
                    and before_links == [digest(p) for p in links], "Restart altered setup assets or shortcuts")
            smoke.record("ordinary-batch-offline-restart")
            smoke.stop("stop-batch-restart")
            # Invoke the actual Shell Link, not Python's intended plan.
            # ShellExecute is asynchronous; only the owned worker handshake
            # can establish success. No click simulation or mocked COM.
            for key in list(os.environ):
                if key.startswith("MOCHI_") or key == "OLLAMA_API_KEY":
                    os.environ.pop(key)
            os.environ.update(MOCHI_NO_BROWSER="1", MOCHI_NO_PAUSE="1", OLLAMA_NO_CLOUD="1",
                              PIP_NO_INDEX="1", HTTP_PROXY="http://127.0.0.1:1",
                              HTTPS_PROXY="http://127.0.0.1:1", ALL_PROXY="http://127.0.0.1:1",
                              NO_PROXY="127.0.0.1,localhost")
            os.startfile(str(links[0]))
            smoke.wait_ready(second)
            require(smoke.chat("What is 6 times 7?") == "42", "Native shortcut chat failed")
            require("emerald" in smoke.chat("What is my favorite color?").lower(), "Shortcut did not retain memory")
            require(before_links == [digest(p) for p in links]
                    and before_speech == smoke.speech_hashes(), "Shortcut launch changed prepared files")
            smoke.record("actual-shell-link-launch")
            smoke.stop("stop-shortcut-run")
            smoke.record("all-functional-checkpoints-passed")
        finally:
            try:
                if smoke.state().get("phase") in ("ready", "starting"):
                    smoke.stop("cleanup-stop")
                startup_log = root / ".mochi-background/startup.log"
                if startup_log.is_file():
                    (args.results / "startup.log").write_bytes(startup_log.read_bytes())
            finally:
                # This is the known fresh hosted desktop; links did not exist
                # before the test. Do not search for/delete other files.
                for link in links:
                    link.unlink(missing_ok=True)
    require(not any(p.exists() or p.is_symlink() for p in links), "Disposable desktop links still present")
    smoke.record("cleanup-confirmed", installation_removed=True, shortcuts_removed=True)
    smoke.record("all-checkpoints-passed")


if __name__ == "__main__":
    main()
