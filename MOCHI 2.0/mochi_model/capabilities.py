"""One bounded, read-only capability snapshot for the local owner HUD.

States describe the evidence present now, not a permission grant:
ready = responding runtime or previous explicit success receipt (see scope);
available = prerequisites/route present, not exercised;
disabled = policy or owner selection blocks the route;
limited = restricted coverage or configured but unverified;
unavailable = negative local prerequisite/previous explicit check;
unknown = no usable evidence. Never run inference, fetch a provider, import a
voice engine, materialize a reference database, or write state to build this.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from . import brain, neural_voice, voice, ollama_install

SCHEMA = "mochi.capabilities/1"


def row(state, reason, action=None):
    return {"state":state,"reason":reason,"action":action}


def runtime_rows(application, owner):
    connected=application is not None and owner in getattr(application,"_adapters",{})
    adapter=brain._adapter(application,owner) if connected else None
    return {
        "command_runner": row("ready" if connected else "unknown",
            "Local command runner responded; individual commands are checked when used."
            if connected else "No connected local adapter was confirmed.","Refresh readiness"),
        "native_brain": row("available" if adapter is not None and callable(getattr(adapter.fallback,"generate",None)) else "unknown",
            "Native fallback is configured; inference was not tested."
            if adapter is not None and callable(getattr(adapter.fallback,"generate",None))
            else "Native fallback is not confirmed.","Brain status")
    }


def connector_rows(application, owner, config, setup=None):
    """Project the same read-only connector facts used by the existing controls."""
    result=runtime_rows(application,owner)
    if not isinstance(config,dict):
        result.update(local_ollama=row("unknown","Local model configuration unavailable.","Refresh connector status"),
                      cloud_api=row("unknown","Cloud key configuration unavailable.","Refresh connector status"))
    else:
        local=config.get("local_connection")
        if config.get("offline_locked") and not config.get("local_ollama_allowed"):
            result["local_ollama"]=row("disabled","Native-only offline lock.")
        elif local=="not_selected":
            result["local_ollama"]=row("disabled","No local model selected.","Use local Ollama")
        elif local=="invalid_selection":
            result["local_ollama"]=row("disabled","Cloud or invalid model cannot be selected for ordinary chat.","Use local Ollama")
        elif local=="reachable":
            result["local_ollama"]=row("ready","Installed model reachable at last check.","Check local connection")
        elif local=="setup_verified":
            result["local_ollama"]=row("ready","Starter answered setup smoke check.","Check local connection")
        elif local=="unreachable":
            result["local_ollama"]=row("unavailable","Selected model unavailable at last check.","Check local connection")
        else:
            result["local_ollama"]=row("unknown","Selected model has not been checked.","Check local connection")
        if config.get("offline_locked"):
            result["cloud_api"]=row("disabled","Cloud access disabled by offline lock.")
        elif not config.get("api_enabled"):
            result["cloud_api"]=row("disabled","Cloud key disabled.","Enable cloud API key")
        elif config.get("api_verified"):
            result["cloud_api"]=row("ready","Last authorized direct response succeeded.","Disable cloud API key")
        else:
            result["cloud_api"]=row("limited","Cloud key configured, not verified.","Disable cloud API key")
    if isinstance(setup,dict):
        result["ollama_setup"]=row("available" if setup.get("setup_supported") is True else "disabled",
            "Explicit setup supported in this launch mode; eligibility is checked when requested."
            if setup.get("setup_supported") is True else "Automatic Ollama setup not supported in this launch mode.",
            "Install Ollama")
        result["piper_setup"]=row("available" if setup.get("piper_setup_supported") is True else "disabled",
            "Explicit voice setup supported in this launch mode; eligibility is checked when requested."
            if setup.get("piper_setup_supported") is True else "Automatic voice setup not supported in this launch mode.",
            "Install Piper voice")
    else:
        result.update(ollama_setup=row("unknown","Ollama setup availability not confirmed."),
                      piper_setup=row("unknown","Voice setup availability not confirmed."))
    return result


def _voice_rows(data):
    try:
        value=neural_voice.status(neural_voice.directory_for(data))
    except (OSError,ValueError,TypeError,AttributeError,ImportError):
        value={}
    result={}
    for key,flag,ready,absent,action in (
        ("piper_en","piper_ready","English Piper files and dependencies present; preview to verify speech.","English Piper not set up.","Install Piper voice"),
        ("piper_it","piper_italian_ready","Italian Piper files and dependencies present; preview to verify speech.","Italian Piper not set up.","Install Italian Piper voice"),
        ("openvoice","ready","OpenVoice files and dependencies present; preview to verify speech.","OpenVoice not set up.","Voice settings"),
    ):
        state=value.get(flag) if isinstance(value,dict) else None
        result[key]=row("available" if state is True else "unavailable" if state is False else "unknown",
                        ready if state is True else absent if state is False else "Voice status unavailable.",
                        "Voice settings" if state is True else action)
    try:
        # No import of Vosk: its native runtime may not be loadable even when
        # a package spec and model directory exist. Say precisely that.
        installed=importlib.util.find_spec("vosk") is not None
        model=(data/"voice"/voice.NAME).is_dir()
        result["microphone"]=row("available" if installed and model else "unavailable",
            "English recognition prerequisites present; microphone and speech not tested." if installed and model
            else "English speech recognition prerequisites missing.","Talk to her" if installed and model else "Use the verified offline kit or explicit speech setup (MOCHI.bat --setup-speech).")
    except (OSError,ValueError,ImportError,AttributeError):
        result["microphone"]=row("unknown","Speech recognition prerequisites not confirmed.")
    result["original_voice"]=row("available","Built-in synthesizer route available; preview to verify audio.","Voice settings")
    return result


def snapshot(application, server, owner):
    """Fixed-size, current local snapshot; failure in one section is isolated."""
    try:config=brain.connector_status(application,owner)
    except (ValueError,AttributeError,TypeError):config=None
    try:setup=ollama_install.setup_status(server)
    except (OSError,ValueError,AttributeError,TypeError):setup=None
    entries=connector_rows(application,owner,config,setup)
    try:data=Path(application.runtime.registry_path).parent
    except (AttributeError,TypeError,ValueError):data=None
    if data is not None:
        entries.update(_voice_rows(data))
    else:
        entries.update({key:row("unknown","Voice status unavailable.") for key in
                        ("piper_en","piper_it","openvoice","microphone","original_voice")})
    entries["translation"]=row("limited",
        "Phrase and grammar coverage only; local-model drafts are unverified. Sumerian is lexical reference only.","Translation")
    entries["reference_library"]=row("available",
        "Local reference commands available; source integrity checked when opened.","Academy")
    entries["dictionary"]=row("available",
        "Offline dictionary route available; data checked on lookup.","Dictionary")
    entries["memory_tools"]=row("available",
        "Local memory and review commands available; permissions and storage checked on use.","Notes")
    if entries["command_runner"]["state"]!="ready":
        for key in ("translation","reference_library","dictionary","memory_tools"):
            entries[key]=row("unknown","Local command runner not confirmed.")
    return {"schema":SCHEMA,"offline_locked":brain._locked(),
            "background_shutdown_available":getattr(server,"local_stop_event",None) is not None,
            "capabilities":entries,
            "provider_turn_limits":config.get("provider_turn_limits") if isinstance(config,dict) else None}
