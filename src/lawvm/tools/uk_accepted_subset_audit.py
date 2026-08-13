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

from lawvm.core.ir import LegalAddress
from lawvm.core.mutation_events import MutationEvent, mutation_event_touched_paths
from lawvm.core.mutation_boundary import dedupe_tree_paths, paths_related
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.statute_tree_paths import rooted_tree_path_from_legal_address
from lawvm.core.write_receipt import WriteReceipt
from lawvm.tools.uk_structural_comparison_v2 import UKComparisonNodeKey
from lawvm.uk_legislation.effect_feed_account import UKEffectFeedAccountHead
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurability,
    UKCheckpointCommensurabilityStatus,
)


UK_ACCEPTED_SUBSET_CHECKER_RULE_ID = "uk_accepted_subset_audit.checker_v1"
UK_ACCEPTED_SUBSET_CERTIFICATE_RULE_ID = (
    "uk_accepted_subset_audit.certificate_integrity_v1"
)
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
UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID = (
    "uk_accepted_subset_audit.side_channel_conservation"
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
        for field_name, value in (
            ("operation_id", self.operation_id),
            ("rule_id", self.rule_id),
            ("reason", self.reason),
        ):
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
    # ``operation_id`` is descriptive and may repeat.  Production callers
    # should carry the input-position identity; ``-1`` preserves the legacy
    # unique-ID compatibility lane for older projection callers.
    operation_index: int = -1

    def __post_init__(self) -> None:
        for field_name, value in (
            ("operation_id", self.operation_id),
            ("source_effect_id", self.source_effect_id),
            ("source_occurrence_id", self.source_occurrence_id),
            ("source_account_root", self.source_account_root),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if self.coordinate_digest and (
            len(self.coordinate_digest) != 64
            or any(
                char not in "0123456789abcdef" for char in self.coordinate_digest
            )
        ):
            raise ValueError("coordinate_digest must be lowercase SHA-256 when present")
        if type(self.target) is not UKComparisonNodeKey:
            raise TypeError("target must be UKComparisonNodeKey")
        if type(self.receipt) is not WriteReceipt:
            raise TypeError("receipt must be WriteReceipt")
        if type(self.write_audit) is not ObservedWriteAudit:
            raise TypeError("write_audit must be ObservedWriteAudit")
        if type(self.mutation_event) is not MutationEvent:
            raise TypeError("mutation_event must be MutationEvent")
        if type(self.operation_index) is not int or self.operation_index < -1:
            raise ValueError("operation_index must be an integer >= -1")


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
    accepted_operation_indices: tuple[int, ...] = ()
    rejected_operation_indices: tuple[int, ...] = ()
    operation_sequence: tuple[str, ...] = ()
    source_account_root: str = ""
    commensurability: UKCheckpointCommensurability | None = None

    def __post_init__(self) -> None:
        for field_name, value in (
            ("operation_ids", self.operation_ids),
            ("accepted_operation_ids", self.accepted_operation_ids),
            ("rejected_operation_ids", self.rejected_operation_ids),
            ("operation_sequence", self.operation_sequence),
            ("accepted_operation_indices", self.accepted_operation_indices),
            ("rejected_operation_indices", self.rejected_operation_indices),
            ("evidence", self.evidence),
            ("findings", self.findings),
        ):
            if type(value) is not tuple:
                raise TypeError(f"accepted-subset {field_name} must be a tuple")
        for field_name, values in (
            ("operation_ids", self.operation_ids),
            ("accepted_operation_ids", self.accepted_operation_ids),
            ("rejected_operation_ids", self.rejected_operation_ids),
            ("operation_sequence", self.operation_sequence),
        ):
            if any(type(value) is not str or not value.strip() for value in values):
                raise TypeError(f"accepted-subset {field_name} must contain text")
        for field_name, values in (
            ("accepted_operation_indices", self.accepted_operation_indices),
            ("rejected_operation_indices", self.rejected_operation_indices),
        ):
            if any(type(value) is not int or value < 0 for value in values):
                raise TypeError(f"accepted-subset {field_name} must contain indices")
            if values != tuple(sorted(set(values))):
                raise ValueError(f"accepted-subset {field_name} must be sorted and unique")
        if any(type(item) is not UKAcceptedOperationEvidence for item in self.evidence):
            raise TypeError("accepted-subset evidence must contain typed rows")
        if any(type(item) is not UKAcceptedSubsetFinding for item in self.findings):
            raise TypeError("accepted-subset findings must contain typed rows")
        if type(self.status) is not UKAcceptedSubsetStatus:
            raise TypeError("accepted-subset status must be UKAcceptedSubsetStatus")
        for field_name, value in (
            ("certificate_root", self.certificate_root),
            ("source_account_root", self.source_account_root),
        ):
            if type(value) is not str:
                raise TypeError(f"accepted-subset {field_name} must be text")
            if value and (
                len(value) != 64
                or any(char not in "0123456789abcdef" for char in value)
            ):
                raise ValueError(
                    f"accepted-subset {field_name} must be lowercase SHA-256 when present"
                )
        if self.commensurability is not None and type(
            self.commensurability
        ) is not UKCheckpointCommensurability:
            raise TypeError(
                "accepted-subset commensurability must be UKCheckpointCommensurability"
            )

    @property
    def accounting_complete(self) -> bool:
        if self.accepted_operation_indices or self.rejected_operation_indices:
            universe = set(range(len(self.operation_ids)))
            accepted = self.accepted_operation_indices
            rejected = self.rejected_operation_indices
            return (
                all(type(index) is int and index >= 0 for index in (*accepted, *rejected))
                and len(set(accepted)) == len(accepted)
                and len(set(rejected)) == len(rejected)
                and not set(accepted) & set(rejected)
                and set(accepted) | set(rejected) == universe
            )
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
            self.derived_status in {
                UKAcceptedSubsetStatus.EXACT,
                UKAcceptedSubsetStatus.QUALIFIED,
            }
            and self.accounting_complete
            and self.certificate_valid
            and not any(finding.blocking for finding in self.findings)
        )

    @property
    def derived_status(self) -> UKAcceptedSubsetStatus:
        """Return the checker-derived publication status.

        ``status`` is retained as the builder's covered claim for certificate
        reproducibility.  Consumers must use this property (or ``to_dict``),
        because a tampered/stale certificate or newly attached blocking finding
        must downgrade the public result even when the stored claim says
        ``exact``.
        """

        if not self.operation_ids:
            return UKAcceptedSubsetStatus.UNSUPPORTED
        if (
            not self.certificate_valid
            or not self.accounting_complete
            or any(finding.blocking for finding in self.findings)
        ):
            return UKAcceptedSubsetStatus.BLOCKED
        if any(
            item.write_audit.audit_status == "qualified" for item in self.evidence
        ):
            return UKAcceptedSubsetStatus.QUALIFIED
        return UKAcceptedSubsetStatus.EXACT

    @property
    def certificate_valid(self) -> bool:
        """Return whether the stored certificate root covers this audit."""

        return self.recompute_certificate_root() == self.certificate_root

    def recompute_certificate_root(self) -> str:
        """Recompute the checker certificate root from typed audit fields."""

        return _digest_payload(_certificate_payload(self))

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": UK_ACCEPTED_SUBSET_CHECKER_RULE_ID,
            "status": self.derived_status.value,
            "operation_ids": list(self.operation_ids),
            "accepted_operation_ids": list(self.accepted_operation_ids),
            "rejected_operation_ids": list(self.rejected_operation_ids),
            "evidence": [
                {
                    "operation_id": item.operation_id,
                    "target": str(item.target.address),
                    "target_address": _address_payload(item.target.address),
                    "root": item.target.root,
                    "source_effect_id": item.source_effect_id,
                    "source_occurrence_id": item.source_occurrence_id,
                    "source_account_root": item.source_account_root,
                    "coordinate_digest": item.coordinate_digest,
                    "receipt_op_id": item.receipt.op_id,
                    "write_audit_op_id": item.write_audit.op_id,
                    "mutation_event_op_id": item.mutation_event.op_id,
                    "operation_index": item.operation_index,
                }
                for item in self.evidence
            ],
            "findings": [finding.to_dict() for finding in self.findings],
            "accounting_complete": self.accounting_complete,
            "accepted_proof_complete": self.accepted_proof_complete,
            "certificate_root": self.certificate_root,
            "certificate_rule_id": UK_ACCEPTED_SUBSET_CERTIFICATE_RULE_ID,
            "certificate_valid": self.certificate_valid,
            "accepted_operation_indices": list(self.accepted_operation_indices),
            "rejected_operation_indices": list(self.rejected_operation_indices),
            "operation_sequence": list(self.operation_sequence),
            "source_account_root": self.source_account_root,
            "commensurability": (
                self.commensurability.to_dict()
                if self.commensurability is not None
                else None
            ),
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


def _address_payload(address: LegalAddress) -> dict[str, object]:
    """Project complete typed target identity into the certificate plane."""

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


def _evidence_fingerprint(item: UKAcceptedOperationEvidence) -> dict[str, object]:
    """Project every load-bearing evidence field into the certificate root."""

    receipt = item.receipt
    audit = item.write_audit
    event = item.mutation_event
    return {
        "operation_id": item.operation_id,
        "operation_index": item.operation_index,
        "target": _address_payload(item.target.address),
        "source_effect_id": item.source_effect_id,
        "source_occurrence_id": item.source_occurrence_id,
        "source_account_root": item.source_account_root,
        "coordinate_digest": item.coordinate_digest,
        "receipt": {
            "op_id": receipt.op_id,
            "action": receipt.action,
            "bound_target_path": receipt.bound_target_path,
            "landed_primary_path": receipt.landed_primary_path,
            "declared_footprint": receipt.declared_footprint,
            "recovery_rule_ids": receipt.recovery_rule_ids,
            "migration_rule_ids": receipt.migration_rule_ids,
            "fallback_rule_ids": receipt.fallback_rule_ids,
            "divergence_kind": receipt.divergence_kind,
        },
        "write_audit": {
            "op_id": audit.op_id,
            "observed_changed_paths": audit.observed_changed_paths,
            "receipt_declared_paths": audit.receipt_declared_paths,
            "undeclared_paths": audit.undeclared_paths,
            "unobserved_declared_paths": audit.unobserved_declared_paths,
            "audit_status": audit.audit_status,
            "matched_rule_ids": audit.matched_rule_ids,
        },
        "mutation_event": {
            "op_id": event.op_id,
            "intrinsic_operation_id": event.intrinsic_operation_id,
            "action": event.action,
            "outcome": event.outcome,
            "resolved_target_path": event.resolved_target_path,
            "created_paths": event.created_paths,
            "removed_paths": event.removed_paths,
            "replaced_paths": event.replaced_paths,
            "renumbered_paths": event.renumbered_paths,
            "failure_reason": event.failure_reason,
        },
    }


def _certificate_evidence_keys(
    evidence: Sequence[UKAcceptedOperationEvidence],
    operation_sequence: tuple[str, ...],
) -> tuple[tuple[str, ...], tuple[int, ...]]:
    """Rebuild the evidence-key projections used by the certificate root."""

    evidence_operation_ids: set[str] = set()
    evidence_operation_indices: set[int] = set()
    for item in evidence:
        if item.operation_index >= 0:
            if item.operation_index >= len(operation_sequence):
                continue
            if item.operation_index in evidence_operation_indices:
                continue
            evidence_operation_indices.add(item.operation_index)
            continue
        if item.operation_id in evidence_operation_ids:
            continue
        evidence_operation_ids.add(item.operation_id)
    return (
        tuple(sorted(evidence_operation_ids)),
        tuple(sorted(evidence_operation_indices)),
    )


def _certificate_payload(audit: UKAcceptedSubsetAudit) -> dict[str, object]:
    """Project all proof-bearing audit fields into the certificate envelope."""

    evidence_operation_ids, evidence_operation_indices = _certificate_evidence_keys(
        audit.evidence,
        audit.operation_sequence,
    )
    return {
        "rule_id": UK_ACCEPTED_SUBSET_CHECKER_RULE_ID,
        "operation_sequence": list(audit.operation_sequence),
        "operation_ids": list(audit.operation_ids),
        "accepted_operation_ids": list(audit.accepted_operation_ids),
        "rejected_operation_ids": list(audit.rejected_operation_ids),
        "accepted_operation_indices": list(sorted(audit.accepted_operation_indices)),
        "rejected_operation_indices": list(sorted(audit.rejected_operation_indices)),
        "evidence_operation_ids": list(evidence_operation_ids),
        "evidence_operation_indices": list(evidence_operation_indices),
        "evidence": [
            _evidence_fingerprint(item)
            for item in sorted(
                audit.evidence,
                key=lambda item: (item.operation_index, item.operation_id),
            )
        ],
        "findings": [finding.to_dict() for finding in audit.findings],
        "status": audit.status.value,
        "source_account_root": audit.source_account_root,
        "commensurability": (
            audit.commensurability.to_dict()
            if audit.commensurability is not None
            else None
        ),
    }


def build_uk_accepted_subset_audit(
    operation_ids: Sequence[str],
    *,
    accepted_operation_ids: Sequence[str],
    rejected_operation_ids: Sequence[str],
    evidence: Sequence[UKAcceptedOperationEvidence],
    source_account: UKEffectFeedAccountHead | None,
    commensurability: UKCheckpointCommensurability | None,
    accepted_operation_indices: Sequence[int] | None = None,
    rejected_operation_indices: Sequence[int] | None = None,
    side_channel_findings: Sequence[UKAcceptedSubsetFinding] = (),
) -> UKAcceptedSubsetAudit:
    """Check the accepted subset without making any execution decision."""

    operation_sequence = tuple(operation_ids)
    accepted_input = tuple(accepted_operation_ids)
    rejected_input = tuple(rejected_operation_ids)
    # The sorted forms are a stable projection; positional accounting below
    # always uses the original input sequence because operation IDs may repeat.
    input_ids = tuple(sorted(operation_sequence, key=str))
    accepted_ids = tuple(sorted(accepted_input, key=str))
    rejected_ids = tuple(sorted(rejected_input, key=str))
    findings: list[UKAcceptedSubsetFinding] = []

    for finding in tuple(side_channel_findings):
        if type(finding) is not UKAcceptedSubsetFinding:
            raise TypeError(
                "side_channel_findings must contain UKAcceptedSubsetFinding rows"
            )
        findings.append(finding)

    if any(
        type(value) is not str or not value.strip()
        for value in (*operation_sequence, *accepted_input, *rejected_input)
    ):
        findings.append(
            _finding(
                "<unidentified>",
                UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                "operation universe contains a blank or non-text identifier",
            )
        )

    input_counts = Counter(operation_sequence)
    explicit_indices = (
        accepted_operation_indices is not None
        or rejected_operation_indices is not None
    )

    def _normalise_indices(
        values: Sequence[int] | None,
        lane: str,
    ) -> tuple[int, ...]:
        normalised: list[int] = []
        for value in tuple(values or ()):
            if type(value) is not int or value < 0:
                findings.append(
                    _finding(
                        "<operation-universe>",
                        UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                        f"{lane} operation index is not a non-negative integer",
                    )
                )
                continue
            if value >= len(operation_sequence):
                findings.append(
                    _finding(
                        "<operation-universe>",
                        UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                        f"{lane} operation index is outside the input universe",
                    )
                )
                continue
            if value in normalised:
                findings.append(
                    _finding(
                        "<operation-universe>",
                        UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                        f"{lane} operation index is duplicated",
                    )
                )
                continue
            normalised.append(value)
        return tuple(normalised)

    if explicit_indices:
        accepted_indices = _normalise_indices(
            accepted_operation_indices, "accepted"
        )
        rejected_indices = _normalise_indices(
            rejected_operation_indices, "rejected"
        )
        if accepted_operation_indices is None or rejected_operation_indices is None:
            findings.append(
                _finding(
                    "<operation-universe>",
                    UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                    "explicit positional accounting must provide both accepted and rejected index lanes",
                )
            )
        if set(accepted_indices) & set(rejected_indices):
            findings.append(
                _finding(
                    "<operation-universe>",
                    UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                    "an operation index is listed as both accepted and rejected",
                )
            )
        if set(accepted_indices) | set(rejected_indices) != set(
            range(len(operation_sequence))
        ):
            findings.append(
                _finding(
                    "<operation-universe>",
                    UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                    "accepted and rejected index lanes do not conserve the input operation universe",
                )
            )
        derived_accepted_ids = tuple(operation_sequence[index] for index in accepted_indices)
        derived_rejected_ids = tuple(operation_sequence[index] for index in rejected_indices)
        if Counter(accepted_input) != Counter(derived_accepted_ids):
            findings.append(
                _finding(
                    "<operation-universe>",
                    UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                    "accepted operation IDs disagree with their positional lane",
                )
            )
        if Counter(rejected_input) != Counter(derived_rejected_ids):
            findings.append(
                _finding(
                    "<operation-universe>",
                    UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                    "rejected operation IDs disagree with their positional lane",
                )
            )
        accepted_ids = tuple(sorted(derived_accepted_ids, key=str))
        rejected_ids = tuple(sorted(derived_rejected_ids, key=str))
    else:
        accepted_indices = ()
        rejected_indices = ()
        if any(count != 1 for count in input_counts.values()):
            findings.append(
                _finding(
                    "<operation-universe>",
                    UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                    "operation universe contains duplicate operation identities; provide positional indices",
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
        if Counter((*accepted_ids, *rejected_ids)) != Counter(input_ids):
            findings.append(
                _finding(
                    "<operation-universe>",
                    UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID,
                    "accepted and rejected lanes do not conserve the input operation universe",
                )
            )

    evidence_by_id: dict[str, UKAcceptedOperationEvidence] = {}
    evidence_by_index: dict[int, UKAcceptedOperationEvidence] = {}
    for item in evidence:
        if item.operation_index >= 0:
            if item.operation_index >= len(operation_sequence):
                findings.append(
                    _finding(
                        item.operation_id,
                        UK_ACCEPTED_SUBSET_EVIDENCE_KEY_RULE_ID,
                        "accepted-evidence row has an out-of-range operation index",
                    )
                )
                continue
            if operation_sequence[item.operation_index] != item.operation_id:
                findings.append(
                    _finding(
                        item.operation_id,
                        UK_ACCEPTED_SUBSET_EVIDENCE_KEY_RULE_ID,
                        "evidence operation ID disagrees with its positional input identity",
                    )
                )
            if item.operation_index in evidence_by_index:
                findings.append(
                    _finding(
                        item.operation_id,
                        UK_ACCEPTED_SUBSET_EVIDENCE_KEY_RULE_ID,
                        "multiple accepted-evidence rows claim one operation index",
                    )
                )
                continue
            evidence_by_index[item.operation_index] = item
            continue
        if item.operation_id in evidence_by_id:
            findings.append(
                _finding(
                    item.operation_id,
                    UK_ACCEPTED_SUBSET_EVIDENCE_KEY_RULE_ID,
                    "multiple legacy accepted-evidence rows claim one operation identity",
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

    if explicit_indices:
        accepted_entries = tuple(
            (index, operation_sequence[index]) for index in sorted(accepted_indices)
        )
    else:
        accepted_entries = tuple((None, operation_id) for operation_id in accepted_ids)

    accepted_index_set = set(accepted_indices)
    accepted_id_set = set(accepted_ids)
    for item in evidence:
        is_accepted = (
            item.operation_index in accepted_index_set
            if item.operation_index >= 0
            else item.operation_id in accepted_id_set
        )
        if not is_accepted:
            findings.append(
                _finding(
                    item.operation_id,
                    UK_ACCEPTED_SUBSET_EVIDENCE_KEY_RULE_ID,
                    "evidence row is not bound to an accepted operation lane",
                )
            )

    if source_account is None or not source_account.complete:
        for _, operation_id in accepted_entries:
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
        for _, operation_id in accepted_entries:
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_COORDINATE_RULE_ID,
                    "accepted operation has no exact legal-state coordinate",
                )
            )

    accepted_evidence: list[UKAcceptedOperationEvidence] = []
    for operation_index, operation_id in accepted_entries:
        item = (
            evidence_by_index.get(operation_index)
            if operation_index is not None
            else None
        )
        if item is None and input_counts[operation_id] == 1:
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
        accepted_evidence.append(item)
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
        expected_target_path = rooted_tree_path_from_legal_address(
            item.target.address
        )
        if item.receipt.bound_target_path != expected_target_path:
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_RECEIPT_RULE_ID,
                    "write receipt bound target path does not match the rooted typed target",
                )
            )
        receipt_declared_paths = dedupe_tree_paths(item.receipt.declared_footprint)
        audited_declared_paths = dedupe_tree_paths(
            item.write_audit.receipt_declared_paths
        )
        if audited_declared_paths != receipt_declared_paths:
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID,
                    "independent write audit does not bind the receipt's declared footprint",
                )
            )
        landed_path = item.receipt.landed_primary_path
        if landed_path is None or (
            receipt_declared_paths
            and not any(
                paths_related(landed_path, declared_path)
                for declared_path in receipt_declared_paths
            )
        ):
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID,
                    "write receipt has no landed primary path covered by its declared footprint",
                )
            )
        event_paths = mutation_event_touched_paths(item.mutation_event)
        if not event_paths:
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID,
                    "successful mutation event has no touched path for the landed receipt",
                )
            )
        elif not receipt_declared_paths or any(
            not any(paths_related(event_path, declared_path) for declared_path in receipt_declared_paths)
            for event_path in event_paths
        ):
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID,
                    "mutation event touched paths are not covered by the receipt footprint",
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
        if (
            not event_matches
            or item.mutation_event.failure_reason
            or item.mutation_event.resolved_target_path != expected_target_path
            or item.mutation_event.resolved_target_ordinals
            != item.target.address.ordinals
        ):
            findings.append(
                _finding(
                    operation_id,
                    UK_ACCEPTED_SUBSET_MUTATION_RULE_ID,
                    "accepted operation lacks a successful mutation event bound to the rooted typed target",
                )
            )

    if not input_ids:
        status = UKAcceptedSubsetStatus.UNSUPPORTED
    elif any(finding.blocking for finding in findings):
        status = UKAcceptedSubsetStatus.BLOCKED
    elif any(
        item.write_audit.audit_status == "qualified" for item in accepted_evidence
    ):
        status = UKAcceptedSubsetStatus.QUALIFIED
    else:
        status = UKAcceptedSubsetStatus.EXACT

    account_root = source_account.account_root if source_account is not None else ""
    audit_without_root = UKAcceptedSubsetAudit(
        operation_ids=input_ids,
        accepted_operation_ids=accepted_ids,
        rejected_operation_ids=rejected_ids,
        evidence=tuple(evidence),
        findings=tuple(findings),
        status=status,
        certificate_root="",
        accepted_operation_indices=tuple(sorted(accepted_indices)),
        rejected_operation_indices=tuple(sorted(rejected_indices)),
        operation_sequence=operation_sequence,
        source_account_root=account_root,
        commensurability=commensurability,
    )
    return UKAcceptedSubsetAudit(
        operation_ids=audit_without_root.operation_ids,
        accepted_operation_ids=audit_without_root.accepted_operation_ids,
        rejected_operation_ids=audit_without_root.rejected_operation_ids,
        evidence=audit_without_root.evidence,
        findings=audit_without_root.findings,
        status=audit_without_root.status,
        certificate_root=audit_without_root.recompute_certificate_root(),
        accepted_operation_indices=audit_without_root.accepted_operation_indices,
        rejected_operation_indices=audit_without_root.rejected_operation_indices,
        operation_sequence=audit_without_root.operation_sequence,
        source_account_root=audit_without_root.source_account_root,
        commensurability=audit_without_root.commensurability,
    )


__all__ = [
    "UK_ACCEPTED_SUBSET_CHECKER_RULE_ID",
    "UK_ACCEPTED_SUBSET_CERTIFICATE_RULE_ID",
    "UK_ACCEPTED_SUBSET_CONSERVATION_RULE_ID",
    "UK_ACCEPTED_SUBSET_COORDINATE_RULE_ID",
    "UK_ACCEPTED_SUBSET_EVIDENCE_KEY_RULE_ID",
    "UK_ACCEPTED_SUBSET_MUTATION_RULE_ID",
    "UK_ACCEPTED_SUBSET_OCCURRENCE_RULE_ID",
    "UK_ACCEPTED_SUBSET_RECEIPT_RULE_ID",
    "UK_ACCEPTED_SUBSET_SIDE_CHANNEL_RULE_ID",
    "UK_ACCEPTED_SUBSET_SOURCE_ACCOUNT_RULE_ID",
    "UK_ACCEPTED_SUBSET_WRITE_AUDIT_RULE_ID",
    "UKAcceptedOperationEvidence",
    "UKAcceptedSubsetAudit",
    "UKAcceptedSubsetFinding",
    "UKAcceptedSubsetStatus",
    "build_uk_accepted_subset_audit",
]
