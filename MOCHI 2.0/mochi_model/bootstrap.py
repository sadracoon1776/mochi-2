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
STARTER_MODEL = "qwen2.5:0.5b"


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
        if os.environ.get("MOCHI_OFFLINE_LOCK") == "1":
            local_only = os.environ.get("MOCHI_ALLOW_LOCAL_OLLAMA") == "1"
            if (not payload.get("offline_locked")
                    or bool(payload.get("local_ollama_allowed")) != local_only):
                raise RuntimeError("MOCHI is already running in a different network/provider mode. Close that instance first.")
        print(f"MOCHI is already running at http://127.0.0.1:{port}")
        if not os.environ.get("MOCHI_NO_BROWSER"):
            webbrowser.open(f"http://127.0.0.1:{port}")
        return True
    except (OSError, urllib.error.URLError, TimeoutError, ValueError):
        return False


def _ollama_executable():
    executable = shutil.which("ollama")
    if executable:
        return executable
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        # WinGet's user-scope official installer may not refresh this process's PATH.
        candidate = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Ollama" / "ollama.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _ollama_environment():
    env = dict(os.environ)
    env.pop("OLLAMA_API_KEY", None)
    env.update(OLLAMA_NO_CLOUD="1", OLLAMA_HOST="127.0.0.1:11434")
    return env


def _setup_ollama():
    """Explicit online setup only; never download during an ordinary launch."""
    executable = _ollama_executable()
    if not executable:
        winget = shutil.which("winget") if os.name == "nt" else None
        if not winget:
            raise RuntimeError("Install Ollama from https://ollama.com/download, then rerun the same setup. Windows setup can use WinGet when available.")
        print("Installing the official user-scope Ollama package via WinGet. Review its prompts.", flush=True)
        subprocess.run([winget, "install", "--id", "Ollama.Ollama", "--exact", "--source", "winget", "--scope", "user"],
                       cwd=ROOT, check=True, timeout=1800, env=_ollama_environment())
        executable = _ollama_executable()
        if not executable:
            raise RuntimeError("Ollama was not found after installation. Reopen Command Prompt and rerun setup.")
    process = _start_ollama()
    try:
        if not _http_ready(OLLAMA_URL):
            raise RuntimeError("The local Ollama service did not become ready.")
        from mochi_model import brain
        if STARTER_MODEL not in brain._available_local_names():
            print("Downloading the optional local starter model (about 398 MB).", flush=True)
            subprocess.run([executable, "pull", STARTER_MODEL], cwd=ROOT, env=_ollama_environment(),
                           check=True, timeout=1800)
        if STARTER_MODEL not in brain._available_local_names():
            raise RuntimeError("The expected local model is not available after setup.")
        print("Local Ollama starter model ready.", flush=True)
        return process
    except BaseException:
        _stop_owned_process(process)
        raise


def _start_ollama(disabled: bool = False):
    """Start a local Ollama server only when installed and not already running."""
    mode = os.environ.get("MOCHI_BRAIN", "").strip().lower()
    selected = os.environ.get("MOCHI_OLLAMA_MODEL", "").strip()
    # Normal MOCHI launch does not even probe Ollama until it is selected.
    if (disabled or mode == "off" or (os.environ.get("MOCHI_OFFLINE_LOCK") == "1"
                and os.environ.get("MOCHI_ALLOW_LOCAL_OLLAMA") != "1")
            or (mode != "ollama" and not selected)
            or os.environ.get("MOCHI_MODEL_PROVIDER", "local").strip().lower() == "remote"):
        print("Ollama startup skipped.")
        return None
    if _http_ready(OLLAMA_URL):
        print("Ollama is already running.")
        return None
    executable = _ollama_executable()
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
            stderr=subprocess.DEVNULL, env=_ollama_environment(), **options,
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
    if args.setup_all:
        command.append("--setup-all")
    if args.local_ollama:
        command.append("--local-ollama")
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
    parser.add_argument("--offline", action="store_true", help="Native-only lock; no network setup, updates or cloud providers.")
    parser.add_argument("--setup-all", action="store_true", help="Explicit one-time online setup: dependencies, Piper, Vosk, optional local Ollama and starter model; then launch locally.")
    parser.add_argument("--local-ollama", action="store_true", help="Run installed local Ollama without web, cloud, updates or downloads; native fallback stays available.")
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

    if args.setup_all and (args.local_ollama or args.offline or args.offline_kit or args.wheelhouse
                           or args.skip_dependencies or args.no_ollama or args.update or args.retrain
                           or args.setup_piper or args.setup_openvoice
                           or os.environ.get("MOCHI_OFFLINE_LOCK") == "1"):
        print("--setup-all requires an explicit online setup; do not combine it with other setup/offline/update modes.")
        return 2
    if args.local_ollama:
        if args.no_ollama or args.setup_piper or args.setup_openvoice or args.update or args.retrain:
            print("--local-ollama accepts only prepared local dependencies and models.")
            return 2
        args.offline = True
        os.environ.update(MOCHI_ALLOW_LOCAL_OLLAMA="1", MOCHI_BRAIN="ollama",
                          MOCHI_OLLAMA_MODEL=os.environ.get("MOCHI_OLLAMA_MODEL") or STARTER_MODEL,
                          MOCHI_MODEL_PROVIDER="local")
    elif args.offline or args.offline_kit or args.wheelhouse:
        os.environ.pop("MOCHI_ALLOW_LOCAL_OLLAMA", None)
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
    if args.no_ollama or (args.offline and not args.local_ollama):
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
            if args.setup_openvoice or args.setup_piper or args.setup_all:
                print("Close the existing MOCHI window before running setup.")
                return 2
            return 0
    except RuntimeError as error:
        print(error)
        return 2

    if not args.setup_all and not args.offline and not args.skip_update and (args.update or os.environ.get("MOCHI_AUTO_UPDATE") == "1"):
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

    # The reference shelf must arrive with the opening source package.
    # This uses the standard library only, before dependency or model setup.
    try:
        from mochi_model import reference_preflight
        reference_preflight.report(ROOT)
        size = reference_preflight.verify_foundations(ROOT)
        print(f"Opening foundational Academy cards verified: {size:,} bytes.")
        size = reference_preflight.verify_taxonomy(ROOT)
        print(f"Opening local noun taxonomy verified: {size:,} bytes.")
        size = reference_preflight.verify_data_pack(ROOT)
        print(f"Opening Star Trek Data study pack verified: {size:,} bytes.")
        from mochi_model import packs
        packs.report_full_books(ROOT)
        packs.report_academy_originals(ROOT)
    except (OSError, ValueError) as error:
        print(f"Opening reference package check failed: {error}")
        print("Restore the complete verified source package or signed update before setup.")
        return 2

    ollama_process = None
    try:
        venv_result = _enter_venv(args)
        if venv_result is not None:
            return venv_result
        if args.offline_kit:
            from mochi_model import offline_bundle
            offline_bundle.install(args.offline_kit, ROOT / "data")
        elif not args.skip_dependencies:
            _ensure_dependencies(offline=args.offline, wheelhouse=args.wheelhouse)
        if args.setup_openvoice or args.setup_piper or args.setup_all:
            from mochi.core import DATA_DIR
            from mochi_model import neural_voice
            neural_voice.setup(neural_voice.directory_for(DATA_DIR), piper_only=args.setup_piper or args.setup_all)
        if args.setup_all:
            from mochi_model import voice
            from mochi.core import DATA_DIR
            voice.setup(DATA_DIR / "voice")
            os.environ.update(MOCHI_BRAIN="ollama", MOCHI_OLLAMA_MODEL=STARTER_MODEL, MOCHI_MODEL_PROVIDER="local")
            ollama_process = _setup_ollama()
            # Only downloads in the explicit preparation stage. The actual chat is locked.
            os.environ.update(MOCHI_OFFLINE_LOCK="1", MOCHI_ALLOW_LOCAL_OLLAMA="1")
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        print(f"Dependency setup failed: {error}")
        _stop_owned_process(ollama_process)
        return 2

    if ollama_process is None:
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
