"""Typed, source-first UK divergence accounting.

This module is deliberately a projection seam.  It joins the rooted comparison
rows with already-owned source, effect-feed, coordinate, receipt, and mutation
evidence.  It never scans amendment prose, resolves an EID, creates an
operation, or changes replay state.

The account is total in the accounting sense: every supplied comparison row
gets exactly one closed terminal, even when a coordinate is unavailable or the
source/effect account is incomplete.  ``accounting_complete`` means that the
projection partition is internally complete; it is not replay authority.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
import hashlib
import json
from collections.abc import Sequence

from lawvm.core.assumption_register import AssumptionRegister
from lawvm.core.assumption_register import (
    assumption_register_root as compute_assumption_register_root,
)
from lawvm.core.ir import IRStatute, LegalAddress
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.statute_tree_paths import rooted_tree_path_from_legal_address
from lawvm.core.write_receipt import WriteReceipt
from lawvm.uk_legislation.effect_feed_account import UKEffectFeedAccountHead
from lawvm.uk_legislation.oracle_suspect_claim import (
    ORACLE_SUSPECT_PROOF_REJECTED_RULE_ID,
    OracleKeeperStatusWitness,
    OracleSuspectProofClaim,
    OracleSuspectProofValidation,
    validate_oracle_suspect_proof,
)
from lawvm.uk_legislation.uk_assumptions import build_uk_assumption_register
from lawvm.uk_legislation.source_state import (
    UKSourceManifestationAssessment,
    UKSourceQualityTier,
    UKSourceRootCounts,
    UKStatuteLegalTreeStatus,
)
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurability,
    UKCheckpointCommensurabilityStatus,
    UKEffectCoordinateDisposition,
    UKEffectTerminal,
)
from lawvm.uk_legislation.uk_operation_account import UKApplyTerminal
from lawvm.tools.uk_structural_comparison_v2 import (
    UKComparisonDisposition,
    UKComparisonNodeKey,
    UKComparisonProfile,
    UKComparisonRow,
    compare_snapshots,
    snapshot_from_ir,
)


UK_DIVERGENCE_ACCOUNT_RULE_ID = "uk_divergence_account.typed_causal_join_v1"
UK_DIVERGENCE_ACCOUNT_SCHEMA = "lawvm.uk_divergence_account.v2"


class UKDivergenceTerminal(StrEnum):
    """Closed terminal causes for one rooted comparison row."""

    COMPARISON_IDENTITY_COLLISION = "comparison_identity_collision"
    COMPARISON_PROFILE_DIFFERENCE = "comparison_profile_difference"
    SOURCE_ABSENT = "source_absent"
    SOURCE_METADATA_ONLY = "source_metadata_only"
    SOURCE_SCHEMA_UNSUPPORTED = "source_schema_unsupported"
    SOURCE_TYPED_EMPTY_STATE = "source_typed_empty_state"
    SOURCE_MALFORMED = "source_malformed"
    SOURCE_WRONG_MANIFESTATION = "source_wrong_manifestation"
    SOURCE_UNREADABLE = "source_unreadable"
    SOURCE_AMBIGUOUS_CHOICE = "source_ambiguous_choice"
    EFFECT_ACCOUNT_PARTIAL = "effect_account_partial"
    EFFECT_DUPLICATE_CONFLICT = "effect_duplicate_conflict"
    TEMPORAL_UNKNOWN = "temporal_unknown"
    EXTENT_APPLICATION_UNKNOWN = "extent_application_unknown"
    COORDINATE_NONCOMMENSURATE = "coordinate_noncommensurate"
    SURFACE_PARSE_RESIDUAL = "surface_parse_residual"
    TARGET_UNRESOLVED = "target_unresolved"
    PAYLOAD_UNOWNED = "payload_unowned"
    OPERATION_REJECTED = "operation_rejected"
    ORDERING_CONFLICT = "ordering_conflict"
    MUTATION_BOUNDARY_BLOCKED = "mutation_boundary_blocked"
    DETERMINISTIC_COMPILER_GAP = "deterministic_compiler_gap"
    MANUAL_COMPILATION_FRONTIER = "manual_compilation_frontier"
    ORACLE_SUSPECT_PROVED = "oracle_suspect_proved"
    ORACLE_SUSPECT_UNPROVED = "oracle_suspect_unproved"
    PRESENTATION_ONLY = "presentation_only"
    AGREEMENT_EXACT = "agreement_exact"
    EVIDENCE_CONFLICT = "evidence_conflict"


class UKDivergenceSourceStatus(StrEnum):
    """Source-manifestation status used by the causal projection.

    The post-parse statuses mirror :class:`UKStatuteLegalTreeStatus`; the
    transport/frontier values are included because a causal account may be
    emitted before a legal-tree parse exists.
    """

    ABSENT = "absent"
    AMBIGUOUS_CHOICE = "ambiguous_choice"
    TOO_SMALL = "too_small"
    MULTIPLE_CHOICES = "multiple_choices"
    PARSED_NONEMPTY = "parsed_nonempty"
    PARSED_EMPTY_TYPED_LEGAL_STATE = "parsed_empty_typed_legal_state"
    METADATA_ONLY = "metadata_only"
    SCHEMA_UNSUPPORTED = "schema_unsupported"
    MALFORMED = "malformed"
    WRONG_MANIFESTATION = "wrong_manifestation"
    UNREADABLE = "unreadable"

    @classmethod
    def from_legal_tree_status(
        cls,
        status: UKStatuteLegalTreeStatus,
    ) -> "UKDivergenceSourceStatus":
        if type(status) is not UKStatuteLegalTreeStatus:
            raise TypeError("status must be UKStatuteLegalTreeStatus")
        return cls(status.value)


@dataclass(frozen=True, slots=True)
class UKDivergenceSourceWitness:
    """Immutable source-manifestation evidence for one statute."""

    statute_id: str
    status: UKDivergenceSourceStatus
    locator: str = ""
    body_sha256: str = ""
    finding_ids: tuple[str, ...] = ()
    requested_manifestation: str = ""
    source_quality_tier: UKSourceQualityTier | None = None
    schema_identity: str = ""
    root_counts: UKSourceRootCounts | None = None

    def __post_init__(self) -> None:
        if type(self.statute_id) is not str:
            raise TypeError("divergence source witness statute_id must be text")
        if type(self.status) is not UKDivergenceSourceStatus:
            raise TypeError("divergence source status must be UKDivergenceSourceStatus")
        for field_name in (
            "locator",
            "body_sha256",
            "requested_manifestation",
            "schema_identity",
        ):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"source witness {field_name} must be text")
        if type(self.finding_ids) is not tuple:
            raise TypeError("source finding_ids must be a tuple")
        if not self.statute_id.strip():
            raise ValueError("divergence source witness requires statute_id")
        if any(type(value) is not str or not value.strip() for value in self.finding_ids):
            raise ValueError("source finding_ids must contain non-empty text")
        if self.body_sha256 and (
            len(self.body_sha256) != 64
            or any(char not in "0123456789abcdef" for char in self.body_sha256)
        ):
            raise ValueError("source body_sha256 must be lowercase SHA-256")
        if self.source_quality_tier is not None and not isinstance(
            self.source_quality_tier, UKSourceQualityTier
        ):
            raise TypeError("source_quality_tier must be UKSourceQualityTier")
        if self.root_counts is not None and type(self.root_counts) is not UKSourceRootCounts:
            raise TypeError("root_counts must be UKSourceRootCounts")

    @classmethod
    def from_assessment(
        cls,
        assessment: UKSourceManifestationAssessment,
    ) -> "UKDivergenceSourceWitness":
        """Project one source-plane assessment without granting authority."""

        return cls(
            statute_id=assessment.work_id,
            status=UKDivergenceSourceStatus.from_legal_tree_status(
                assessment.legal_tree_status
            ),
            locator=assessment.source_locator,
            body_sha256=assessment.body_sha256,
            finding_ids=tuple(finding.rule_id for finding in assessment.findings),
            requested_manifestation=assessment.requested_manifestation,
            source_quality_tier=assessment.source_quality_tier,
            schema_identity=assessment.schema_identity,
            root_counts=assessment.root_counts,
        )


@dataclass(frozen=True, slots=True)
class UKDivergenceNodeEvidence:
    """Evidence explicitly keyed to one rooted comparison subject.

    Receipts and mutation events historically carry relative label paths.  The
    caller therefore supplies the already-resolved ``UKComparisonNodeKey``;
    this account never attempts to recover a root or ordinal from those paths.
    """

    key: UKComparisonNodeKey
    source_effect_ids: tuple[str, ...] = ()
    operation_ids: tuple[str, ...] = ()
    receipts: tuple[WriteReceipt, ...] = ()
    write_audits: tuple[ObservedWriteAudit, ...] = ()
    mutation_events: tuple[MutationEvent, ...] = ()
    apply_terminals: tuple[UKApplyTerminal, ...] = ()
    finding_ids: tuple[str, ...] = ()
    keeper_status: OracleKeeperStatusWitness | None = None

    def __post_init__(self) -> None:
        if type(self.key) is not UKComparisonNodeKey:
            raise TypeError("divergence node evidence key must be UKComparisonNodeKey")
        for field_name in (
            "source_effect_ids",
            "operation_ids",
            "receipts",
            "write_audits",
            "mutation_events",
            "apply_terminals",
            "finding_ids",
        ):
            if type(getattr(self, field_name)) is not tuple:
                raise TypeError(f"{field_name} must be a tuple")
        for field_name in (
            "source_effect_ids",
            "operation_ids",
            "finding_ids",
        ):
            values = getattr(self, field_name)
            if any(type(value) is not str or not value.strip() for value in values):
                raise ValueError(f"{field_name} must contain non-empty text")
        if any(type(receipt) is not WriteReceipt for receipt in self.receipts):
            raise TypeError("receipts must contain WriteReceipt values")
        if any(type(audit) is not ObservedWriteAudit for audit in self.write_audits):
            raise TypeError("write_audits must contain ObservedWriteAudit values")
        if any(type(event) is not MutationEvent for event in self.mutation_events):
            raise TypeError("mutation_events must contain MutationEvent values")
        if any(type(terminal) is not UKApplyTerminal for terminal in self.apply_terminals):
            raise TypeError("apply_terminals must contain UKApplyTerminal values")
        if self.keeper_status is not None and not isinstance(
            self.keeper_status, OracleKeeperStatusWitness
        ):
            raise TypeError("keeper_status must be an OracleKeeperStatusWitness")
        receipt_ids = tuple(receipt.op_id for receipt in self.receipts)
        if any(not value.strip() for value in receipt_ids):
            raise ValueError("receipt op_id is required for divergence evidence")
        event_ids = tuple(
            event.intrinsic_operation_id or event.op_id
            for event in self.mutation_events
        )
        if any(not value.strip() for value in event_ids):
            raise ValueError("mutation event op_id is required for divergence evidence")


@dataclass(frozen=True, slots=True)
class UKDivergenceCount:
    """Stable count row used instead of a semantic ``dict``."""

    label: str
    count: int

    def __post_init__(self) -> None:
        if type(self.label) is not str:
            raise TypeError("divergence count label must be text")
        if type(self.count) is not int:
            raise TypeError("divergence count count must be an integer")
        if not self.label.strip() or self.count < 0:
            raise ValueError("divergence count requires a label and non-negative count")


@dataclass(frozen=True, slots=True)
class UKDivergenceRow:
    """One total, rooted causal account row."""

    key: UKComparisonNodeKey
    disposition: UKComparisonDisposition
    terminal: UKDivergenceTerminal
    comparison_profile: UKComparisonProfile = UKComparisonProfile.EXACT
    replay_structural_digest: str = ""
    oracle_structural_digest: str = ""
    source_effect_ids: tuple[str, ...] = ()
    operation_ids: tuple[str, ...] = ()
    receipt_op_ids: tuple[str, ...] = ()
    write_audit_op_ids: tuple[str, ...] = ()
    mutation_event_ids: tuple[str, ...] = ()
    apply_terminal_statuses: tuple[str, ...] = ()
    apply_terminal_reason_codes: tuple[str, ...] = ()
    finding_ids: tuple[str, ...] = ()
    reason: str = ""
    oracle_suspect_proof_validation: OracleSuspectProofValidation | None = None
    # Collision rows intentionally carry no selected replay/oracle surface.
    # Preserve their physical member cardinalities so the causal account's
    # replay/oracle universes remain total rather than silently dropping the
    # nodes correctly withheld by comparison-v2.
    replay_collision_count: int = 0
    oracle_collision_count: int = 0

    def __post_init__(self) -> None:
        if type(self.key) is not UKComparisonNodeKey:
            raise TypeError("divergence row key must be UKComparisonNodeKey")
        if type(self.disposition) is not UKComparisonDisposition:
            raise TypeError("divergence disposition must be UKComparisonDisposition")
        if type(self.terminal) is not UKDivergenceTerminal:
            raise TypeError("divergence terminal must be UKDivergenceTerminal")
        if type(self.comparison_profile) is not UKComparisonProfile:
            raise TypeError(
                "divergence comparison_profile must be UKComparisonProfile"
            )
        for field_name in (
            "source_effect_ids",
            "operation_ids",
            "receipt_op_ids",
            "write_audit_op_ids",
            "mutation_event_ids",
            "apply_terminal_statuses",
            "apply_terminal_reason_codes",
            "finding_ids",
        ):
            if type(getattr(self, field_name)) is not tuple:
                raise TypeError(f"{field_name} must be a tuple")
            values = getattr(self, field_name)
            if any(type(value) is not str or not value.strip() for value in values):
                raise ValueError(f"{field_name} must contain non-empty text")
        if self.oracle_suspect_proof_validation is not None and not isinstance(
            self.oracle_suspect_proof_validation, OracleSuspectProofValidation
        ):
            raise TypeError(
                "oracle_suspect_proof_validation must be an "
                "OracleSuspectProofValidation"
            )
        if type(self.reason) is not str:
            raise TypeError("divergence row reason must be text")
        if type(self.replay_collision_count) is not int or self.replay_collision_count < 0:
            raise ValueError("replay_collision_count must be a non-negative integer")
        if type(self.oracle_collision_count) is not int or self.oracle_collision_count < 0:
            raise ValueError("oracle_collision_count must be a non-negative integer")
        if self.disposition is not UKComparisonDisposition.COLLISION and (
            self.replay_collision_count or self.oracle_collision_count
        ):
            raise ValueError(
                "collision cardinalities are only valid on collision rows"
            )


@dataclass(frozen=True, slots=True)
class UKDivergenceConservation:
    """Partition proof for the comparison universe."""

    input_row_count: int
    accounted_row_count: int
    replay_universe_count: int
    oracle_universe_count: int
    disposition_counts: tuple[UKDivergenceCount, ...]
    terminal_counts: tuple[UKDivergenceCount, ...]
    duplicate_row_keys: tuple[str, ...] = ()
    duplicate_evidence_keys: tuple[str, ...] = ()
    orphan_evidence_keys: tuple[str, ...] = ()
    violations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for field_name, value in (
            ("input_row_count", self.input_row_count),
            ("accounted_row_count", self.accounted_row_count),
            ("replay_universe_count", self.replay_universe_count),
            ("oracle_universe_count", self.oracle_universe_count),
        ):
            if type(value) is not int or value < 0:
                raise ValueError(
                    f"divergence conservation {field_name} must be non-negative integer"
                )
        for field_name, value in (
            ("disposition_counts", self.disposition_counts),
            ("terminal_counts", self.terminal_counts),
            ("duplicate_row_keys", self.duplicate_row_keys),
            ("duplicate_evidence_keys", self.duplicate_evidence_keys),
            ("orphan_evidence_keys", self.orphan_evidence_keys),
            ("violations", self.violations),
        ):
            if type(value) is not tuple:
                raise TypeError(f"divergence conservation {field_name} must be a tuple")
        if any(type(item) is not UKDivergenceCount for item in self.disposition_counts):
            raise TypeError("divergence disposition counts must be typed rows")
        if any(type(item) is not UKDivergenceCount for item in self.terminal_counts):
            raise TypeError("divergence terminal counts must be typed rows")
        for field_name, values in (
            ("duplicate_row_keys", self.duplicate_row_keys),
            ("duplicate_evidence_keys", self.duplicate_evidence_keys),
            ("orphan_evidence_keys", self.orphan_evidence_keys),
            ("violations", self.violations),
        ):
            if any(type(value) is not str or not value.strip() for value in values):
                raise TypeError(f"divergence conservation {field_name} must contain text")

    @property
    def partition_ok(self) -> bool:
        return (
            self.input_row_count == self.accounted_row_count
            and not self.duplicate_row_keys
            and not self.duplicate_evidence_keys
            and not self.orphan_evidence_keys
            and not self.violations
            and sum(item.count for item in self.disposition_counts)
            == self.accounted_row_count
            and sum(item.count for item in self.terminal_counts)
            == self.accounted_row_count
        )


@dataclass(frozen=True, slots=True)
class UKDivergenceAccount:
    """Complete projection account for one UK replay/keeper comparison."""

    statute_id: str
    source: UKDivergenceSourceWitness
    effect_account_root: str
    effect_account_complete: bool
    commensurability: UKCheckpointCommensurability
    assumption_register_root: str
    rows: tuple[UKDivergenceRow, ...]
    conservation: UKDivergenceConservation
    account_root: str
    effect_coordinate_dispositions: tuple[UKEffectCoordinateDisposition, ...] = ()

    def __post_init__(self) -> None:
        if type(self.statute_id) is not str or not self.statute_id.strip():
            raise ValueError("divergence account requires statute_id")
        if type(self.source) is not UKDivergenceSourceWitness:
            raise TypeError("divergence account source must be UKDivergenceSourceWitness")
        if type(self.effect_account_root) is not str:
            raise TypeError("divergence account effect_account_root must be text")
        if self.effect_account_root and (
            len(self.effect_account_root) != 64
            or any(char not in "0123456789abcdef" for char in self.effect_account_root)
        ):
            raise ValueError("divergence account effect_account_root must be lowercase SHA-256")
        if type(self.effect_account_complete) is not bool:
            raise TypeError("divergence account effect_account_complete must be bool")
        if type(self.commensurability) is not UKCheckpointCommensurability:
            raise TypeError(
                "divergence account commensurability must be UKCheckpointCommensurability"
            )
        if type(self.assumption_register_root) is not str or not self.assumption_register_root.startswith(
            "sha256:"
        ):
            raise ValueError(
                "divergence account requires a content-addressed UK assumption "
                "register root"
            )
        if type(self.rows) is not tuple or any(
            type(row) is not UKDivergenceRow for row in self.rows
        ):
            raise TypeError("divergence account rows must contain typed rows")
        if type(self.conservation) is not UKDivergenceConservation:
            raise TypeError("divergence account conservation must be typed")
        if type(self.account_root) is not str or len(self.account_root) != 64 or any(
            char not in "0123456789abcdef" for char in self.account_root
        ):
            raise ValueError("divergence account account_root must be lowercase SHA-256")
        if type(self.effect_coordinate_dispositions) is not tuple or any(
            type(item) is not UKEffectCoordinateDisposition
            for item in self.effect_coordinate_dispositions
        ):
            raise TypeError(
                "divergence account effect coordinate dispositions must be typed tuple"
            )

    @property
    def accounting_complete(self) -> bool:
        return self.conservation.partition_ok

    @property
    def comparable(self) -> bool:
        return not self.commensurability.blocking

    @property
    def effect_coordinate_complete(self) -> bool:
        """Whether every supplied source-effect coordinate is terminal."""

        return bool(self.effect_coordinate_dispositions) and all(
            item.terminal for item in self.effect_coordinate_dispositions
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": UK_DIVERGENCE_ACCOUNT_SCHEMA,
            "rule_id": UK_DIVERGENCE_ACCOUNT_RULE_ID,
            "statute_id": self.statute_id,
            "account_root": self.account_root,
            "effect_account_root": self.effect_account_root,
            "effect_account_complete": self.effect_account_complete,
            "assumption_register_root": self.assumption_register_root,
            "effect_coordinate_dispositions": [
                item.to_dict() for item in self.effect_coordinate_dispositions
            ],
            "effect_coordinate_complete": self.effect_coordinate_complete,
            "source": {
                "status": self.source.status.value,
                "locator": self.source.locator,
                "body_sha256": self.source.body_sha256,
                "finding_ids": list(self.source.finding_ids),
                "requested_manifestation": self.source.requested_manifestation,
                "source_quality_tier": (
                    self.source.source_quality_tier.value
                    if self.source.source_quality_tier is not None
                    else None
                ),
                "schema_identity": self.source.schema_identity,
                "root_counts": (
                    self.source.root_counts.to_dict()
                    if self.source.root_counts is not None
                    else None
                ),
            },
            "commensurability": self.commensurability.to_dict(),
            "rows": [
                {
                    "address": str(row.key.address),
                    "address_typed": _address_payload(row.key.address),
                    "root": row.key.root,
                    "disposition": row.disposition.value,
                    "comparison_profile": row.comparison_profile.value,
                    "comparison_profile_rule_id": row.comparison_profile.rule_id,
                    "terminal": row.terminal.value,
                    "replay_structural_digest": row.replay_structural_digest,
                    "oracle_structural_digest": row.oracle_structural_digest,
                    "source_effect_ids": list(row.source_effect_ids),
                    "operation_ids": list(row.operation_ids),
                    "receipt_op_ids": list(row.receipt_op_ids),
                    "write_audit_op_ids": list(row.write_audit_op_ids),
                    "mutation_event_ids": list(row.mutation_event_ids),
                    "apply_terminal_statuses": list(row.apply_terminal_statuses),
                    "apply_terminal_reason_codes": list(row.apply_terminal_reason_codes),
                    "finding_ids": list(row.finding_ids),
                    "reason": row.reason,
                    "replay_collision_count": row.replay_collision_count,
                    "oracle_collision_count": row.oracle_collision_count,
                    "oracle_suspect_proof_validation": (
                        row.oracle_suspect_proof_validation.to_dict()
                        if row.oracle_suspect_proof_validation is not None
                        else None
                    ),
                }
                for row in self.rows
            ],
            "conservation": {
                "input_row_count": self.conservation.input_row_count,
                "accounted_row_count": self.conservation.accounted_row_count,
                "replay_universe_count": self.conservation.replay_universe_count,
                "oracle_universe_count": self.conservation.oracle_universe_count,
                "disposition_counts": [
                    {"label": item.label, "count": item.count}
                    for item in self.conservation.disposition_counts
                ],
                "terminal_counts": [
                    {"label": item.label, "count": item.count}
                    for item in self.conservation.terminal_counts
                ],
                "duplicate_row_keys": list(self.conservation.duplicate_row_keys),
                "duplicate_evidence_keys": list(self.conservation.duplicate_evidence_keys),
                "orphan_evidence_keys": list(self.conservation.orphan_evidence_keys),
                "violations": list(self.conservation.violations),
                "partition_ok": self.conservation.partition_ok,
            },
            "accounting_complete": self.accounting_complete,
            "comparable": self.comparable,
        }


def _missing_coordinate() -> UKCheckpointCommensurability:
    return UKCheckpointCommensurability(
        left_digest="",
        right_digest="",
        status=UKCheckpointCommensurabilityStatus.UNKNOWN,
        mismatched_dimensions=("coordinate",),
        reason="legal-state coordinate was not supplied",
    )


def _source_terminal(status: UKDivergenceSourceStatus) -> UKDivergenceTerminal | None:
    return {
        UKDivergenceSourceStatus.ABSENT: UKDivergenceTerminal.SOURCE_ABSENT,
        UKDivergenceSourceStatus.AMBIGUOUS_CHOICE: UKDivergenceTerminal.SOURCE_AMBIGUOUS_CHOICE,
        UKDivergenceSourceStatus.TOO_SMALL: UKDivergenceTerminal.SOURCE_ABSENT,
        UKDivergenceSourceStatus.MULTIPLE_CHOICES: UKDivergenceTerminal.SOURCE_AMBIGUOUS_CHOICE,
        UKDivergenceSourceStatus.PARSED_EMPTY_TYPED_LEGAL_STATE: (
            UKDivergenceTerminal.SOURCE_TYPED_EMPTY_STATE
        ),
        UKDivergenceSourceStatus.METADATA_ONLY: UKDivergenceTerminal.SOURCE_METADATA_ONLY,
        UKDivergenceSourceStatus.SCHEMA_UNSUPPORTED: UKDivergenceTerminal.SOURCE_SCHEMA_UNSUPPORTED,
        UKDivergenceSourceStatus.MALFORMED: UKDivergenceTerminal.SOURCE_MALFORMED,
        UKDivergenceSourceStatus.WRONG_MANIFESTATION: UKDivergenceTerminal.SOURCE_WRONG_MANIFESTATION,
        UKDivergenceSourceStatus.UNREADABLE: UKDivergenceTerminal.SOURCE_UNREADABLE,
    }.get(status)


def _effect_terminal(account: UKEffectFeedAccountHead | None) -> UKDivergenceTerminal | None:
    if account is None:
        return UKDivergenceTerminal.EFFECT_ACCOUNT_PARTIAL
    if any("conflict" in rule.casefold() for rule in account.parse_rejection_rules):
        return UKDivergenceTerminal.EFFECT_DUPLICATE_CONFLICT
    if not account.complete:
        return UKDivergenceTerminal.EFFECT_ACCOUNT_PARTIAL
    return None


def _effect_coordinate_terminal(
    dispositions: Sequence[UKEffectCoordinateDisposition],
    effect_ids: Sequence[str],
) -> tuple[UKDivergenceTerminal, str] | None:
    """Classify blocked coordinate evidence for effects joined to one row.

    The coordinate disposition is an evidence-plane join, not a replay permit.
    A row with no keyed effect evidence is left to the other account owners;
    the account must not smear one effect's unknown state across unrelated
    rooted nodes.
    """

    by_id = {item.effect_id: item for item in dispositions}
    relevant = tuple(by_id[effect_id] for effect_id in effect_ids if effect_id in by_id)
    if not relevant:
        return None
    if any(
        item.temporal
        not in {UKEffectTerminal.RESOLVED, UKEffectTerminal.NOT_APPLICABLE}
        for item in relevant
    ):
        return (
            UKDivergenceTerminal.TEMPORAL_UNKNOWN,
            "a joined source effect has a non-terminal temporal disposition",
        )
    if any(
        value
        not in {UKEffectTerminal.RESOLVED, UKEffectTerminal.NOT_APPLICABLE}
        for item in relevant
        for value in (
            item.extent,
            item.application,
            item.purpose,
            item.savings,
            item.expiry,
            item.prospective,
        )
    ):
        return (
            UKDivergenceTerminal.EXTENT_APPLICATION_UNKNOWN,
            "a joined source effect has a non-terminal extent/application disposition",
        )
    return None


def _rejected_proof(
    claim: OracleSuspectProofClaim,
    reason: str,
) -> OracleSuspectProofValidation:
    return OracleSuspectProofValidation(
        claim_id=claim.claim_id,
        statute_id=claim.statute_id,
        validated=False,
        rule_id=ORACLE_SUSPECT_PROOF_REJECTED_RULE_ID,
        reason=reason,
    )


def _validate_oracle_suspect_proof_for_row(
    claim: OracleSuspectProofClaim | None,
    *,
    row: UKComparisonRow,
    source: UKDivergenceSourceWitness,
    effect_account: UKEffectFeedAccountHead | None,
    commensurability: UKCheckpointCommensurability,
    evidence: UKDivergenceNodeEvidence | None,
    keeper_manifestation_digest: str,
) -> OracleSuspectProofValidation | None:
    """Run the exact claim validator against already-keyed node evidence."""

    if claim is None:
        return None
    if evidence is None:
        return _rejected_proof(claim, "oracle-suspect proof has no keyed node evidence")
    if evidence.keeper_status is None:
        return _rejected_proof(
            claim,
            "oracle-suspect proof has no keeper annotation/effect status witness",
        )
    if effect_account is None:
        return _rejected_proof(claim, "oracle-suspect proof has no source effect account")
    if claim.effect_id not in evidence.source_effect_ids:
        return _rejected_proof(
            claim,
            "oracle-suspect proof effect is not admitted for the rooted node",
        )
    receipt_ids = {receipt.op_id for receipt in evidence.receipts}
    if any(op_id not in evidence.operation_ids for op_id in receipt_ids):
        return _rejected_proof(
            claim,
            "oracle-suspect proof receipt is not linked to an admitted operation",
        )
    return validate_oracle_suspect_proof(
        claim,
        comparison_row=row,
        commensurability=commensurability,
        effect_account=effect_account,
        source_manifestation_digest=source.body_sha256,
        keeper_manifestation_digest=keeper_manifestation_digest,
        keeper_status=evidence.keeper_status,
        receipts=evidence.receipts,
        write_audits=evidence.write_audits,
        mutation_events=evidence.mutation_events,
    )


def _evidence_target_binding_conflict(
    evidence: UKDivergenceNodeEvidence,
) -> bool:
    """Return whether side-channel writes name a different rooted subject.

    A node-evidence key is an accounting join key, not a portable permission.
    Receipts and mutation events are independently produced target witnesses;
    accepting a row merely because its caller supplied a key would let an
    arbitrary side channel masquerade as proof for that subject.  Keep the
    evidence visible, but classify the row as conflicted instead of allowing it
    to support an oracle/editorial or replay conclusion.
    """

    expected_path = rooted_tree_path_from_legal_address(evidence.key.address)
    for receipt in evidence.receipts:
        if receipt.bound_target_path != expected_path:
            return True
    for event in evidence.mutation_events:
        if event.resolved_target_path != expected_path:
            return True
        if event.resolved_target_ordinals != evidence.key.address.ordinals:
            return True
    return False


def _row_terminal(
    row: UKComparisonRow,
    *,
    source: UKDivergenceSourceWitness,
    effect_account: UKEffectFeedAccountHead | None,
    commensurability: UKCheckpointCommensurability,
    evidence: UKDivergenceNodeEvidence | None,
    effect_coordinate_dispositions: Sequence[UKEffectCoordinateDisposition],
    evidence_conflict: bool,
    evidence_binding_conflict: bool,
    proof_validation: OracleSuspectProofValidation | None,
) -> tuple[UKDivergenceTerminal, str]:
    if commensurability.blocking:
        return (
            UKDivergenceTerminal.COORDINATE_NONCOMMENSURATE,
            commensurability.reason or "coordinate commensurability is blocking",
        )
    if evidence_conflict:
        return UKDivergenceTerminal.EVIDENCE_CONFLICT, "duplicate evidence for rooted subject"
    if evidence_binding_conflict:
        return (
            UKDivergenceTerminal.EVIDENCE_CONFLICT,
            "receipt or mutation event is not bound to the keyed rooted subject",
        )
    if row.disposition is UKComparisonDisposition.COLLISION:
        return UKDivergenceTerminal.COMPARISON_IDENTITY_COLLISION, "rooted comparison collision"
    if row.disposition is UKComparisonDisposition.SAME:
        source_terminal = _source_terminal(source.status)
        if source_terminal is not None:
            return source_terminal, f"source manifestation status is {source.status.value}"
        effect_terminal = _effect_terminal(effect_account)
        if effect_terminal is not None:
            return effect_terminal, "effect-feed account is not complete"
        coordinate_terminal = _effect_coordinate_terminal(
            effect_coordinate_dispositions,
            evidence.source_effect_ids if evidence is not None else (),
        )
        if coordinate_terminal is not None:
            return coordinate_terminal
        return UKDivergenceTerminal.AGREEMENT_EXACT, "exact rooted components agree"
    if row.disposition is UKComparisonDisposition.TEXT_DIFF:
        return UKDivergenceTerminal.COMPARISON_PROFILE_DIFFERENCE, "rooted exact profile differs"
    if row.disposition is UKComparisonDisposition.ONLY_ORACLE:
        source_terminal = _source_terminal(source.status)
        if source_terminal is not None:
            return source_terminal, f"source manifestation status is {source.status.value}"
        effect_terminal = _effect_terminal(effect_account)
        if effect_terminal is not None:
            return effect_terminal, "effect-feed account is not complete"
        coordinate_terminal = _effect_coordinate_terminal(
            effect_coordinate_dispositions,
            evidence.source_effect_ids if evidence is not None else (),
        )
        if coordinate_terminal is not None:
            return coordinate_terminal
        if proof_validation is not None and proof_validation.validated:
            return (
                UKDivergenceTerminal.ORACLE_SUSPECT_PROVED,
                proof_validation.reason,
            )
        if proof_validation is not None:
            return UKDivergenceTerminal.ORACLE_SUSPECT_UNPROVED, proof_validation.reason
        if evidence is not None and evidence.source_effect_ids:
            return (
                UKDivergenceTerminal.OPERATION_REJECTED,
                "source effect is present but no replay node landed",
            )
        return (
            UKDivergenceTerminal.DETERMINISTIC_COMPILER_GAP,
            "complete source/effect account has no replay node",
        )
    if row.disposition is UKComparisonDisposition.ONLY_REPLAY:
        source_terminal = _source_terminal(source.status)
        if source_terminal is not None:
            return source_terminal, f"source manifestation status is {source.status.value}"
        effect_terminal = _effect_terminal(effect_account)
        if effect_terminal is not None:
            return effect_terminal, "effect-feed account is not complete"
        coordinate_terminal = _effect_coordinate_terminal(
            effect_coordinate_dispositions,
            evidence.source_effect_ids if evidence is not None else (),
        )
        if coordinate_terminal is not None:
            return coordinate_terminal
        return (
            UKDivergenceTerminal.ORACLE_SUSPECT_UNPROVED,
            "replay-only node cannot be an oracle-suspect feed repeal; "
            "retain it as an unproved oracle-side divergence",
        )
    raise ValueError(f"{UK_DIVERGENCE_ACCOUNT_RULE_ID}: unsupported comparison disposition")


def _digest_payload(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _address_payload(address: LegalAddress) -> dict[str, object]:
    """Project full rooted address identity into the divergence account."""

    return {
        "path": [
            {"kind": kind, "label": label}
            for kind, label in address.path
        ],
        "ordinals": [
            {"path_index": path_index, "ordinal": ordinal}
            for path_index, ordinal in address.ordinals
        ],
        "root": address.root,
        "special": address.special.value if address.special is not None else None,
    }


def _address_identity_text(address: LegalAddress) -> str:
    return json.dumps(_address_payload(address), sort_keys=True, separators=(",", ":"))


def _count_rows(values: Sequence[str]) -> tuple[UKDivergenceCount, ...]:
    counts = Counter(values)
    return tuple(
        UKDivergenceCount(label=label, count=counts[label])
        for label in sorted(counts)
    )


def build_uk_divergence_account(
    rows: Sequence[UKComparisonRow],
    *,
    source: UKDivergenceSourceWitness,
    effect_account: UKEffectFeedAccountHead | None,
    commensurability: UKCheckpointCommensurability | None,
    assumptions: Sequence[AssumptionRegister] | None = None,
    effect_coordinate_dispositions: Sequence[UKEffectCoordinateDisposition] = (),
    node_evidence: Sequence[UKDivergenceNodeEvidence] = (),
    oracle_suspect_claims: Sequence[OracleSuspectProofClaim] = (),
    keeper_manifestation_digest: str = "",
) -> UKDivergenceAccount:
    """Join canonical UK artifacts into one total causal account.

    ``rows`` must come from :func:`compare_snapshots` or its coordinate-gated
    sibling.  The builder validates statute identity and duplicate keyed
    evidence, but does not try to repair either.  A missing coordinate is
    represented as a blocking ``UNKNOWN`` commensurability and every row is
    retained with ``coordinate_noncommensurate``.
    """

    if not rows and not source.statute_id:
        raise ValueError("divergence account requires a statute id")
    # Comparison order is a projection detail.  Account roots must not depend
    # on traversal/fetch order, so canonicalize only by the already-typed
    # rooted key and retain duplicate rows for the conservation violation.
    row_tuple = tuple(
        sorted(
            rows,
            key=lambda row: (
                _address_identity_text(row.key.address),
                row.disposition.value,
                row.replay.structural_digest if row.replay is not None else "",
                row.oracle.structural_digest if row.oracle is not None else "",
            ),
        )
    )
    if any(row.key.statute_id != source.statute_id for row in row_tuple):
        raise ValueError("comparison rows and source witness must name one statute")
    if effect_account is not None and effect_account.statute_id != source.statute_id:
        raise ValueError("effect account and source witness must name one statute")
    coordinate = commensurability or _missing_coordinate()
    resolved_assumption_root = compute_assumption_register_root(
        build_uk_assumption_register() if assumptions is None else assumptions
    )
    coordinate_disposition_rows = tuple(
        sorted(effect_coordinate_dispositions, key=lambda item: item.effect_id)
    )
    if any(
        type(item) is not UKEffectCoordinateDisposition
        for item in coordinate_disposition_rows
    ):
        raise TypeError("effect_coordinate_dispositions must be typed dispositions")
    disposition_ids = tuple(item.effect_id for item in coordinate_disposition_rows)
    if len(set(disposition_ids)) != len(disposition_ids):
        raise ValueError("effect_coordinate_dispositions must have unique effect ids")

    evidence_by_key: dict[UKComparisonNodeKey, UKDivergenceNodeEvidence] = {}
    duplicate_evidence: set[UKComparisonNodeKey] = set()
    for evidence in node_evidence:
        if evidence.key.statute_id != source.statute_id:
            raise ValueError("node evidence and source witness must name one statute")
        if evidence.key in evidence_by_key:
            duplicate_evidence.add(evidence.key)
            continue
        evidence_by_key[evidence.key] = evidence

    proof_by_key: dict[UKComparisonNodeKey, OracleSuspectProofClaim] = {}
    duplicate_proof_keys: set[UKComparisonNodeKey] = set()
    seen_proof_ids: set[str] = set()
    duplicate_proof_ids: set[str] = set()
    for claim in oracle_suspect_claims:
        if claim.statute_id != source.statute_id:
            raise ValueError("oracle-suspect claim and source witness must name one statute")
        if claim.claim_id in seen_proof_ids:
            duplicate_proof_ids.add(claim.claim_id)
        seen_proof_ids.add(claim.claim_id)
        if claim.subject in proof_by_key:
            duplicate_proof_keys.add(claim.subject)
            continue
        proof_by_key[claim.subject] = claim

    row_key_counts = Counter(row.key for row in row_tuple)
    duplicate_rows = tuple(
        sorted(
            _address_identity_text(key.address)
            for key, count in row_key_counts.items()
            if count > 1
        )
    )
    entries: list[UKDivergenceRow] = []
    evidence_binding_conflict_keys: set[UKComparisonNodeKey] = set()
    for evidence in evidence_by_key.values():
        if _evidence_target_binding_conflict(evidence):
            evidence_binding_conflict_keys.add(evidence.key)
    for row in row_tuple:
        evidence = evidence_by_key.get(row.key)
        proof_validation = _validate_oracle_suspect_proof_for_row(
            proof_by_key.get(row.key),
            row=row,
            source=source,
            effect_account=effect_account,
            commensurability=coordinate,
            evidence=evidence,
            keeper_manifestation_digest=keeper_manifestation_digest,
        )
        terminal, reason = _row_terminal(
            row,
            source=source,
            effect_account=effect_account,
            commensurability=coordinate,
            evidence=evidence,
            evidence_conflict=row.key in duplicate_evidence,
            evidence_binding_conflict=row.key in evidence_binding_conflict_keys,
            effect_coordinate_dispositions=coordinate_disposition_rows,
            proof_validation=proof_validation,
        )
        receipt_ids = (
            tuple(receipt.op_id for receipt in evidence.receipts)
            if evidence is not None
            else ()
        )
        event_ids = (
            tuple(
                event.intrinsic_operation_id or event.op_id
                for event in evidence.mutation_events
            )
            if evidence is not None
            else ()
        )
        audit_ids = (
            tuple(audit.op_id for audit in evidence.write_audits)
            if evidence is not None
            else ()
        )
        terminal_statuses = (
            tuple(terminal.status.value for terminal in evidence.apply_terminals)
            if evidence is not None
            else ()
        )
        terminal_reason_codes = (
            tuple(terminal.reason_code for terminal in evidence.apply_terminals)
            if evidence is not None
            else ()
        )
        entries.append(
            UKDivergenceRow(
                key=row.key,
                disposition=row.disposition,
                terminal=terminal,
                comparison_profile=row.profile,
                replay_structural_digest=(
                    row.replay.structural_digest if row.replay is not None else ""
                ),
                oracle_structural_digest=(
                    row.oracle.structural_digest if row.oracle is not None else ""
                ),
                source_effect_ids=evidence.source_effect_ids if evidence is not None else (),
                operation_ids=evidence.operation_ids if evidence is not None else (),
                receipt_op_ids=receipt_ids,
                write_audit_op_ids=audit_ids,
                mutation_event_ids=event_ids,
                apply_terminal_statuses=terminal_statuses,
                apply_terminal_reason_codes=terminal_reason_codes,
                finding_ids=(evidence.finding_ids if evidence is not None else ()),
                reason=reason,
                oracle_suspect_proof_validation=proof_validation,
                replay_collision_count=row.replay_collision_count,
                oracle_collision_count=row.oracle_collision_count,
            )
        )

    disposition_values = tuple(row.disposition.value for row in entries)
    terminal_values = tuple(row.terminal.value for row in entries)
    row_keys = {row.key for row in row_tuple}
    violations: list[str] = []
    if duplicate_rows:
        violations.append("uk_divergence_account_duplicate_comparison_key")
    if duplicate_evidence:
        violations.append("uk_divergence_account_duplicate_evidence_key")
    if evidence_binding_conflict_keys:
        violations.append("uk_divergence_account_evidence_target_binding_mismatch")
    orphan_evidence = tuple(
        sorted(
            _address_identity_text(key.address)
            for key in evidence_by_key
            if key not in row_keys
        )
    )
    if orphan_evidence:
        violations.append("uk_divergence_account_orphan_evidence_key")
    if duplicate_proof_keys:
        violations.append("uk_divergence_account_duplicate_oracle_suspect_proof_key")
    if duplicate_proof_ids:
        violations.append("uk_divergence_account_duplicate_oracle_suspect_claim_id")
    orphan_proof_claims = tuple(
        sorted(
            claim.claim_id
            for key, claim in proof_by_key.items()
            if key not in row_keys
        )
    )
    if orphan_proof_claims:
        violations.append("uk_divergence_account_unmatched_oracle_suspect_claim")
    conservation = UKDivergenceConservation(
        input_row_count=len(row_tuple),
        accounted_row_count=len(entries),
        replay_universe_count=sum(
            (1 if row.replay is not None else 0) + row.replay_collision_count
            for row in row_tuple
        ),
        oracle_universe_count=sum(
            (1 if row.oracle is not None else 0) + row.oracle_collision_count
            for row in row_tuple
        ),
        disposition_counts=_count_rows(disposition_values),
        terminal_counts=_count_rows(terminal_values),
        duplicate_row_keys=duplicate_rows,
        duplicate_evidence_keys=tuple(
            sorted(_address_identity_text(key.address) for key in duplicate_evidence)
        ),
        orphan_evidence_keys=orphan_evidence,
        violations=tuple(violations),
    )
    root_payload = {
        "schema": UK_DIVERGENCE_ACCOUNT_SCHEMA,
        "rule_id": UK_DIVERGENCE_ACCOUNT_RULE_ID,
        "statute_id": source.statute_id,
        "source": {
            "status": source.status.value,
            "locator": source.locator,
            "body_sha256": source.body_sha256,
            "finding_ids": list(source.finding_ids),
            "requested_manifestation": source.requested_manifestation,
            "source_quality_tier": (
                source.source_quality_tier.value
                if source.source_quality_tier is not None
                else None
            ),
            "schema_identity": source.schema_identity,
            "root_counts": (
                source.root_counts.to_dict()
                if source.root_counts is not None
                else None
            ),
        },
        "effect_account_root": effect_account.account_root if effect_account is not None else "",
        "effect_account_complete": effect_account.complete if effect_account is not None else False,
        "assumption_register_root": resolved_assumption_root,
        "effect_coordinate_dispositions": [
            item.to_dict() for item in coordinate_disposition_rows
        ],
        "effect_coordinate_complete": bool(coordinate_disposition_rows)
        and all(item.terminal for item in coordinate_disposition_rows),
        "keeper_manifestation_digest": keeper_manifestation_digest,
        "commensurability": coordinate.to_dict(),
        "rows": [
            {
                "address": str(row.key.address),
                "address_typed": _address_payload(row.key.address),
                "disposition": row.disposition.value,
                "comparison_profile": row.comparison_profile.value,
                "comparison_profile_rule_id": row.comparison_profile.rule_id,
                "terminal": row.terminal.value,
                "replay_structural_digest": row.replay_structural_digest,
                "oracle_structural_digest": row.oracle_structural_digest,
                "source_effect_ids": list(row.source_effect_ids),
                "operation_ids": list(row.operation_ids),
                "receipt_op_ids": list(row.receipt_op_ids),
                "write_audit_op_ids": list(row.write_audit_op_ids),
                "mutation_event_ids": list(row.mutation_event_ids),
                "apply_terminal_statuses": list(row.apply_terminal_statuses),
                "apply_terminal_reason_codes": list(row.apply_terminal_reason_codes),
                "finding_ids": list(row.finding_ids),
                "reason": row.reason,
                "replay_collision_count": row.replay_collision_count,
                "oracle_collision_count": row.oracle_collision_count,
                "oracle_suspect_proof_validation": (
                    row.oracle_suspect_proof_validation.to_dict()
                    if row.oracle_suspect_proof_validation is not None
                    else None
                ),
            }
            for row in entries
        ],
        "conservation": {
            "input_row_count": conservation.input_row_count,
            "accounted_row_count": conservation.accounted_row_count,
            "replay_universe_count": conservation.replay_universe_count,
            "oracle_universe_count": conservation.oracle_universe_count,
            "disposition_counts": [
                {"label": item.label, "count": item.count}
                for item in conservation.disposition_counts
            ],
            "terminal_counts": [
                {"label": item.label, "count": item.count}
                for item in conservation.terminal_counts
            ],
            "duplicate_row_keys": list(conservation.duplicate_row_keys),
            "duplicate_evidence_keys": list(conservation.duplicate_evidence_keys),
            "orphan_evidence_keys": list(conservation.orphan_evidence_keys),
            "violations": list(conservation.violations),
            "orphan_oracle_suspect_claim_ids": list(orphan_proof_claims),
            "duplicate_oracle_suspect_claim_ids": sorted(duplicate_proof_ids),
        },
    }
    return UKDivergenceAccount(
        statute_id=source.statute_id,
        source=source,
        effect_account_root=(effect_account.account_root if effect_account is not None else ""),
        effect_account_complete=(effect_account.complete if effect_account is not None else False),
        commensurability=coordinate,
        assumption_register_root=resolved_assumption_root,
        rows=tuple(entries),
        conservation=conservation,
        account_root=_digest_payload(root_payload),
        effect_coordinate_dispositions=coordinate_disposition_rows,
    )


def build_uk_divergence_account_for_snapshots(
    replay: IRStatute,
    oracle: IRStatute,
    *,
    source: UKDivergenceSourceWitness,
    effect_account: UKEffectFeedAccountHead | None,
    commensurability: UKCheckpointCommensurability | None,
    assumptions: Sequence[AssumptionRegister] | None = None,
    effect_coordinate_dispositions: Sequence[UKEffectCoordinateDisposition] = (),
    node_evidence: Sequence[UKDivergenceNodeEvidence] = (),
    oracle_suspect_claims: Sequence[OracleSuspectProofClaim] = (),
    keeper_manifestation_digest: str = "",
    comparison_profile: UKComparisonProfile = UKComparisonProfile.EXACT,
) -> UKDivergenceAccount:
    """Build an account from the canonical rooted IR comparison seam.

    This convenience entry point is intentionally thin: snapshot construction
    and comparison remain owned by ``uk_structural_comparison_v2`` and all
    coordinate/source/effect gates still flow through
    :func:`build_uk_divergence_account`.
    """

    if replay.statute_id != oracle.statute_id:
        raise ValueError("replay and oracle must name one statute")
    rows = compare_snapshots(
        snapshot_from_ir(replay),
        snapshot_from_ir(oracle),
        profile=comparison_profile,
    )
    return build_uk_divergence_account(
        rows,
        source=source,
        effect_account=effect_account,
        commensurability=commensurability,
        assumptions=assumptions,
        effect_coordinate_dispositions=effect_coordinate_dispositions,
        node_evidence=node_evidence,
        oracle_suspect_claims=oracle_suspect_claims,
        keeper_manifestation_digest=keeper_manifestation_digest,
    )


__all__ = [
    "UK_DIVERGENCE_ACCOUNT_RULE_ID",
    "UK_DIVERGENCE_ACCOUNT_SCHEMA",
    "UKDivergenceAccount",
    "UKDivergenceConservation",
    "UKDivergenceCount",
    "UKDivergenceNodeEvidence",
    "UKDivergenceRow",
    "UKDivergenceSourceStatus",
    "UKDivergenceSourceWitness",
    "UKDivergenceTerminal",
    "build_uk_divergence_account",
    "build_uk_divergence_account_for_snapshots",
]
