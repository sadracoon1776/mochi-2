"""Explainable, provenance-based confidence assessments for curated claims.

This module reports evidence coverage, source independence, conflicts and age.
It does not assign truth, infer publisher reputation, or change stored knowledge.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from datetime import datetime, timedelta, timezone
from itertools import product
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

from .knowledge_reconciliation import _conflict_features, _conflict_from_features

DEFAULT_MAX_AGE_DAYS = 365


def _parse_time(value: str | None) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _source_origin(url: str | None) -> str | None:
    if not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").casefold().rstrip(".")
        if parsed.scheme not in {"http", "https"} or not host:
            return None
        # Conservative independence rule: exact hostname only. Related
        # subdomains are not assumed independent or merged automatically.
        return host
    except ValueError:
        return None


class KnowledgeConfidence:
    """Read-only assessment of curated claims against current reviewed sources."""

    def __init__(
        self, reconciliation: Any, ledger: Any, reviews: Any,
        *, max_age_days: int = DEFAULT_MAX_AGE_DAYS,
        clock: Any | None = None,
    ) -> None:
        if not isinstance(max_age_days, int) or isinstance(max_age_days, bool) or max_age_days < 1:
            raise ValueError("max_age_days must be a positive integer.")
        self.reconciliation = reconciliation
        self.ledger = ledger
        self.reviews = reviews
        self.max_age_days = max_age_days
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _reference_state(self):
        """Read one bounded collection of review dependencies for all paths."""
        observations = self.ledger.list_observations()
        by_observation = {row["observation_id"]: row for row in observations}
        if len(by_observation) != len(observations):
            raise ValueError("Observation IDs are ambiguous; no roots projected.")
        latest = {row["source_url"]: row for row in observations}
        accepted = {row["observation_id"]: row for row in self.reviews.list_queue(status="accept_for_reference")}
        approved = {row["proposal_id"]: row for row in self.reconciliation.proposals.list_proposals(status="approved_for_manual_use")}
        clock = self.clock()
        if clock.tzinfo is None:
            raise ValueError("Reference checks require a timezone-aware clock.")
        return by_observation, latest, accepted, approved, clock

    def _evidence(self, claim, state):
        """Validate exactly the same provenance for retrieval and proof roots."""
        by_observation, latest, accepted, approved, clock = state
        observation_id = claim.get("observation_id")
        evidence = by_observation.get(observation_id, {})
        url = claim.get("source_url")
        content_hash = claim.get("content_hash")
        review = accepted.get(observation_id, {})
        proposal = approved.get(claim.get("proposal_id"), {})
        fetched = _parse_time(evidence.get("fetched_at"))
        reason = None
        if claim.get("lifecycle_status") != "active":
            reason = "claim_not_active"
        elif not evidence:
            reason = "source_observation_missing"
        elif not isinstance(url, str) or not _source_origin(url) or evidence.get("source_url") != url:
            reason = "source_url_mismatch"
        elif latest.get(url, {}).get("observation_id") != observation_id:
            reason = "source_revision_superseded"
        elif (not isinstance(evidence.get("content"), str) or evidence.get("content_hash") != content_hash
              or hashlib.sha256(evidence["content"].encode("utf-8")).hexdigest() != content_hash):
            reason = "source_content_hash_invalid"
        elif evidence.get("trust") != "untrusted" or type(evidence.get("revision")) is not int or evidence["revision"] < 1:
            reason = "source_metadata_invalid"
        elif (not review or review.get("review_id") != claim.get("review_id")
              or review.get("source_url") != url or review.get("content_hash") != content_hash):
            reason = "no_current_accepted_review"
        elif (not proposal or proposal.get("proposed_knowledge") != claim.get("statement")
              or any(proposal.get(k) != claim.get(k) for k in ("source_url", "content_hash", "observation_id", "review_id"))
              or claim.get("admitted_by") != "authorized_operator"):
            reason = "proposal_or_admission_mismatch"
        elif fetched is None or fetched > clock:
            reason = "source_outdated"
        if reason:
            return {"valid": False, "reason": reason}
        return {
            "valid": True, "outdated": clock - fetched > timedelta(days=self.max_age_days),
            "source_url": url, "source_origin": _source_origin(url), "fetched_at": evidence["fetched_at"],
            "review_id": review["review_id"], "reviewed_at": review.get("reviewed_at"),
            "source_revision": evidence["revision"], "content_hash": content_hash,
        }

    def _assessment_state(self):
        before = self.archive_fingerprint()
        claims = self.reconciliation.list_claims()
        by_id = {row["claim_id"]: row for row in claims}
        if len(by_id) != len(claims):
            raise ValueError("Ambiguous curated claim IDs.")
        state = self._reference_state()
        # Full archive structure, revisions and reviews are loaded and bound
        # to the fresh fingerprint. Only expensive per-claim evidence checks
        # (including content hashing) are deferred; every matching statement
        # and possible conflicting wording is still checked by _assess_claim.
        # This mapping lives only inside one assessment.
        assessor = self
        class FreshEvidence(dict):
            def __missing__(self, claim_id):
                detail = assessor._evidence(by_id[claim_id], state)
                self[claim_id] = detail
                return detail
        return before, claims, FreshEvidence(), state[-1]

    def assess(self, claim_id: str) -> dict[str, Any]:
        before, claims, evidence, clock = self._assessment_state()
        claim = next((item for item in claims if item.get("claim_id") == claim_id), None)
        if claim is None:
            raise KeyError(f"Unknown curated claim: {claim_id}")
        features = lru_cache(maxsize=1024)(_conflict_features)
        result = self._assess_claim(claim, claims, evidence, clock, features)
        if self.archive_fingerprint() != before:
            raise ValueError("Reference state changed during assessment; retry.")
        return result

    def assess_all(self, *, selected_ids: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        """Assess all claims, or only an explicit bounded set of target claims.

        Every target is still compared against the complete, validated
        archive. Selection reduces the number of targets, never the source
        or conflicting-claim set.
        """
        if selected_ids is not None and (
                not isinstance(selected_ids, tuple) or not 1 <= len(selected_ids) <= 32
                or not all(isinstance(cid, str) and 0 < len(cid) <= 128 for cid in selected_ids)
                or len(set(selected_ids)) != len(selected_ids)):
            raise ValueError("Select 1–32 distinct curated claim IDs.")
        before, claims, evidence, clock = self._assessment_state()
        if selected_ids is None:
            targets = claims
        else:
            wanted = set(selected_ids)
            targets = [row for row in claims if row["claim_id"] in wanted]
            if len(targets) != len(wanted):
                raise KeyError("Unknown selected curated claim ID.")
        # Pure wording features are shared only within this fresh assessment.
        # Revisions, reviews, lifecycle, clock and the byte-identity checks
        # are still evaluated before and after each demand.
        features = lru_cache(maxsize=1024)(_conflict_features)
        results = [self._assess_claim(claim, claims, evidence, clock, features) for claim in targets]
        if self.archive_fingerprint() != before:
            raise ValueError("Reference state changed during assessment; retry.")
        return results

    def assess_matching(self, match):
        """Select display targets within the same fresh archive as their checks.

        The host's read-only relevance predicate receives statement text, not
        authority or provenance. All claims remain available to each assessment
        for duplicate-source and contradiction checks, including nonmatches.
        Numbering follows the original unfiltered archive. No cross-turn cache.
        """
        before, claims, evidence, clock = self._assessment_state()
        features = lru_cache(maxsize=1024)(_conflict_features)
        results = []
        for number, claim in enumerate(claims, 1):
            if claim["lifecycle_status"] in ("retired", "superseded"):
                continue
            if match(claim["statement"]):
                check = self._assess_claim(claim, claims, evidence, clock, features)
                results.append((number, claim, check))
        if self.archive_fingerprint() != before:
            raise ValueError("Reference state changed during assessment; retry.")
        return results

    def archive_fingerprint(self):
        """Bounded byte identity for demand selection and projection together."""
        paths = (self.reconciliation.path, self.ledger.path, self.reviews.path,
                 self.reconciliation.proposals.path)
        digests = []
        for path in paths:
            if not path.exists():
                digests.append(None)
                continue
            with path.open("rb") as handle:
                data = handle.read(16 * 1024 * 1024 + 1)
            if len(data) > 16 * 1024 * 1024:
                raise ValueError("Reviewed focus archive exceeds the read-only limit.")
            digests.append(hashlib.sha256(data).hexdigest())
        return tuple(digests)

    def reviewed_focus(self, scope: str, claim_ids: tuple[str, ...], *,
                       operator_authorized: bool) -> ReviewedRootProjection:
        """Project a small explicit demand into the shadow proof kernel.

        Accepted-reference/admitted records are roots of *reference support*,
        not proof of factual truth. No user wording, guessed relationships,
        persisted memory, rules, execution or chat routing is accepted here.
        """
        if operator_authorized is not True:
            raise PermissionError("Explicit operator authorization is required for a reviewed focus.")
        if (not isinstance(scope, str) or not 0 < len(scope) <= 128 or not scope.strip()
                or not isinstance(claim_ids, tuple) or not 1 <= len(claim_ids) <= 32
                or not all(isinstance(x, str) and 0 < len(x) <= 128 for x in claim_ids)
                or len(set(claim_ids)) != len(claim_ids)):
            raise ValueError("Select 1–32 distinct explicit curated claim IDs in a bounded scope.")
        before = self.archive_fingerprint()
        all_claims = self.reconciliation.list_claims()
        claims = {row["claim_id"]: row for row in all_claims}
        if len(claims) != len(all_claims):
            raise ValueError("Ambiguous curated claim IDs.")
        state = self._reference_state()
        projection = self._project_reviewed(scope, claim_ids, claims, state)
        if self.archive_fingerprint() != before:
            raise ValueError("Reviewed source state changed during projection; retry without using these results.")
        return projection

    def _project_reviewed(self, scope, claim_ids, claims, state):
        """Internal projection from one already authorized, fingerprint-bound archive.

        The public reviewed_focus verifies authority, bounds and unchanged
        bytes. The host typed-chain path applies those same checks while
        projecting a sequence of live frontiers without reloading the ledger
        for each hop. Never use the partial result without the outer check.
        """
        if (not isinstance(scope, str) or not 0 < len(scope) <= 128 or not scope.strip()
                or not isinstance(claim_ids, tuple) or not 1 <= len(claim_ids) <= 32
                or not all(isinstance(x, str) and 0 < len(x) <= 128 for x in claim_ids)
                or len(set(claim_ids)) != len(claim_ids)):
            raise ValueError("Select 1–32 distinct explicit curated claim IDs in a bounded scope.")
        lineage = []
        withheld = []
        premises = set()
        revisions = {}
        wanted = []
        for claim_id in claim_ids:
            if claim_id not in claims:
                raise KeyError(f"Unknown curated claim: {claim_id}")
            claim = claims[claim_id]
            statement = claim["statement"]
            if not isinstance(statement, str) or not statement.strip() or len(statement) > 4000:
                raise ValueError("Curated statement is invalid or exceeds the projection limit.")
            # Exact statement equivalence only; case and spelling remain distinct.
            claim_key = "reference:" + hashlib.sha256(statement.encode("utf-8")).hexdigest()
            wanted.append(claim_key)
            evidence = self._evidence(claim, state)
            if not evidence["valid"] or evidence["outdated"]:
                withheld.append((claim_id, evidence.get("reason", "source_outdated")))
                continue
            observation_id = claim["observation_id"]
            url = evidence["source_url"]
            content_hash = evidence["content_hash"]
            # Identical content copies collapse to one root, even if stored
            # under different URLs. The separate lineage retains every record.
            # This deliberately makes no inference of independent corroboration.
            origin = "content:" + content_hash
            revisions[origin] = content_hash
            premise = ReviewedPremise(scope, claim_key, origin, content_hash, True)
            premises.add(premise)
            lineage.append(ReferenceLineage(claim_id, claim_key, statement, url,
                observation_id, evidence["source_revision"], content_hash,
                claim["review_id"], claim["proposal_id"]))
        return ReviewedRootProjection(scope, tuple(sorted(premises, key=lambda row: (row.claim, row.origin))),
            tuple(sorted(revisions.items())), tuple(lineage), tuple(withheld), tuple(dict.fromkeys(wanted)))

    def _assess_claim(
        self, claim: dict[str, Any], claims: list[dict[str, Any]], evidence_by_id, now, features,
    ) -> dict[str, Any]:
        evidence = evidence_by_id[claim["claim_id"]]
        if not evidence["valid"]:
            return {
                "claim_id": claim["claim_id"],
                "statement": claim["statement"],
                "confidence_status": "never_verified",
                "source_count": 0,
                "independent_source_count": 0,
                "sources": [],
                "conflicts_with": [],
                "reason": evidence["reason"],
                "reliability_note": "No current, hash-matched, accepted source review is available.",
                "effect": "assessment_only_no_knowledge_or_memory_change",
            }

        # A claim may acquire additional reference coverage when separately
        # admitted claims have the exact same normalized statement.
        def normalize(value: str) -> str:
            return " ".join(value.casefold().split()).strip(" .!?")
        related = [
            item for item in claims
            if normalize(item.get("statement", "")) == normalize(claim.get("statement", ""))
        ]
        sources = []
        seen_observations = set()
        for item in related:
            if item.get("observation_id") in seen_observations:
                continue
            detail = evidence_by_id[item["claim_id"]]
            if detail["valid"] and ((not evidence["outdated"] and not detail["outdated"])
                                    or item["claim_id"] == claim["claim_id"]):
                seen_observations.add(item.get("observation_id"))
                sources.append({
                    "source_url": detail["source_url"],
                    "origin": detail["source_origin"],
                    "observation_id": item.get("observation_id"),
                    "fetched_at": detail["fetched_at"],
                    "review_id": detail["review_id"],
                    "content_hash": detail["content_hash"],
                })
        # Count only distinct host/content pairs, never several copies of the
        # same bytes. This conservative count is not verified independence.
        origins, digests = set(), set()
        for item in sorted(sources, key=lambda row: (row["origin"], row["content_hash"])):
            if item["origin"] not in origins and item["content_hash"] not in digests:
                origins.add(item["origin"])
                digests.add(item["content_hash"])
        fetched_dates = [_parse_time(item.get("fetched_at")) for item in sources]
        valid_dates = [item for item in fetched_dates if item is not None]
        newest = max(valid_dates) if valid_dates else None
        age_days = max(0, int((now - newest).total_seconds() // 86400)) if newest else None
        outdated = evidence["outdated"] or age_days is None or now - newest > timedelta(days=self.max_age_days)

        conflicts = []
        for other in claims:
            if other["claim_id"] == claim["claim_id"]:
                continue
            # Wording is a necessary condition, never proof of conflict.
            # Scan the entire claim set, but validate provenance only for a
            # possible conflict. Stale/invalid evidence never becomes active.
            if evidence["outdated"] or not _conflict_from_features(features(claim["statement"]), features(other["statement"])):
                continue
            detail = evidence_by_id[other["claim_id"]]
            if detail["valid"] and not detail["outdated"]:
                conflicts.append(other["claim_id"])

        if conflicts and not outdated:
            status = "conflicting_sources"
            reason = "A separately curated claim may contradict this statement; the heuristic requires human review."
        elif outdated:
            status = "outdated"
            reason = f"Newest usable source is older than {self.max_age_days} days or has no valid fetch date."
        elif len(origins) >= 2:
            status = "multiple_independent_sources"
            reason = "Exact matching claims have current accepted evidence from distinct hostnames and distinct content digests."
        else:
            status = "single_source"
            reason = "At least one current reference supports this statement; copies do not increase distinct support."

        return {
            "claim_id": claim["claim_id"],
            "statement": claim["statement"],
            "confidence_status": status,
            "source_count": len(sources),
            "independent_source_count": len(origins),
            "sources": sources,
            "conflicts_with": conflicts,
            "has_conflicts": bool(conflicts),
            "is_outdated": outdated,
            "newest_source_age_days": age_days,
            "max_age_days": self.max_age_days,
            "reason": reason,
            "reliability_note": (
                "Source review confirms suitability as reference material, not factual truth. "
                "Distinct hostnames and content digests are limited signals, not proof of independent corroboration."
            ),
            "effect": "assessment_only_no_knowledge_or_memory_change",
        }


# Infinity Chess shadow experiment. These records are an explicit, scoped,
# read-only input from a trusted reviewer, never inferred from user text.
# A memory link, similarity match or repeated model output is not evidence.
@dataclass(frozen=True)
class ReviewedPremise:
    scope: str
    claim: str
    origin: str
    revision: str
    reviewed: bool


@dataclass(frozen=True)
class ReferenceLineage:
    """Exact curated record identity; never automatic proof or authority."""
    claim_id: str
    claim_key: str
    statement: str
    source_url: str
    observation_id: str
    source_revision: int
    content_hash: str
    review_id: str
    proposal_id: str


@dataclass(frozen=True)
class ReviewedRootProjection:
    scope: str
    premises: tuple[ReviewedPremise, ...]
    revisions: tuple[tuple[str, str], ...]
    lineage: tuple[ReferenceLineage, ...]
    withheld: tuple[tuple[str, str], ...]
    focus: tuple[str, ...]

    @property
    def current_revisions(self) -> dict[str, str]:
        return dict(self.revisions)


@dataclass(frozen=True)
class Justification:
    scope: str
    conclusion: str
    requires: tuple[str, ...]


@dataclass(frozen=True)
class ReasonSnapshot:
    scope: str
    support: dict[str, tuple[tuple[tuple[str, str, str], ...], ...]]
    conflicts: tuple[str, ...]
    pending: tuple[str, ...]
    complete: bool
    evaluations: int
    evaluated: tuple[str, ...] | None = None

    def status(self, claim: str) -> str:
        if not self.complete:
            return "budget_exhausted"
        if self.evaluated is not None and claim not in self.evaluated:
            return "not_evaluated"
        if claim in self.conflicts:
            return "conflict"
        if claim in self.support:
            return "supported"
        if claim in self.pending:
            return "provisional"
        return "unknown"


    def support_shape(self, claim: str) -> dict[str, Any] | None:
        """Compact description of current support, not independent truth.

        Distinct root triples can share the same origin. Count minimal origin
        sets and detect shared dependencies without repeating proof traversal.
        Disjoint origin sets do not establish epistemic independence.
        """
        if self.status(claim) != "supported":
            return None
        bases = self.support.get(claim, ())
        if not 1 <= len(bases) <= 16 or any(not basis or len(basis)>128 for basis in bases):
            return None
        origin_sets = {frozenset(root[0] for root in basis) for basis in bases}
        minimal = [group for group in origin_sets if not any(other < group for other in origin_sets)]
        common = set.intersection(*(set(group) for group in minimal))
        return {
            "proof_bases": len(bases),
            "minimal_origin_sets": len(minimal),
            "min_origins": min(map(len,minimal)),
            "shared_origin_count": len(common),
            "has_disjoint_origin_sets": any(not left & right for i,left in enumerate(minimal)
                                            for right in minimal[i+1:]),
        }


def reason_snapshot(scope: str, premises: tuple[ReviewedPremise, ...],
                    current_revisions: dict[str, str],
                    justifications: tuple[Justification, ...],
                    incompatible: tuple[tuple[str, str], ...] = (), *,
                    focus: tuple[str, ...] | None = None) -> ReasonSnapshot:
    """Experimental bounded reason maintenance over explicit reviewed inputs.

    Each justification is an AND, multiple justifications for a claim are OR.
    Support is a minimal set of original (origin, revision, claim) triples;
    circulation cannot create new originating evidence. A caller must supply
    authenticated, scoped revision selections and approved justifications.
    This routine neither resolves semantic conflicts nor writes any records.
    A focus restricts activation to the question, its ancestors and competing
    claims, without treating dormant records as invalid. An out-of-budget
    snapshot must not be used as partial knowledge.
    """
    def key(value):
        return isinstance(value, str) and 0 < len(value) <= 128 and bool(value.strip())

    if (not key(scope) or not isinstance(premises, tuple)
            or not isinstance(justifications, tuple) or not isinstance(incompatible, tuple)
            or not isinstance(current_revisions, dict)):
        raise ValueError("A bounded scoped snapshot is required.")
    if (len(premises) > 128 or len(justifications) > 64
            or len(incompatible) > 32 or len(current_revisions) > 128):
        return ReasonSnapshot(scope, {}, (), (), False, 0)
    if focus is not None and (not isinstance(focus, tuple) or not 1 <= len(focus) <= 32
                              or not all(key(c) for c in focus)):
        raise ValueError("Focus needs a small set of explicit claim identifiers.")
    if any(not key(k) or not key(v) for k, v in current_revisions.items()):
        raise ValueError("Revision selections need explicit identifiers.")
    for row in premises:
        if (not isinstance(row, ReviewedPremise) or row.scope != scope
                or not all(key(v) for v in (row.claim, row.origin, row.revision))
                or type(row.reviewed) is not bool):
            raise ValueError("Premises must be reviewed records from this scope.")
    for rule in justifications:
        if (not isinstance(rule, Justification) or rule.scope != scope
                or not key(rule.conclusion) or not isinstance(rule.requires, tuple)
                or not 1 <= len(rule.requires) <= 8
                or not all(key(x) for x in rule.requires)):
            raise ValueError("Justifications need explicit nonempty scoped premises.")
    for pair in incompatible:
        if (not isinstance(pair, tuple) or len(pair) != 2
                or not all(key(x) for x in pair) or pair[0] == pair[1]):
            raise ValueError("Conflicts must be explicit pairs of distinct claims.")

    # Deduplicate copied source facts/rules. Revisions are selected externally;
    # merely receiving a newer document does not change reviewed knowledge.
    selected = [p for p in premises if current_revisions.get(p.origin) == p.revision]
    pending = tuple(sorted({p.claim for p in selected if not p.reviewed}))
    roots = {(p.claim, (p.origin, p.revision, p.claim)) for p in selected if p.reviewed}
    rules = sorted({(r.conclusion, tuple(sorted(set(r.requires)))) for r in justifications})
    exclusions = sorted({tuple(sorted(pair)) for pair in incompatible})
    evaluated = None
    if focus is not None:
        # Activation is relevance only, not a change in a source's validity.
        # Walk back through every alternative's prerequisites, and through
        # explicit potential conflicts, until no new relevant claims remain.
        dependencies = {}
        for claim, required in rules:
            dependencies.setdefault(claim, set()).update(required)
        for a, b in exclusions:
            dependencies.setdefault(a, set()).add(b)
            dependencies.setdefault(b, set()).add(a)
        needed = set(focus)
        queue = list(focus)
        while queue:
            for other in sorted(dependencies.get(queue.pop(), ())):
                if other not in needed:
                    needed.add(other)
                    queue.append(other)
        evaluated = tuple(sorted(needed))
        roots = {(claim, token) for claim, token in roots if claim in needed}
        rules = [(claim, req) for claim, req in rules if claim in needed]
        exclusions = [pair for pair in exclusions if all(c in needed for c in pair)]
        pending = tuple(c for c in pending if c in needed)
    work = 0

    class BudgetExceeded(Exception):
        pass

    def step():
        nonlocal work
        work += 1
        if work > 4096:
            raise BudgetExceeded

    def closure(blocked):
        support = {}

        def add(claim, basis):
            if claim in blocked:
                return False
            alternatives = support.setdefault(claim, set())
            # Discard a path that only adds redundant ancestors; cycles with
            # no roots never enter the closure. Keep alternative valid bases.
            if any(old <= basis for old in alternatives):
                return False
            alternatives.difference_update(old for old in tuple(alternatives) if basis < old)
            alternatives.add(basis)
            if len(alternatives) > 16:
                raise BudgetExceeded
            return True

        for claim, root in sorted(roots):
            step()
            add(claim, frozenset((root,)))
        changed = True
        while changed:
            changed = False
            for conclusion, required in rules:
                step()
                if conclusion in blocked or any(p not in support for p in required):
                    continue
                buckets = [tuple(sorted(support[p], key=lambda b: tuple(sorted(b))))
                           for p in required]
                for combination in product(*buckets):
                    step()
                    changed |= add(conclusion, frozenset().union(*combination))
        return support

    try:
        initial = closure(set())
        # A contradiction is a review request, not permission to pick a winner.
        # Conservatively remove both disputed premises and dependent paths.
        # Disjoint, independently supported claims survive.
        blocked = {c for pair in exclusions if all(v in initial for v in pair) for c in pair}
        support = closure(blocked) if blocked else initial
    except BudgetExceeded:
        return ReasonSnapshot(scope, {}, (), pending, False, work, evaluated)
    stable = {claim: tuple(sorted(tuple(sorted(basis)) for basis in alternatives))
              for claim, alternatives in sorted(support.items())}
    return ReasonSnapshot(scope, stable, tuple(sorted(blocked)), pending, True, work, evaluated)


@dataclass(frozen=True)
class HypotheticalPremise:
    """A syntactically admitted assumption, not independently reviewed evidence."""
    claim: str
    clause: str


def hypothetical_snapshot(premises: tuple[HypotheticalPremise, ...],
                          rules: tuple[Justification, ...],
                          incompatible: tuple[tuple[str, str], ...],
                          focus: tuple[str, ...]) -> ReasonSnapshot:
    """Reuse the bounded proof kernel ONLY for an isolated supplied scenario.

    No curated claim, live source, memory or review is created. A supported
    result means derivable under the supplied assumptions, not verified true.
    Repeated identical assertions share an assumption token. The caller must
    validate the entire input grammar and label any response conditional.
    """
    from hashlib import sha256
    scope = "hypothetical-turn"
    if not isinstance(premises, tuple) or len(premises) > 128:
        return ReasonSnapshot(scope, {}, (), (), False, 0)
    rows = []
    for premise in premises:
        if (not isinstance(premise, HypotheticalPremise) or
                not isinstance(premise.clause, str) or not 0 < len(premise.clause) <= 2000):
            raise ValueError("Explicit bounded hypothetical clauses required.")
        token = sha256(" ".join(premise.clause.casefold().split()).encode()).hexdigest()
        # This in-memory kernel record admits an assumption for a proof. Its
        # origin and scope cannot be confused with an actual reviewed source.
        rows.append(ReviewedPremise(scope, premise.claim, "assumption:" + token, "turn", True))
    revisions = {p.origin: p.revision for p in rows}
    return reason_snapshot(scope, tuple(rows), revisions, rules, incompatible, focus=focus)
