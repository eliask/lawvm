"""Author-owned oracle_suspect claim: a feed-vs-consolidation contradiction.

Task #211's deferred **D3** class (the oracle-defect lane; mirrors the EE / NO
``oracle_suspect`` discipline). Concrete shape::

    ukpga/1949/97 s.80(5) / s.80(6) <- uksi/2005/1082 Sch.5 para.6 / Sch.6
        feed:    repealed, Applied="true", commenced 2005-04-26
        oracle:  retains BOTH subsections LIVE with no repeal annotation

The official effects feed (a legislation.gov.uk product) marks the provision
repealed and APPLIED with a real commenced date, yet the SAME publisher's
consolidation (the oracle) retains it live and UNANNOTATED. Replay correctly
applied the feed-authorised repeal, so the resulting oracle-only presence
residual is a **publisher self-contradiction** — an oracle defect, not a replay
bug. This is exactly the ``authoritative oracle ≠ correct`` case the honesty
regime types as ``oracle_suspect``: a first-class, high-value finding, NOT a
divergence to repair toward.

Contract (mirrors the house style — ``source_feed_reconciliation_claim`` /
``deixis_application_claim``):

- A claim PROPOSES that named eIds are oracle-defective. The safe effect is a
  COMPARISON-ONLY, monotone presence drop: a validated claim's eIds are removed
  from the oracle side of the replay-vs-oracle compare set ONLY where replay
  does not carry them (feed-repealed ⇒ replay dropped them). It NEVER forces
  replay to re-add the provision and NEVER touches ``compiled`` ops or
  materialized text — replay stays byte-identical.
- A deterministic validator binds the claim to REALITY, never inferring: it
  requires (a) a compiled REPEAL op whose target eId matches the claimed eId,
  (b) the bound feed effect to be a repeal with ``applied`` true, and (c) the
  oracle to STILL carry the eId live (the contradiction). If any leg fails the
  claim is rejected and contributes no presence drop.
- With NO claim authored the presence set is empty and every comparison is
  byte-unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from collections.abc import Mapping
from enum import StrEnum
from typing import Any
from collections.abc import Iterable

from lawvm.core.statute_tree_paths import rooted_tree_path_from_legal_address
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.write_receipt import WriteReceipt
from lawvm.uk_legislation.effect_feed_account import UKEffectFeedAccountHead
from lawvm.uk_legislation.phase_discipline import UK_PHASE_EFFECT_METADATA_FRONTEND
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurability,
    UKCheckpointCommensurabilityStatus,
)
from lawvm.tools.uk_structural_comparison_v2 import (
    UKComparisonDisposition,
    UKComparisonNodeKey,
    UKComparisonRow,
)

# ── Claim kind + rule ids ────────────────────────────────────────────────────
ORACLE_SUSPECT_CLAIM_KIND = "oracle_suspect_feed_repeal"

CLAIM_VALIDATED_RULE_ID = "uk_oracle_suspect_claim_validated"
CLAIM_REJECTED_SCHEMA_RULE_ID = "uk_oracle_suspect_claim_rejected_schema"
CLAIM_REJECTED_NO_REPEAL_OP_RULE_ID = "uk_oracle_suspect_claim_rejected_no_repeal_op"
CLAIM_REJECTED_FEED_NOT_APPLIED_RULE_ID = (
    "uk_oracle_suspect_claim_rejected_feed_not_applied"
)
CLAIM_REJECTED_ORACLE_ABSENT_RULE_ID = (
    "uk_oracle_suspect_claim_rejected_oracle_absent"
)
# Persisted oracle-suspect rows live on the compare/evidence plane.  A malformed
# row is therefore retained as a store residual rather than being allowed to
# abort the benchmark or silently disappear from the claim accounting.
ORACLE_SUSPECT_CLAIM_STORE_RESIDUAL_RULE_ID = (
    "uk_oracle_suspect_claim_store_residual"
)
ORACLE_SUSPECT_LEGACY_PROFILE_REFUSED_RULE_ID = (
    "uk_oracle_suspect_claim_legacy_profile_refused"
)
ORACLE_SUSPECT_PROOF_VALIDATED_RULE_ID = "uk_oracle_suspect_proof_validated"
ORACLE_SUSPECT_PROOF_REJECTED_RULE_ID = "uk_oracle_suspect_proof_rejected"

# Old persisted rows name only compare-side eIds.  They remain useful as a
# deliberately weaker diagnostic profile, but cannot be promoted to the exact
# rooted proof lane without a migration crosswalk and fresh keeper evidence.
ORACLE_SUSPECT_LEGACY_PROFILE = "legacy_bare_eid_comparison_only"


class UKKeeperAnnotationStatus(StrEnum):
    """Keeper annotation state required by the oracle-suspect proof lane."""

    LIVE_UNANNOTATED = "live_unannotated"
    LIVE_ANNOTATED = "live_annotated"
    UNKNOWN = "unknown"


class UKKeeperEffectStatus(StrEnum):
    """Keeper effect status required by the oracle-suspect proof lane."""

    REPEAL_NOT_MARKED = "repeal_not_marked"
    REPEAL_MARKED = "repeal_marked"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class OracleKeeperStatusWitness:
    """Parser-owned keeper status for one exact comparison subject.

    A manifestation digest proves which keeper bytes were inspected, but not
    what the keeper asserted about the subject.  This evidence-only carrier
    retains the status values and their stable source reference.  It never
    authorizes replay or removes a comparison row by itself.
    """

    source_ref: str
    annotation_status: UKKeeperAnnotationStatus
    effect_status: UKKeeperEffectStatus

    def __post_init__(self) -> None:
        if type(self.source_ref) is not str:
            raise TypeError("keeper status source_ref must be text")
        if not self.source_ref.strip():
            raise ValueError("keeper status witness requires source_ref")
        if type(self.annotation_status) is not UKKeeperAnnotationStatus:
            raise TypeError("keeper annotation status must be UKKeeperAnnotationStatus")
        if type(self.effect_status) is not UKKeeperEffectStatus:
            raise TypeError("keeper effect status must be UKKeeperEffectStatus")

    def to_dict(self) -> dict[str, str]:
        return {
            "source_ref": self.source_ref,
            "annotation_status": self.annotation_status.value,
            "effect_status": self.effect_status.value,
        }


@dataclass(frozen=True, slots=True)
class OracleSuspectClaim:
    """Owned determination that named eIds are oracle-defective (D3).

    Fields:

    - ``claim_id``: stable id for the claim row.
    - ``claim_kind``: ``oracle_suspect_feed_repeal``.
    - ``statute_id`` / ``effect_id``: the affected statute and the bound feed
      repeal effect (e.g. ``ukpga/1949/97`` <- ``uksi/2005/1082`` Sch.5 para.6).
    - ``suspect_eids``: the oracle eIds the claim types oracle_suspect (the
      compare-surface eIds, e.g. ``section-80-5`` / ``section-80-6``).
    - ``affected_target``: human-readable feed target (``s. 80(5)/(6)``).
    - ``rationale``: free-form provenance note (not validated).
    - ``claimant`` / ``claim_status``: provenance and lifecycle.
    """

    claim_id: str
    claim_kind: str
    statute_id: str
    effect_id: str
    suspect_eids: tuple[str, ...]
    affected_target: str = ""
    rationale: str = ""
    claimant: str = ""
    claim_status: str = "proposed"

    def __post_init__(self) -> None:
        for field_name, value in (
            ("claim_id", self.claim_id),
            ("claim_kind", self.claim_kind),
            ("statute_id", self.statute_id),
            ("effect_id", self.effect_id),
            ("affected_target", self.affected_target),
            ("rationale", self.rationale),
            ("claimant", self.claimant),
            ("claim_status", self.claim_status),
        ):
            if type(value) is not str:
                raise TypeError(f"oracle-suspect claim {field_name} must be text")
        if type(self.suspect_eids) is not tuple:
            raise TypeError("oracle-suspect claim suspect_eids must be a tuple")
        if any(type(eid) is not str for eid in self.suspect_eids):
            raise TypeError("oracle-suspect claim suspect_eids must contain text")

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "claim_kind": self.claim_kind,
            "statute_id": self.statute_id,
            "effect_id": self.effect_id,
            "suspect_eids": list(self.suspect_eids),
            "affected_target": self.affected_target,
            "rationale": self.rationale,
            "claimant": self.claimant,
            "claim_status": self.claim_status,
        }


def legacy_oracle_suspect_profile_diagnostic(
    claim: OracleSuspectClaim,
) -> dict[str, Any]:
    """Record explicit refusal to promote a legacy bare-EID claim.

    The legacy claim may still participate in the comparison-only presence
    projection after its ordinary reality validator succeeds.  This diagnostic
    makes that profile boundary durable: no rooted subject, state coordinate,
    source occurrence, keeper status, or landed-write chain is inferred from
    the old row, and no replay authority is granted.
    """

    if not isinstance(claim, OracleSuspectClaim):
        raise TypeError("legacy oracle-suspect profile requires OracleSuspectClaim")
    return {
        "rule_id": ORACLE_SUSPECT_LEGACY_PROFILE_REFUSED_RULE_ID,
        "phase": "benchmark_compare",
        "blocking": False,
        "strict_disposition": "record",
        "quirks_disposition": QuirksDisposition.RECORD,
        "family": "oracle_suspect_claim",
        "reason": (
            "legacy bare-EID oracle_suspect claim remains comparison-only; "
            "promotion to exact rooted proof was explicitly refused because "
            "the legacy row has no subject coordinate, source-account root, "
            "keeper status, or landed-write chain"
        ),
        "claim_id": claim.claim_id,
        "statute_id": claim.statute_id,
        "profile": ORACLE_SUSPECT_LEGACY_PROFILE,
        "replay_authorized": False,
        "proof_promotion": "refused",
        "suspect_eids": list(claim.suspect_eids),
    }


@dataclass(frozen=True, slots=True)
class OracleSuspectClaimValidation:
    """Deterministic validation result for an oracle_suspect claim."""

    claim_id: str
    statute_id: str
    effect_id: str
    validated: bool
    rule_id: str
    reason: str
    suspect_eids: tuple[str, ...] = ()
    detail: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name, value in (
            ("claim_id", self.claim_id),
            ("statute_id", self.statute_id),
            ("effect_id", self.effect_id),
            ("rule_id", self.rule_id),
            ("reason", self.reason),
        ):
            if type(value) is not str:
                raise TypeError(f"oracle-suspect validation {field_name} must be text")
        if type(self.validated) is not bool:
            raise TypeError("oracle-suspect validation validated must be bool")
        if type(self.suspect_eids) is not tuple or any(
            type(eid) is not str for eid in self.suspect_eids
        ):
            raise TypeError("oracle-suspect validation suspect_eids must be text tuple")
        if type(self.detail) is not dict:
            raise TypeError("oracle-suspect validation detail must be a dict")

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "claim_id": self.claim_id,
            "statute_id": self.statute_id,
            "effect_id": self.effect_id,
            "validated": self.validated,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "suspect_eids": list(self.suspect_eids),
            "owner_phase": UK_PHASE_EFFECT_METADATA_FRONTEND,
        }
        for key in sorted(self.detail):
            row.setdefault(key, self.detail[key])
        return row


@dataclass(frozen=True, slots=True)
class OracleSuspectProofClaim:
    """Exact-subject oracle-suspect claim for the post-foundation lane.

    This carrier is intentionally separate from :class:`OracleSuspectClaim`.
    Existing persisted bare-EID rows remain legacy comparison diagnostics; they
    cannot silently graduate into a proof-bearing oracle adjudication.
    """

    claim_id: str
    statute_id: str
    subject: UKComparisonNodeKey
    effect_id: str
    source_occurrence_id: str
    source_account_root: str
    source_manifestation_digest: str
    coordinate_digest: str
    keeper_manifestation_digest: str
    keeper_status_source_ref: str
    keeper_annotation_status: UKKeeperAnnotationStatus
    keeper_effect_status: UKKeeperEffectStatus
    receipt_op_ids: tuple[str, ...]
    mutation_event_ids: tuple[str, ...]
    claimant: str = ""

    def __post_init__(self) -> None:
        if type(self.subject) is not UKComparisonNodeKey:
            raise TypeError("oracle-suspect proof subject must be UKComparisonNodeKey")
        for field_name, value in (
            ("claim_id", self.claim_id),
            ("statute_id", self.statute_id),
            ("effect_id", self.effect_id),
            ("source_occurrence_id", self.source_occurrence_id),
            ("source_account_root", self.source_account_root),
            ("source_manifestation_digest", self.source_manifestation_digest),
            ("coordinate_digest", self.coordinate_digest),
            ("keeper_manifestation_digest", self.keeper_manifestation_digest),
            ("keeper_status_source_ref", self.keeper_status_source_ref),
            ("claimant", self.claimant),
        ):
            if type(value) is not str:
                raise TypeError(f"oracle-suspect proof {field_name} must be text")
        if not self.claim_id.strip() or not self.statute_id.strip():
            raise ValueError("oracle-suspect proof requires claim_id and statute_id")
        if self.subject.statute_id != self.statute_id:
            raise ValueError("oracle-suspect proof subject must name the claim statute")
        required_fields = (
            ("effect_id", self.effect_id),
            ("source_occurrence_id", self.source_occurrence_id),
            ("source_account_root", self.source_account_root),
            ("source_manifestation_digest", self.source_manifestation_digest),
            ("coordinate_digest", self.coordinate_digest),
            ("keeper_manifestation_digest", self.keeper_manifestation_digest),
            ("keeper_status_source_ref", self.keeper_status_source_ref),
        )
        for field_name, value in required_fields:
            if not value.strip():
                raise ValueError(f"oracle-suspect proof requires {field_name}")
        digest_fields = (
            ("source_account_root", self.source_account_root),
            ("source_manifestation_digest", self.source_manifestation_digest),
            ("coordinate_digest", self.coordinate_digest),
            ("keeper_manifestation_digest", self.keeper_manifestation_digest),
        )
        for field_name, value in digest_fields:
            if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
                raise ValueError(f"oracle-suspect proof {field_name} must be lowercase SHA-256")
        if type(self.keeper_annotation_status) is not UKKeeperAnnotationStatus:
            raise TypeError(
                "oracle-suspect proof keeper_annotation_status must be "
                "UKKeeperAnnotationStatus"
            )
        if type(self.keeper_effect_status) is not UKKeeperEffectStatus:
            raise TypeError(
                "oracle-suspect proof keeper_effect_status must be "
                "UKKeeperEffectStatus"
            )
        if type(self.receipt_op_ids) is not tuple:
            raise TypeError("oracle-suspect proof receipt_op_ids must be a tuple")
        if not self.receipt_op_ids or any(
            type(value) is not str or not value.strip() for value in self.receipt_op_ids
        ):
            raise ValueError("oracle-suspect proof requires receipt op ids")
        if len(set(self.receipt_op_ids)) != len(self.receipt_op_ids):
            raise ValueError("oracle-suspect proof receipt op ids must be unique")
        if type(self.mutation_event_ids) is not tuple:
            raise TypeError("oracle-suspect proof mutation_event_ids must be a tuple")
        if not self.mutation_event_ids or any(
            type(value) is not str or not value.strip()
            for value in self.mutation_event_ids
        ):
            raise ValueError("oracle-suspect proof requires mutation event ids")
        if len(set(self.mutation_event_ids)) != len(self.mutation_event_ids):
            raise ValueError("oracle-suspect proof mutation event ids must be unique")

    def to_dict(self) -> dict[str, object]:
        return {
            "claim_id": self.claim_id,
            "statute_id": self.statute_id,
            "subject": str(self.subject.address),
            "effect_id": self.effect_id,
            "source_occurrence_id": self.source_occurrence_id,
            "source_account_root": self.source_account_root,
            "source_manifestation_digest": self.source_manifestation_digest,
            "coordinate_digest": self.coordinate_digest,
            "keeper_manifestation_digest": self.keeper_manifestation_digest,
            "keeper_status_source_ref": self.keeper_status_source_ref,
            "keeper_annotation_status": self.keeper_annotation_status.value,
            "keeper_effect_status": self.keeper_effect_status.value,
            "receipt_op_ids": list(self.receipt_op_ids),
            "mutation_event_ids": list(self.mutation_event_ids),
            "claimant": self.claimant,
        }


@dataclass(frozen=True, slots=True)
class OracleSuspectProofValidation:
    """Typed result of exact oracle-suspect proof validation."""

    claim_id: str
    statute_id: str
    validated: bool
    rule_id: str
    reason: str
    keeper_status_source_ref: str = ""
    keeper_annotation_status: str = ""
    keeper_effect_status: str = ""

    def __post_init__(self) -> None:
        for field_name, value in (
            ("claim_id", self.claim_id),
            ("statute_id", self.statute_id),
            ("rule_id", self.rule_id),
            ("reason", self.reason),
            ("keeper_status_source_ref", self.keeper_status_source_ref),
            ("keeper_annotation_status", self.keeper_annotation_status),
            ("keeper_effect_status", self.keeper_effect_status),
        ):
            if type(value) is not str:
                raise TypeError(f"oracle-suspect proof validation {field_name} must be text")
        if type(self.validated) is not bool:
            raise TypeError("oracle-suspect proof validation validated must be bool")

    def to_dict(self) -> dict[str, str | bool]:
        return {
            "claim_id": self.claim_id,
            "statute_id": self.statute_id,
            "validated": self.validated,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "keeper_status_source_ref": self.keeper_status_source_ref,
            "keeper_annotation_status": self.keeper_annotation_status,
            "keeper_effect_status": self.keeper_effect_status,
        }


def validate_oracle_suspect_proof(
    claim: OracleSuspectProofClaim,
    *,
    comparison_row: UKComparisonRow,
    commensurability: UKCheckpointCommensurability,
    effect_account: UKEffectFeedAccountHead,
    source_manifestation_digest: str,
    keeper_manifestation_digest: str,
    keeper_status: OracleKeeperStatusWitness,
    receipts: Iterable[WriteReceipt],
    write_audits: Iterable[ObservedWriteAudit],
    mutation_events: Iterable[MutationEvent],
) -> OracleSuspectProofValidation:
    """Validate the proof chain without changing replay or comparison state."""

    def reject(reason: str) -> OracleSuspectProofValidation:
        return OracleSuspectProofValidation(
            claim_id=claim.claim_id,
            statute_id=claim.statute_id,
            validated=False,
            rule_id=ORACLE_SUSPECT_PROOF_REJECTED_RULE_ID,
            reason=reason,
        )

    if comparison_row.key != claim.subject:
        return reject("claim subject does not match the comparison row")
    if comparison_row.disposition is not UKComparisonDisposition.ONLY_ORACLE:
        return reject(
            "oracle-suspect proof requires a rooted oracle-only comparison row"
        )
    if commensurability.status is not UKCheckpointCommensurabilityStatus.EXACT:
        return reject("oracle-suspect proof requires exact coordinate commensurability")
    if (
        commensurability.left_digest != claim.coordinate_digest
        or commensurability.right_digest != claim.coordinate_digest
    ):
        return reject("claim coordinate digest does not match both comparison coordinates")
    if effect_account.statute_id != claim.statute_id:
        return reject("effect account and claim name different statutes")
    if not effect_account.complete or effect_account.account_root != claim.source_account_root:
        return reject("source effect account is partial or has a different root")
    if source_manifestation_digest != claim.source_manifestation_digest:
        return reject("source manifestation digest does not match the claim")
    if keeper_manifestation_digest != claim.keeper_manifestation_digest:
        return reject("keeper manifestation digest does not match the claim")
    if claim.keeper_status_source_ref != keeper_status.source_ref:
        return reject("keeper status source reference does not match the claim")
    if keeper_status.annotation_status is not UKKeeperAnnotationStatus.LIVE_UNANNOTATED:
        return reject(
            "keeper annotation status does not establish a live unannotated subject"
        )
    if keeper_status.effect_status is not UKKeeperEffectStatus.REPEAL_NOT_MARKED:
        return reject(
            "keeper effect status does not establish an unmarked repeal"
        )
    if claim.keeper_annotation_status is not keeper_status.annotation_status:
        return reject("keeper annotation status does not match the claim")
    if claim.keeper_effect_status is not keeper_status.effect_status:
        return reject("keeper effect status does not match the claim")
    occurrences = tuple(
        occurrence
        for occurrence in effect_account.occurrences
        if occurrence.occurrence_id == claim.source_occurrence_id
        and occurrence.effect_id == claim.effect_id
    )
    if len(occurrences) != 1:
        return reject("claim effect occurrence is absent or ambiguous in the account")
    records = tuple(
        record
        for record in effect_account.records
        if record.effect_id == claim.effect_id
    )
    if len(records) != 1:
        return reject("claim effect has no unique canonical record in the source account")
    if not records[0].applied:
        return reject("claim effect is not marked applied in the source account")
    receipt_rows = tuple(receipts)
    receipt_ids = tuple(receipt.op_id for receipt in receipt_rows)
    if len(set(receipt_ids)) != len(receipt_ids):
        return reject("proof receipt evidence contains duplicate operation identities")
    receipt_map = {receipt.op_id: receipt for receipt in receipt_rows}
    if any(op_id not in receipt_map for op_id in claim.receipt_op_ids):
        return reject("claim is missing one or more named landed write receipts")
    if any(not receipt_map[op_id].divergence_explained for op_id in claim.receipt_op_ids):
        return reject("a named write receipt carries an unexplained bound-to-landed divergence")
    expected_target_path = rooted_tree_path_from_legal_address(claim.subject.address)
    if any(
        receipt_map[op_id].bound_target_path != expected_target_path
        for op_id in claim.receipt_op_ids
    ):
        return reject(
            "a named write receipt is not bound to the claimed rooted comparison subject"
        )
    audit_rows = tuple(write_audits)
    audit_ids = tuple(audit.op_id for audit in audit_rows)
    if len(set(audit_ids)) != len(audit_ids):
        return reject("proof write-audit evidence contains duplicate operation identities")
    audit_map = {audit.op_id: audit for audit in audit_rows}
    if any(op_id not in audit_map for op_id in claim.receipt_op_ids):
        return reject("claim is missing one or more independent write audits")
    if any(
        audit_map[op_id].audit_status not in {"clean", "qualified"}
        for op_id in claim.receipt_op_ids
    ):
        return reject("a named write audit reports an undeclared mutation")
    event_rows = tuple(event for event in mutation_events if not event.failure_reason)
    event_keys = tuple(
        event.intrinsic_operation_id or event.op_id for event in event_rows
    )
    if len(set(event_keys)) != len(event_keys):
        return reject("proof mutation-event evidence contains duplicate identities")
    event_map = {
        event.intrinsic_operation_id or event.op_id: event for event in event_rows
    }
    event_ids = set(event_map)
    if any(event_id not in event_ids for event_id in claim.mutation_event_ids):
        return reject("claim is missing one or more independent mutation events")
    if any(event_map[event_id].op_id not in receipt_map for event_id in claim.mutation_event_ids):
        return reject("a named mutation event is not linked to a landed receipt")
    if any(
        event_map[event_id].resolved_target_path != expected_target_path
        or event_map[event_id].resolved_target_ordinals
        != claim.subject.address.ordinals
        for event_id in claim.mutation_event_ids
    ):
        return reject(
            "a named mutation event is not bound to the claimed rooted comparison subject"
        )
    return OracleSuspectProofValidation(
        claim_id=claim.claim_id,
        statute_id=claim.statute_id,
        validated=True,
        rule_id=ORACLE_SUSPECT_PROOF_VALIDATED_RULE_ID,
        reason=(
            "exact rooted replay-only subject, commensurate coordinates, complete "
            "source/effect account, keeper/source digests, and landed-write proof "
            "support an oracle-suspect comparison claim"
        ),
        keeper_status_source_ref=keeper_status.source_ref,
        keeper_annotation_status=keeper_status.annotation_status.value,
        keeper_effect_status=keeper_status.effect_status.value,
    )


def _claim_text(
    row: Mapping[str, object],
    key: str,
    *,
    default: str = "",
) -> str:
    """Read a persisted claim text field without changing its value by coercion."""
    value = row.get(key)
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValueError(
            f"{key} must be a string when present; got {type(value).__name__}"
        )
    return value


def claim_from_dict(row: Mapping[str, object]) -> OracleSuspectClaim:
    """Build a claim carrier from a mapping row (plain deserializer, no validation).

    ``suspect_eids`` is a semantic collection, not a stringly-typed list.  Keep
    malformed carriers rejectable at the persistence boundary so a mapping,
    scalar, boolean, or numeric member cannot become a different oracle claim
    through ``str(...)`` coercion.
    """
    if not isinstance(row, Mapping):
        raise TypeError(
            "oracle_suspect claim row must be a mapping; "
            f"got {type(row).__name__}"
        )
    raw_eids = row.get("suspect_eids")
    if raw_eids is None:
        suspect_eids = ()
    elif isinstance(raw_eids, (list, tuple)):
        parsed_eids: list[str] = []
        for index, eid in enumerate(raw_eids):
            if not isinstance(eid, str):
                raise ValueError(
                    "suspect_eids entries must be strings; "
                    f"index {index} has {type(eid).__name__}"
                )
            if not eid.strip():
                raise ValueError(
                    f"suspect_eids entry at index {index} must be non-blank"
                )
            parsed_eids.append(eid)
        suspect_eids = tuple(parsed_eids)
    else:
        raise ValueError(
            "suspect_eids must be a list or tuple of strings; "
            f"got {type(raw_eids).__name__}"
        )
    return OracleSuspectClaim(
        claim_id=_claim_text(row, "claim_id"),
        claim_kind=_claim_text(row, "claim_kind"),
        statute_id=_claim_text(row, "statute_id"),
        effect_id=_claim_text(row, "effect_id"),
        suspect_eids=suspect_eids,
        affected_target=_claim_text(row, "affected_target"),
        rationale=_claim_text(row, "rationale"),
        claimant=_claim_text(row, "claimant"),
        claim_status=_claim_text(row, "claim_status", default="proposed"),
    )


def _normalize_eid(eid: str) -> str:
    """Loose compare-eid normalizer: lowercase, hyphen/underscore/colon → hyphen."""
    text = str(eid or "").strip().lower()
    for ch in ("_", ":", "/"):
        text = text.replace(ch, "-")
    return "-".join(part for part in text.split("-") if part)


def validate_oracle_suspect_claim(
    claim: OracleSuspectClaim,
    *,
    statute_id: str,
    repeal_op_target_eids: Iterable[str],
    repeal_effect_ids_applied: Iterable[str],
    oracle_eids: Iterable[str],
) -> OracleSuspectClaimValidation:
    """Bind an oracle_suspect claim to reality (never inferring the decision).

    The claim is validated iff, for EVERY claimed suspect eId:

    * a compiled REPEAL op targets it (replay applied the feed-authorised
      repeal — ``repeal_op_target_eids``);
    * the bound feed effect is an APPLIED repeal (``effect_id`` ∈
      ``repeal_effect_ids_applied``); and
    * the oracle STILL carries the eId live (``oracle_eids``) — the publisher
      self-contradiction.

    Any failing leg rejects the whole claim (no partial credit); the returned
    ``suspect_eids`` on a validated claim are the normalized eIds to drop from
    the oracle compare side.
    """
    if (
        not claim.claim_id
        or claim.claim_kind != ORACLE_SUSPECT_CLAIM_KIND
        or claim.statute_id != statute_id
        or not claim.effect_id
        or not claim.suspect_eids
    ):
        return OracleSuspectClaimValidation(
            claim_id=claim.claim_id,
            statute_id=statute_id,
            effect_id=claim.effect_id,
            validated=False,
            rule_id=CLAIM_REJECTED_SCHEMA_RULE_ID,
            reason=(
                "oracle_suspect claim is missing a required field, names a "
                "different statute, or carries no suspect eIds"
            ),
        )

    applied_effect_ids = {str(e) for e in repeal_effect_ids_applied if str(e or "")}
    if claim.effect_id not in applied_effect_ids:
        return OracleSuspectClaimValidation(
            claim_id=claim.claim_id,
            statute_id=statute_id,
            effect_id=claim.effect_id,
            validated=False,
            rule_id=CLAIM_REJECTED_FEED_NOT_APPLIED_RULE_ID,
            reason=(
                "bound effect is not an APPLIED feed repeal; oracle_suspect "
                "requires a feed-authorised repeal replay actually applied"
            ),
        )

    repeal_norm = {_normalize_eid(e) for e in repeal_op_target_eids if str(e or "")}
    oracle_norm = {_normalize_eid(e) for e in oracle_eids if str(e or "")}
    suspect_norm = tuple(_normalize_eid(e) for e in claim.suspect_eids)

    missing_repeal = [e for e in suspect_norm if e not in repeal_norm]
    if missing_repeal:
        return OracleSuspectClaimValidation(
            claim_id=claim.claim_id,
            statute_id=statute_id,
            effect_id=claim.effect_id,
            validated=False,
            rule_id=CLAIM_REJECTED_NO_REPEAL_OP_RULE_ID,
            reason=(
                "no compiled REPEAL op targets a claimed suspect eId; replay did "
                "not apply the repeal, so there is no oracle contradiction to type"
            ),
            detail={"eids_without_repeal_op": sorted(missing_repeal)},
        )

    oracle_present = [e for e in suspect_norm if e not in oracle_norm]
    if oracle_present:
        return OracleSuspectClaimValidation(
            claim_id=claim.claim_id,
            statute_id=statute_id,
            effect_id=claim.effect_id,
            validated=False,
            rule_id=CLAIM_REJECTED_ORACLE_ABSENT_RULE_ID,
            reason=(
                "the oracle does NOT retain a claimed suspect eId live, so there "
                "is no publisher self-contradiction (nothing to type oracle_suspect)"
            ),
            detail={"eids_absent_from_oracle": sorted(oracle_present)},
        )

    return OracleSuspectClaimValidation(
        claim_id=claim.claim_id,
        statute_id=statute_id,
        effect_id=claim.effect_id,
        validated=True,
        rule_id=CLAIM_VALIDATED_RULE_ID,
        reason=(
            "feed marks the provision repealed + Applied with a real commenced "
            "date, replay applied it, yet the oracle retains it live unannotated "
            "— a publisher self-contradiction typed oracle_suspect (no replay "
            "forced; comparison-only presence drop)"
        ),
        suspect_eids=suspect_norm,
    )


def validated_oracle_suspect_eids(
    claims: Iterable[OracleSuspectClaim],
    *,
    statute_id: str,
    repeal_op_target_eids: Iterable[str],
    repeal_effect_ids_applied: Iterable[str],
    oracle_eids: Iterable[str],
    validations_out: list[dict[str, Any]] | None = None,
) -> set[str]:
    """Return the union of normalized suspect eIds across VALIDATED claims.

    Each claim is validated independently; rejected claims contribute nothing.
    When ``validations_out`` is supplied every validation record is appended for
    audit (validated and rejected alike).
    """
    repeal_targets = tuple(repeal_op_target_eids)
    applied_ids = tuple(repeal_effect_ids_applied)
    oracle = tuple(oracle_eids)
    out: set[str] = set()
    for claim in claims:
        validation = validate_oracle_suspect_claim(
            claim,
            statute_id=statute_id,
            repeal_op_target_eids=repeal_targets,
            repeal_effect_ids_applied=applied_ids,
            oracle_eids=oracle,
        )
        if validations_out is not None:
            validations_out.append(validation.to_dict())
        if validation.validated:
            out.update(validation.suspect_eids)
    return out
