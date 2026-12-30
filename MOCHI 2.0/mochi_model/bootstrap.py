"""Start MOCHI services and open its primary Mochi-2 Interface.html chat UI."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
VENV_DIR = ROOT / ".venv"
OLLAMA_URL = "http://127.0.0.1:11434/api/tags"


def _http_ready(url: str, timeout: float = 0.6) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as response:
            return 200 <= response.status < 300
    except (OSError, urllib.error.URLError, TimeoutError):
        return False


def _existing_mochi(port: int) -> bool:
    url = f"http://127.0.0.1:{port}/health"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=0.6) as response:
            payload = json.loads(response.read(4096).decode("utf-8"))
        if (not isinstance(payload, dict) or payload.get("status") != "ready"
                or payload.get("agent") != "mochi-local" or payload.get("protocol") != "MOCHI/1.0"):
            return False
        if os.environ.get("MOCHI_OFFLINE_LOCK") == "1" and not payload.get("offline_locked"):
            raise RuntimeError("MOCHI is already running without the offline lock. Close that instance first.")
        print(f"MOCHI is already running at http://127.0.0.1:{port}")
        if not os.environ.get("MOCHI_NO_BROWSER"):
            webbrowser.open(f"http://127.0.0.1:{port}")
        return True
    except (OSError, urllib.error.URLError, TimeoutError, ValueError):
        return False


def _start_ollama(disabled: bool = False):
    """Start a local Ollama server only when installed and not already running."""
    mode = os.environ.get("MOCHI_BRAIN", "").strip().lower()
    selected = os.environ.get("MOCHI_OLLAMA_MODEL", "").strip()
    # Normal MOCHI launch does not even probe Ollama until it is selected.
    if (disabled or mode == "off" or os.environ.get("MOCHI_OFFLINE_LOCK") == "1"
            or (mode != "ollama" and not selected)
            or os.environ.get("MOCHI_MODEL_PROVIDER", "local").strip().lower() == "remote"):
        print("Ollama startup skipped.")
        return None
    if _http_ready(OLLAMA_URL):
        print("Ollama is already running.")
        return None
    executable = shutil.which("ollama")
    if not executable:
        print("Ollama isn't installed; MOCHI will use its bundled local model.")
        return None

    flags = 0
    options = {}
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        options["creationflags"] = flags
    else:
        options["start_new_session"] = True
    try:
        process = subprocess.Popen(
            [executable, "serve"], cwd=ROOT,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, env={**os.environ, "OLLAMA_NO_CLOUD": "1"}, **options,
        )
    except OSError as error:
        print(f"Couldn't start Ollama ({error}); the bundled model remains available.")
        return None

    for _ in range(20):
        if _http_ready(OLLAMA_URL):
            print("Ollama started.")
            return process
        if process.poll() is not None:
            break
        time.sleep(0.5)
    print("Ollama didn't become ready; MOCHI will use its bundled local model.")
    return process


def _stop_owned_process(process) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _venv_python() -> Path:
    return VENV_DIR / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _inside_venv() -> bool:
    try:
        return Path(sys.prefix).resolve() == VENV_DIR.resolve()
    except OSError:
        return False


def _enter_venv(args) -> int | None:
    """Create an isolated environment once, then continue using its interpreter."""
    if _inside_venv():
        return None
    python = _venv_python()
    if not python.is_file():
        if VENV_DIR.exists():
            raise RuntimeError(
                f"The existing virtual environment is incomplete: {VENV_DIR}. "
                "Repair or remove that folder, then launch MOCHI again."
            )
        print("Creating MOCHI's isolated Python environment...")
        subprocess.run([sys.executable, "-m", "venv", str(VENV_DIR)], cwd=ROOT, check=True)
    command = [str(python), str(Path(__file__).resolve()), "--skip-update"]
    if args.skip_dependencies:
        command.append("--skip-dependencies")
    if args.no_ollama:
        command.append("--no-ollama")
    if args.offline:
        command.append("--offline")
    if args.retrain:
        command.append("--retrain")
    if args.wheelhouse:
        command.extend(["--wheelhouse", str(args.wheelhouse)])
    if args.offline_kit:
        command.extend(["--offline-kit", str(args.offline_kit)])
    if args.setup_openvoice:
        command.append("--setup-openvoice")
    if args.setup_piper:
        command.append("--setup-piper")
    command.extend(["--steps", str(args.steps)])
    return subprocess.run(command, cwd=ROOT, check=False).returncode


def _ensure_dependencies(*, offline=False, wheelhouse: Path | None = None) -> None:
    variant = os.environ.get("MOCHI_TORCH_VARIANT", "").strip().lower()
    if variant not in {"cpu", "gpu"}:
        # CUDA is only selected when an NVIDIA runtime is actually present.
        # Apple Silicon uses the standard wheel so PyTorch can use MPS.
        variant = "gpu" if sys.platform == "darwin" or shutil.which("nvidia-smi") else "cpu"
    requirements = ROOT / "requirements.txt"
    if not requirements.is_file():
        raise FileNotFoundError(f"Missing dependency file: {requirements}")
    packages = ["-r", str(requirements), "torch>=2.6,<3.0"]
    # Make a healthy, previously installed local environment boot offline.
    # pip checks the complete requirements graph, not just two imports.
    local_options = ["--no-index"]
    if wheelhouse is not None:
        wheelhouse = wheelhouse.resolve()
        if not wheelhouse.is_dir():
            raise RuntimeError("The local wheelhouse directory does not exist.")
        local_options.extend(["--find-links", str(wheelhouse), "--only-binary=:all:"])
    local = subprocess.run(
        [sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check", "install",
         *local_options, *packages], cwd=ROOT, check=False,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    if local.returncode == 0:
        return
    if offline or wheelhouse is not None:
        raise RuntimeError("Offline dependency check failed. Provide a complete compatible wheelhouse or install requirements once while online, then relaunch offline.")
    command = [sys.executable, "-m", "pip", "install"]
    if variant == "cpu":
        command.extend([
            "--index-url", "https://download.pytorch.org/whl/cpu",
            "--extra-index-url", "https://pypi.org/simple",
        ])
    command.extend(packages)
    print(f"Checking and installing required Python packages ({variant} PyTorch build)...")
    subprocess.run(command, cwd=ROOT, check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-update", action="store_true")
    parser.add_argument("--update", action="store_true", help="Explicitly check for signed updates.")
    parser.add_argument("--offline", action="store_true", help="Lock provider routing offline, disallow update and dependency downloads.")
    parser.add_argument("--skip-dependencies", action="store_true")
    parser.add_argument("--wheelhouse", type=Path, help="Install required dependencies only from a local wheel directory (no package index).")
    parser.add_argument("--offline-kit", type=Path, help="Install the verified Windows x64 CPython 3.13 offline kit.")
    speech_setup = parser.add_mutually_exclusive_group()
    speech_setup.add_argument("--setup-openvoice", action="store_true", help="Explicit one-time online setup of the alternate local conversion voice.")
    speech_setup.add_argument("--setup-piper", action="store_true", help="Explicit one-time online setup of the default local Piper voice.")
    parser.add_argument("--no-ollama", action="store_true")
    parser.add_argument("--retrain", action="store_true")
    parser.add_argument("--steps", type=int, default=3000)
    args = parser.parse_args(argv)

    if sys.version_info < (3, 10):
        print("MOCHI requires Python 3.10 or newer.")
        return 2

    # Resolve a user's relative directory before changing working directory or
    # entering the venv. A wheelhouse implies fully offline provider routing.
    if args.wheelhouse is not None:
        args.wheelhouse = args.wheelhouse.resolve()
        if not args.wheelhouse.is_dir():
            print("The local wheelhouse directory does not exist.")
            return 2
        args.offline = True
    if args.offline_kit is not None:
        args.offline_kit = args.offline_kit.resolve()
        args.offline = True
        if args.wheelhouse or args.skip_dependencies or args.setup_openvoice or args.setup_piper or args.update:
            print("The verified offline kit cannot be combined with alternate installation or update modes.")
            return 2
        from mochi_model import offline_bundle
        if not offline_bundle.compatible():
            print("This offline kit requires 64-bit Windows and CPython 3.13.")
            return 2
    os.chdir(ROOT)
    if (args.setup_openvoice or args.setup_piper) and (args.offline or os.environ.get("MOCHI_OFFLINE_LOCK", "").strip() == "1"):
        print("Speech installation requires an explicit online setup. Offline launch never downloads voice models.")
        return 2
    if args.offline:
        os.environ["MOCHI_OFFLINE_LOCK"] = "1"
    if args.no_ollama or args.offline:
        os.environ["MOCHI_BRAIN"] = "off"
    try:
        port = int(os.environ.get("MOCHI_LOCAL_PORT", "8000"))
    except ValueError:
        print("MOCHI_LOCAL_PORT must be a valid port number.")
        return 2
    if not 1 <= port <= 65535:
        print("MOCHI_LOCAL_PORT must be between 1 and 65535.")
        return 2
    try:
        if _existing_mochi(port):
            if args.setup_openvoice or args.setup_piper:
                print("Close the existing MOCHI window before installing local speech.")
                return 2
            return 0
    except RuntimeError as error:
        print(error)
        return 2

    if not args.offline and not args.skip_update and (args.update or os.environ.get("MOCHI_AUTO_UPDATE") == "1"):
        try:
            # Prefer the existing isolated interpreter: it has the verifier even
            # when the system Python does not. Never install unverified code.
            python = _venv_python()
            if python.is_file() and not _inside_venv():
                result = subprocess.run([str(python), str(ROOT / "update.py")], cwd=ROOT, check=False).returncode
            else:
                from update import main as check_updates
                result = check_updates([])
            if result != 0:
                print("The updater couldn't complete safely; MOCHI will not start.")
                return 2
        except (OSError, ValueError, RuntimeError) as error:
            print(f"Update check skipped: {error}")

    try:
        venv_result = _enter_venv(args)
        if venv_result is not None:
            return venv_result
        if args.offline_kit:
            from mochi_model import offline_bundle
            offline_bundle.install(args.offline_kit, ROOT / "data")
        elif not args.skip_dependencies:
            _ensure_dependencies(offline=args.offline, wheelhouse=args.wheelhouse)
        if args.setup_openvoice or args.setup_piper:
            from mochi.core import DATA_DIR
            from mochi_model import neural_voice
            neural_voice.setup(neural_voice.directory_for(DATA_DIR), piper_only=args.setup_piper)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        print(f"Dependency setup failed: {error}")
        return 2

    ollama_process = _start_ollama(args.no_ollama)
    command = [sys.executable, "-m", "mochi_model.launch", "--steps", str(args.steps)]
    if args.retrain:
        command.append("--retrain")
    try:
        return subprocess.run(command, cwd=ROOT, check=False).returncode
    except OSError as error:
        print(f"Couldn't launch MOCHI: {error}")
        return 2
    finally:
        _stop_owned_process(ollama_process)


if __name__ == "__main__":
    raise SystemExit(main())
