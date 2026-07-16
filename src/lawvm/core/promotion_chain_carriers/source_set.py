"""First-link carrier: the typed source-witness set.

The promotion chain's first link is the set of source witnesses the whole
dossier stands on. The being-deleted NEW fork independently sorted only
``source_unit_ids`` while keeping parallel manifestation/role/lane/span tuples,
destroying per-source correspondence (sol permit design 2026-07-16 §4.1). This
carrier repairs that: each :class:`SourceWitnessRecord` binds one source
record + manifestation + extracted unit + lane-selection evidence together, and
the record fields never travel in separate arrays.

Reuses the substrate source-plane identities verbatim
(:class:`~lawvm.substrate.source.SourceRecord` /
:class:`~lawvm.substrate.source.SourceManifestation` /
:class:`~lawvm.substrate.source.SourceUnit`), the shared
:class:`~lawvm.core.source_lane.SourceLaneSelectionEvidence`, and the promotion
:class:`~lawvm.core.promotion_chain_carriers.types.PromotionResidual` — no new
missing-row identity is minted. Roots use the substrate algebra
(``leaf_hash`` / ``set_root``) directly.

This carrier is EVIDENCE ONLY. It authorizes nothing. Construction records even
an incomplete or link-inconsistent set (as typed residuals) so a verifier can
return a typed rejection rather than dropping it — and, per sol's step-2 review
(2026-07-16), identity is recomputed live from the records on every
``recompute_id()`` so a post-construction nested mutation cannot pass a stale
cached root.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum

from lawvm.core.source_lane import SourceLaneSelectionEvidence
from lawvm.substrate.roots import leaf_hash, set_root
from lawvm.substrate.source import (
    SourceManifestation,
    SourceRecord,
    SourceRole,
    SourceUnit,
)

from .hashing import (
    JsonValue,
    SCHEMA_SOURCE_WITNESS_SET,
    _DOMAIN_SOURCE_WITNESS_RECORD,
    _DOMAIN_SOURCE_WITNESS_SET,
    _require_hash,
    detail_commitment,
)
from .types import PromotionResidual

_KNOWN_SOURCE_ROLES: frozenset[str] = frozenset(role.value for role in SourceRole)
_DOMAIN_SOURCE_LANE_DETAIL = "promotion_source_witness_lane_detail"

# The closed set of lane-attempt statuses that actually denote a SUCCESSFUL
# selection. A prefix test on "selected" is unsafe: production evidence carries
# failure statuses like "selected_parse_failed" and context-only markers like
# "context_selected_not_payload". Anything outside this set fails closed (the
# witness gets a typed residual); a new success status must be added here
# deliberately rather than admitted implicitly.
_LANE_SUCCESS_STATUSES: frozenset[str] = frozenset(
    {"selected", "selected_existing_identical"}
)


def _lane_selection_body(evidence: SourceLaneSelectionEvidence) -> dict[str, JsonValue]:
    """Closed canonical projection of the lane-selection evidence.

    Only the typed declared fields cross this waist. The free-form ``detail``
    mappings on the evidence and each attempt are intentionally excluded here and
    separately captured (with a content commitment) by the record; an
    unnormalized ``detail`` becomes a blocking residual carrying that commitment
    rather than open JSON at the promotion waist.
    """

    return {
        "rule_id": evidence.rule_id,
        "phase": evidence.phase,
        "reason": evidence.reason,
        "selected_lane": evidence.selected_lane,
        "selected_locator": evidence.selected_locator,
        "blocking": evidence.blocking,
        "strict_disposition": evidence.strict_disposition,
        "quirks_disposition": str(evidence.quirks_disposition.value),
        "attempts": [
            {
                "lane": attempt.lane,
                "locator": attempt.locator,
                "lane_attempt_status": attempt.lane_attempt_status,
            }
            for attempt in evidence.attempts
        ],
    }


def _detail_commitment(detail: Mapping[str, object]) -> str:
    return detail_commitment(_DOMAIN_SOURCE_LANE_DETAIL, detail)


@dataclass(frozen=True, slots=True)
class SourceWitnessRecord:
    """One source witness: record + manifestation + extracted unit + lane choice.

    Construction verifies the three parent-edge links, the source-role
    vocabulary, the lane coherence (not blocking, a lane actually selected, the
    selected locator proven against the manifestation), and lane-detail
    emptiness; any failure is captured as a typed blocking residual (never a
    silent pass, never a raise). The record's leaf hash commits the complete
    projection AND the residual ids, so two records that differ only in a
    rejected detail do not collapse to the same leaf.
    """

    source_record: SourceRecord
    source_unit: SourceUnit
    manifestation: SourceManifestation
    lane_selection: SourceLaneSelectionEvidence
    residuals: tuple[PromotionResidual, ...] = field(init=False)
    record_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.source_record, SourceRecord):
            raise TypeError("source_record must be a SourceRecord")
        if not isinstance(self.source_unit, SourceUnit):
            raise TypeError("source_unit must be a SourceUnit")
        if not isinstance(self.manifestation, SourceManifestation):
            raise TypeError("manifestation must be a SourceManifestation")
        if not isinstance(self.lane_selection, SourceLaneSelectionEvidence):
            raise TypeError("lane_selection must be a SourceLaneSelectionEvidence")

        object.__setattr__(
            self,
            "residuals",
            tuple(sorted(self._compute_residuals(), key=lambda item: item.residual_id)),
        )
        object.__setattr__(
            self,
            "record_leaf_hash",
            leaf_hash(_DOMAIN_SOURCE_WITNESS_RECORD, self._identity_body()),
        )

    def _compute_residuals(self) -> list[PromotionResidual]:
        residuals: list[PromotionResidual] = []
        subject = self.source_unit.source_unit_id

        def add(code: str, detail_hash: str = "") -> None:
            residuals.append(
                PromotionResidual(
                    code=code, blocking=True, subject_id=subject, detail_hash=detail_hash
                )
            )

        if self.manifestation.source_record_id != self.source_record.source_record_id:
            add("source_witness_manifestation_record_mismatch")
        if self.source_unit.manifestation_id != self.manifestation.manifestation_id:
            add("source_witness_unit_manifestation_mismatch")
        if self.source_unit.source_record_id != self.source_record.source_record_id:
            add("source_witness_unit_record_mismatch")

        # The unit's source role must be a member of the closed substrate
        # vocabulary — an unknown role (e.g. "verified_authority") is never a
        # valid witness. SourceRole is (str, Enum), so take .value for members and
        # the raw string for anything a caller passed unqualified.
        raw_role = self.source_unit.source_role
        role = raw_role.value if isinstance(raw_role, Enum) else str(raw_role)
        if role not in _KNOWN_SOURCE_ROLES:
            add("source_witness_unknown_source_role")

        # Lane coherence: a blocking lane, a lane that selected nothing, a lane
        # whose selected attempt did not actually succeed, and an unproved locator
        # relationship each defeat the witness. There is no typed locator-transform
        # relation yet, so the ACTUAL successful attempt AND the declared selected
        # locator must both byte-match the manifestation locator — an empty,
        # mismatched, or elsewhere-pointing locator is UNPROVEN (fails closed)
        # rather than silently accepted. Success and locator are NOT independent:
        # the attempt that succeeded must be the one that witnessed the bytes.
        selected_lane = self.lane_selection.selected_lane
        man_locator = str(self.manifestation.locator.value)
        if self.lane_selection.blocking:
            add("source_witness_lane_blocking")
        if selected_lane.startswith("no_source_lane_selected_"):
            add("source_witness_no_lane_selected")
        else:
            successful = [
                attempt
                for attempt in self.lane_selection.attempts
                if attempt.lane == selected_lane
                and str(attempt.lane_attempt_status) in _LANE_SUCCESS_STATUSES
            ]
            if not successful:
                add("source_witness_selected_lane_not_successful")
            elif not any(str(attempt.locator) == man_locator for attempt in successful):
                # A lane succeeded, but its own locator never witnessed this
                # manifestation's bytes.
                add("source_witness_locator_relation_unverified")
        if str(self.lane_selection.selected_locator or "") != man_locator:
            add("source_witness_locator_relation_unverified")

        # The free-form detail waist must be empty after named normalization; when
        # it is not, the residual carries a commitment to the actual detail so two
        # different unnormalized details do not collapse to one residual.
        selection_detail = dict(self.lane_selection.detail)
        if selection_detail:
            add("source_witness_lane_detail_not_empty", _detail_commitment(selection_detail))
        attempt_details = {
            f"attempt_{index}": dict(attempt.detail)
            for index, attempt in enumerate(self.lane_selection.attempts)
            if dict(attempt.detail)
        }
        if attempt_details:
            add(
                "source_witness_lane_attempt_detail_not_empty",
                _detail_commitment(attempt_details),
            )
        return residuals

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "source_record": self.source_record.to_canonical_dict(),
            "manifestation": self.manifestation.to_canonical_dict(),
            "source_unit": self.source_unit.to_canonical_dict(),
            "lane_selection": _lane_selection_body(self.lane_selection),
            "residual_ids": [residual.residual_id for residual in self.residuals],
        }

    def recompute_leaf_hash(self) -> str:
        return leaf_hash(_DOMAIN_SOURCE_WITNESS_RECORD, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "record_leaf_hash": self.record_leaf_hash,
        }


@dataclass(frozen=True, slots=True)
class SourceWitnessSet:
    """The promotion chain's first link: a correspondence-safe set of witnesses.

    ``is_complete`` requires a non-empty record set and no open/blocking source
    residual — it is NOT merely ``not residuals``. (Missing-required-source-role
    completeness under the pinned source policy is a dossier-level check deferred
    to promotion-dossier v2, which owns the policy object.)

    Identity is recomputed live from the records on every ``recompute_id()``: the
    stored ``source_witness_record_set_root`` / ``all_residuals`` are transport
    snapshots, but a verifier that mutates a nested record and calls
    ``recompute_id()`` gets a different id than the one it is checking against.
    """

    records: tuple[SourceWitnessRecord, ...]
    source_policy_fingerprint: str
    residuals: tuple[PromotionResidual, ...] = ()
    all_residuals: tuple[PromotionResidual, ...] = field(init=False)
    source_witness_record_set_root: str = field(init=False)
    source_witness_set_id: str = field(init=False)

    def __post_init__(self) -> None:
        records = tuple(self.records)
        for index, record in enumerate(records):
            if not isinstance(record, SourceWitnessRecord):
                raise TypeError(f"records[{index}] must be a SourceWitnessRecord")
        caller_residuals = tuple(self.residuals)
        for index, residual in enumerate(caller_residuals):
            if not isinstance(residual, PromotionResidual):
                raise TypeError(f"residuals[{index}] must be a PromotionResidual")
        object.__setattr__(self, "records", records)
        object.__setattr__(
            self,
            "source_policy_fingerprint",
            _require_hash(self.source_policy_fingerprint, "source_policy_fingerprint"),
        )
        object.__setattr__(self, "residuals", caller_residuals)
        object.__setattr__(self, "all_residuals", self._aggregate_residuals())
        object.__setattr__(
            self, "source_witness_record_set_root", self._record_set_root()
        )
        object.__setattr__(
            self,
            "source_witness_set_id",
            leaf_hash(_DOMAIN_SOURCE_WITNESS_SET, self._identity_body()),
        )

    def _aggregate_residuals(self) -> tuple[PromotionResidual, ...]:
        aggregated: list[PromotionResidual] = list(self.residuals)
        for record in self.records:
            aggregated.extend(record.residuals)
        # Correspondence conflict: two records claiming the same extracted unit.
        seen: set[str] = set()
        duplicated: set[str] = set()
        for record in self.records:
            unit_id = record.source_unit.source_unit_id
            if unit_id in seen:
                duplicated.add(unit_id)
            seen.add(unit_id)
        for unit_id in sorted(duplicated):
            aggregated.append(
                PromotionResidual(
                    code="source_witness_duplicate_source_unit",
                    blocking=True,
                    subject_id=unit_id,
                )
            )
        deduped = {residual.residual_id: residual for residual in aggregated}
        return tuple(sorted(deduped.values(), key=lambda item: item.residual_id))

    def _record_set_root(self) -> str:
        distinct = sorted({record.recompute_leaf_hash() for record in self.records})
        return set_root(_DOMAIN_SOURCE_WITNESS_RECORD, distinct)

    @property
    def is_complete(self) -> bool:
        return bool(self.records) and not any(
            residual.is_open_blocking for residual in self.all_residuals
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        # Recomputed live: never trusts the cached root/residual snapshot.
        return {
            "schema": SCHEMA_SOURCE_WITNESS_SET,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "source_witness_record_set_root": self._record_set_root(),
            "source_policy_fingerprint": self.source_policy_fingerprint,
            "residual_ids": [
                residual.residual_id for residual in self._aggregate_residuals()
            ],
        }

    def recompute_id(self) -> str:
        return leaf_hash(_DOMAIN_SOURCE_WITNESS_SET, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        # De-duplicate by record leaf so the transported records match the
        # distinct-leaf basis of the set root (identity and transport agree; an
        # exact-duplicate record is already flagged by a blocking residual).
        distinct: dict[str, SourceWitnessRecord] = {}
        for record in self.records:
            distinct.setdefault(record.record_leaf_hash, record)
        ordered = sorted(distinct.values(), key=lambda record: record.record_leaf_hash)
        return {
            **self._identity_body(),
            "source_witness_set_id": self.source_witness_set_id,
            "records": [record.to_canonical_dict() for record in ordered],
            "is_complete": self.is_complete,
        }
