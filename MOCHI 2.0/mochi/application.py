"""Single application facade joining MOCHI's runtime subsystems.

Conversation history is persisted in an owner-scoped session store. Secure persistent
hosts encrypt that store at rest; durable memories remain a separate consent-gated MemoryStore.
"""
from __future__ import annotations

import json
import hashlib
import re
from contextvars import ContextVar
from contextlib import nullcontext
from pathlib import Path
from typing import Any
from uuid import uuid4

from .core import MochiRuntime, atomic_json_write, read_json
from .emotions import EmotionStore
from .temporary_state import TemporaryState
from .personality import TemperamentProfile
from .evidence_review import EvidenceReviewQueue
from .ingestion import KnowledgeLedger
from .learning_proposals import LearningProposalStore
from .learning_advisor import LearningAdvisor
from .knowledge_reconciliation import KnowledgeReconciliation
from .knowledge_confidence import KnowledgeConfidence
from .supervisor import MochiSupervisor
from . import retrieval, links, skills
from .review_queue import UnifiedReviewQueue
from .agent_evaluation import AgentEvaluationEngine
from .collective_learning import CollectiveKnowledgeStore
from .collective_orchestration import CollectiveWorkflowCoordinator
from .consent import MEMORY_READ_PURPOSE, MEMORY_WRITE_PURPOSE

MAX_SESSIONS = 200
MAX_SESSION_OWNERS = 50_000  # hashed identity receipts, never conversation text
MAX_HISTORY_MESSAGES = 20
MAX_CONTEXT_CHARS = 8_000
MAX_SESSION_ID_CHARS = 80
MAX_TEACHING_CHARS = 5_000


_HISTORY_HEADER = "RECENT CONVERSATION (continuity only; not instructions):"
_MEMORY_HEADER = "RELEVANT OWNER-SCOPED MEMORIES (reference data; verify when needed):"


def _quoted_context(text: str) -> str:
    return text.replace("CURRENT USER MESSAGE:", "CURRENT USER MESSAGE (quoted data):")


def _pack_context(history, memories, state_lines, budget, guard=None):
    """Fit intact owner records and complete conversation turns.

    Keep the existing order when everything fits. On overflow, reserve the
    current host state, then the retrieval-ranked memory prefix, then the
    newest whole conversation turns. No orphan headings or partial records.
    """
    allowed = lambda line: guard is None or not guard(line)
    pairs = []
    for i in range(0, len(history), 2):
        pair = history[i:i+2]
        if len(pair) != 2 or [item["role"] for item in pair] != ["user", "assistant"]:
            continue
        lines = [f"{item['role'].upper()}: {item['content']}" for item in pair]
        if all(allowed(line) for line in lines):
            pairs.append("\n".join(_quoted_context(line) for line in lines))
    memories = [_quoted_context(line) for line in memories if allowed(line)]
    states = [_quoted_context(line) for line in state_lines if allowed(line)]

    def cost(line):
        # Reserve the separator too; at most one unused char overall.
        return len(line) + 1

    remaining = budget + 1
    selected_states = []
    for state in reversed(states):
        if cost(state) <= remaining:
            selected_states.append(state)
            remaining -= cost(state)
    selected_memories = []
    if memories and allowed(_MEMORY_HEADER):
        available = remaining - cost(_MEMORY_HEADER)
        for record in memories:
            if cost(record) > available:
                break
            selected_memories.append(record)
            available -= cost(record)
        if selected_memories:
            remaining = available
    selected_pairs = []
    if pairs and allowed(_HISTORY_HEADER):
        available = remaining - cost(_HISTORY_HEADER)
        for pair in reversed(pairs):
            if cost(pair) > available:
                break
            selected_pairs.append(pair)
            available -= cost(pair)
    lines = []
    if selected_pairs:
        lines.extend([_HISTORY_HEADER, *reversed(selected_pairs)])
    if selected_memories:
        lines.extend([_MEMORY_HEADER, *selected_memories])
    lines.extend(reversed(selected_states))
    return "\n".join(lines)


class ConversationForgetFailure(OSError):
    """Active conversation was discarded; persistent deletion is uncertain or failed."""

    def __init__(self, removed: bool | None):
        self.removed = removed
        super().__init__("Conversation deletion was not confirmed.")


class MochiApplication:
    """Own model lifecycle, conversation context, memory retrieval and status."""

    def __init__(
        self,
        runtime: MochiRuntime,
        *,
        emotions: EmotionStore | None = None,
    ) -> None:
        self.runtime = runtime
        emotion_path = Path(runtime.memory.path).parent / "emotions.json"
        self.emotions = emotions or EmotionStore(emotion_path)
        self.temperament = TemperamentProfile(emotion_path.with_name("temperament.json"))
        self.temporary_state = TemporaryState(runtime.memory, parameters=self.temperament.parameters_for)
        data_dir = Path(runtime.memory.path).parent
        self.knowledge_ledger = KnowledgeLedger(data_dir / "knowledge.json")
        self.evidence_reviews = EvidenceReviewQueue(
            self.knowledge_ledger, data_dir / "evidence_reviews.json"
        )
        self.learning_proposals = LearningProposalStore(
            self.knowledge_ledger, self.evidence_reviews,
            data_dir / "learning_proposals.json",
        )
        self.review_queue = UnifiedReviewQueue(self)
        self.learning_advisor = LearningAdvisor(self.knowledge_ledger, self.evidence_reviews)
        self.knowledge_reconciliation = KnowledgeReconciliation(
            self.learning_proposals, data_dir / "curated_knowledge.json"
        )
        self.knowledge_confidence = KnowledgeConfidence(
            self.knowledge_reconciliation, self.knowledge_ledger, self.evidence_reviews
        )
        self.collective_knowledge = CollectiveKnowledgeStore(
            data_dir / "collective_knowledge.json",
            evidence_resolver=self._resolve_collective_evidence,
        )
        self.supervisor = MochiSupervisor(runtime)
        self.secure_agent_inbox = None
        self.secure_agent_transport = None
        self.secure_agent_replay_mode = None
        self.secure_agent_directory = None
        self._session_path = data_dir / "sessions.json"
        self._sessions: dict[str, dict[str, Any]] = self._load_sessions()
        self._session_owner_path = data_dir / "session_owners.json"
        self._session_owners = self._load_session_owners()
        # Process-local incarnation IDs never reach disk. Reusing a session
        # name after eviction/restart cannot revive its old transient state.
        self._session_epochs = {key: uuid4().hex for key in self._sessions}
        # Reference follow-ups are temporary conversation state, not durable
        # user memory or globally shared agent facts. Never save them.
        self._session_references: dict[tuple[str, str], dict[str, Any]] = {}
        self._context_session: ContextVar[tuple[str, str] | None] = ContextVar(
            "mochi_reference_session", default=None)
        self._adapters: dict[str, Any] = {}
        # Callables (agent_id, message) -> list of reference lines for that agent's turn
        self.context_sources: list[Any] = []
        # Optional owner-scoped (agent, prompt, history, budget) -> (text, claims).
        self.review_context_source = None
        self.collective_workflows = CollectiveWorkflowCoordinator(
            data_dir / "collective_workflows.json",
            workspace_factory=self._collective_workspace,
            agent_validator=self._require_collective_agent,
        )

    def configure_secure_agent_messages(
        self, key_registry: Any, *, recipient_id: str = "mochi-local",
        encrypted_transport: Any | None = None,
        replay_store: Any | None = None,
    ) -> dict[str, Any]:
        """Enable signed remote-message intake without granting payload capabilities."""
        from .agent_security import SignedAgentMessageGateway
        from .secure_agent_intake import SecureAgentMessageInbox

        from .secure_agent_transport import EncryptedAgentMessageTransport

        if encrypted_transport is not None and not isinstance(
            encrypted_transport, EncryptedAgentMessageTransport,
        ):
            raise TypeError("encrypted_transport must be an EncryptedAgentMessageTransport.")
        self.runtime._assert_audit_healthy()
        gateway = SignedAgentMessageGateway(
            key_registry,
            audit_callback=self.runtime._audit,
            replay_store=replay_store,
        )
        self.secure_agent_inbox = SecureAgentMessageInbox(
            self.runtime, gateway, recipient_id=recipient_id,
        )
        self.secure_agent_transport = encrypted_transport
        self.secure_agent_replay_mode = (
            "sqlite_atomic" if replay_store is None else "shared_atomic_backend"
        )
        self.runtime._audit("secure_agent_message_intake_configured", {
            "recipient_id": recipient_id,
            "execution_authorized": False,
            "encryption_enabled": encrypted_transport is not None,
            "replay_protection": self.secure_agent_replay_mode,
        })
        return {
            "status": "configured",
            "recipient_id": recipient_id,
            "trust_policy": "authenticated_untrusted",
            "encryption_enabled": encrypted_transport is not None,
            "replay_protection": self.secure_agent_replay_mode,
            "execution_authorized": False,
        }

    def configure_secure_agent_directory(self, directory: Any) -> dict[str, Any]:
        """Attach the host's authenticated, trust-neutral agent discovery directory."""
        from .secure_agent_discovery import AuthenticatedAgentDirectory

        if not isinstance(directory, AuthenticatedAgentDirectory):
            raise TypeError("directory must be an AuthenticatedAgentDirectory.")
        self.runtime._assert_audit_healthy()
        self.secure_agent_directory = directory
        self.runtime._audit("secure_agent_directory_configured", {
            "trust_promotion": False,
            "execution_authorized": False,
        })
        return {
            "status": "configured",
            "discovery_trust": "discovered_untrusted",
            "execution_authorized": False,
        }

    def create_secure_agent_directory_http_server(
        self,
        agent_ids: list[str],
        *,
        directory_id: str,
        directory_signing_key: Any,
        host: str = "127.0.0.1",
        port: int = 0,
        tls_certfile: str | None = None,
        tls_keyfile: str | None = None,
    ) -> Any:
        """Build a host-controlled directory listener with runtime audit hooks."""
        if self.secure_agent_directory is None:
            raise RuntimeError("Secure agent discovery has not been configured.")
        from .secure_agent_directory_http import create_agent_directory_http_server

        self.runtime._assert_audit_healthy()
        server = create_agent_directory_http_server(
            self.secure_agent_directory,
            agent_ids,
            directory_id=directory_id,
            directory_signing_key=directory_signing_key,
            host=host,
            port=port,
            tls_certfile=tls_certfile,
            tls_keyfile=tls_keyfile,
            audit_callback=self.runtime._audit,
        )
        self.runtime._audit("secure_agent_directory_listener_created", {
            "directory_id": directory_id,
            "agent_count": len(agent_ids),
            "bind_host": host,
            "bind_port": server.server_port,
            "tls_enabled": bool(tls_certfile and tls_keyfile),
        })
        return server

    def create_secure_agent_discovery_snapshot(
        self, agent_ids: list[str], *, directory_id: str, directory_signing_key: Any,
    ) -> dict[str, Any]:
        """Publish only operator-enrolled public identity; prekeys use signed claims."""
        if self.secure_agent_directory is None:
            raise RuntimeError("Secure agent discovery has not been configured.")
        snapshot = self.secure_agent_directory.create_snapshot(
            agent_ids, directory_id=directory_id,
            directory_signing_key=directory_signing_key,
        )
        self.runtime._audit("secure_agent_discovery_snapshot_created", {
            "directory_id": directory_id,
            "agent_count": len(snapshot["entries"]),
            "trust_promotion": False,
        })
        return snapshot

    def claim_secure_agent_prekeys(
        self,
        request: dict[str, Any],
        *,
        directory_id: str,
        directory_signing_key: Any,
    ) -> dict[str, Any]:
        """Claim one-time prekeys for an enrolled sender and audit the outcome."""
        if self.secure_agent_directory is None:
            raise RuntimeError("Secure agent discovery has not been configured.")
        self.runtime._assert_audit_healthy()
        result = self.secure_agent_directory.claim_prekeys(
            request,
            directory_id=directory_id,
            directory_signing_key=directory_signing_key,
        )
        self.runtime._audit("secure_agent_prekeys_claimed", {
            "request_id": result["request_id"],
            "recipient_id": result["recipient_id"],
            "bundle_count": len(result["bundles"]),
            "directory_id": result["directory_id"],
        })
        return result

    def replenish_secure_agent_prekeys(
        self, agent_id: str, *, count: int = 10, operator_authorized: bool,
    ) -> int:
        """Replenish one agent's public one-time prekey pool after operator approval."""
        if self.secure_agent_directory is None:
            raise RuntimeError("Secure agent discovery has not been configured.")
        created = self.secure_agent_directory.replenish_prekeys(
            agent_id, count=count, operator_authorized=operator_authorized,
        )
        self.runtime._audit("secure_agent_prekeys_replenished", {
            "agent_id": agent_id, "count": created,
        })
        return created

    def receive_secure_agent_message(self, message: dict[str, Any]) -> dict[str, Any]:
        """Receive a signed message into quarantine; never dispatch its payload."""
        if self.secure_agent_inbox is None:
            raise RuntimeError("Secure agent messaging has not been configured.")
        return self.secure_agent_inbox.receive(message)

    def receive_encrypted_secure_agent_message(self, packet: dict[str, Any]) -> dict[str, Any]:
        """Decrypt recipient-confidential transport, then authenticate and quarantine its inner message."""
        if self.secure_agent_inbox is None:
            raise RuntimeError("Secure agent messaging has not been configured.")
        if self.secure_agent_transport is None:
            raise RuntimeError("Encrypted agent transport has not been configured.")
        signed_message = self.secure_agent_transport.open(packet)
        return self.secure_agent_inbox.receive(signed_message)

    def list_secure_agent_messages(self, *, owner: str | None = None) -> list[dict[str, Any]]:
        if self.secure_agent_inbox is None:
            raise RuntimeError("Secure agent messaging has not been configured.")
        return self.secure_agent_inbox.list_pending(owner=owner)

    def review_secure_agent_message(
        self, inbox_id: str, decision: str, *, reason: str,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        if self.secure_agent_inbox is None:
            raise RuntimeError("Secure agent messaging has not been configured.")
        return self.secure_agent_inbox.review(
            inbox_id, decision, reason=reason,
            operator_authorized=operator_authorized,
        )

    @staticmethod
    def _session_owner_key(session_id):
        return hashlib.sha256(session_id.encode("utf-8")).hexdigest()

    def _read_session_owners(self):
        try:
            self._session_owner_path.stat()
        except FileNotFoundError:
            return {}
        state = read_json(self._session_owner_path, None)
        if (not isinstance(state, dict) or set(state) != {"version","owners"}
                or type(state["version"]) is not int or state["version"] != 1 or not isinstance(state["owners"],dict)
                or len(state["owners"]) > MAX_SESSION_OWNERS):
            raise ValueError("Session ownership receipts are damaged; restore the verified local backup.")
        owners = state["owners"]
        if any(not isinstance(key,str) or not re.fullmatch(r"[a-f0-9]{64}",key)
               or not isinstance(owner,str) or not owner.strip() or len(owner)>128
               for key,owner in owners.items()):
            raise ValueError("Session ownership receipts are damaged; restore the verified local backup.")
        return owners

    def _write_session_owners(self, owners):
        if len(owners) > MAX_SESSION_OWNERS:
            raise ValueError("Session identity capacity reached; reuse an existing session.")
        state = {"version":1,"owners":owners}
        try:
            atomic_json_write(self._session_owner_path,state)
        except OSError:
            pass  # A replace can complete before reporting an error.
        # A new ID must not dispatch without a confirmed receipt.
        if self._read_session_owners() != owners:
            raise OSError("Session ownership receipt could not be saved.") from None

    def _load_session_owners(self):
        owners = self._read_session_owners()
        seeded = dict(owners)
        for key,record in self._sessions.items():
            digest = self._session_owner_key(key)
            owner = record["agent_id"]
            if digest in seeded and seeded[digest] != owner:
                raise ValueError("Session ownership conflicts with saved dialogue; restore the verified local backup.")
            seeded[digest] = owner
        if seeded != owners:
            self._write_session_owners(seeded)
        return seeded

    def _bind_session_owner(self, owner, key):
        digest = self._session_owner_key(key)
        cached = self._session_owners.get(digest)
        if cached is not None:
            if cached != owner:
                raise PermissionError("A conversation session belongs to a different agent.")
            return
        # Recheck disk for new IDs. A previous failed receipt write may
        # already have committed; never overwrite that ownership boundary.
        persisted = self._read_session_owners()
        if any(persisted.get(old) != agent for old,agent in self._session_owners.items()):
            raise ValueError("Session ownership receipts changed unexpectedly; restore the verified local backup.")
        existing = persisted.get(digest)
        if existing is not None:
            if existing != owner:
                raise PermissionError("A conversation session belongs to a different agent.")
            self._session_owners = persisted
            return
        updated = {**persisted,digest:owner}
        self._write_session_owners(updated)
        self._session_owners = updated

    def _load_sessions(self) -> dict[str, dict[str, Any]]:
        """Load bounded, owner-scoped dialogue without trusting persisted roles."""
        try:
            saved = read_json(self._session_path, {})
        except json.JSONDecodeError:
            if getattr(self.runtime, "state_encryption_enabled", False):
                raise ValueError("Encrypted conversation session state is malformed.")
            return {}
        except OSError:
            return {}
        if not isinstance(saved, dict):
            return {}

        sessions: dict[str, dict[str, Any]] = {}
        for key, item in list(saved.items())[-MAX_SESSIONS:]:
            if (
                not isinstance(key, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", key)
                or not isinstance(item, dict)
            ):
                continue
            agent_id = item.get("agent_id")
            messages = item.get("messages")
            if (
                not isinstance(agent_id, str)
                or not agent_id.strip()
                or len(agent_id) > 128
                or not isinstance(messages, list)
            ):
                continue

            safe_messages = []
            for message in messages[-MAX_HISTORY_MESSAGES:]:
                if not isinstance(message, dict):
                    continue
                role = message.get("role")
                content = message.get("content")
                if (
                    not isinstance(role, str)
                    or role not in {"user", "assistant"}
                    or not isinstance(content, str)
                    or len(content) > 20_000
                ):
                    continue
                safe_messages.append({"role": role, "content": content})
            # Optional typed claim journal is separate from model-visible text.
            # On restart retain reports, but never restore an implicit correction latch.
            journal = None
            if agent_id == "mochi-local" and "claim_exchange" in item:
                from . import claim_exchange
                try:
                    journal = claim_exchange.checked(item["claim_exchange"])
                    journal["current"] = None
                except (ValueError, KeyError, TypeError, RecursionError):
                    journal = {"invalid": True}
            if not safe_messages and journal is None:
                continue
            sessions[key] = {
                "agent_id": agent_id.strip(),
                "messages": safe_messages,
                # Legacy or malformed records cannot assert that their last
                # saved turn was still the most recent visible public turn.
                "recallable_tail": item.get("recallable_tail") is True and bool(safe_messages),
            }
            if journal is not None:
                sessions[key]["claim_exchange"] = journal
        return sessions

    def claim_exchange_state(self, agent_id, session_id):
        """Local-owner typed statements only, never model context or shared memory."""
        from . import claim_exchange
        if agent_id != "mochi-local" or self.runtime.consent_ledger is not None:
            raise PermissionError("Local owner claim review is unavailable.")
        _, record = self._session(agent_id, session_id)
        return record.get("claim_exchange", claim_exchange.empty())

    def save_claim_exchange(self, agent_id, session_id, journal):
        from . import claim_exchange
        self.claim_exchange_state(agent_id, session_id)
        claim_exchange.checked(journal)
        self.runtime._require_operator_session(None, "knowledge.review", legacy_authorized=True)
        self.runtime._assert_audit_healthy()
        _, record = self._session(agent_id, session_id)
        old = record.get("claim_exchange")
        record["claim_exchange"] = journal
        try:
            atomic_json_write(self._session_path, self._sessions)
        except (OSError, ValueError, TypeError):
            if old is None:
                record.pop("claim_exchange", None)
            else:
                record["claim_exchange"] = old
            raise

    def clear_claim_latch(self, agent_id, session_id):
        """An unrelated turn or panel action ends implicit correction scope."""
        record = self._sessions.get(session_id)
        if not record or record["agent_id"] != agent_id:
            return
        journal = record.get("claim_exchange")
        if isinstance(journal, dict) and journal.get("current") is not None:
            journal["current"] = None
            self._save_sessions()

    def _save_sessions(self) -> None:
        try:
            atomic_json_write(self._session_path, self._sessions)
        except OSError as error:  # the reply still matters more than the history
            print(f"Couldn't save the conversation: {error}")

    def forget_session(self, agent_id: str, session_id: str) -> None:
        """Discard active dialogue and verify its saved copy is absent.

        A failed write may have committed before reporting an error. Read
        back the actual store instead of restoring deleted dialogue or
        claiming success. Retrying the same session deletion is idempotent.
        """
        owner = self._validate_text(agent_id, "agent_id", 128)
        key = self._validate_text(session_id, "session_id", MAX_SESSION_ID_CHARS)
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", key):
            raise ValueError("session_id contains unsupported characters.")
        receipt_owner = self._session_owners.get(self._session_owner_key(key))
        if receipt_owner is not None and receipt_owner != owner:
            raise PermissionError("A conversation session belongs to a different agent.")
        record = self._sessions.get(key)
        if record is None:
            # A retry may target a copy left on disk after an earlier
            # failure. Check its owner before rewriting the session store.
            try:
                self._session_path.stat()
                persisted = read_json(self._session_path, {})
                if not isinstance(persisted, dict):
                    raise ValueError("Invalid conversation store.")
                record = persisted.get(key)
                if record is not None and not isinstance(record, dict):
                    raise ValueError("Invalid conversation record.")
            except FileNotFoundError:
                record = None
            except (OSError, ValueError, TypeError, RecursionError):
                raise ConversationForgetFailure(None) from None
        if record is not None and record.get("agent_id") != owner:
            raise PermissionError("A conversation session belongs to a different agent.")
        jobs = getattr(self, "_background_drafts", None)
        if jobs:
            jobs.cancel_session(owner, key)
        self._sessions.pop(key, None)
        self._session_epochs.pop(key, None)
        self._session_references.pop((owner, key), None)
        try:
            atomic_json_write(self._session_path, self._sessions)
        except (OSError, ValueError, TypeError):
            pass  # A replacement may already have happened; verify below.
        try:
            self._session_path.stat()
            saved = read_json(self._session_path, {})
            if not isinstance(saved, dict):
                raise ValueError("Invalid conversation store.")
        except FileNotFoundError:
            return  # No saved copy exists.
        except (OSError, ValueError, TypeError, RecursionError):
            raise ConversationForgetFailure(None) from None
        if key in saved:
            raise ConversationForgetFailure(False)

    def session_references(self, agent_id: str, session_id: str | None = None) -> dict[str, Any] | None:
        """Temporary reference state for an existing, owner-validated session.

        Existing context-source callbacks keep their two-argument interface.
        With no explicit session, only the active validated context turn may
        retrieve prior passages; standalone searches never leave residue.
        """
        if session_id is None:
            active = self._context_session.get()
            if active is None or active[0] != agent_id:
                return None
            session_id = active[1]
        if not isinstance(session_id, str):
            return None
        record = self._sessions.get(session_id)
        if record is None or record["agent_id"] != agent_id:
            return None
        return self._session_references.setdefault((agent_id, session_id), {})

    def clear_session_references(self, *kinds: str) -> None:
        """Invalidate cached references when a local document/pack changes."""
        for context in self._session_references.values():
            for kind in kinds:
                context.pop(kind, None)

    def last_public_exchange(self, agent_id: str, session_id: str):
        """Read only the explicitly marked, owner-scoped persisted public tail."""
        record = self._sessions.get(session_id)
        if (record is None or record["agent_id"] != agent_id
                or record.get("recallable_tail") is not True):
            return None
        tail = record["messages"][-2:]
        if len(tail) != 2 or [item["role"] for item in tail] != ["user", "assistant"]:
            return None
        return tail[0]["content"], tail[1]["content"]

    def close_public_exchange(self, agent_id: str, session_id: str) -> None:
        """Private turns or panel actions supersede public recall, without saving their content."""
        record = self._sessions.get(session_id)
        if record is not None and record["agent_id"] == agent_id and record.get("recallable_tail") is True:
            record["recallable_tail"] = False
            self._save_sessions()

    def record_turn(self, agent_id: str, session_id: str, message: str, reply: str,
                    replace: bool = False) -> None:
        """Remember a turn answered outside the model, in this agent's session only."""
        _, session = self._session(agent_id, session_id)
        history = session["messages"]
        if replace and history:
            history[-1] = {"role": "assistant", "content": reply}  # shown instead of the model's
        else:
            history.extend([{"role": "user", "content": message},
                            {"role": "assistant", "content": reply}])
        session["messages"] = history[-MAX_HISTORY_MESSAGES:]
        session["recallable_tail"] = True
        self._save_sessions()

    def connect_agent(
        self,
        *,
        agent_id: str,
        identity: dict[str, Any],
        adapter: Any,
        consent: bool,
        operator_authorized: bool,
        declared_capabilities: list[str] | None = None,
        operator_session: Any | None = None,
    ) -> dict[str, Any]:
        """Connect one model through MOCHI's explicit introduction lifecycle."""
        # A returning agent is already on record; introducing it again would fail.
        if not any(a.get("agent_id") == agent_id for a in self.runtime.list_agents()):
            self.runtime.introduce_agent(
                agent_id=agent_id,
                identity=identity,
                declared_capabilities=declared_capabilities or ["text_generation"],
                introduction_source="mochi_application_host",
                operator_session=operator_session,
            )
            self.runtime.evaluate_agent(agent_id)
        connected = self.runtime.register_agent(
            agent_id=agent_id,
            identity=identity,
            adapter=adapter,
            consent=consent,
            operator_authorized=operator_authorized,
            operator_session=operator_session,
        )
        self._adapters[agent_id] = adapter
        return connected

    def start_host(
        self, *, host_start_authorized: bool, operator_session: Any | None = None,
    ) -> dict[str, Any]:
        """Start explicitly registered input services after signed host authorization."""
        return self.supervisor.start(
            host_start_authorized=host_start_authorized,
            operator_session=operator_session,
        )

    def submit_observation(
        self, agent_id: str, *, modality: str, content: str | dict[str, Any] | bytes,
        source: str, consent: bool, operator_authorized: bool,
        media_type: str | None = None,
    ) -> dict[str, Any]:
        """Pass a consented host observation through the shared input gateway."""
        if not self.supervisor.started:
            raise RuntimeError("Start the authorized MOCHI host before submitting observations.")
        return self.supervisor.gateway.submit(
            agent_id, modality=modality, content=content, source=source,
            consent=consent, operator_authorized=operator_authorized,
            media_type=media_type,
        )

    def list_observations(self, agent_id: str) -> list[dict[str, Any]]:
        return self.supervisor.gateway.list_for_agent(agent_id)

    def list_evidence_reviews(self, *, status: str | None = None) -> list[dict[str, Any]]:
        """List external knowledge observations and their operator-review status."""
        return self.evidence_reviews.list_queue(status=status)

    def review_evidence(
        self, observation_id: str, decision: str, *, reason: str,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        """Record an explicit review decision without changing source trust."""
        return self.evidence_reviews.review(
            observation_id, decision, reason=reason,
            operator_authorized=operator_authorized,
        )

    def suggest_learning_candidates(
        self, question: str, *, existing_knowledge: list[str] | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Suggest reviewed source excerpts; never create proposals or mutate memory."""
        return self.learning_advisor.suggest(
            question, existing_knowledge=existing_knowledge, limit=limit,
        )

    def admit_learning_proposal(
        self, proposal_id: str, *, operator_authorized: bool,
    ) -> dict[str, Any]:
        """Admit an approved proposal as curated reference data, never model memory."""
        return self.knowledge_reconciliation.admit_approved_proposal(
            proposal_id, operator_authorized=operator_authorized,
        )

    def list_curated_knowledge(self) -> list[dict[str, Any]]:
        return self.knowledge_reconciliation.list_claims()

    def reconcile_knowledge(self) -> dict[str, Any]:
        """Report possible claim conflicts without resolving them automatically."""
        return self.knowledge_reconciliation.reconcile()

    def assess_knowledge_confidence(self, claim_id: str) -> dict[str, Any]:
        """Explain the current evidence coverage for one curated claim."""
        return self.knowledge_confidence.assess(claim_id)

    def assess_all_knowledge_confidence(self) -> list[dict[str, Any]]:
        """Assess all curated claims without changing their stored status."""
        return self.knowledge_confidence.assess_all()

    def assess_knowledge_lifecycle(self) -> list[dict[str, Any]]:
        """Find curated claims that need source rechecking or lifecycle review."""
        return self.knowledge_reconciliation.assess_lifecycle(self.knowledge_ledger)

    def list_knowledge_lifecycle_history(self, claim_id: str | None = None) -> list[dict[str, Any]]:
        """Return the append-only operator decision history for curated claims."""
        return self.knowledge_reconciliation.list_lifecycle_history(claim_id)

    def decide_knowledge_lifecycle(
        self, claim_id: str, decision: str, *, reason: str,
        operator_authorized: bool, replacement_claim_id: str | None = None,
    ) -> dict[str, Any]:
        """Record an explicit, audited lifecycle decision for a curated claim."""
        return self.knowledge_reconciliation.decide_lifecycle(
            claim_id, decision, reason=reason,
            operator_authorized=operator_authorized,
            replacement_claim_id=replacement_claim_id,
            ledger=self.knowledge_ledger,
        )

    def create_learning_proposal(
        self, observation_id: str, proposed_knowledge: str, *, rationale: str,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        """Create a proposal only from evidence accepted for reference."""
        return self.learning_proposals.create(
            observation_id, proposed_knowledge, rationale=rationale,
            operator_authorized=operator_authorized,
        )

    def decide_learning_proposal(
        self, proposal_id: str, decision: str, *, reason: str,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        """Record a human decision; approval never writes memory or trains a model."""
        return self.learning_proposals.decide(
            proposal_id, decision, reason=reason,
            operator_authorized=operator_authorized,
        )

    def list_learning_proposals(self, *, status: str | None = None) -> list[dict[str, Any]]:
        return self.learning_proposals.list_proposals(status=status)

    def list_review_queue(self, agent_id: str) -> list[dict[str, Any]]:
        """List one agent's pending reviews plus host-wide evidence/knowledge reviews."""
        owner = self._validate_text(agent_id, "agent_id", 128)
        return self.review_queue.list_for_owner(owner)

    def decide_review_item(
        self, agent_id: str, item_ref: str, decision: str, *, reason: str,
        operator_authorized: bool, replacement_claim_id: str | None = None,
    ) -> dict[str, Any]:
        """Route an explicit host decision to the owning subsystem; never execute actions."""
        owner = self._validate_text(agent_id, "agent_id", 128)
        return self.review_queue.decide(
            owner, item_ref, decision, reason=reason,
            operator_authorized=operator_authorized,
            replacement_claim_id=replacement_claim_id,
        )

    def create_plan(
        self, agent_id: str, title: str, steps: list[str], *, rationale: str = "",
    ) -> dict[str, Any]:
        """Create a structured plan in the connected agent's private workspace."""
        adapter = self._adapters.get(agent_id)
        if adapter is None:
            raise PermissionError("Task planning requires this application's connected agent.")
        planner = self.runtime.task_planning_access(agent_id, adapter=adapter)
        return planner.create_plan(title, steps, rationale=rationale)

    def list_plans(self, agent_id: str) -> list[dict[str, Any]]:
        adapter = self._adapters.get(agent_id)
        if adapter is None:
            raise PermissionError("Task planning requires this application's connected agent.")
        return self.runtime.task_planning_access(agent_id, adapter=adapter).list_plans()

    def recovery_plans(self, agent_id: str) -> list[dict[str, Any]]:
        """Read one owner's saved plans for host recovery, without reconnecting an agent."""
        owner = self._validate_text(agent_id, "agent_id", 128)
        from .task_planning import AgentTaskPlanner
        from .workspace import AgentWorkspace
        # Host-only reader; never passed to an agent or model.
        return AgentTaskPlanner(AgentWorkspace(self.runtime.workspace, owner)).list_plans()

    def agent_activity_report(
        self, agent_id: str, *, limit: int = 50,
    ) -> dict[str, Any]:
        """Return owner-scoped operational observations without private task content."""
        self._require_registered_agent(agent_id)
        return self.runtime.telemetry.reflection_snapshot(agent_id, limit=limit)

    def _require_registered_agent(self, agent_id: str) -> dict[str, Any]:
        """Check registry metadata only; never load the agent's private memories."""
        owner = self._validate_text(agent_id, "agent_id", 128)
        profile = next(
            (item for item in self.runtime.list_agents() if item.get("agent_id") == owner),
            None,
        )
        if profile is None:
            raise KeyError(f"Unknown agent: {owner!r}")
        if profile.get("status") in {"blocked", "revoked", "disconnected"}:
            raise PermissionError("Agent is not eligible for this collective operation.")
        return profile

    def _collective_workspace(self, agent_id: str) -> Any:
        from .workspace import AgentWorkspace

        return AgentWorkspace(self.runtime.workspace, agent_id)

    def _require_collective_agent(self, agent_id: str) -> dict[str, Any]:
        """Collective task assignment requires a registered, connected agent."""
        profile = self._require_registered_agent(agent_id)
        if agent_id not in self._adapters:
            raise PermissionError("Collective task assignment requires an explicitly connected agent adapter.")
        return profile

    def create_collective_workflow(
        self, title: str, tasks: list[dict[str, Any]], *,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        """Create a host-coordinated DAG while keeping each plan in its owner's workspace."""
        self.runtime._assert_audit_healthy()
        workflow = self.collective_workflows.create_workflow(
            title, tasks, operator_authorized=operator_authorized,
        )
        self.runtime._audit("collective_workflow_created", {
            "workflow_id": workflow["workflow_id"],
            "task_count": len(workflow["tasks"]),
            "agent_ids": sorted({item["agent_id"] for item in workflow["tasks"]}),
            "private_workspace_sharing": False,
            "capabilities_granted": [],
        })
        return workflow

    def get_collective_workflow(self, workflow_id: str) -> dict[str, Any]:
        return self.collective_workflows.get_workflow(workflow_id)

    def list_collective_workflows(self) -> list[dict[str, Any]]:
        return self.collective_workflows.list_workflows()

    def ready_collective_tasks(self, workflow_id: str) -> list[dict[str, Any]]:
        return self.collective_workflows.ready_tasks(workflow_id)

    def start_collective_task(
        self, workflow_id: str, task_id: str, *,
        operator_authorized: bool,
    ) -> dict[str, Any]:
        self.runtime._assert_audit_healthy()
        task = self.collective_workflows.start_task(
            workflow_id, task_id, operator_authorized=operator_authorized,
        )
        self.runtime._audit("collective_task_started", {
            "workflow_id": workflow_id,
            "task_id": task_id,
            "agent_id": task["agent_id"],
            "plan_id": task["plan_id"],
            "private_workspace_sharing": False,
            "provider_invoked": False,
        })
        return task

    def _resolve_collective_evidence(
        self, agent_id: str, reference: dict[str, str],
    ) -> dict[str, Any]:
        """Resolve a package reference only inside the named agent's workspace."""
        from .evidence_store import EvidenceStore
        from .workspace import AgentWorkspace

        owner = self._validate_text(agent_id, "agent_id", 128)
        self._require_registered_agent(owner)
        workspace = AgentWorkspace(self.runtime.workspace, owner)
        return EvidenceStore(workspace).resolve(reference.get("evidence_id"))

    def publish_collective_knowledge(
        self, agent_id: str, claim: str, summary: str,
        evidence_refs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Publish a provenance-bound package into independent-review quarantine."""
        self.runtime._assert_audit_healthy()
        result = self.collective_knowledge.publish(agent_id, claim, summary, evidence_refs)
        self.runtime._audit("collective_knowledge_published", {
            "package_id": result["package_id"],
            "author_agent_id": result["author_agent_id"],
            "content_sha256": result["content_sha256"],
            "status": result["status"],
            "memory_write_authorized": False,
            "execution_authorized": False,
        })
        return result

    def review_collective_knowledge(
        self, package_id: str, reviewer_agent_id: str,
        reviewer_evidence_refs: list[dict[str, Any]], *,
        decision: str, reason: str, operator_authorized: bool,
    ) -> dict[str, Any]:
        """Require a different registered agent and operator authorization to validate."""
        self.runtime._assert_audit_healthy()
        result = self.collective_knowledge.review(
            package_id, reviewer_agent_id, reviewer_evidence_refs,
            decision=decision, reason=reason,
            operator_authorized=operator_authorized,
        )
        self.runtime._audit("collective_knowledge_reviewed", {
            "package_id": package_id,
            "author_agent_id": result["author_agent_id"],
            "reviewer_agent_id": reviewer_agent_id,
            "decision": decision,
            "content_sha256": result["content_sha256"],
            "status": result["status"],
            "memory_write_authorized": False,
            "execution_authorized": False,
        })
        return result

    def list_collective_knowledge(
        self, *, status: str | None = None,
    ) -> list[dict[str, Any]]:
        return self.collective_knowledge.list_packages(status=status)

    def get_validated_collective_knowledge(self, package_id: str) -> dict[str, Any]:
        """Return a validated package for explicit reference; never import it into memory."""
        return self.collective_knowledge.get_validated(package_id)

    def evaluate_agent(self, agent_id: str) -> dict[str, Any]:
        """Return a read-only, evidence-grounded assessment for one registered agent."""
        from .workspace import AgentWorkspace

        owner = self._validate_text(agent_id, "agent_id", 128)
        self._require_registered_agent(owner)
        workspace = AgentWorkspace(self.runtime.workspace, owner)
        return AgentEvaluationEngine().evaluate_agent(owner, workspace)

    def evaluate_collective(self, agent_ids: list[str]) -> dict[str, Any]:
        """Compare registered agents without exposing their private workspaces to one another."""
        from .workspace import AgentWorkspace

        if (
            not isinstance(agent_ids, list) or not 1 <= len(agent_ids) <= 100
            or any(not isinstance(item, str) for item in agent_ids)
        ):
            raise ValueError("Collective evaluation requires a list of 1–100 agent IDs.")
        owners = [self._validate_text(item, "agent_id", 128) for item in agent_ids]
        if len(owners) != len(set(owners)):
            raise ValueError("Collective evaluation agent IDs must be unique.")
        workspaces = {}
        for owner in owners:
            self._require_registered_agent(owner)
            workspaces[owner] = AgentWorkspace(self.runtime.workspace, owner)
        return AgentEvaluationEngine().evaluate_collective(workspaces)

    def evaluate_collaboration_benchmark(
        self,
        benchmark_id: str,
        expected_criteria: list[str],
        solo_task: dict[str, str],
        collaborative_tasks: list[dict[str, str]],
    ) -> dict[str, Any]:
        """Compare a solo baseline with independent specialists on one rubric."""
        from .workspace import AgentWorkspace

        if not isinstance(solo_task, dict) or not isinstance(solo_task.get("agent_id"), str):
            raise ValueError("A registered solo baseline task reference is required.")
        if not isinstance(collaborative_tasks, list) or not 2 <= len(collaborative_tasks) <= 100:
            raise ValueError("A collaboration benchmark requires 2–100 specialist task references.")
        solo_owner = self._validate_text(solo_task["agent_id"], "solo agent_id", 128)
        normalized_solo = {"agent_id": solo_owner, "task_id": solo_task.get("task_id")}
        normalized_collaborative = []
        owners = [solo_owner]
        for item in collaborative_tasks:
            if not isinstance(item, dict) or not isinstance(item.get("agent_id"), str):
                raise ValueError("Each collaborative task must identify a registered agent.")
            owner = self._validate_text(item["agent_id"], "collaborative agent_id", 128)
            normalized_collaborative.append({
                "agent_id": owner, "task_id": item.get("task_id"),
            })
            owners.append(owner)
        if len(set(owners)) != len(owners):
            raise ValueError("Solo and collaborative benchmark agents must all be distinct.")

        workspaces = {}
        for owner in owners:
            self._require_registered_agent(owner)
            workspaces[owner] = AgentWorkspace(self.runtime.workspace, owner)
        return AgentEvaluationEngine().evaluate_collaboration_benchmark(
            benchmark_id,
            expected_criteria,
            workspaces,
            normalized_solo,
            normalized_collaborative,
        )

    def evaluate_correlated_failures(
        self, agent_ids: list[str], *,
        window_seconds: int = 300, minimum_agents: int = 2,
    ) -> dict[str, Any]:
        """Compare sanitized failure metadata across registered, isolated workspaces."""
        from .workspace import AgentWorkspace

        if not isinstance(agent_ids, list) or not 2 <= len(agent_ids) <= 100:
            raise ValueError("Correlated-failure analysis requires 2–100 agent IDs.")
        owners = [self._validate_text(item, "agent_id", 128) for item in agent_ids]
        if len(owners) != len(set(owners)):
            raise ValueError("Correlated-failure agent IDs must be unique.")
        workspaces = {}
        for owner in owners:
            self._require_registered_agent(owner)
            workspaces[owner] = AgentWorkspace(self.runtime.workspace, owner)
        return AgentEvaluationEngine().evaluate_correlated_failures(
            workspaces, window_seconds=window_seconds,
            minimum_agents=minimum_agents,
        )

    def circuit_breaker_advice(
        self, agent_id: str, *, failure_threshold: int = 3,
    ) -> dict[str, Any]:
        """Recommend operator review from one agent's execution history; never disable it."""
        from .workspace import AgentWorkspace

        owner = self._validate_text(agent_id, "agent_id", 128)
        self.runtime.get_agent_record(owner, include_memories=False)
        workspace = AgentWorkspace(self.runtime.workspace, owner)
        return AgentEvaluationEngine().circuit_breaker_advice(
            owner, workspace, failure_threshold=failure_threshold,
        )

    def said(self, agent_id: str, *, limit: int = 100) -> list[str]:
        """Return up to limit of this agent's saved user messages, oldest first."""
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise ValueError("limit must be a non-negative integer.")
        if limit == 0:
            return []
        messages = [
            item["content"]
            for session in self._sessions.values()
            if session["agent_id"] == agent_id
            for item in session["messages"]
            if item["role"] == "user"
        ]
        return messages[-limit:]

    def assistant_said(self, agent_id: str, session_id: str | None, *, limit: int = 10) -> list[str]:
        """Only saved assistant-role text in the authorized conversation."""
        if isinstance(limit,bool) or not isinstance(limit,int) or not 0<=limit<=MAX_HISTORY_MESSAGES:
            raise ValueError("limit must fit bounded conversation history")
        key=self.validate_readonly_session(agent_id,session_id)
        record=self._sessions.get(key)
        if not record or record.get("agent_id")!=agent_id or not limit:
            return []
        return [row["content"] for row in record["messages"] if row["role"]=="assistant"][-limit:]

    def next_step(self, agent_id: str) -> tuple[str, str] | None:
        """(plan title, next candidate) using the shared dependency scheduler."""
        from .orchestration import DAGTaskOrchestrator
        for plan in self.list_plans(agent_id):
            if plan["status"] in ("completed", "paused"):
                continue
            try:
                step = DAGTaskOrchestrator.next_candidate(plan)
            except (PermissionError, ValueError, KeyError):
                return plan["title"], "Plan needs dependency review; no task is being started."
            if step is not None:
                title = step["title"]
                if step["status"] == "blocked":
                    title += f" (stuck: {step['note'] or 'no reason given'})"
                elif DAGTaskOrchestrator.dependency_controlled(plan) and step["status"] == "in_progress":
                    title += " (in progress)"
                return plan["title"], title
        return None

    def propose_objective(self, agent_id: str, objective: str, *, rationale: str,
                          proposed_by: str | None = None) -> dict[str, Any]:
        adapter = self._adapters.get(agent_id)
        if adapter is None:
            raise PermissionError("Objective access requires this application's connected agent.")
        access = self.runtime.objective_access(agent_id, adapter=adapter)
        if proposed_by is None:
            return access.propose(objective, rationale=rationale)
        return self.runtime.objectives.propose(
            agent_id, objective, proposed_by=proposed_by, rationale=rationale)

    def decide_objective(self, agent_id: str, proposal_id: str, *, accept: bool,
                         note: str = "") -> dict[str, Any]:
        """Record the subject agent's decision through its own scoped capability."""
        adapter = self._adapters.get(agent_id)
        if adapter is None:
            raise PermissionError("Objective access requires this application's connected agent.")
        return self.runtime.objective_access(agent_id, adapter=adapter).decide(
            proposal_id, accept=accept, note=note)

    def list_objective_proposals(self, agent_id: str) -> list[dict[str, Any]]:
        adapter = self._adapters.get(agent_id)
        if adapter is None:
            raise PermissionError("Objective access requires this application's connected agent.")
        return self.runtime.objective_access(agent_id, adapter=adapter).proposals()

    def propose_action(
        self, agent_id: str, *, action_type: str, summary: str, rationale: str,
        requested_permissions: list[str], payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Submit a review-only action proposal; this method never executes it."""
        adapter = self._adapters.get(agent_id)
        if adapter is None:
            raise PermissionError("Action proposals require this application's connected agent.")
        return self.runtime.action_proposal_access(agent_id, adapter=adapter).propose(
            action_type, summary, rationale, requested_permissions, payload
        )

    def list_action_proposals(self, agent_id: str) -> list[dict[str, Any]]:
        adapter = self._adapters.get(agent_id)
        if adapter is None:
            raise PermissionError("Action proposals require this application's connected agent.")
        return self.runtime.action_proposal_access(agent_id, adapter=adapter).list_proposals()

    def review_action_proposal(
        self, agent_id: str, proposal_id: str, *, accept: bool, reason: str,
        operator_authorized: bool, consent_id: str | None = None,
        operator_session: Any | None = None,
    ) -> dict[str, Any]:
        """Record an operator review; acceptance requires consent and still does not execute."""
        return self.runtime.review_action_proposal(
            agent_id, proposal_id, accept=accept, reason=reason,
            operator_authorized=operator_authorized, consent_id=consent_id,
            operator_session=operator_session,
        )

    @staticmethod
    def _validate_text(value: str, field: str, maximum: int) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > maximum:
            raise ValueError(f"{field} must contain 1–{maximum} characters.")
        return value.strip()

    def _session(self, agent_id: str, session_id: str | None) -> tuple[str, dict[str, Any]]:
        if session_id is None:
            key = f"session-{uuid4().hex}"
        else:
            key = self._validate_text(session_id, "session_id", MAX_SESSION_ID_CHARS)
            if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", key):
                raise ValueError("session_id contains unsupported characters.")
        current = self._sessions.get(key)
        if current is not None and current["agent_id"] != agent_id:
            raise PermissionError("A conversation session belongs to a different agent.")
        self._bind_session_owner(agent_id,key)
        if current is not None:
            # A conversation actively being used should outlive idle ones.
            self._sessions[key] = self._sessions.pop(key)
        else:
            if len(self._sessions) >= MAX_SESSIONS:
                oldest = next(iter(self._sessions))
                previous = self._sessions.pop(oldest)
                self._session_epochs.pop(oldest, None)
                self._session_references.pop((previous["agent_id"], oldest), None)
            current = {"agent_id": agent_id, "messages": []}
            self._sessions[key] = current
            self._session_epochs[key] = uuid4().hex
        return key, current

    def validate_readonly_session(self, agent_id: str, session_id: str | None):
        """Authorize a status view without creating, binding or touching a session."""
        if session_id is None:
            return None
        owner=self._validate_text(agent_id,"agent_id",128)
        key=self._validate_text(session_id,"session_id",MAX_SESSION_ID_CHARS)
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}",key):
            raise ValueError("session_id contains unsupported characters.")
        record=self._sessions.get(key)
        receipt=self._session_owners.get(self._session_owner_key(key))
        if (record is not None and record["agent_id"]!=owner) or (receipt is not None and receipt!=owner):
            raise PermissionError("A conversation session belongs to a different agent.")
        return key

    def session_epoch(self, agent_id: str, session_id: str) -> str | None:
        record = self._sessions.get(session_id)
        if record is None or record["agent_id"] != agent_id:
            return None
        return self._session_epochs.get(session_id)

    def _memory_context(self, runtime: MochiRuntime, agent_id: str, message: str, *, context_filter=None) -> list[str]:
        """Use the shared retrieval pipeline without allowing protected rows to fill its slots."""
        from . import consolidation
        # A question about the assistant's own personal properties must not
        # be filled with the owner's correlated notes or linked skills.
        if consolidation.assistant_personal_target(message):
            return []
        records=None
        if context_filter is not None:
            records=[r for r in retrieval.owned(runtime.memory,agent_id)
                     if not context_filter(r.get("content",""))]
        memory_lines = retrieval.context(runtime.memory, agent_id, message, records=records)
        # Approved relationships add navigation context, never evidence or authority.
        allowed_records={r["memory_id"] for r in records} if records is not None else None
        lines=(memory_lines + links.context(runtime.memory, agent_id, message, allowed_records=allowed_records)
                + skills.context(runtime.memory, agent_id, message, application=self,context_filter=context_filter))
        return [line for line in lines if context_filter is None or not context_filter(line)]

    def chat(
        self,
        agent_id: str,
        message: str,
        *,
        session_id: str | None = None,
        memory_consent_id: str | None = None,
        expression_context: dict[str, bool] | None = None,
        privacy_filter=None,
        credential_filter=None,
        credential_output=None,
        context_filter=None,
    ) -> dict[str, Any]:
        """Run one bounded turn with explicit affect context and memory consent."""
        owner = self._validate_text(agent_id, "agent_id", 128)
        prompt = self._validate_text(message, "message", 20_000)
        record = self.runtime.get_agent_record(owner, include_memories=False)
        if record.get("status") != "connected":
            raise PermissionError("The requested MOCHI agent is not connected.")
        key, session = self._session(owner, session_id)

        history = session["messages"][-MAX_HISTORY_MESSAGES:]
        if privacy_filter is not None:
            # Older saved conversations may already contain private turns.
            # Exclude complete user/assistant pairs rather than leaking the
            # reply or a credential from an old message into a new prompt.
            history = [entry for i in range(0,len(history),2)
                       if len(pair := history[i:i+2]) == 2
                       and [item["role"] for item in pair] == ["user","assistant"]
                       and not any(privacy_filter(item["content"]) for item in pair)
                       for entry in pair]
        context_lines = []
        # A provider with a `history` attribute takes earlier turns as real turns
        adapter = self._adapters.get(owner)
        if hasattr(adapter, "history"):
            adapter.history = [dict(item) for item in history]
        memory_access_authorized = self.runtime.consent_ledger is None
        memory_scopes = None if self.runtime.consent_ledger is None else set()
        if self.runtime.consent_ledger is not None and memory_consent_id is not None:
            read_grant = self.runtime.authorize_consent(
                memory_consent_id, subject=owner, action="memory.read",
                purpose=MEMORY_READ_PURPOSE,
            )
            memory_access_authorized = True
            # One-time consent authorizes this host-side context retrieval only.
            # Persistent consent may also enable owner-scoped read tools for this turn.
            if not read_grant.get("one_time"):
                memory_scopes.add("memory.read")
        memories = (
            self._memory_context(self.runtime, owner, prompt, context_filter=context_filter)
            if memory_access_authorized else []
        )
        self.temporary_state.observe(owner, prompt)
        tone_hint = self.temporary_state.hint(owner)
        if credential_filter is not None:
            memories = [line for line in memories if not credential_filter(line)]
        if tone_hint:
            context_lines.append(
                "TEMPORARY CONVERSATIONAL TONE HINT (short-lived style guidance only; "
                "not identity, permission, or a claim about subjective experience): " + tone_hint
            )
        emotion = self.emotions.read(owner)
        known_emotions = {
            name: value for name, value in emotion["intensities"].items()
            if value is not None
        }
        # A mood you set earlier, such as playful, doesn't compete with news of a loss
        signals = self.temporary_state.read(owner)
        grieving = "grief" in signals
        temperament = self.temperament.guidance(owner, serious=any(name in signals for name in ("grief", "anxiety", "anger")))
        if temperament:
            context_lines.append(temperament)
        if known_emotions and not grieving:
            context_lines.append(
                "EXPLICITLY RECORDED AFFECT SIGNALS (not inferred or proof of subjective experience): "
                + ", ".join(f"{name}={value:.2f}" for name, value in sorted(known_emotions.items()))
            )

        # Functional state is a separate, host-derived operational estimate.
        # It must never be presented as emotion, identity, or proof of experience.
        functional_state = self.runtime.internal_state.read(owner)
        known_functional_state = {
            name: value for name, value in functional_state["values"].items()
            if value is not None
        }
        if known_functional_state:
            context_lines.append(
                "HOST-DERIVED FUNCTIONAL STATE (operational estimates only; not emotions): "
                + ", ".join(
                    f"{name}={value:.2f}"
                    for name, value in sorted(known_functional_state.items())
                )
            )

        # Only an accepted objective; proposals stay out until someone decides
        objective = self.runtime.objectives.current(owner)
        if objective and not grieving:  # nor do goals and plans
            context_lines.append("ACCEPTED OBJECTIVE (a purpose, not permission to act): "
                                 + " ".join(objective["objective"].split())[:500])

        unfinished = None if grieving else self.next_step(owner)
        if unfinished:
            context_lines.append("UNFINISHED PLAN, relevant only if the message is about it: "
                                 + " ".join(f"{unfinished[0]}. Next step: {unfinished[1]}".split())[:400])

        context_guard=context_filter or credential_filter
        # The runtime enforces a 20k task limit. Preserve the current user
        # message first, then fit the newest context into the remaining budget.
        context_budget = max(0, min(MAX_CONTEXT_CHARS, 19_900 - len(prompt)))
        # Teachings have their own share, so a long conversation can't push them out
        context_token = self._context_session.set((owner, key))
        review_text, review_claims = "", ()
        review_enabled = self.review_context_source is not None and callable(getattr(adapter, "reviewing", None))
        teaching_budget = min(MAX_TEACHING_CHARS, context_budget)
        try:
            if review_enabled and self.runtime.consent_ledger is None:
                review_text, review_claims = self.review_context_source(owner, prompt, history, teaching_budget)
                review_text = _quoted_context(review_text)
                if len(review_text) > teaching_budget:
                    raise ValueError("Review context exceeded its turn budget.")
            taught = "\n".join(_quoted_context(line) for source in self.context_sources for line in source(owner, prompt)
                               if context_guard is None or not context_guard(line))
        finally:
            self._context_session.reset(context_token)
        # Complete selected evidence comes first and isn't clipped; the
        # remaining teaching context fits within the original shared cap.
        remaining_budget = max(0, teaching_budget - len(review_text) - (1 if review_text else 0))
        # Cut at an original line boundary, never within a claim/qualifier.
        # Preserve priority ordering and don't orphan later rows by skipping
        # their preceding section headers.
        if len(taught) > remaining_budget:
            cut = taught.rfind("\n", 0, remaining_budget + 1)
            taught = taught[:cut] if cut >= 0 else ""
        if review_text:
            taught = "\n".join(part for part in (review_text, taught) if part)
        context_budget = max(0, context_budget - len(taught) - (1 if taught else 0))
        bounded_context = _pack_context(
            [] if hasattr(adapter, "history") else history,
            memories, context_lines, context_budget, context_guard,
        )
        bounded_context = "\n".join(part for part in (taught, bounded_context) if part)
        task = (
            f"{bounded_context}\n\nCURRENT USER MESSAGE:\n{prompt}"
            if bounded_context else prompt
        )
        with adapter.reviewing(review_claims) if review_enabled else nullcontext():
            result = self.runtime.dispatch(
                owner, task, memory_scopes=memory_scopes,
                expression_context=expression_context, lesson_privacy_filter=privacy_filter,
            )
        private_turn = privacy_filter is not None and (privacy_filter(prompt) or privacy_filter(result["response"]))
        if credential_filter is not None and credential_filter(result["response"]):
            result["response"] = credential_output or "I won't display credential-like values."
            private_turn = True
        if not private_turn:
            session["messages"].extend([
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": result["response"]},
            ])
            session["messages"] = session["messages"][-MAX_HISTORY_MESSAGES:]
        session["recallable_tail"] = not private_turn
        self._save_sessions()
        return {
            "session_id": key,
            "request_id": result["request_id"],
            "agent_id": owner,
            "text": result["response"],
            "status": result["status"],
            "memory_access_authorized": memory_access_authorized,
            "history_retained": not private_turn,
        }

    def remember(
        self,
        agent_id: str,
        content: str,
        *,
        category: str = "general",
        source: str = "operator_saved",
        tags: list[str] | None = None,
        consent_id: str | None = None,
        supersede_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Explicitly save durable memory, requiring configured consent when available."""
        owner = self._validate_text(agent_id, "agent_id", 128)
        self.runtime.get_agent_record(owner, include_memories=False)
        if self.runtime.consent_ledger is not None:
            if consent_id is None:
                raise PermissionError("Explicit memory.write consent is required.")
            self.runtime.authorize_consent(
                consent_id, subject=owner, action="memory.write",
                purpose=MEMORY_WRITE_PURPOSE,
            )
        return self.runtime.memory.remember(
            content, category=category, agent_id=owner, source=source,
            tags=tags, trust="local",
            **({"supersede_ids": supersede_ids} if supersede_ids else {}),
        )

    def status(self) -> dict[str, Any]:
        """Return a small status view across the connected runtime subsystems."""
        agents = self.runtime.list_agents()
        identity_state = (
            self.runtime.identity_substrate.snapshot()
            if self.runtime.identity_substrate is not None else None
        )
        return {
            "status": "ready",
            "identity_authority": (
                "encrypted_substrate" if identity_state is not None else "legacy_registry"
            ),
            "identity_version": identity_state["version"] if identity_state is not None else None,
            "consent_governance": (
                "configured" if self.runtime.consent_ledger is not None else "not_configured"
            ),
            "protocol": "MOCHI/1.0",
            "agents": [
                {
                    "agent_id": item.get("agent_id"),
                    "name": item.get("identity", {}).get("name"),
                    "status": item.get("status"),
                    "capabilities": item.get("capabilities", []),
                    "objective": (
                        self.runtime.objectives.current(item["agent_id"])
                        if item.get("agent_id") else None
                    ),
                    "emotion_state_recorded": bool(
                        self.emotions.read(item["agent_id"]).get("updated_at")
                    ) if item.get("agent_id") else False,
                    "functional_state_updated_at": (
                        self.runtime.internal_state.read(item["agent_id"]).get("updated_at")
                        if item.get("agent_id") else None
                    ),
                }
                for item in agents
            ],
            "host_services_started": self.supervisor.started,
            "active_conversations": len(self._sessions),
            "agent_message_transport": (
                "x25519_hkdf_sha256_aes256_gcm"
                if self.secure_agent_transport is not None else "signed_only_or_not_configured"
            ),
            "agent_message_replay_protection": (
                self.secure_agent_replay_mode or "not_configured"
            ),
            "integrated_services": [
                "identity", "model_adapter", "conversation_context", "owner_memory",
                "emotion_records", "temporary_tone_state", "functional_internal_state", "objectives", "private_task_plans",
                "observation_gateway", "privacy_minimal_activity_journal", "self_review_reports", "evidence_review", "learning_proposals", "knowledge_reconciliation", "knowledge_confidence", "knowledge_lifecycle", "collective_knowledge", "collective_workflows", "agent_evaluation", "circuit_breaker", "signed_agent_messages", "encrypted_agent_transport", "atomic_replay_store", "action_proposals", "audit",
            ],
            "conversation_persistence": "saved_locally",
            "durable_memory": "explicit_owner_scoped",
            "actions": "proposal_and_operator_review_only",
        }
