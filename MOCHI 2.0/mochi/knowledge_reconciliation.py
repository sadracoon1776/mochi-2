"""Operator-curated knowledge claims with evidence provenance.

Only proposals explicitly approved for manual use can be admitted. Reconciliation
reports possible conflicts; it never chooses a winner or silently edits a claim.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .core import atomic_json_write, read_json

DEFAULT_PATH = Path(__file__).resolve().parents[1] / "data" / "curated_knowledge.json"
NEGATIONS = {"no", "not", "never", "none", "without", "cannot", "can't", "isn't", "aren't", "doesn't", "don't"}
MAX_RECONCILE_FEATURE_CLAIMS = 256
MAX_RECONCILE_FEATURE_CHARS = 64 * 1024


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _tokens(value: str) -> set[str]:
    return {
        token.casefold()
        for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9_'-]{2,}", value)
    }


# Shared exact relation frames used by local chat and reviewed skill checks.
STATE_SUBJECT = r"(?:[a-z][a-z0-9-]* ){0,5}(?:valve|door|window|gate)"
STATE_VALUE = r"open|closed|not open|not closed"
LOCK_VALUE = r"locked|unlocked|not locked|not unlocked"


def state_subject(value):
    from .consolidation import _plain_object, _qualified
    prefix = value.rsplit(" ", 1)[0] if " " in value else ""
    return (_plain_object(value) and not _qualified(value)
            and not re.search(r"\b(?:valve|door|window|gate|near|beside|inside|outside|under|above|on|in|at|the|is|was|will|currently|now|previously|formerly|old)\b", prefix))


def reviewed_relation(statement):
    from .consolidation import note_signature, statement_normalized, _qualified
    from .claim_exchange import color_relation
    if color := color_relation(statement):
        return color
    signature = note_signature(statement)
    if signature[0] == "capital-of" and not _qualified(statement):
        return signature
    match = re.fullmatch(rf"(?:the )?({STATE_SUBJECT}) is ({STATE_VALUE})", statement_normalized(statement))
    if match and state_subject(match[1]):
        return "open-closed", match[1], match[2]
    lock = re.fullmatch(rf"(?:the )?({STATE_SUBJECT}) is ({LOCK_VALUE})", statement_normalized(statement))
    if lock and state_subject(lock[1]):
        return "lock-state", lock[1], lock[2]
    report = re.fullmatch(r"report ([a-f0-9]{12}) (?:is|was) (fictional|a real incident)", statement_normalized(statement))
    # The full grammar already excludes qualifiers. The twelve hex digits
    # are an opaque report identifier, not a quantity in the statement.
    if report:
        return "report-kind", report[1], "fictional" if report[2] == "fictional" else "real"
    return None


def incompatible_values(relation, a, b):
    if a == b:
        return False
    return relation in {"capital-of", "report-kind", "reported-color"} or (relation == "open-closed" and {a,b} in (
        {"open", "closed"}, {"open", "not open"}, {"closed", "not closed"})) or (relation == "lock-state" and {a,b} in (
        {"locked", "unlocked"}, {"locked", "not locked"}, {"unlocked", "not unlocked"}))


def _conflict_features(statement: str):
    """Pure immutable wording features, not a cached belief or source."""
    terms = _tokens(statement)
    return reviewed_relation(statement), bool(terms & NEGATIONS), frozenset(terms - NEGATIONS)


def _conflict_from_features(left, right) -> bool:
    x, a_negated, a = left
    y, b_negated, b = right
    if x and y and x[:2] == y[:2]:
        return incompatible_values(x[0], x[2], y[2])
    if len(a) < 3 or len(b) < 3 or a_negated == b_negated:
        return False
    return len(a & b) / min(len(a), len(b)) >= 0.6


def _possible_conflict(left: str, right: str) -> bool:
    # Same subject and different value merits review, not a verdict.
    return _conflict_from_features(_conflict_features(left), _conflict_features(right))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class KnowledgeReconciliation:
    """Append-only, provenance-linked store of manually admitted knowledge claims."""

    def __init__(self, proposals: Any, path: Path | None = None) -> None:
        self.proposals = proposals
        self.path = path or DEFAULT_PATH

    def _load(self) -> dict[str, Any]:
        data = read_json(self.path, {"schema_version": 1, "events": []})
        if (
            not isinstance(data, dict)
            or data.get("schema_version") != 1
            or not isinstance(data.get("events"), list)
        ):
            raise ValueError("Curated knowledge ledger has an invalid structure.")
        self.verify(data)
        return data

    def _save(self, data: dict[str, Any]) -> None:
        atomic_json_write(self.path, data)

    @staticmethod
    def verify(data: dict[str, Any]) -> dict[str, Any]:
        previous = "0" * 64
        for index, event in enumerate(data["events"]):
            body = {key: value for key, value in event.items() if key != "hash"}
            if (
                event.get("sequence") != index + 1
                or event.get("previous_hash") != previous
                or event.get("hash") != _digest(_canonical(body))
            ):
                raise ValueError(
                    f"Curated knowledge integrity failed at event {index}; writes are blocked."
                )
            previous = event["hash"]
        return {"valid": True, "events": len(data["events"]), "head_hash": previous}

    @staticmethod
    def _append(data: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        body["sequence"] = len(data["events"]) + 1
        body["previous_hash"] = data["events"][-1]["hash"] if data["events"] else "0" * 64
        body["hash"] = _digest(_canonical(body))
        data["events"].append(body)
        return body

    def admit_approved_proposal(
        self, proposal_id: str, *, operator_authorized: bool,
    ) -> dict[str, Any]:
        if not operator_authorized:
            raise PermissionError("Explicit operator authorization is required.")
        proposal = next(
            (item for item in self.proposals.list_proposals()
             if item.get("proposal_id") == proposal_id),
            None,
        )
        if proposal is None:
            raise KeyError(f"Unknown learning proposal: {proposal_id}")
        if proposal.get("status") != "approved_for_manual_use":
            raise PermissionError("Only proposals approved for manual use can be admitted.")
        observation = self.proposals._current_observation(proposal["observation_id"])
        if observation.get("content_hash") != proposal.get("content_hash"):
            raise ValueError("Proposal evidence is no longer current.")
        if observation.get("trust") != "untrusted":
            raise ValueError("Source trust state is invalid; admission is blocked.")
        review = next(
            (item for item in self.proposals.reviews._load()["reviews"]
             if item.get("review_id") == proposal.get("review_id")),
            None,
        )
        if (
            not review
            or review.get("decision") != "accept_for_reference"
            or review.get("content_hash") != proposal.get("content_hash")
        ):
            raise ValueError("Proposal evidence review is no longer valid.")

        data = self._load()
        if any(
            item.get("event_type") == "claim_admitted"
            and item.get("proposal_id") == proposal_id
            for item in data["events"]
        ):
            raise ValueError("This proposal has already been admitted.")
        event = self._append(data, {
            "event_type": "claim_admitted",
            "claim_id": f"claim-{_digest(proposal_id)[:12]}",
            "proposal_id": proposal_id,
            "statement": proposal["proposed_knowledge"],
            "source_url": proposal.get("source_url"),
            "observation_id": proposal.get("observation_id"),
            "content_hash": proposal.get("content_hash"),
            "review_id": proposal.get("review_id"),
            "admitted_at": _now(),
            "admitted_by": "authorized_operator",
            "status": "curated_unverified",
            "effect": "curated_reference_only_no_memory_or_model_change",
        })
        self._save(data)
        return json.loads(json.dumps(event))

    def list_claims(self) -> list[dict[str, Any]]:
        events = self._load()["events"]
        claims = [json.loads(json.dumps(item)) for item in events if item.get("event_type") == "claim_admitted"]
        latest: dict[str, dict[str, Any]] = {}
        for event in events:
            if event.get("event_type") == "claim_lifecycle_decision":
                latest[event["claim_id"]] = event
        for claim in claims:
            decision = latest.get(claim["claim_id"])
            claim["lifecycle_status"] = decision["resulting_status"] if decision else "active"
            claim["lifecycle_updated_at"] = decision.get("decided_at") if decision else None
            claim["lifecycle_event_id"] = decision.get("event_id") if decision else None
        return claims

    def list_lifecycle_history(self, claim_id: str | None = None) -> list[dict[str, Any]]:
        """Return immutable lifecycle decisions in append order."""
        events = [
            item for item in self._load()["events"]
            if item.get("event_type") == "claim_lifecycle_decision"
        ]
        if claim_id is not None:
            events = [item for item in events if item.get("claim_id") == claim_id]
        return json.loads(json.dumps(events))

    def assess_lifecycle(self, ledger: Any) -> list[dict[str, Any]]:
        """Identify claims whose source revision or review is no longer current."""
        results = []
        for claim in self.list_claims():
            observations = ledger.list_observations(source_url=claim.get("source_url"))
            current = observations[-1] if observations else None
            if claim["lifecycle_status"] in {"retired", "superseded"}:
                status = claim["lifecycle_status"]
            elif current is None:
                status = "source_missing"
            elif current.get("observation_id") != claim.get("observation_id") or current.get("content_hash") != claim.get("content_hash"):
                status = "pending_recheck"
            else:
                accepted_review = next(
                    (item for item in self.proposals.reviews.list_queue(status="accept_for_reference")
                     if item.get("observation_id") == current.get("observation_id")
                     and item.get("content_hash") == current.get("content_hash")),
                    None,
                )
                status = claim["lifecycle_status"] if accepted_review else "pending_recheck"
            results.append({
                "claim_id": claim["claim_id"], "statement": claim["statement"],
                "lifecycle_status": status, "stored_lifecycle_status": claim["lifecycle_status"],
                "source_url": claim.get("source_url"),
                "claim_observation_id": claim.get("observation_id"),
                "current_observation_id": current.get("observation_id") if current else None,
                "current_content_hash": current.get("content_hash") if current else None,
                "requires_operator_review": status in {"pending_recheck", "source_missing"},
                "effect": "assessment_only_no_claim_or_memory_change",
            })
        return results

    def decide_lifecycle(self, claim_id: str, decision: str, *, reason: str, operator_authorized: bool, ledger: Any, replacement_claim_id: str | None = None) -> dict[str, Any]:
        """Append an explicit lifecycle decision; claim admission remains immutable."""
        if not operator_authorized:
            raise PermissionError("Explicit operator authorization is required.")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
            raise ValueError("A reason of 1–2000 characters is required.")
        claims = self.list_claims()
        claim = next((item for item in claims if item["claim_id"] == claim_id), None)
        if claim is None:
            raise KeyError(f"Unknown curated claim: {claim_id}")
        if claim["lifecycle_status"] in {"retired", "superseded"}:
            raise ValueError("This claim is already closed in its lifecycle.")
        if decision not in {"reaffirm", "retire", "supersede"}:
            raise ValueError("Decision must be reaffirm, retire, or supersede.")
        if decision == "reaffirm":
            observations = ledger.list_observations(source_url=claim.get("source_url"))
            if not observations or observations[-1].get("observation_id") != claim.get("observation_id") or observations[-1].get("content_hash") != claim.get("content_hash"):
                raise ValueError("A stale claim cannot be reaffirmed; review current source evidence first.")
            review = next((item for item in self.proposals.reviews.list_queue(status="accept_for_reference") if item.get("observation_id") == claim.get("observation_id") and item.get("content_hash") == claim.get("content_hash")), None)
            if review is None:
                raise ValueError("Current source revision requires an accepted review before reaffirmation.")
            resulting_status = "active"
        elif decision == "retire":
            resulting_status = "retired"
        else:
            replacement = next((item for item in claims if item["claim_id"] == replacement_claim_id), None)
            if not replacement or replacement["claim_id"] == claim_id:
                raise ValueError("A distinct, admitted replacement claim is required.")
            if replacement["lifecycle_status"] in {"retired", "superseded"}:
                raise ValueError("Replacement claim must be active.")
            replacement_observations = ledger.list_observations(source_url=replacement.get("source_url"))
            if not replacement_observations or replacement_observations[-1].get("observation_id") != replacement.get("observation_id") or replacement_observations[-1].get("content_hash") != replacement.get("content_hash"):
                raise ValueError("Replacement claim must have current source evidence.")
            replacement_review = next(
                (item for item in self.proposals.reviews.list_queue(status="accept_for_reference")
                 if item.get("observation_id") == replacement.get("observation_id")
                 and item.get("content_hash") == replacement.get("content_hash")),
                None,
            )
            if replacement_review is None:
                raise ValueError("Replacement claim must have a current accepted source review.")
            resulting_status = "superseded"
        data = self._load()
        event = self._append(data, {
            "event_type": "claim_lifecycle_decision", "event_id": f"lifecycle-{uuid4().hex[:12]}",
            "claim_id": claim_id, "decision": decision, "reason": reason.strip(),
            "replacement_claim_id": replacement_claim_id if decision == "supersede" else None,
            "resulting_status": resulting_status, "decided_at": _now(),
            "decided_by": "authorized_operator",
            "effect": "lifecycle_metadata_only_no_memory_or_model_change",
        })
        self._save(data)
        return json.loads(json.dumps(event))

    def reconcile(self) -> dict[str, Any]:
        """Return possible pairwise conflicts; never modify claim status."""
        claims = self.list_claims()
        conflicts = []
        # Wording features are pure, but the ledger has no direct claim cap.
        # Bound the per-call working set; oversized reports keep the exact
        # legacy comparison path, without skipping any claim or pair.
        features = None
        if (1 < len(claims) <= MAX_RECONCILE_FEATURE_CLAIMS
                and all(isinstance(claim.get("statement"), str) for claim in claims)
                and sum(len(claim["statement"]) for claim in claims) <= MAX_RECONCILE_FEATURE_CHARS):
            features = [_conflict_features(claim["statement"]) for claim in claims]
        for index, left in enumerate(claims):
            for right_index in range(index + 1, len(claims)):
                right = claims[right_index]
                match = (_conflict_from_features(features[index], features[right_index])
                         if features is not None
                         else _possible_conflict(left["statement"], right["statement"]))
                if match:
                    conflicts.append({
                        "left_claim_id": left["claim_id"],
                        "right_claim_id": right["claim_id"],
                        "left_statement": left["statement"],
                        "right_statement": right["statement"],
                        "status": "possible_conflict_requires_human_review",
                        "resolution": None,
                    })
        return {
            "claims_reviewed": len(claims),
            "possible_conflicts": conflicts,
            "automatic_resolutions": 0,
        }
