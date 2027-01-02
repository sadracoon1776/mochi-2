"""Start MOCHI services and open its primary Mochi-2 Interface.html chat UI."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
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
        if args.background or getattr(args,"first_run_selected",None):
            from mochi_model.runtime_guard import installation_lease
            with installation_lease(ROOT,purpose="venv"):
                if not python.is_file():
                    print("Creating MOCHI's isolated Python environment...")
                    subprocess.run([sys.executable, "-m", "venv", str(VENV_DIR)], cwd=ROOT, check=True)
        else:
            print("Creating MOCHI's isolated Python environment...")
            subprocess.run([sys.executable, "-m", "venv", str(VENV_DIR)], cwd=ROOT, check=True)
    command = [str(python), str(Path(__file__).resolve()), "--skip-update"]
    if getattr(args,"first_run_selected",None):
        return subprocess.run([str(python),str(Path(__file__).resolve()),"--first-run-selected",args.first_run_selected],cwd=ROOT,check=False).returncode
    if args.background:
        command.append("--background")
    if args.skip_dependencies:
        command.append("--skip-dependencies")
    if args.setup_all:
        command.append("--setup-all")
    if args.setup_ollama:
        command.append("--setup-ollama")
    if args.setup_piper_session:
        command.append("--setup-piper-session")
    if args.piper_locale!="en":
        command.extend(["--piper-locale",args.piper_locale])
    if args.allow_cloud_key:
        command.append("--allow-cloud-key")
    if args.setup_console:
        command.append("--setup-console")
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
    if args.setup_speech:
        command.append("--setup-speech")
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


def _refresh_desktop_shortcuts():
    """Report desktop convenience separately from a healthy MOCHI runtime."""
    from mochi_model import background_launcher
    if background_launcher.create_desktop_shortcut(ROOT):
        print("Desktop shortcut check completed; existing shortcuts preserved.")
    elif (os.name == "nt" and not os.environ.get("MOCHI_NO_BROWSER")
          and not os.environ.get("MOCHI_DESKTOP_LAUNCH")):
        print("MOCHI is ready, but desktop shortcuts could not be prepared. Relaunch MOCHI.bat to retry without reinstalling.")


def _background_prepared(args,port):
    from mochi_model import background_launcher,offline_bundle
    from mochi_model.runtime_guard import installation_lease,INCOMPLETE_UPDATE_NAME
    # The startup lease serializes preparations and the launch handshake.
    with installation_lease(ROOT,purpose="startup"):
        if _existing_mochi(port):
            _refresh_desktop_shortcuts()
            return 0
        # Avoid setup racing a foreground instance or updater.
        with installation_lease(ROOT):
            marker=ROOT/INCOMPLETE_UPDATE_NAME
            if marker.exists() or marker.is_symlink():
                raise RuntimeError("A previous update is incomplete. Review the signed updater's backup first.")
            if args.offline_kit:
                offline_bundle.install(args.offline_kit,ROOT/"data")
            elif not args.skip_dependencies:
                _ensure_dependencies(offline=True,wheelhouse=args.wheelhouse)
            from mochi_model import neural_voice,voice
            # Kit installation has just verified every source and destination
            # voice asset. A source-only launch checks the same installed
            # pinned files read-only before reporting readiness.
            missing={"piper":[],"vosk":[]} if args.offline_kit else offline_bundle.installed_speech_missing(ROOT/"data")
            piper=neural_voice.status(neural_voice.directory_for(ROOT/"data"))
            piper_missing=list(dict.fromkeys(piper["piper_missing"]+missing["piper"]))
            if not piper_missing:
                try:
                    neural_voice.load_local_onnx_runtime()
                    import piper_tts  # noqa: F401
                except (ImportError,OSError,ValueError):
                    piper_missing.append("Piper / ONNX native runtime (check Microsoft VC++ prerequisite)")
            vosk_missing=missing["vosk"]
            try:recognizer_ready=voice.ready(ROOT/"data"/"voice")
            except (ImportError,OSError):recognizer_ready=False
            if not recognizer_ready:
                vosk_missing=vosk_missing+["Vosk package or model directory (check Microsoft VC++ prerequisite)"]
            piper_ready=not piper_missing
            vosk_ready=not vosk_missing
            print("Piper Amy Medium: "+("ready" if piper_ready else "missing or invalid: "+", ".join(piper_missing)))
            print("Vosk small English: "+("ready" if vosk_ready else "missing or invalid: "+", ".join(vosk_missing)))
            if (args.offline_kit or args.setup_speech) and not (piper_ready and vosk_ready):
                raise RuntimeError("Offline speech dependencies are not ready. Check Python 3.13 x64 and Microsoft VC++ prerequisite installation.")
            if not (piper_ready and vosk_ready):
                print("Text chat remains available. For ready offline speech, extract the complete verified offline kit, or quit and explicitly run MOCHI.bat --setup-speech while online. No downloads are attempted during ordinary launch.")
        code=background_launcher.launch_background(ROOT,port,no_browser=bool(os.environ.get("MOCHI_NO_BROWSER")))
        if code==0:
            if getattr(args,"first_run_selected",None):
                try:_record_first_run(args.first_run_selected)
                except (OSError,ValueError):
                    print("MOCHI is ready, but setup completion could not be saved. No shortcut was created; review the background control folder.")
                    return 2
            _refresh_desktop_shortcuts()
        return code


def _prepare_english_speech_assets(data):
    from mochi_model import offline_bundle,neural_voice,voice
    # Do not silently overwrite an owner's different or damaged voice
    # files. The pinned kit can supply missing files without changing
    # existing ones; full model replacement is an explicit decision.
    missing=offline_bundle.installed_speech_missing(data)
    for names in missing.values():
        for relative in names:
            target=data/relative
            if target.exists() or target.is_symlink():
                raise RuntimeError("An existing speech asset differs from the pinned version; no overwrite. Restore it or use a fresh installation folder.")
    if missing["vosk"] and (data/"voice"/voice.NAME).exists():
        raise RuntimeError("Existing Vosk model is incomplete. Restore missing verified kit files or use a fresh installation folder.")
    print("Explicit online speech setup: preparing pinned Piper Amy Medium and Vosk English; no Ollama or cloud chat setup.")
    _ensure_dependencies(offline=False)
    neural_voice.setup(neural_voice.directory_for(data),piper_only=True)
    voice.setup(data/"voice")
    if any(offline_bundle.installed_speech_missing(data).values()):
        raise RuntimeError("Speech setup did not produce every pinned asset. No background instance was started.")


def _prepare_speech(args,port):
    """Explicit network preparation of the two existing native voice paths."""
    from mochi_model import offline_bundle,neural_voice,voice
    from mochi_model.runtime_guard import installation_lease,INCOMPLETE_UPDATE_NAME
    data=ROOT/"data"
    with installation_lease(ROOT,purpose="startup"):
        with installation_lease(ROOT):
            marker=ROOT/INCOMPLETE_UPDATE_NAME
            if marker.exists() or marker.is_symlink():
                raise RuntimeError("A previous update is incomplete. Review its backup before setup.")
            _prepare_english_speech_assets(data)
    # From this point, the normal readiness handshake is strictly native-only.
    os.environ.update(MOCHI_OFFLINE_LOCK="1",MOCHI_BRAIN="off",MOCHI_MODEL_PROVIDER="local")
    os.environ.pop("MOCHI_ALLOW_LOCAL_OLLAMA",None)
    args.offline=True
    args.skip_dependencies=True
    return _background_prepared(args,port)


def _check_ollama_inference():
    """Small, synthetic setup smoke check, independent of user conversation."""
    from mochi_model import brain
    if STARTER_MODEL not in brain._available_local_names():
        raise RuntimeError("Expected local starter model unavailable.")
    body={"model":STARTER_MODEL,"stream":False,
          "messages":[{"role":"user","content":"Reply with OK."}],
          "options":{"num_ctx":1024,"num_predict":12,"temperature":0}}
    result=brain._call("/api/chat",body,timeout=90)
    message=result.get("message",{}) if isinstance(result,dict) else {}
    if (not isinstance(result,dict) or not isinstance(message,dict) or
            result.get("model")!=STARTER_MODEL or result.get("done") is not True
            or not isinstance(message.get("content"),str) or not message["content"].strip()
            or message.get("tool_calls")):
        raise RuntimeError("The installed starter did not return a local inference response.")
    print("Local starter model responded to the setup smoke check.",flush=True)


@contextmanager
def _wait_setup_lease(purpose,deadline):
    """Bounded wait for the prior launch/worker to release its own lock."""
    from mochi_model.runtime_guard import installation_lease,RuntimeBusyError
    while True:
        lease=installation_lease(ROOT,purpose=purpose)
        try:lease.__enter__()
        except RuntimeBusyError:
            if time.monotonic()>=deadline:
                raise RuntimeError("Close the existing MOCHI session, then retry setup.") from None
            time.sleep(.2)
        else:break
    try:yield
    finally:lease.__exit__(None,None,None)


def _prepare_ollama_only(args,port):
    """Wait for the old local runtime to close, then prepare only Ollama."""
    from mochi_model.runtime_guard import INCOMPLETE_UPDATE_NAME
    deadline=time.monotonic()+30
    with _wait_setup_lease("startup",deadline),_wait_setup_lease("runtime",deadline):
        process=None
        try:
            marker=ROOT/INCOMPLETE_UPDATE_NAME
            if marker.exists() or marker.is_symlink():
                raise RuntimeError("A previous update is incomplete. Review the signed updater backup first.")
            if not args.skip_dependencies:
                _ensure_dependencies(offline=True)
            os.environ.update(MOCHI_BRAIN="ollama",MOCHI_OLLAMA_MODEL=STARTER_MODEL,MOCHI_MODEL_PROVIDER="local")
            os.environ.pop("OLLAMA_API_KEY",None)
            os.environ.pop("MOCHI_ALLOW_LOCAL_OLLAMA",None)
            process=_setup_ollama()
            _check_ollama_inference()
            return process
        except BaseException:
            _stop_owned_process(process)
            raise


def _launch_prepared_ollama(args,port):
    process=None
    try:
        process=_prepare_ollama_only(args,port)
        os.environ["MOCHI_OLLAMA_SETUP_VERIFIED"]="1"
        if args.allow_cloud_key:
            # Explicit operator-selected NEW foreground mode. The key still
            # starts unconfigured and consultations need confirmation.
            os.environ.pop("MOCHI_OFFLINE_LOCK",None)
            print("Local Ollama ready. Cloud-key configuration is available but disabled.")
        else:
            os.environ.update(MOCHI_OFFLINE_LOCK="1",MOCHI_ALLOW_LOCAL_OLLAMA="1")
            print("Local Ollama ready. The new session is locked offline.")
        command=[sys.executable,"-m","mochi_model.launch","--steps",str(args.steps)]
        return subprocess.run(command,cwd=ROOT,check=False).returncode
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,subprocess.SubprocessError) as error:
        # Avoid printing arbitrary provider/installer response data.
        print("Ollama setup failed ("+type(error).__name__+"). Reopen the normal MOCHI shortcut for native chat, or retry setup.",flush=True)
        print("Check disk space and connectivity, close other MOCHI instances, and install Ollama manually from https://ollama.com/download if WinGet or the local executable is unavailable.",flush=True)
        return 2
    finally:
        _stop_owned_process(process)


def _setup_and_smoke_piper(directory,locale):
    from mochi_model import neural_voice
    kwargs={"locale":"it"} if locale=="it" else {}
    result=neural_voice.setup(directory,piper_only=True,**kwargs)
    if not result.get("piper_italian_ready" if locale=="it" else "piper_ready"):
        raise RuntimeError("Piper setup did not verify its pinned assets.")
    _smoke_piper(directory,locale)


def _smoke_piper(directory,locale):
    import io,wave
    from mochi_model import neural_voice
    kwargs={"locale":"it"} if locale=="it" else {}
    # An in-memory, synthetic voice smoke check; no owner text or audio.
    audio=neural_voice.synthesize(directory,"Ciao, sono Mochi." if locale=="it" else "Hello, I'm Mochi.",engine="piper",**kwargs)
    try:
        with wave.open(io.BytesIO(audio),"rb") as wav:
            if (wav.getnchannels()!=1 or wav.getsampwidth()!=2 or wav.getframerate()!=neural_voice.SAMPLE_RATE
                    or wav.getnframes()<1024):
                raise RuntimeError("Piper did not produce the expected local WAV.")
    except (wave.Error,EOFError,TypeError):
        raise RuntimeError("Piper did not produce the expected local WAV.") from None
    print("Pinned Piper assets and local speech smoke check passed.",flush=True)


def _prepare_piper_only(args):
    """Install existing pinned Piper package/model, then verify actual speech."""
    from mochi import core
    from mochi_model import neural_voice
    from mochi_model.runtime_guard import INCOMPLETE_UPDATE_NAME
    deadline=time.monotonic()+30
    with _wait_setup_lease("startup",deadline),_wait_setup_lease("runtime",deadline):
        marker=ROOT/INCOMPLETE_UPDATE_NAME
        if marker.exists() or marker.is_symlink():
            raise RuntimeError("A previous update is incomplete.")
        directory=neural_voice.directory_for(core.DATA_DIR)
        locale=getattr(args,"piper_locale","en")
        _setup_and_smoke_piper(directory,locale)


def _launch_prepared_piper(args,port):
    from mochi_model import brain
    process=None
    try:
        _prepare_piper_only(args)
        os.environ["MOCHI_PIPER_SETUP_VERIFIED"]="1"
        os.environ["MOCHI_PIPER_SETUP_LOCALE"]=getattr(args,"piper_locale","en")
        locked=os.environ.pop("MOCHI_PIPER_RESTORE_LOCKED","1")!="0"
        background=os.environ.pop("MOCHI_PIPER_RESTORE_BACKGROUND","0")=="1"
        model=os.environ.pop("MOCHI_PIPER_RESTORE_MODEL","")
        os.environ.pop("OLLAMA_API_KEY",None)
        os.environ.pop("MOCHI_ALLOW_LOCAL_OLLAMA",None)
        os.environ.update(MOCHI_BRAIN="off",MOCHI_MODEL_PROVIDER="local")
        os.environ.pop("MOCHI_OLLAMA_MODEL",None)
        if locked:os.environ["MOCHI_OFFLINE_LOCK"]="1"
        else:os.environ.pop("MOCHI_OFFLINE_LOCK",None)
        if isinstance(model,str) and brain.MODEL_NAME.fullmatch(model) and not brain.cloud_name(model):
            if locked:os.environ["MOCHI_ALLOW_LOCAL_OLLAMA"]="1"
            os.environ.update(MOCHI_BRAIN="ollama",MOCHI_OLLAMA_MODEL=model)
            process=_start_ollama()
            selected,_=brain._choose(("local",model))
            if not selected:
                _stop_owned_process(process);process=None
                os.environ.update(MOCHI_BRAIN="off")
                os.environ.pop("MOCHI_OLLAMA_MODEL",None)
                os.environ.pop("MOCHI_ALLOW_LOCAL_OLLAMA",None)
                print("Previous local model is unavailable; continuing with native MOCHI.")
        if background and locked and os.environ.get("MOCHI_BRAIN")=="off":
            args.offline=True;args.skip_dependencies=True
            return _background_prepared(args,port)
        return subprocess.run([sys.executable,"-m","mochi_model.launch","--steps",str(args.steps)],
                              cwd=ROOT,check=False).returncode
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,ImportError,subprocess.SubprocessError) as error:
        print("Piper setup failed ("+type(error).__name__+"). Check connectivity, disk space and the existing Python/ONNX prerequisites, then retry. Native chat and the original synthesizer are still available via the normal shortcut.",flush=True)
        return 2
    finally:
        _stop_owned_process(process)


FIRST_RUN_PROFILES = ("recommended","italian","ollama","complete")
FIRST_RUN_MARKER = "first-run.json"
FIRST_RUN_MARKER_PROFILES=(*FIRST_RUN_PROFILES,"offline")


def _first_run_record():
    # Existing controlled directory, bounded regular-file reader. This is a
    # setup preference only; never trusted as proof of present asset integrity.
    from mochi_model import background_launcher
    state=background_launcher._read(ROOT,FIRST_RUN_MARKER)
    if (state and set(state)=={"version","profile"} and type(state["version"]) is int
            and state["version"]==1 and state["profile"] in FIRST_RUN_MARKER_PROFILES):
        return state
    return None


def _record_first_run(profile):
    from mochi_model import background_launcher
    if profile not in FIRST_RUN_MARKER_PROFILES:
        raise ValueError("Invalid first-run profile.")
    if profile=="offline" and _first_run_record():
        return  # do not discard another successful installation profile
    background_launcher._write(ROOT,FIRST_RUN_MARKER,json.dumps({"version":1,"profile":profile}).encode("ascii"))


def _first_run():
    # No-argument source launcher only. Never prompt or install on the
    # desktop shortcut, on a verified kit, or under an explicit offline lock.
    kit=ROOT/"offline-kit"
    if (kit/"requirements.lock").is_file():
        return main(["--offline-kit",str(kit),"--background"])
    if os.environ.get("MOCHI_OFFLINE_LOCK","").strip()=="1" or _first_run_record():
        return main(["--offline","--background"])
    if sys.stdin is None or not sys.stdin.isatty():
        print("Interactive first launch needs your approval. Run MOCHI.bat from a terminal, or use --offline for a prepared installation.")
        return 2
    # One profile choice authorizes only the listed one-time setup.
    print("Welcome to MOCHI. Choose one installation profile (press Enter for recommended):")
    print("  1. Recommended: native brain, English Piper Amy (~63 MB) and Vosk English (up to 80 MB download).")
    print("  2. Recommended + Italian Piper Paola (~63 MB extra; Italian speech output).")
    print("  3. Recommended + local Ollama and Qwen starter (~398 MB model plus Ollama installer).")
    print("  4. Everything above, including both local voices and Ollama.")
    print("  5. No downloads: open an already prepared installation offline.")
    print("  0. Cancel without installing.")
    print("Profiles 1-4 also install missing Python packages / PyTorch (size varies; allow several GB).")
    print("Bundled books are verified, not downloaded. No cloud account or key is required.")
    try:
        choice=input("Select 0-5 [1]: ").strip() or "1"
    except (EOFError,KeyboardInterrupt):
        print("Setup cancelled.")
        return 0
    if choice=="0":
        print("Setup cancelled.")
        return 0
    if choice=="5":
        code=main(["--offline","--background"])
        if code==0:
            from mochi_model.runtime_guard import installation_lease
            with installation_lease(ROOT,purpose="startup"):
                _record_first_run("offline")
        return code
    if choice not in {"1","2","3","4"}:
        print("Unknown selection; no installation performed.")
        return 2
    return main(["--first-run-selected",FIRST_RUN_PROFILES[int(choice)-1]])


def _smoke_vosk(data):
    """Load the recognizer and process only a synthetic second of silence."""
    import io,wave
    from mochi_model import voice
    audio=io.BytesIO()
    with wave.open(audio,"wb") as clip:
        clip.setnchannels(1);clip.setsampwidth(2);clip.setframerate(16000)
        clip.writeframes(b"\x00"*32000)
    if not isinstance(voice.transcribe(data,audio.getvalue()),str):
        raise RuntimeError("Vosk did not return a local recognition result.")
    print("Pinned Vosk model loaded and synthetic recognition check passed.")


def _prepare_first_run(args,port):
    # Same pinned assets and runtime lease used by existing explicit setup.
    from mochi_model import neural_voice,offline_bundle,voice
    from mochi_model.runtime_guard import installation_lease,INCOMPLETE_UPDATE_NAME
    if os.environ.get("MOCHI_OFFLINE_LOCK","").strip()=="1":
        raise RuntimeError("Offline lock is active; first-run online setup is disabled.")
    data=ROOT/"data"
    directory=neural_voice.directory_for(data)
    profile=args.first_run_selected
    process=None
    with installation_lease(ROOT,purpose="startup"),installation_lease(ROOT):
        marker=ROOT/INCOMPLETE_UPDATE_NAME
        if marker.exists() or marker.is_symlink():
            raise RuntimeError("A previous update is incomplete. Review its signed backup first.")
        try:
            # Preflight all selected existing voice assets before installing
            # anything. Never silently replace a custom or damaged voice.
            if data.is_symlink() or getattr(data,"is_junction",lambda:False)():
                raise ValueError("Refusing redirected personal data directory.")
            locales=("en","it") if profile in {"italian","complete"} else ("en",)
            for locale in locales:
                for asset in neural_voice.piper_assets(locale):
                    target=offline_bundle._contained(data,(directory/asset.file).relative_to(data).as_posix())
                    if (target.exists() or target.is_symlink()) and not neural_voice._verified(target,asset):
                        raise RuntimeError("Existing voice asset differs from the pinned version; no overwrite.")
            _prepare_english_speech_assets(data)
            _smoke_piper(directory,"en")
            if "it" in locales:
                _setup_and_smoke_piper(directory,"it")
            if not voice.ready(data/"voice"):
                raise RuntimeError("Vosk package and recognizer are not ready.")
            _smoke_vosk(data/"voice")
            if profile in {"ollama","complete"}:
                os.environ.update(MOCHI_BRAIN="ollama",MOCHI_OLLAMA_MODEL=STARTER_MODEL,MOCHI_MODEL_PROVIDER="local")
                os.environ.pop("OLLAMA_API_KEY",None)
                process=_setup_ollama()
                _check_ollama_inference()
                print("Optional Ollama is installed and verified. Use the MOCHI Run desktop shortcut for local-model chat, or MOCHI.bat --local-ollama.")
        finally:
            _stop_owned_process(process)
    # No implicit wider network/provider permission is carried into chat.
    os.environ.update(MOCHI_OFFLINE_LOCK="1",MOCHI_BRAIN="off",MOCHI_MODEL_PROVIDER="local")
    for key in ("MOCHI_ALLOW_LOCAL_OLLAMA","MOCHI_OLLAMA_MODEL","OLLAMA_API_KEY"):
        os.environ.pop(key,None)
    args.offline=True
    args.skip_dependencies=True
    args.background=True
    args.setup_speech=True  # require the complete verified English assets
    return _background_prepared(args,port)


def main(argv: list[str] | None = None) -> int:
    raw=list(sys.argv[1:] if argv is None else argv)
    if raw==["--first-run"]:
        return _first_run()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first-run",action="store_true",help="Interactive one-time first-launch setup.")
    parser.add_argument("--first-run-selected",choices=FIRST_RUN_PROFILES,help=argparse.SUPPRESS)
    parser.add_argument("--background",action="store_true",help="Native offline background worker; no console after ready.")
    parser.add_argument("--stop-background",action="store_true",help="Ask the owned local background worker to stop after its current request.")
    parser.add_argument("--skip-update", action="store_true")
    parser.add_argument("--update", action="store_true", help="Explicitly check for signed updates.")
    parser.add_argument("--offline", action="store_true", help="Native-only lock; no network setup, updates or cloud providers.")
    parser.add_argument("--setup-piper-session",action="store_true",help="Explicit pinned Piper voice setup, then restart the current intended local mode.")
    parser.add_argument("--piper-locale",choices=("en","it"),default="en",help="Choose the standalone Piper voice to install (English Amy or Italian Paola).")
    parser.add_argument("--setup-ollama",action="store_true",help="Explicit online setup of only the official Ollama package and fixed local starter; then launch locally.")
    parser.add_argument("--allow-cloud-key",action="store_true",help="Only with --setup-ollama: permit optional cloud-key configuration in the new session; never enable it automatically.")
    parser.add_argument("--setup-console",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--setup-all", action="store_true", help="Explicit one-time online setup: dependencies, Piper, Vosk, optional local Ollama and starter model; then launch locally.")
    parser.add_argument("--local-ollama", action="store_true", help="Run installed local Ollama without web, cloud, updates or downloads; native fallback stays available.")
    parser.add_argument("--skip-dependencies", action="store_true")
    parser.add_argument("--wheelhouse", type=Path, help="Install required dependencies only from a local wheel directory (no package index).")
    parser.add_argument("--offline-kit", type=Path, help="Install the verified Windows x64 CPython 3.13 offline kit.")
    speech_setup = parser.add_mutually_exclusive_group()
    speech_setup.add_argument("--setup-openvoice", action="store_true", help="Explicit one-time online setup of the alternate local conversion voice.")
    speech_setup.add_argument("--setup-piper", action="store_true", help="Explicit one-time online setup of the default local Piper voice.")
    speech_setup.add_argument("--setup-speech",action="store_true",help="Explicit one-time online Piper Amy Medium and Vosk preparation; then open native offline chat without Ollama.")
    parser.add_argument("--no-ollama", action="store_true")
    parser.add_argument("--retrain", action="store_true")
    parser.add_argument("--steps", type=int, default=3000)
    args = parser.parse_args(argv)
    if args.first_run:
        print("--first-run must be used alone.")
        return 2
    if args.first_run_selected:
        if raw!=["--first-run-selected",args.first_run_selected] or os.environ.get("MOCHI_OFFLINE_LOCK","").strip()=="1":
            print("First-run setup requires a separate explicit online launch.")
            return 2
        args.skip_update=True

    if args.piper_locale!="en" and not (args.setup_piper_session or args.setup_piper):
        print("Italian voice selection requires an explicit Piper-only setup.")
        return 2
    if args.allow_cloud_key and not args.setup_ollama:
        print("--allow-cloud-key requires --setup-ollama.")
        return 2
    if args.setup_console and not (args.setup_ollama or args.setup_piper_session):
        return 2
    if args.setup_piper_session:
        if (args.setup_ollama or args.background or args.setup_all or args.offline or args.local_ollama or args.offline_kit
                or args.wheelhouse or args.no_ollama or args.update or args.retrain
                or args.setup_piper or args.setup_openvoice or args.setup_speech
                or os.environ.get("MOCHI_OFFLINE_LOCK","").strip()=="1"):
            print("--setup-piper-session requires a separate explicit online setup session.")
            return 2
        if sys.platform=="android" or hasattr(sys,"getandroidapilevel") or not (sys.platform in {"win32","darwin"} or sys.platform.startswith("linux")):
            print("Piper setup is unsupported on this platform.")
            return 2
        args.skip_update=True
    if args.setup_ollama:
        if sys.platform=="android" or hasattr(sys,"getandroidapilevel") or not (sys.platform in {"win32","darwin"} or sys.platform.startswith("linux")):
            print("This operating system has no supported Ollama setup path here.")
            return 2
        if (args.background or args.setup_all or args.offline or args.local_ollama or args.offline_kit
                or args.wheelhouse or args.no_ollama or args.update or args.retrain
                or args.setup_piper or args.setup_openvoice or args.setup_speech
                or os.environ.get("MOCHI_OFFLINE_LOCK","").strip()=="1"):
            print("--setup-ollama requires a separate explicit online setup session.")
            return 2
        args.skip_update=True

    if args.stop_background:
        # This command is deliberately standalone and uses only stdlib.
        raw=list(sys.argv[1:] if argv is None else argv)
        if raw!=["--stop-background"]:
            print("--stop-background must be used alone.")
            return 2
        from mochi_model.background_launcher import stop_background
        try:return stop_background(ROOT)
        except (OSError,ValueError) as error:
            print(f"Could not request background stop: {error}")
            return 2
    if args.background:
        if (args.setup_all or args.local_ollama or args.setup_openvoice or args.setup_piper or args.setup_speech
                or args.update or args.retrain):
            print("Background mode is native offline only; use the existing foreground command for explicit setup, training or Ollama.")
            return 2
        args.offline=True
        # The existing explicit foreground mode remains the opt-in provider path.
        os.environ["MOCHI_MODEL_PROVIDER"]="local"
    if args.setup_speech:
        if (args.setup_all or args.offline or args.local_ollama or args.offline_kit
                or args.wheelhouse or args.skip_dependencies or args.update or args.retrain
                or os.environ.get("MOCHI_OFFLINE_LOCK")=="1"):
            print("--setup-speech is an explicit online preparation; use the verified kit for offline setup.")
            return 2
        os.environ.update(MOCHI_BRAIN="off",MOCHI_MODEL_PROVIDER="local")
        os.environ.pop("MOCHI_ALLOW_LOCAL_OLLAMA",None)
    if sys.version_info < (3, 10):
        print("MOCHI requires Python 3.10 or newer.")
        return 2

    if args.setup_all and (args.local_ollama or args.offline or args.offline_kit or args.wheelhouse
                           or args.skip_dependencies or args.no_ollama or args.update or args.retrain
                           or args.setup_piper or args.setup_openvoice or args.setup_speech
                           or os.environ.get("MOCHI_OFFLINE_LOCK") == "1"):
        print("--setup-all requires an explicit online setup; do not combine it with other setup/offline/update modes.")
        return 2
    if args.local_ollama:
        if args.no_ollama or args.setup_piper or args.setup_openvoice or args.setup_speech or args.update or args.retrain:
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
        if not (args.setup_ollama or args.setup_piper_session) and _existing_mochi(port):
            if args.setup_openvoice or args.setup_piper or args.setup_all or args.setup_speech or args.first_run_selected:
                print("Quit the existing MOCHI instance or use MOCHI.bat --stop-background before setup.")
                return 2
            if args.background:
                _refresh_desktop_shortcuts()
            return 0
    except RuntimeError as error:
        print(error)
        return 2

    if not args.setup_all and not args.setup_speech and not args.offline and not args.skip_update and (args.update or os.environ.get("MOCHI_AUTO_UPDATE") == "1"):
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
        print(f"Opening Academy classics verified: {reference_preflight.verify_classics(ROOT):,} bytes.")
        print(f"Opening Italian Academy sources verified: {reference_preflight.verify_italian(ROOT):,} bytes.")
        size = reference_preflight.verify_foundations(ROOT)
        print(f"Opening foundational Academy cards verified: {size:,} bytes.")
        size=reference_preflight.verify_geography(ROOT)
        print(f"Opening Academy geography verified: {size:,} bytes.")
        size = reference_preflight.verify_taxonomy(ROOT)
        print(f"Opening local noun taxonomy verified: {size:,} bytes.")
        size = reference_preflight.verify_data_pack(ROOT)
        print(f"Opening Star Trek Data study pack verified: {size:,} bytes.")
        size = reference_preflight.verify_cookbook_pack(ROOT)
        print(f"Opening World Home Cooking study pack verified: {size:,} bytes.")
        size = reference_preflight.verify_practical_pack(ROOT)
        print(f"Opening Practical Home and Trail study pack verified: {size:,} bytes.")
        size = reference_preflight.verify_history_civics(ROOT)
        print(f"Opening history and civics study pack verified: {size:,} bytes.")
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
        if args.first_run_selected:
            return _prepare_first_run(args,port)
        if args.setup_ollama:
            return _launch_prepared_ollama(args,port)
        if args.setup_piper_session:
            return _launch_prepared_piper(args,port)
        if args.setup_speech:
            return _prepare_speech(args,port)
        if args.background:
            return _background_prepared(args,port)
        if args.offline_kit:
            from mochi_model import offline_bundle
            offline_bundle.install(args.offline_kit, ROOT / "data")
        elif not args.skip_dependencies:
            _ensure_dependencies(offline=args.offline, wheelhouse=args.wheelhouse)
        if args.setup_openvoice or args.setup_piper or args.setup_all:
            from mochi.core import DATA_DIR
            from mochi_model import neural_voice
            neural_voice.setup(neural_voice.directory_for(DATA_DIR), piper_only=args.setup_piper or args.setup_all,
                               **({"locale":"it"} if args.setup_piper and args.piper_locale=="it" else {}))
        if args.setup_all:
            from mochi_model import voice
            from mochi.core import DATA_DIR
            voice.setup(DATA_DIR / "voice")
            os.environ.update(MOCHI_BRAIN="ollama", MOCHI_OLLAMA_MODEL=STARTER_MODEL, MOCHI_MODEL_PROVIDER="local")
            ollama_process = _setup_ollama()
            # Only downloads in the explicit preparation stage. The actual chat is locked.
            os.environ.update(MOCHI_OFFLINE_LOCK="1", MOCHI_ALLOW_LOCAL_OLLAMA="1")
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, ImportError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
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
    code=main()
    if code and "--setup-console" in sys.argv and sys.stdin is not None and sys.stdin.isatty():
        try:input("Setup did not finish. Press Enter to close this window.")
        except (EOFError, KeyboardInterrupt):pass
    raise SystemExit(code)
