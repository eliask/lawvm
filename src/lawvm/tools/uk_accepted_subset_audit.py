"""Checker-derived audit of the UK accepted replay subset.

This module is a report-only proof surface.  It does not mint an operation,
change replay state, or turn a positive certificate into authority.  The
checker joins the already-owned source account, legal-state coordinate, rooted
subject, landed receipt, independent write audit, and mutation event.  Anything
that cannot be joined exactly remains a blocking finding.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
import hashlib
import json

from lawvm.core.mutation_events import MutationEvent
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.write_receipt import WriteReceipt
from lawvm.tools.uk_structural_comparison_v2 import UKComparisonNodeKey
from lawvm.uk_legislation.effect_feed_account import UKEffectFeedAccountHead
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurability,
    UKCheckpointCommensurabilityStatus,
)


UK_ACCEPTED_SUBSET_CHECKER_RULE_ID = "uk_accepted_subset_audit.checker_v1"
UK_ACCEPTED_SUBSET_MISSING_EVIDENCE_RULE_ID = (
    "uk_accepted_subset_audit.missing_evidence"
)
UK_ACCEPTED_SUBSET_SOURCE_ACCOUNT_RULE_ID = (
    "uk_accepted_subset_audit.source_account_blocked"
)
UK_ACCEPTED_SUBSET_COORDINATE_RULE_ID = (
    "uk_accepted_subset_audit.coordinate_blocked"
)
UK_ACCEPTED_SUBSET_OCCURRENCE_RULE_ID = (
    "uk_accepted_subset_audit.source_occurrence_unresolved"
)
UK_ACCEPTED_SUBSET_RECEIPT_RULE_ID = "uk_accepted_subset_audit.receipt_invalid"
UK_ACCEPTED_SUBSET_WRITE_AUDIT_RULE_ID = (
    "uk_accepted_subset_audit.write_audit_invalid"
)
UK_ACCEPTED_SUBSET_MUTATION_RULE_ID = (
    "uk_accepted_subset_audit.mutation_event_invalid"
)
UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID = (
    "uk_accepted_subset_audit.operation_conservation"
)
UK_ACCEPTED_SUBSET_EVIDENCE_KEY_RULE_ID = (
    "uk_accepted_subset_audit.evidence_key_invalid"
)


class UKAcceptedSubsetStatus(StrEnum):
    """Closed publication status; this status never grants replay authority."""

    EXACT = "exact"
    QUALIFIED = "qualified"
    BLOCKED = "blocked"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class UKAcceptedSubsetFinding:
    """One blocking or qualifying checker result for an accepted operation."""

    operation_id: str
    rule_id: str
    reason: str
    blocking: bool = True

    def __post_init__(self) -> None:
        for field_name in ("operation_id", "rule_id", "reason"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if type(self.blocking) is not bool:
            raise TypeError("finding blocking must be bool")

    def to_dict(self) -> dict[str, object]:
        return {
            "operation_id": self.operation_id,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True)
class UKAcceptedOperationEvidence:
    """All independent evidence required for one claimed accepted operation."""

    operation_id: str
    target: UKComparisonNodeKey
    source_effect_id: str
    source_occurrence_id: str
    source_account_root: str
    coordinate_digest: str
    receipt: WriteReceipt
    write_audit: ObservedWriteAudit
    mutation_event: MutationEvent

    def __post_init__(self) -> None:
        for field_name in (
            "operation_id",
            "source_effect_id",
            "source_occurrence_id",
            "source_account_root",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if self.coordinate_digest and (
            len(self.coordinate_digest) != 64
            or any(
                char not in "0123456789abcdef" for char in self.coordinate_digest
            )
        ):
            raise ValueError("coordinate_digest must be lowercase SHA-256 when present")
        if not isinstance(self.target, UKComparisonNodeKey):
            raise TypeError("target must be UKComparisonNodeKey")
        if type(self.receipt) is not WriteReceipt:
            raise TypeError("receipt must be WriteReceipt")
        if type(self.write_audit) is not ObservedWriteAudit:
            raise TypeError("write_audit must be ObservedWriteAudit")
        if type(self.mutation_event) is not MutationEvent:
            raise TypeError("mutation_event must be MutationEvent")


@dataclass(frozen=True, slots=True)
class UKAcceptedSubsetAudit:
    """Conserved checker result over one declared operation universe."""

    operation_ids: tuple[str, ...]
    accepted_operation_ids: tuple[str, ...]
    rejected_operation_ids: tuple[str, ...]
    evidence: tuple[UKAcceptedOperationEvidence, ...]
    findings: tuple[UKAcceptedSubsetFinding, ...]
    status: UKAcceptedSubsetStatus
    certificate_root: str

    @property
    def accounting_complete(self) -> bool:
        input_ids = Counter(self.operation_ids)
        classified = Counter(
            (*self.accepted_operation_ids, *self.rejected_operation_ids)
        )
        return (
            not any(count != 1 for count in input_ids.values())
            and input_ids == classified
            and not (
                set(self.accepted_operation_ids)
                & set(self.rejected_operation_ids)
            )
        )

    @property
    def accepted_proof_complete(self) -> bool:
        return (
            self.status in {
                UKAcceptedSubsetStatus.EXACT,
                UKAcceptedSubsetStatus.QUALIFIED,
            }
            and self.accounting_complete
            and not any(finding.blocking for finding in self.findings)
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": UK_ACCEPTED_SUBSET_CHECKER_RULE_ID,
            "status": self.status.value,
            "operation_ids": list(self.operation_ids),
            "accepted_operation_ids": list(self.accepted_operation_ids),
            "rejected_operation_ids": list(self.rejected_operation_ids),
            "evidence": [
                {
                    "operation_id": item.operation_id,
                    "target": str(item.target.address),
                    "root": item.target.root,
                    "source_effect_id": item.source_effect_id,
                    "source_occurrence_id": item.source_occurrence_id,
                    "source_account_root": item.source_account_root,
                    "coordinate_digest": item.coordinate_digest,
                    "receipt_op_id": item.receipt.op_id,
                    "write_audit_op_id": item.write_audit.op_id,
                    "mutation_event_op_id": item.mutation_event.op_id,
                }
                for item in self.evidence
            ],
            "findings": [finding.to_dict() for finding in self.findings],
            "accounting_complete": self.accounting_complete,
            "accepted_proof_complete": self.accepted_proof_complete,
            "certificate_root": self.certificate_root,
        }


def _finding(
    operation_id: str,
    rule_id: str,
    reason: str,
) -> UKAcceptedSubsetFinding:
    return UKAcceptedSubsetFinding(
        operation_id=operation_id,
        rule_id=rule_id,
        reason=reason,
    )


def _digest_payload(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def build_uk_accepted_subset_audit(
    operation_ids: Sequence[str],
    *,
    accepted_operation_ids: Sequence[str],
    rejected_operation_ids: Sequence[str],
    evidence: Sequence[UKAcceptedOperationEvidence],
    source_account: UKEffectFeedAccountHead | None,
    commensurability: UKCheckpointCommensurability | None,
) -> UKAcceptedSubsetAudit:
    """Check the accepted subset without making any execution decision."""

    input_ids = tuple(sorted(operation_ids))
    accepted_ids = tuple(sorted(accepted_operation_ids))
    rejected_ids = tuple(sorted(rejected_operation_ids))
    findings: list[UKAcceptedSubsetFinding] = []

    if any(type(value) is not str or not value.strip() for value in (*input_ids, *accepted_ids, *rejected_ids)):
        findings.append(
            _finding(
                "<unidentified>",
                UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                "operation universe contains a blank or non-text identifier",
            )
        )
    input_counts = Counter(input_ids)
    if any(count != 1 for count in input_counts.values()):
        findings.append(
            _finding(
                "<operation-universe>",
                UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                "operation universe contains duplicate operation identities",
            )
        )
    if set(accepted_ids) & set(rejected_ids):
        findings.append(
            _finding(
                "<operation-universe>",
                UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                "an operation is listed as both accepted and rejected",
            )
        )
    if Counter((*accepted_ids, *rejected_ids)) != input_counts:
        findings.append(
            _finding(
                "<operation-universe>",
                UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                "accepted and rejected lanes do not conserve the input operation universe",
            )
        )

    evidence_by_id: dict[str, UKAcceptedOperationEvidence] = {}
    for item in evidence:
        if item.operation_id in evidence_by_id:
            findings.append(
                _finding(
                    item.operation_id,
                    UK_ACCEPTED_SUBSET_EVIDENCE_KEY_RULE_ID,
                    "multiple accepted-evidence rows claim one operation identity",
                )
            )
            continue
        evidence_by_id[item.operation_id] = item
        if item.operation_id not in input_counts:
            findings.append(
                _finding(
                    item.operation_id,
                    UK_ACCEPTED_SUBSET_EVIDENCE_KEY_RULE_ID,
                    "accepted-evidence row is outside the declared operation universe",
                )
            )

    if source_account is None or not source_account.complete:
        for operation_id in accepted_ids:
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_SOURCE_ACCOUNT_RULE_ID,
                    "accepted operation has no complete immutable source account",
                )
            )
    if (
        commensurability is None
        or commensurability.status is not UKCheckpointCommensurabilityStatus.EXACT
    ):
        for operation_id in accepted_ids:
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_COORDINATE_RULE_ID,
                    "accepted operation has no exact legal-state coordinate",
                )
            )

    for operation_id in accepted_ids:
        item = evidence_by_id.get(operation_id)
        if item is None:
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_MISSING_EVIDENCE_RULE_ID,
                    "accepted operation has no complete evidence row",
                )
            )
            continue
        if source_account is not None and source_account.complete:
            if (
                item.target.statute_id != source_account.statute_id
                or item.source_account_root != source_account.account_root
            ):
                findings.append(
                    _finding(
                        operation_id,
                        UK_ACCEPTED_SUBSET_SOURCE_ACCOUNT_RULE_ID,
                        "accepted operation is not bound to the supplied source account root",
                    )
                )
            occurrences = tuple(
                occurrence
                for occurrence in source_account.occurrences
                if occurrence.occurrence_id == item.source_occurrence_id
                and occurrence.effect_id == item.source_effect_id
            )
            if len(occurrences) != 1:
                findings.append(
                    _finding(
                        operation_id,
                        UK_ACCEPTED_SUBSET_OCCURRENCE_RULE_ID,
                        "source effect occurrence is absent or ambiguous",
                    )
                )
            records = tuple(
                record
                for record in source_account.records
                if record.effect_id == item.source_effect_id
            )
            if len(records) != 1 or not records[0].applied:
                findings.append(
                    _finding(
                        operation_id,
                        UK_ACCEPTED_SUBSET_OCCURRENCE_RULE_ID,
                        "source effect has no unique applied canonical record",
                    )
                )
        if (
            commensurability is not None
            and commensurability.status is UKCheckpointCommensurabilityStatus.EXACT
            and (
                item.coordinate_digest != commensurability.left_digest
                or item.coordinate_digest != commensurability.right_digest
            )
        ):
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_COORDINATE_RULE_ID,
                    "accepted operation coordinate digest differs from the exact comparison coordinate",
                )
            )
        if (
            item.receipt.op_id != operation_id
            or not item.receipt.divergence_explained
        ):
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_RECEIPT_RULE_ID,
                    "accepted operation lacks a landed, explained write receipt",
                )
            )
        if (
            item.write_audit.op_id != operation_id
            or item.write_audit.audit_status not in {"clean", "qualified"}
        ):
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_WRITE_AUDIT_RULE_ID,
                    "accepted operation lacks a clean or qualified independent write audit",
                )
            )
        event_matches = (
            item.mutation_event.op_id == operation_id
            or item.mutation_event.intrinsic_operation_id == operation_id
        )
        if not event_matches or item.mutation_event.failure_reason:
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_MUTATION_RULE_ID,
                    "accepted operation lacks a successful matching mutation event",
                )
            )

    if not input_ids:
        status = UKAcceptedSubsetStatus.UNSUPPORTED
    elif any(finding.blocking for finding in findings):
        status = UKAcceptedSubsetStatus.BLOCKED
    elif any(
        item.write_audit.audit_status == "qualified" for item in evidence
    ):
        status = UKAcceptedSubsetStatus.QUALIFIED
    else:
        status = UKAcceptedSubsetStatus.EXACT

    canonical = {
        "rule_id": UK_ACCEPTED_SUBSET_CHECKER_RULE_ID,
        "operation_ids": list(input_ids),
        "accepted_operation_ids": list(accepted_ids),
        "rejected_operation_ids": list(rejected_ids),
        "evidence_operation_ids": sorted(evidence_by_id),
        "findings": [finding.to_dict() for finding in findings],
        "status": status.value,
        "source_account_root": source_account.account_root
        if source_account is not None
        else "",
        "commensurability": (
            commensurability.to_dict() if commensurability is not None else None
        ),
    }
    return UKAcceptedSubsetAudit(
        operation_ids=input_ids,
        accepted_operation_ids=accepted_ids,
        rejected_operation_ids=rejected_ids,
        evidence=tuple(evidence),
        findings=tuple(findings),
        status=status,
        certificate_root=_digest_payload(canonical),
    )


__all__ = [
    "UK_ACCEPTED_SUBSET_CHECKER_RULE_ID",
    "UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID",
    "UK_ACCEPTED_SUBSET_COORDINATE_RULE_ID",
    "UK_ACCEPTED_SUBSET_EVIDENCE_KEY_RULE_ID",
    "UK_ACCEPTED_SUBSET_MUTATION_RULE_ID",
    "UK_ACCEPTED_SUBSET_OCCURRENCE_RULE_ID",
    "UK_ACCEPTED_SUBSET_RECEIPT_RULE_ID",
    "UK_ACCEPTED_SUBSET_SOURCE_ACCOUNT_RULE_ID",
    "UK_ACCEPTED_SUBSET_WRITE_AUDIT_RULE_ID",
    "UKAcceptedOperationEvidence",
    "UKAcceptedSubsetAudit",
    "UKAcceptedSubsetFinding",
    "UKAcceptedSubsetStatus",
    "build_uk_accepted_subset_audit",
]
