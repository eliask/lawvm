"""First-link carrier: the pre-claim candidate set.

The second link conserves the *alternatives* a resolver chose among, before any
one is promoted to a :class:`CandidateClaim`. A claim already carries
``candidate_set_hash``, so claims cannot be the candidate-set leaves without a
circular identity (sol permit design 2026-07-16 §4.2). This module instead
carries a nested :class:`CandidateRecord` whose materiality is committed through
the *shared* :func:`~lawvm.core.promotion_chain_carriers.materiality.operation_materiality_body`
canonicalizer — so a selected candidate's materiality commitment is byte-for-byte
the one the later claim recomputes, and materiality cannot silently change after
the set is closed.

Reuses :class:`~lawvm.core.filter_result.FilterResult` (accepted / rejected /
pending conservation) and the closed
:class:`~lawvm.core.candidate_set_coverage.CandidateSetCoverage` vocabulary
verbatim; no new coverage-status or candidate identity is minted. Roots use the
substrate algebra (``leaf_hash`` / ``set_root`` / ``map_root``) directly.

EVIDENCE ONLY — authorizes nothing. Per sol's step-2 review (2026-07-16): the
coverage certificate is bound to the actual accepted population; the three lanes
are validated as a disjoint partition (cross-lane and within-lane duplication are
typed blocking residuals, never silently pre-deduplicated); the full accepted /
rejected / pending lanes are transported so a consumer can recompute the
advertised root and ``is_mintable``; and only the closed declared coverage fields
enter the coverage leaf (open ``detail`` cannot change the commitment).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from lawvm.core.candidate_set_coverage import (
    CANDIDATE_SET_COMPLETE,
    CandidateSetCoverage,
)
from lawvm.core.filter_result import FilterResult, PendingItem, RejectedItem
from lawvm.substrate.roots import leaf_hash, map_root, set_root

from .hashing import (
    JsonValue,
    SCHEMA_CANDIDATE_SET,
    _DOMAIN_CANDIDATE_RECORD,
    _DOMAIN_CANDIDATE_SET,
    _DOMAIN_CANDIDATE_SET_COVERAGE,
    _DOMAIN_CANDIDATE_SET_PENDING,
    _DOMAIN_CANDIDATE_SET_REJECTED,
    _DOMAIN_CANDIDATE_SET_RESIDUAL,
    _DOMAIN_MUTATION_REGION,
    _DOMAIN_OPERATION_MATERIALITY,
    _normalize_address,
    _normalize_required,
    _normalize_set,
    _require_enum,
    _require_hash,
    content_address,
    detail_commitment,
)
from .materiality import operation_materiality_body
from .types import EffectiveTimeScope, PayloadMaterialityKind, PromotionResidual

_DOMAIN_COVERAGE_DETAIL = "promotion_candidate_set_coverage_detail"
_DOMAIN_CANDIDATE_MULTIPLICITY_DETAIL = "promotion_candidate_set_multiplicity_detail"

@dataclass(frozen=True, slots=True, match_args=False)
class CandidateRecord:
    """One alternative legal-operation interpretation, pre-claim.

    Carries exactly the materiality inputs a later :class:`CandidateClaim` needs.
    Normalizes them with the same shared helpers the claim uses, so
    ``operation_materiality_commitment`` here equals the claim's for identical
    inputs (the property a verifier relies on).
    """

    candidate_id: str
    action_family: str
    target_address: tuple[tuple[str, str], ...]
    target_region: tuple[str, ...]
    payload_materiality_kind: PayloadMaterialityKind
    payload_materiality_commitment: str
    effective_time_scope: EffectiveTimeScope
    extent_commitment: str
    branch_id: str
    authority_regime: str
    jurisdiction: str
    expected_migration_paths: tuple[str, ...] = ()
    expected_recovery_paths: tuple[str, ...] = ()
    expected_editorial_projection_paths: tuple[str, ...] = ()
    target_region_commitment: str = field(init=False)
    operation_materiality_commitment: str = field(init=False)
    candidate_record_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        _require_enum(
            self.payload_materiality_kind,
            PayloadMaterialityKind,
            "payload_materiality_kind",
        )
        if not isinstance(self.effective_time_scope, EffectiveTimeScope):
            raise TypeError("effective_time_scope must be EffectiveTimeScope")
        object.__setattr__(self, "candidate_id", _normalize_required(self.candidate_id, "candidate_id"))
        object.__setattr__(self, "action_family", _normalize_required(self.action_family, "action_family"))
        object.__setattr__(self, "target_address", _normalize_address(self.target_address))
        region = _normalize_set(self.target_region, "target_region")
        if not region:
            raise ValueError("target_region must not be empty")
        object.__setattr__(self, "target_region", region)
        object.__setattr__(self, "payload_materiality_commitment",
            _require_hash(self.payload_materiality_commitment, "payload_materiality_commitment"),
        )
        object.__setattr__(self, "extent_commitment", _require_hash(self.extent_commitment, "extent_commitment"))
        object.__setattr__(self, 'branch_id', _normalize_required(self.branch_id, 'branch_id'))
        object.__setattr__(self, 'authority_regime', _normalize_required(self.authority_regime, 'authority_regime'))
        object.__setattr__(self, 'jurisdiction', _normalize_required(self.jurisdiction, 'jurisdiction'))
        object.__setattr__(self, 'expected_migration_paths', _normalize_set(self.expected_migration_paths, 'expected_migration_paths'))
        object.__setattr__(self, 'expected_recovery_paths', _normalize_set(self.expected_recovery_paths, 'expected_recovery_paths'))
        object.__setattr__(self, 'expected_editorial_projection_paths', _normalize_set(self.expected_editorial_projection_paths, 'expected_editorial_projection_paths'))
        # target_region_commitment + operation_materiality_commitment use the
        # promotion content_address recipe the claim uses — required for equality.
        object.__setattr__(self, "target_region_commitment",
            content_address(_DOMAIN_MUTATION_REGION, list(self.target_region)),
        )
        object.__setattr__(self, "operation_materiality_commitment",
            content_address(_DOMAIN_OPERATION_MATERIALITY, self._materiality_body()),
        )
        object.__setattr__(self, "candidate_record_leaf_hash",
            leaf_hash(_DOMAIN_CANDIDATE_RECORD, self._identity_body()),
        )

    def _materiality_body(self) -> dict[str, JsonValue]:
        return operation_materiality_body(
            candidate_id=self.candidate_id,
            action_family=self.action_family,
            target_address=self.target_address,
            target_region_commitment=self.recompute_target_region_commitment(),
            payload_materiality_kind=self.payload_materiality_kind,
            payload_materiality_commitment=self.payload_materiality_commitment,
            effective_time_scope=self.effective_time_scope,
            extent_commitment=self.extent_commitment,
            branch_id=self.branch_id,
            authority_regime=self.authority_regime,
            jurisdiction=self.jurisdiction,
            expected_migration_paths=self.expected_migration_paths,
            expected_recovery_paths=self.expected_recovery_paths,
            expected_editorial_projection_paths=self.expected_editorial_projection_paths,
        )

    def recompute_target_region_commitment(self) -> str:
        return content_address(_DOMAIN_MUTATION_REGION, list(self.target_region))

    def recompute_operation_materiality_commitment(self) -> str:
        return content_address(_DOMAIN_OPERATION_MATERIALITY, self._materiality_body())

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            **self._materiality_body(),
            "target_region": list(self.target_region),
            "operation_materiality_commitment": self.operation_materiality_commitment,
        }

    def recompute_leaf_hash(self) -> str:
        return leaf_hash(_DOMAIN_CANDIDATE_RECORD, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "candidate_record_leaf_hash": self.candidate_record_leaf_hash,
        }


def _rejected_body(rejected: RejectedItem[CandidateRecord]) -> dict[str, JsonValue]:
    return {
        "item": rejected.item._identity_body(),
        "reason": rejected.reason,
        "reason_code": rejected.reason_code,
        "blocking": rejected.blocking,
    }


def _pending_body(pending: PendingItem[CandidateRecord]) -> dict[str, JsonValue]:
    return {
        "item": pending.item._identity_body(),
        "reason": pending.reason,
        "reason_code": pending.reason_code,
        "condition": pending.condition,
    }


def _coverage_projection(coverage: CandidateSetCoverage) -> dict[str, JsonValue]:
    """Closed projection of the DECLARED coverage fields only.

    The open ``detail`` mapping is deliberately excluded: it must be empty after
    named normalization (an unnormalized detail is a typed residual), and it must
    never be able to change the coverage commitment.
    """

    return {
        "scope_id": coverage.scope_id,
        "candidate_set_kind": coverage.candidate_set_kind,
        "phase": coverage.phase,
        "rule_id": coverage.rule_id,
        "reason": coverage.reason,
        "completeness_status": str(coverage.completeness_status),
        "candidate_count": coverage.candidate_count,
        "candidate_ids": list(coverage.candidate_ids),
        "missing_candidate_count": coverage.missing_candidate_count,
        "selected_candidate_ids": list(coverage.selected_candidate_ids),
        "blocker_counts": {
            key: _admit_blocker_count(value)
            for key, value in coverage.blocker_counts.items()
        },
        "blocker_families": list(coverage.blocker_families),
        "next_promotion_allowed": coverage.next_promotion_allowed,
        "next_promotion_requires": list(coverage.next_promotion_requires),
    }


def _admit_blocker_count(value: object) -> int:
    """Admit an exact blocker count from closed coverage (``bool`` rejected)."""
    if type(value) is int:
        return value
    raise TypeError(
        "blocker_counts values require type(x) is int "
        f"(bool rejected); got {type(value).__name__}"
    )


def _detail_commitment(detail: Mapping[str, JsonValue]) -> str:
    return detail_commitment(_DOMAIN_COVERAGE_DETAIL, detail)


@dataclass(frozen=True, slots=True, match_args=False)
class CandidateSet:
    """Conserved set of candidate interpretations for one resolution scope.

    ``is_mintable`` (evidence property, not consumed for authority here) requires
    at least one accepted candidate, a ``complete`` coverage status whose declared
    population exactly matches the accepted lane, no pending candidates, no
    blocking rejected record, and no open/blocking residual. It is a necessary —
    not sufficient — condition the dossier later re-checks against the selected
    claim.
    """

    construction_family: str
    scope_id: str
    candidates: FilterResult[CandidateRecord]
    coverage: CandidateSetCoverage
    generator_fingerprint: str
    residuals: tuple[PromotionResidual, ...] = ()
    all_residuals: tuple[PromotionResidual, ...] = field(init=False)
    candidate_set_hash: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.candidates, FilterResult):
            raise TypeError("candidates must be a FilterResult[CandidateRecord]")
        if not isinstance(self.coverage, CandidateSetCoverage):
            raise TypeError("coverage must be a CandidateSetCoverage")
        for lane_name, lane in (
            ("accepted_items", self.candidates.accepted_items),
            ("rejected_payloads", self.candidates.rejected_payloads),
            ("pending_payloads", self.candidates.pending_payloads),
        ):
            for index, record in enumerate(lane):
                if not isinstance(record, CandidateRecord):
                    raise TypeError(f"candidates.{lane_name}[{index}] must be a CandidateRecord")
        caller_residuals = tuple(self.residuals)
        for index, residual in enumerate(caller_residuals):
            if not isinstance(residual, PromotionResidual):
                raise TypeError(f"residuals[{index}] must be a PromotionResidual")
        object.__setattr__(self, 'construction_family', _normalize_required(self.construction_family, 'construction_family'))
        object.__setattr__(self, 'scope_id', _normalize_required(self.scope_id, 'scope_id'))
        object.__setattr__(self, "generator_fingerprint",
            _require_hash(self.generator_fingerprint, "generator_fingerprint"),
        )
        object.__setattr__(self, "residuals", caller_residuals)
        object.__setattr__(self, "all_residuals", self._aggregate_residuals())
        object.__setattr__(self, "candidate_set_hash",
            map_root(_DOMAIN_CANDIDATE_SET, self._root_mapping()),
        )

    def _accepted_ids(self) -> list[str]:
        return [record.candidate_id for record in self.candidates.accepted_items]

    def _aggregate_residuals(self) -> tuple[PromotionResidual, ...]:
        aggregated: list[PromotionResidual] = list(self.residuals)

        def add(code: str, subject_id: str = "", detail_hash: str = "") -> None:
            aggregated.append(
                PromotionResidual(
                    code=code,
                    blocking=True,
                    subject_id=subject_id or self.scope_id,
                    detail_hash=detail_hash,
                )
            )

        caller_counts: dict[str, int] = {}
        for residual in self.residuals:
            caller_counts[residual.residual_id] = (caller_counts[residual.residual_id] if residual.residual_id in caller_counts else 0) + 1
        for residual_id, occurrence_count in sorted(caller_counts.items()):
            if occurrence_count < 2:
                continue
            add(
                "candidate_set_duplicate_caller_residual",
                subject_id=residual_id,
                detail_hash=detail_commitment(
                    _DOMAIN_CANDIDATE_MULTIPLICITY_DETAIL,
                    {
                        "residual_id": residual_id,
                        "occurrence_count": occurrence_count,
                    },
                ),
            )

        # Coverage detail must be empty; when it is not, commit the actual detail
        # so different unnormalized details yield different residuals.
        coverage_detail = dict(self.coverage.detail)
        if coverage_detail:
            add("candidate_set_coverage_detail_not_empty", detail_hash=_detail_commitment(coverage_detail))

        # Lane partition: a candidate id must live in exactly one lane, and no lane
        # may carry it twice. This defeats silent cross-lane / within-lane
        # duplication that pre-`set_root` de-duplication would otherwise erase.
        lane_ids = {
            "accepted": [r.candidate_id for r in self.candidates.accepted_items],
            "rejected": [r.item.candidate_id for r in self.candidates.rejected_items],
            "pending": [r.item.candidate_id for r in self.candidates.pending_items],
        }
        for lane, ids in lane_ids.items():
            occurrence_counts: dict[str, int] = {}
            for candidate_id in ids:
                occurrence_counts[candidate_id] = (occurrence_counts[candidate_id] if candidate_id in occurrence_counts else 0) + 1
            for candidate_id, occurrence_count in sorted(occurrence_counts.items()):
                if occurrence_count < 2:
                    continue
                add(
                    f"candidate_set_duplicate_{lane}_candidate",
                    subject_id=candidate_id,
                    detail_hash=detail_commitment(
                        _DOMAIN_CANDIDATE_MULTIPLICITY_DETAIL,
                        {
                            "lane": lane,
                            "candidate_id": candidate_id,
                            "occurrence_count": occurrence_count,
                        },
                    ),
                )
        multi_lane = {
            candidate_id
            for candidate_id in set().union(*(set(ids) for ids in lane_ids.values()))
            if sum(candidate_id in set(ids) for ids in lane_ids.values()) > 1
        }
        for candidate_id in sorted(multi_lane):
            add("candidate_set_candidate_in_multiple_lanes", subject_id=candidate_id)

        # Coverage population binding: a set that claims complete coverage must
        # bind exactly the accepted population (count + ids), and every selected id
        # must occur exactly once among accepted candidates.
        accepted_ids = lane_ids["accepted"]
        if self.coverage.scope_id != self.scope_id:
            add("candidate_set_coverage_scope_mismatch")
        if len(self.coverage.candidate_ids) != len(set(self.coverage.candidate_ids)):
            add("candidate_set_coverage_duplicate_candidate_id")
        if self.coverage.candidate_count != len(self.coverage.candidate_ids):
            add("candidate_set_coverage_declared_count_mismatch")
        if self.coverage.completeness_status == CANDIDATE_SET_COMPLETE:
            if self.coverage.missing_candidate_count != 0:
                add("candidate_set_coverage_complete_with_missing_candidates")
            if set(self.coverage.candidate_ids) != set(accepted_ids):
                add("candidate_set_coverage_population_mismatch")
            if self.coverage.candidate_count != len(accepted_ids):
                add("candidate_set_coverage_count_mismatch")
            # A set that claims complete coverage may not simultaneously declare
            # outstanding blockers, unmet promotion requirements, or that the next
            # promotion step is not yet allowed — those declared coverage fields
            # otherwise let is_mintable ignore a self-contradictory certificate.
            if self.coverage.blocker_counts or self.coverage.blocker_families:
                add("candidate_set_coverage_declares_blockers")
            if self.coverage.next_promotion_requires:
                add("candidate_set_coverage_declares_unmet_requirements")
            if not self.coverage.next_promotion_allowed:
                add("candidate_set_coverage_promotion_not_allowed")
        for selected in self.coverage.selected_candidate_ids:
            if accepted_ids.count(selected) != 1:
                add("candidate_set_selected_not_uniquely_accepted", subject_id=selected)

        deduped = {residual.residual_id: residual for residual in aggregated}
        return tuple(sorted(deduped.values(), key=lambda item: item.residual_id))

    def _header_leaf(self) -> str:
        return leaf_hash(
            _DOMAIN_CANDIDATE_SET,
            {
                "schema": SCHEMA_CANDIDATE_SET,
                "authority_plane": "evidence",
                "authorizes_mutation": False,
                "construction_family": self.construction_family,
                "scope_id": self.scope_id,
                "generator_fingerprint": self.generator_fingerprint,
            },
        )

    def _root_mapping(self) -> dict[str, str]:
        accepted_leaves = sorted(record.recompute_leaf_hash() for record in self.candidates.accepted_items)
        rejected_leaves = sorted(
            leaf_hash(_DOMAIN_CANDIDATE_SET_REJECTED, _rejected_body(rejected))
            for rejected in self.candidates.rejected_items
        )
        pending_leaves = sorted(
            leaf_hash(_DOMAIN_CANDIDATE_SET_PENDING, _pending_body(pending))
            for pending in self.candidates.pending_items
        )
        residual_ids = sorted(residual.residual_id for residual in self._aggregate_residuals())
        return {
            "header": self._header_leaf(),
            # Duplicate leaves are already turned into blocking residuals above
            # (which change the residual root), so de-duplicating here for the
            # substrate set-root does not hide multiplicity from the identity.
            "accepted": set_root(_DOMAIN_CANDIDATE_RECORD, sorted(set(accepted_leaves))),
            "rejected": set_root(_DOMAIN_CANDIDATE_SET_REJECTED, sorted(set(rejected_leaves))),
            "pending": set_root(_DOMAIN_CANDIDATE_SET_PENDING, sorted(set(pending_leaves))),
            "coverage": leaf_hash(_DOMAIN_CANDIDATE_SET_COVERAGE, _coverage_projection(self.coverage)),
            "residuals": set_root(_DOMAIN_CANDIDATE_SET_RESIDUAL, residual_ids),
        }

    @property
    def is_mintable(self) -> bool:
        if not self.candidates.accepted_items:
            return False
        if self.coverage.completeness_status != CANDIDATE_SET_COMPLETE:
            return False
        if self.candidates.pending_items:
            return False
        if any(rejected.blocking for rejected in self.candidates.rejected_items):
            return False
        return not any(residual.is_open_blocking for residual in self.all_residuals)

    def recompute_all_residuals(self) -> tuple[PromotionResidual, ...]:
        """Return the live aggregate rather than the construction snapshot."""

        return self._aggregate_residuals()

    def recompute_mintability(self) -> bool:
        """Re-evaluate local mintability from the live candidate graph."""

        if not self.candidates.accepted_items:
            return False
        if self.coverage.completeness_status != CANDIDATE_SET_COMPLETE:
            return False
        if self.candidates.pending_items:
            return False
        if any(rejected.blocking for rejected in self.candidates.rejected_items):
            return False
        return not any(residual.is_open_blocking for residual in self.recompute_all_residuals())

    def recompute_hash(self) -> str:
        return map_root(_DOMAIN_CANDIDATE_SET, self._root_mapping())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        # Preserve every occurrence. Multiplicity is a blocking, count-committed
        # residual, and transport retains the population needed to reconstruct it.
        accepted = sorted(
            (record.to_canonical_dict() for record in self.candidates.accepted_items),
            key=lambda body: str(body["candidate_record_leaf_hash"]),
        )
        rejected = sorted(
            (
                {
                    **_rejected_body(item),
                    "leaf_hash": leaf_hash(
                        _DOMAIN_CANDIDATE_SET_REJECTED,
                        _rejected_body(item),
                    ),
                }
                for item in self.candidates.rejected_items
            ),
            key=lambda body: str(body["leaf_hash"]),
        )
        pending = sorted(
            (
                {
                    **_pending_body(item),
                    "leaf_hash": leaf_hash(
                        _DOMAIN_CANDIDATE_SET_PENDING,
                        _pending_body(item),
                    ),
                }
                for item in self.candidates.pending_items
            ),
            key=lambda body: str(body["leaf_hash"]),
        )
        return {
            "schema": SCHEMA_CANDIDATE_SET,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "construction_family": self.construction_family,
            "scope_id": self.scope_id,
            "generator_fingerprint": self.generator_fingerprint,
            "candidate_set_hash": self.candidate_set_hash,
            "accepted_candidates": accepted,
            "rejected_candidates": rejected,
            "pending_candidates": pending,
            "coverage": _coverage_projection(self.coverage),
            "residual_ids": [residual.residual_id for residual in self.all_residuals],
            "caller_residuals": [residual.to_canonical_dict() for residual in self.residuals],
            "is_mintable": self.is_mintable,
        }
