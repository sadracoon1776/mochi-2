"""Centralized deny-by-default policy and explicit, revocable consent."""
from __future__ import annotations
import time
from typing import Any
from types import MappingProxyType
from uuid import uuid4
from .core import utc_now
from .encrypted_state import EncryptedStateStore

MEMORY_READ_PURPOSE = "include owner-scoped memories in conversation context"
MEMORY_WRITE_PURPOSE = "save durable owner-scoped memory"


def action_proposal_consent_purpose(proposal_id: str) -> str:
    if not isinstance(proposal_id, str) or not proposal_id.strip() or len(proposal_id) > 128:
        raise ValueError("A valid action proposal ID is required.")
    return f"approve action proposal:{proposal_id.strip()}"


ACTION_SCOPES = MappingProxyType({
    "memory.read": "memory.read", "memory.write": "memory.write",
    "memory.export": "memory.export", "identity.propose": "identity.propose",
    "identity.change": "identity.change", "external.action": "external.action",
    "private_state.read": "private_state.read", "private_state.export": "private_state.export",
})

class GovernancePolicy:
    """One authoritative action-to-scope map; unknown actions are denied."""
    def required_scope(self, action: str) -> str:
        if not isinstance(action, str) or action not in ACTION_SCOPES:
            raise PermissionError("Unknown actions are denied by governance policy.")
        return ACTION_SCOPES[action]

    def check(self, action: str, granted_scopes: set[str] | list[str] | tuple[str, ...]) -> bool:
        required = self.required_scope(action)
        if required not in set(granted_scopes):
            raise PermissionError(f"Action {action!r} requires explicit scope {required!r}.")
        return True

class ConsentLedger:
    """Encrypted consent records bound to a subject, scope, purpose, and expiry."""
    def __init__(
        self, store: EncryptedStateStore, policy: GovernancePolicy | None = None, *,
        operator_session_authenticator: Any | None = None,
        require_operator_sessions: bool = False,
    ) -> None:
        self.store, self.policy = store, policy or GovernancePolicy()
        self.operator_session_authenticator = operator_session_authenticator
        self.require_operator_sessions = bool(require_operator_sessions)

    def _require_operator(self, operator_session: Any | None, legacy_authorized: bool) -> None:
        if self.operator_session_authenticator is not None and operator_session is not None:
            self.operator_session_authenticator.authorize(operator_session, "consent.manage")
            return
        if self.require_operator_sessions:
            raise PermissionError("A signed consent.manage operator session is required.")
        if legacy_authorized is not True:
            raise PermissionError("Operator authorization is required.")

    def _read(self) -> dict[str, Any]:
        state = self.store.load({"schema_version": 1, "consents": []})
        if state.get("schema_version") != 1 or not isinstance(state.get("consents"), list):
            raise ValueError("Consent ledger is malformed or uses an unsupported schema.")
        return state

    def grant(self, *, subject: str, action: str, purpose: str, subject_consented: bool,
              operator_authorized: bool, expires_in_seconds: int = 3600,
              one_time: bool = False, operator_session: Any | None = None) -> dict[str, Any]:
        if subject_consented is not True:
            raise PermissionError("Explicit subject consent is required.")
        self._require_operator(operator_session, operator_authorized)
        if not isinstance(subject, str) or not subject.strip():
            raise ValueError("Consent subject is required.")
        if not isinstance(purpose, str) or not purpose.strip():
            raise ValueError("Consent purpose is required.")
        if isinstance(expires_in_seconds, bool) or not isinstance(expires_in_seconds, int) or not 1 <= expires_in_seconds <= 31536000:
            raise ValueError("Consent expiry must be between 1 second and one year.")
        if not isinstance(one_time, bool):
            raise TypeError("one_time must be an explicit boolean.")
        scope = self.policy.required_scope(action)
        state = self._read()
        record = {"consent_id": "consent-" + uuid4().hex[:16],
                  "subject": subject.strip(), "action": action, "scope": scope,
                  "purpose": purpose.strip(), "created_at": utc_now(),
                  "expires_at_epoch": time.time() + expires_in_seconds,
                  "one_time": one_time, "consumed": False, "revoked": False}
        state["consents"].append(record)
        self.store.save(state)
        return dict(record)

    def authorize(self, consent_id: str, *, subject: str, action: str, purpose: str) -> dict[str, Any]:
        required = self.policy.required_scope(action)
        state = self._read()
        record = next((item for item in state["consents"] if item.get("consent_id") == consent_id), None)
        if record is None or record.get("revoked") or record.get("consumed"):
            raise PermissionError("No active, unused consent record exists.")
        if record.get("subject") != subject or record.get("action") != action or record.get("scope") != required:
            raise PermissionError("Consent does not match the subject and requested action.")
        if record.get("purpose") != purpose:
            raise PermissionError("Consent cannot be reused for a different purpose.")
        if time.time() >= float(record.get("expires_at_epoch", 0)):
            raise PermissionError("Consent has expired.")
        if record.get("one_time"):
            record["consumed"], record["consumed_at"] = True, utc_now()
            self.store.save(state)
        return dict(record)

    def revoke(
        self, consent_id: str, *, operator_authorized: bool, reason: str,
        operator_session: Any | None = None,
    ) -> dict[str, Any]:
        self._require_operator(operator_session, operator_authorized)
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("A revocation reason is required.")
        state = self._read()
        record = next((item for item in state["consents"] if item.get("consent_id") == consent_id), None)
        if record is None:
            raise KeyError(consent_id)
        record.update({"revoked": True, "revoked_at": utc_now(),
                       "revocation_reason": reason.strip()})
        self.store.save(state)
        return dict(record)
