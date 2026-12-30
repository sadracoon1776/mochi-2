"""Owner-controlled model routing. Cloud answers never become ordinary chat turns."""
from __future__ import annotations

import re
import secrets
import time

from . import brain

HELP = """MOCHI's brain — offline by default
Brain status — current ordinary-chat route
Brain offline — use MOCHI's own model; cancel a pending cloud request
Brain native v1 — choose the validated bundled checkpoint
Brain native v2 — experimental candidate withheld from ordinary chat until independently evaluated
Brain models — inspect installed local Ollama models (loopback only)
Brain local MODEL — select an installed local Ollama model for this session
Brain cloud prepare MODEL: question — preview a single external consultation
Brain cloud send CODE — explicitly send only that question
Brain cancel — discard a pending cloud consultation

Start Ollama yourself for local models or the signed-in desktop cloud relay.
Local models need no API key. Settings > Connectors can optionally enable the
direct Ollama cloud API with a session-only key; it never changes normal chat.
A cloud reply is untrusted reference text,
not a command, lesson, memory, or permission. No conversation history, identity,
documents or saved memory are attached. External calls may use your allowance."""


def handle(application, owner, text):
    command = text.strip()
    if not re.match(r"^brain(?:\s|$)", command, re.I):
        return None
    if owner != "mochi-local":
        raise PermissionError("Only the local operator panel can select MOCHI's model.")
    lower = command.lower()
    if lower in {"brain", "brain help"}:
        return HELP
    adapter = brain._adapter(application, owner)
    if lower == "brain status":
        return brain.status(application, owner)
    if lower == "brain offline":
        return brain.select(application, owner)
    if lower == "brain native v2":
        return "Native v2 is an experimental checkpoint withheld from ordinary chat until a new candidate passes independent evaluation. Current brain unchanged."
    if match := re.fullmatch(r"brain native (v1)", lower):
        if adapter is None:
            raise ValueError("This agent does not have MOCHI's native adapter.")
        from pathlib import Path
        from .model.provider import LocalModelAdapter, ModelProviderError
        path = Path(__file__).resolve().parent / "build" / f"mochi_tiny_{match[1]}.pt"
        try:
            checkpoint = LocalModelAdapter(path)
        except (OSError, ValueError, RuntimeError, ModelProviderError) as error:
            raise ValueError(f"Could not load the selected native model. Current brain unchanged: {error}") from error
        # Load first, swap only when valid. The agent, identity and stores stay intact.
        adapter.fallback = checkpoint
        adapter.choice = ("tiny", None)
        adapter.pending_cloud = None
        adapter.history = []
        application.model_info["model"] = f"MOCHI-native-{match[1]}"
        return f"Selected MOCHI native {match[1]}. " + brain.status(application, owner)
    if lower == "brain cancel":
        if adapter:
            adapter.pending_cloud = None
        return "Pending cloud consultation discarded. Nothing sent."
    if lower == "brain models":
        if brain._locked():
            raise PermissionError("This instance was launched with the offline lock.")
        try:
            items = brain._call("/api/tags")["models"]
            names = [r["name"] for r in items if isinstance(r, dict) and isinstance(r.get("name"), str)
                     and brain.MODEL_NAME.fullmatch(r["name"]) and not brain._cloud_record(r)]
        except (OSError, KeyError, ValueError, TypeError) as exc:
            raise ValueError("Ollama is not answering on this computer.") from exc
        return "Installed local models:\n" + ("\n".join(names[:40]) or "(none)")
    if match := re.fullmatch(r"brain local (\S+)", command, re.I):
        return brain.select(application, owner, match[1])
    if match := re.fullmatch(r"brain cloud prepare (\S+):\s*(.+)", command, re.I | re.S):
        if brain._locked() or adapter is None:
            raise PermissionError("Cloud consultation is unavailable in this offline-locked instance.")
        name, question = match[1], match[2]
        route = "direct" if adapter._api_key else "relay"
        if not brain.MODEL_NAME.fullmatch(name):
            raise ValueError("Choose a valid model name.")
        if route == "relay" and not brain.cloud_name(name):
            raise ValueError("Choose an explicit Ollama cloud model with a :cloud tag, or enable the optional direct API in Settings.")
        if route == "direct":
            # Direct API uses cloud model names without the desktop relay suffix.
            name = name.removesuffix(":cloud")
            if not brain.MODEL_NAME.fullmatch(name):
                raise ValueError("Choose a valid direct API model name.")
            if adapter._api_key in question:
                raise ValueError("Do not include your API key in the question.")
        if len(question) > 4000:
            raise ValueError("Cloud question exceeds 4000 characters.")
        token = secrets.token_hex(6)
        adapter.pending_cloud = (token, time.monotonic() + 120, name, question, route)
        destination = "Direct HTTPS: ollama.com" if route == "direct" else "Signed-in local Ollama cloud relay"
        return (f"Cloud consultation PREVIEW (not sent)\nModel: {name}\nConnector: {destination}\n"
                f"Only this question will be sent:\n{question}\n\n"
                f"Type Brain cloud send {token} within two minutes to send, or Brain cancel. "
                "Do not send private information unless you want the external provider to receive it.")
    if match := re.fullmatch(r"brain cloud send ([a-f0-9]{12})", command, re.I):
        pending = adapter.pending_cloud if adapter else None
        if adapter:
            adapter.pending_cloud = None  # single use, even after failure
        if not pending or match[1].lower() != pending[0] or pending[1] < time.monotonic():
            raise PermissionError("No matching current cloud preview. Prepare a new one first.")
        if brain._locked():
            raise PermissionError("This instance was launched with the offline lock.")
        _, _, name, question, route = pending
        if route == "direct" and not adapter._api_key:
            raise PermissionError("The direct cloud API was disabled; prepare a new preview.")
        try:
            answer = brain.ask_cloud_once(name, question, route=route, api_key=adapter._api_key if route == "direct" else None)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return f"Cloud consultation did not return an answer ({type(exc).__name__}). Ordinary chat remains local."
        return f"External consultation — {name} (untrusted reference)\n{answer}\n\nNot added to memory or lessons."
    return HELP
