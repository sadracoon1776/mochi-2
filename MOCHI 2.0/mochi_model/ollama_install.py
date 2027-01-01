"""Explicit local-owner setup handoff; never change the running network lock."""
from __future__ import annotations

import os
import secrets
import subprocess
import sys
from pathlib import Path

from . import brain, bootstrap

PLATFORMS=("windows","linux","macos","android16")
CONFIRM="install_ollama_and_starter"
PIPER_CONFIRM="install_pinned_piper"


def host_platform():
    if sys.platform=="android" or hasattr(sys,"getandroidapilevel"):
        return "android16"
    if sys.platform=="win32":
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform=="darwin":
        return "macos"
    return "unsupported"


def setup_status(server):
    platform=host_platform()
    # The owned native background can explicitly hand off to a different
    # process. An explicitly locked foreground is not silently unlocked.
    handoff=bool(getattr(server,"local_stop_event",None) is not None or not brain._locked())
    installed=bool(bootstrap._ollama_executable()) if platform in {"windows","linux","macos"} else False
    supported=handoff and (platform=="windows" or platform in {"linux","macos"} and installed)
    return {"host_platform":platform,"installed_executable":installed,
            "setup_supported":bool(supported),"handoff_allowed":handoff,
            "piper_setup_supported":bool((handoff or brain._local_ollama_allowed()) and platform in {"windows","linux","macos"})}


def _spawn_setup(command,**options):
    return subprocess.Popen(command,**options)


def _validate_owner(application,owner):
    if (owner!="mochi-local" or brain._adapter(application,owner) is None
            or application.runtime.require_operator_sessions
            or application.runtime.consent_ledger is not None):
        raise PermissionError("Only the local operator can start setup.")
    profile=next((row for row in application.runtime.list_agents() if row.get("agent_id")==owner),{})
    if profile.get("status")!="connected" or profile.get("operator_authorized") is not True or profile.get("consent_recorded") is not True:
        raise PermissionError("The local owner is not connected.")


def _setup_environment():
    # This is a NEW explicitly authorized setup process, not an in-place
    # unlock. Pass only platform/process necessities and explicit local paths,
    # not a copy of potentially credential-bearing environment variables.
    allowed={"PATH","PATHEXT","SYSTEMROOT","WINDIR","SYSTEMDRIVE","COMSPEC","OS",
        "USERPROFILE","HOMEDRIVE","HOMEPATH","HOME","USER","USERNAME","LOGNAME","USERDOMAIN",
        "APPDATA","LOCALAPPDATA","PROGRAMDATA","ALLUSERSPROFILE","PUBLIC","PROGRAMFILES",
        "PROGRAMFILES(X86)","PROGRAMW6432","COMMONPROGRAMFILES","COMMONPROGRAMFILES(X86)",
        "COMMONPROGRAMW6432","TEMP","TMP","TMPDIR","PROCESSOR_ARCHITECTURE","PROCESSOR_IDENTIFIER",
        "NUMBER_OF_PROCESSORS","SESSIONNAME","LANG","LC_ALL","LC_CTYPE","DISPLAY","WAYLAND_DISPLAY",
        "XDG_RUNTIME_DIR","XDG_DATA_HOME","XDG_CONFIG_HOME","DBUS_SESSION_BUS_ADDRESS","TERM",
        "VIRTUAL_ENV","PYTHONUTF8","PYTHONIOENCODING","OLLAMA_MODELS","MOCHI_LOCAL_CHECKPOINT",
        "MOCHI_EXTENSION_ID","MOCHI_PROVIDER_MAX_CALLS","MOCHI_PROVIDER_MAX_INPUT_BYTES",
        "MOCHI_PROVIDER_MAX_OUTPUT_TOKENS","MOCHI_PROVIDER_CHAT_MAX_TOKENS"}
    return {key:value for key,value in os.environ.items() if key.upper() in allowed}


def launch_setup(server, application, owner, *, platform, cloud_key, confirmation):
    """Launch only our fixed setup command; return after process creation.

    The caller must have validated a same-origin, explicitly confirmed owner
    request. No credentials or previous conversation are passed to the child.
    The current process's environment, routing and lock remain unchanged.
    """
    if (not isinstance(platform,str) or platform not in PLATFORMS or type(cloud_key) is not bool or confirmation!=CONFIRM):
        raise ValueError("Explicit platform and setup confirmation required.")
    _validate_owner(application,owner)
    status=setup_status(server)
    if platform!=status["host_platform"] or not status["setup_supported"]:
        raise PermissionError("Selected platform or current launch mode does not support automatic setup.")
    if getattr(server,"ollama_setup_started",False):
        raise ValueError("Setup is already starting.")

    root=Path(__file__).resolve().parents[1]
    command=[sys.executable,str(root/"mochi_model"/"bootstrap.py"),"--setup-ollama",
             "--skip-update","--skip-dependencies","--setup-console"]
    if cloud_key:
        command.append("--allow-cloud-key")
    env=_setup_environment()
    run=secrets.token_hex(12)
    env.update(MOCHI_BRAIN="off",MOCHI_MODEL_PROVIDER="local",
               MOCHI_LOCAL_PORT=str(server.server_port),MOCHI_OLLAMA_SETUP_RUN=run)
    env.pop("MOCHI_OLLAMA_SETUP_VERIFIED",None)
    # Windows gives WinGet a real console for its official installer prompts.
    # On Linux/macOS an existing Ollama is required; no remote shell script
    # or arbitrary terminal command is launched.
    options={"creationflags":subprocess.CREATE_NEW_CONSOLE} if platform=="windows" else {"start_new_session":True,"stdin":subprocess.DEVNULL}
    child=_spawn_setup(command,cwd=root,env=env,close_fds=True,**options)
    if child.poll() is not None:
        raise OSError("The local setup process failed to start.")
    server.ollama_setup_started=True
    return {"status":"setup_started","cloud_key_controls_requested":cloud_key,
            "starter_model":bootstrap.STARTER_MODEL,"run":run,
            "message":"The separate setup process was launched. MOCHI will close this session; wait for the installer and new local interface. If setup fails, launch the normal MOCHI shortcut again."}


def launch_piper_setup(server,application,owner,*,confirmation,locale="en"):
    """Prepare only the pinned local Piper voice in a separate setup process."""
    if confirmation!=PIPER_CONFIRM or locale not in ("en","it"):
        raise ValueError("Explicit supported Piper voice confirmation required.")
    _validate_owner(application,owner)
    status=setup_status(server)
    if not status["piper_setup_supported"]:
        raise PermissionError("Piper setup is unavailable for this platform or launch mode.")
    if getattr(server,"ollama_setup_started",False):
        raise ValueError("Setup is already starting.")
    current=brain.connector_status(application,owner)
    model=current["local_model"]
    local=bool(current["ordinary_mode"]=="local" and isinstance(model,str)
               and brain.MODEL_NAME.fullmatch(model) and not brain.cloud_name(model))
    root=Path(__file__).resolve().parents[1]
    command=[sys.executable,str(root/"mochi_model"/"bootstrap.py"),"--setup-piper-session",
             "--skip-update","--skip-dependencies","--setup-console"]
    if locale=="it":command.extend(["--piper-locale","it"])
    env=_setup_environment()
    run=secrets.token_hex(12)
    background=getattr(server,"local_stop_event",None) is not None
    env.update(MOCHI_BRAIN="off",MOCHI_MODEL_PROVIDER="local",
               MOCHI_LOCAL_PORT=str(server.server_port),MOCHI_PIPER_SETUP_RUN=run,
               MOCHI_PIPER_RESTORE_LOCKED="1" if current["offline_locked"] else "0",
               MOCHI_PIPER_RESTORE_BACKGROUND="1" if background else "0")
    if local:
        env["MOCHI_PIPER_RESTORE_MODEL"]=model
    options={"creationflags":subprocess.CREATE_NEW_CONSOLE} if status["host_platform"]=="windows" else {"start_new_session":True,"stdin":subprocess.DEVNULL}
    child=_spawn_setup(command,cwd=root,env=env,close_fds=True,**options)
    if child.poll() is not None:
        raise OSError("The voice setup process failed to start.")
    server.ollama_setup_started=True  # shared one-setup-at-a-time guard
    return {"status":"piper_setup_started","run":run,"locale":locale,
            "message":"The separate Piper setup was launched. MOCHI will close this session; wait for voice verification and the new interface. Cloud keys are not carried across restart. Reopen the normal MOCHI shortcut if setup fails."}
