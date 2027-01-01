"""Owner-controlled model routing. Cloud answers never become ordinary chat turns."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
import urllib.error

from mochi.core import MAX_MEMORY_CONTENT_CHARS, MemoryStore
from mochi import retrieval
from . import brain, consent

HELP = """MOCHI's brain — offline by default
Brain status — current ordinary-chat route
Brain offline — use MOCHI's own model; cancel a pending cloud request
Brain native v1 — choose the validated bundled checkpoint
Brain native v2 — experimental candidate withheld from ordinary chat until independently evaluated
Brain models — inspect installed local Ollama models (loopback only)
Brain local MODEL — select an installed local Ollama model for this session
Brain cloud prepare MODEL: question — preview a single external consultation
Brain cloud send CODE — explicitly send only that question
Brain cancel — discard a pending cloud consultation or unsaved reference
Brain retain CODE — keep the displayed consultation as a local, unverified reference
Brain references — list saved reference IDs
Brain recall reference: topic — find relevant saved reference IDs offline
Brain reference ID — read the original question, answer and provenance
Brain forget reference ID — delete one saved reference

Start Ollama yourself for local models or the signed-in desktop cloud relay.
Local models need no API key. Settings > Connectors can optionally enable the
direct Ollama cloud API with a session-only key; it never changes normal chat.
A cloud reply is untrusted reference text,
not a command, approved lesson, fact, or permission. Only explicit retention
saves it in a separate local reference compartment; it never becomes proof. No conversation history, identity,
documents or saved memory are attached. External calls may use your allowance."""


# Retained consultations are deliberately not normal agent memories or model
# context. The existing local MemoryStore supplies atomic persistence and IDs;
# a separate compartment prevents reference text from becoming a live claim.
def _reference_store(application):
    runtime = application.runtime
    if runtime.consent_ledger is not None or runtime.require_operator_sessions:
        raise PermissionError("Consultation retention requires the ordinary local owner workflow.")
    runtime._assert_audit_healthy()
    return MemoryStore(runtime.memory.path.parent / "provider_references.json")


def _references(application, owner):
    return _reference_store(application).records_for_agent(owner)


def _payload(row):
    data = json.loads(row["content"])
    if (row["category"] != "provider_reference" or row["trust"] != "untrusted"
            or set(data) != {"model", "route", "question", "answer", "sha256"}):
        raise ValueError("Invalid saved consultation reference.")
    encoded = json.dumps({k: v for k, v in data.items() if k != "sha256"},
                         ensure_ascii=False, sort_keys=True)
    if data["sha256"] != hashlib.sha256(encoded.encode("utf-8")).hexdigest():
        raise ValueError("Saved consultation digest does not match.")
    return data


def _reference_command(application, owner, adapter, command):
    if match := re.fullmatch(r"brain retain ([a-f0-9]{12})", command, re.I):
        pending = getattr(adapter, "pending_reference", None)
        if adapter:
            adapter.pending_reference = None
        if not pending or pending[0] != match[1].lower() or pending[1] < time.monotonic():
            raise PermissionError("No matching displayed consultation. Request a new preview and answer.")
        store = _reference_store(application)
        payload = pending[2]
        rows = store.records_for_agent(owner)
        for row in rows:
            if _payload(row)["sha256"] == payload["sha256"]:
                return f"Already retained as {row['memory_id']}; repetition is not corroboration."
        if len(rows) >= 100:
            return "Reference compartment is full (100). Forget an old reference before retaining another."
        row = store.remember(json.dumps(payload, ensure_ascii=False, sort_keys=True),
                             category="provider_reference", agent_id=owner,
                             source="owner_retained_ollama_consultation", trust="untrusted")
        return (f"Retained locally as {row['memory_id']} (unverified AI reference, not a fact or lesson). "
                "Use Brain recall reference: topic offline, or Teach: question = answer after independent review.")
    if command.casefold() == "brain references":
        rows = _references(application, owner)
        listing = [f"{r['memory_id']} | {_payload(r)['model']} | {r['created_at']} | "
                   + " ".join(_payload(r)["question"].split())[:100] for r in reversed(rows[-20:])]
        return "Retained AI references (unverified):\n" + ("\n".join(listing) or "(none)")
    if match := re.fullmatch(r"brain recall reference:\s*(.{1,300})", command, re.I):
        terms = retrieval.words(match[1])
        found = []
        if terms:
            for row in _references(application, owner):
                data = _payload(row)
                overlap = terms & retrieval.words(data["question"] + " " + data["answer"])
                if overlap and len(overlap) / len(terms) >= .5:
                    found.append((len(overlap), row, data))
        found.sort(key=lambda item: (item[0], item[1]["created_at"]), reverse=True)
        lines = [f"{r['memory_id']} | {d['model']} | {r['created_at']} | "
                 + retrieval.preview(d["answer"], match[1], 240) for _, r, d in found[:5]]
        return ("Offline AI reference matches (unverified, not proof):\n" + "\n".join(lines)
                + "\nUse Brain reference ID for the complete record." if lines
                else "No matching retained AI reference. No external model contacted.")
    if match := re.fullmatch(r"brain (forget reference|reference) (mem-[a-f0-9]{12})", command, re.I):
        store = _reference_store(application)
        row = next((r for r in store.records_for_agent(owner) if r["memory_id"] == match[2].lower()), None)
        if not row:
            return "No such retained AI reference."
        if match[1].casefold() == "forget reference":
            store.forget(row["memory_id"], agent_id=owner)
            return "Retained reference removed from local recall."
        data = _payload(row)
        return (f"Unverified AI reference {row['memory_id']} | Ollama {data['route']} | "
                f"{data['model']} | retained {row['created_at']}\nSHA-256: {data['sha256']}\n"
                f"Original question:\n{data['question']}\nOriginal answer (untrusted text):\n{data['answer']}")
    return None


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
    reference = _reference_command(application, owner, adapter, command)
    if reference is not None:
        return reference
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
        adapter.pending_reference = None
        adapter.history = []
        application.model_info["model"] = f"MOCHI-native-{match[1]}"
        return f"Selected MOCHI native {match[1]}. " + brain.status(application, owner)
    if lower == "brain cancel":
        unsaved = bool(adapter and adapter.pending_reference)
        if adapter:
            adapter.pending_cloud = None
            adapter.pending_reference = None
        if unsaved:
            return "Unsaved consultation reference discarded. No new request sent."
        return "Pending cloud consultation discarded. Nothing sent."
    if lower == "brain models":
        if brain._native_only():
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
        adapter.pending_reference = None
        name, question = match[1], match[2]
        if consent.credential_disclosure(question):
            adapter.pending_cloud = None
            raise ValueError("Credential values cannot be sent in a cloud consultation.")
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
        destination = "Direct HTTPS: ollama.com" if route == "direct" else "Local Ollama cloud relay (requires sign-in; not checked)"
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
        except urllib.error.HTTPError as exc:
            if route=="direct":adapter._api_key_verified=False
            if exc.code==401:
                adapter._cloud_auth_issue="direct_key_required" if route=="direct" else "relay_signin_required"
                # Never expose provider error bodies, sign-in URLs or token
                # material. Do not retry; the consumed send code stays spent.
                guidance=("Direct cloud authorization was rejected. If already signed in to Ollama, create or replace a direct API key in your Ollama account; enter it in Brain or Settings > Connectors."
                          if route=="direct" else
                          "Ollama cloud relay requires sign-in. Open the installed Ollama app and sign in under Settings, or run ollama signin in your terminal. No SSH key belongs in MOCHI.")
                return guidance+" Open Cloud sign-in help in Brain or Settings > Connectors. Ordinary local chat needs no sign-in or key. Prepare a new preview before sending again."
            adapter._cloud_auth_issue=None
            return f"Cloud consultation did not return an answer (HTTP {exc.code}). Ordinary chat remains local."
        except (OSError, ValueError, KeyError, TypeError) as exc:
            if route=="direct":adapter._api_key_verified=False
            adapter._cloud_auth_issue=None
            return f"Cloud consultation did not return an answer ({type(exc).__name__}). Ordinary chat remains local."
        if route=="direct":adapter._api_key_verified=True
        adapter._cloud_auth_issue=None
        message = f"External consultation — {name} (untrusted reference)\n{answer}\n\nNot added to memory or lessons."
        # The exact displayed question and answer are the only possible
        # retention payload. No model-authored instruction can approve itself.
        if (application.runtime.consent_ledger is None and not application.runtime.require_operator_sessions
                and not consent.sensitive(question) and not consent.sensitive(answer)
                and answer.strip()):
            payload = {"model": name, "route": route, "question": question, "answer": answer}
            encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            payload["sha256"] = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
            if len(json.dumps(payload, ensure_ascii=False, sort_keys=True)) <= MAX_MEMORY_CONTENT_CHARS:
                token = secrets.token_hex(6)
                adapter.pending_reference = (token, time.monotonic() + 300, payload)
                message += f"\nTo retain this entire unverified reference locally (unencrypted in ordinary mode), type Brain retain {token} within five minutes. No automatic learning."
        return message
    return HELP
