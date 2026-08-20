"""Private, evidence-only preflight for the bounded FI A6 witness.

This module is deliberately narrower than a certificate or release bundle.  It
consumes the real replay result and the real A6 batch account, recomputes every
reference root, and emits either a reference-closed byte bundle or a typed
refusal.  The result is private evidence: it is not a claim, permit, replay
input, currentness answer, or publication artifact.
"""

from dataclasses import dataclass, field
from enum import StrEnum
import hashlib
import os
from pathlib import Path
import re
from typing import ClassVar, TypeAlias

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.promotion_chain_carriers.hashing import (
    JsonValue,
    canonical_json_bytes,
    canonical_json_hash,
    is_content_hash,
)
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.ordinary_candidate_population import (
    FI_2026_87_AFFECTED_WORK_ID,
    FI_2026_87_AFFECTING_WORK_ID,
)
from lawvm.finland.ordinary_operation_account import (
    FiOrdinaryOperationBatchClosed,
    FiOrdinaryOperationBatchIncomplete,
    FiOrdinaryOperationBatchRejected,
    FiOrdinaryOperationBatchResult,
)
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks
from lawvm.finland.statute import ReplayResult
from lawvm.substrate.canonical_json import nfc

PRIVATE_BUNDLE_CANDIDATE_SCHEMA = "lawvm.private_evidence_bundle_candidate.v1"
PRIVATE_BUNDLE_REFUSAL_SCHEMA = "lawvm.private_evidence_bundle_refusal.v1"
PRIVATE_BUNDLE_RULE_ID = "fi.private_evidence_bundle_preflight.v1"


class PrivateEvidenceBundleRefusalCode(StrEnum):
    """Closed refusal family for the private RC2 preflight."""

    INPUT_ROOT_MISSING = "RC2.INPUT_ROOT_MISSING"
    REFERENCE_CLOSURE_FAILED = "RC2.REFERENCE_CLOSURE_FAILED"
    RECEIPT_PARITY_FAILED = "RC2.RECEIPT_PARITY_FAILED"
    NONCLAIM_MISSING = "RC2.NONCLAIM_MISSING"
    START_STATE_MISMATCH = "RC2.START_STATE_MISMATCH"
    OUTPUT_WRITE_FAILED = "RC2.OUTPUT_WRITE_FAILED"


class PrivateEvidenceBundleError(ValueError):
    """Malformed private bundle carrier or reference graph."""


def _text(value: object, field_name: str, *, required: bool = True) -> str:
    if type(value) is not str or value != value.strip() or value != nfc(value):
        raise PrivateEvidenceBundleError(f"{field_name} must be canonical NFC text")
    if required and not value:
        raise PrivateEvidenceBundleError(f"{field_name} is required")
    if len(value) > 400:
        raise PrivateEvidenceBundleError(f"{field_name} exceeds the diagnostic bound")
    return value


def _hash(value: object, field_name: str) -> str:
    text = _text(value, field_name)
    if not is_content_hash(text):
        raise PrivateEvidenceBundleError(f"{field_name} must be a content hash")
    return text


def _bytes_root(value: bytes, field_name: str) -> str:
    if type(value) is not bytes or not value:
        raise PrivateEvidenceBundleError(f"{field_name} must contain non-empty bytes")
    return "sha256:" + hashlib.sha256(value).hexdigest()


def _commit(value: object) -> str:
    text = _text(value, "starting_commit")
    if re.fullmatch(r"[0-9a-f]{40,64}", text) is None:
        raise PrivateEvidenceBundleError(
            "starting_commit must be a lower-case hexadecimal git commit"
        )
    return text


@dataclass(frozen=True, slots=True)
class PrivateEvidenceBundleReferenceV1:
    """One named, content-addressed edge in the private reference graph."""

    reference_kind: str
    reference_id: str
    referenced_root: str

    def __post_init__(self) -> None:
        _text(self.reference_kind, "reference_kind")
        _text(self.reference_id, "reference_id")
        _hash(self.referenced_root, "referenced_root")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": PRIVATE_BUNDLE_CANDIDATE_SCHEMA,
            "rule_id": PRIVATE_BUNDLE_RULE_ID,
            "reference_kind": self.reference_kind,
            "reference_id": self.reference_id,
            "referenced_root": self.referenced_root,
        }


@dataclass(frozen=True, slots=True)
class PrivateEvidenceBundleCandidateV1:
    """Reference-closed private evidence bundle, never a public claim."""

    starting_commit: str
    source_population_root: str
    canonical_population_root: str
    a3_dossier_root: str
    a5_population_root: str
    a6_batch_root: str
    occurrence_root: str
    terminal_root: str
    before_byte_state_root: str
    after_byte_state_root: str
    receipts_root: str
    reference_graph: tuple[PrivateEvidenceBundleReferenceV1, ...]
    residual_ids: tuple[str, ...]
    nonclaim_ids: tuple[str, ...]
    account_projection: dict[str, JsonValue]
    bundle_bytes: bytes = field(init=False, repr=False)
    bundle_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    publishes_claim: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "starting_commit", _commit(self.starting_commit))
        for field_name in (
            "source_population_root",
            "canonical_population_root",
            "a3_dossier_root",
            "a5_population_root",
            "a6_batch_root",
            "occurrence_root",
            "terminal_root",
            "before_byte_state_root",
            "after_byte_state_root",
            "receipts_root",
        ):
            object.__setattr__(self, field_name, _hash(getattr(self, field_name), field_name))
        if type(self.reference_graph) is not tuple or any(
            type(item) is not PrivateEvidenceBundleReferenceV1
            for item in self.reference_graph
        ):
            raise PrivateEvidenceBundleError(
                "reference_graph must be an exact tuple of typed references"
            )
        reference_keys = [
            (item.reference_kind, item.reference_id) for item in self.reference_graph
        ]
        if len(reference_keys) != len(set(reference_keys)):
            raise PrivateEvidenceBundleError("reference_graph contains duplicate edges")
        if type(self.residual_ids) is not tuple or any(
            type(value) is not str or not value.strip() for value in self.residual_ids
        ):
            raise PrivateEvidenceBundleError("residual_ids must be tuple[str, ...]")
        if type(self.nonclaim_ids) is not tuple or any(
            type(value) is not str or not value.strip() for value in self.nonclaim_ids
        ):
            raise PrivateEvidenceBundleError("nonclaim_ids must be tuple[str, ...]")
        if type(self.account_projection) is not dict:
            raise PrivateEvidenceBundleError("account_projection must be a JSON mapping")
        self._validate_projection()
        encoded = canonical_json_bytes(self.to_canonical_dict(include_bytes=False))
        object.__setattr__(self, "bundle_bytes", encoded)
        object.__setattr__(self, "bundle_root", _bytes_root(encoded, "bundle_bytes"))

    def _validate_projection(self) -> None:
        projection = self.account_projection
        if projection.get("schema") != "lawvm.fi.ordinary_operation_batch_closed.v1":
            raise PrivateEvidenceBundleError(
                "account_projection is not the exact closed A6 schema"
            )
        if projection.get("batch_root") != self.a6_batch_root:
            raise PrivateEvidenceBundleError(
                "account_projection batch_root is detached from a6_batch_root"
            )
        account_roots = projection.get("accounts")
        continuity_roots = projection.get("continuity")
        if type(account_roots) is not list or type(continuity_roots) is not list:
            raise PrivateEvidenceBundleError(
                "account_projection must retain account and continuity roots"
            )
        if len(account_roots) != 2 or len(continuity_roots) != 1:
            raise PrivateEvidenceBundleError(
                "private bounded bundle requires two singleton accounts and one handoff"
            )
        if projection.get("execution_mode") != "sequential_nonatomic":
            raise PrivateEvidenceBundleError("private bundle lost sequential execution mode")
        if projection.get("atomicity_status") != "source_group_atomicity_unproved":
            raise PrivateEvidenceBundleError("private bundle lost atomicity nonclaim")
        if projection.get("authorizes_mutation") is not False:
            raise PrivateEvidenceBundleError("private bundle cannot authorize mutation")
        if projection.get("replay_authorized") is not False:
            raise PrivateEvidenceBundleError("private bundle cannot authorize replay")

    def to_canonical_dict(self, *, include_bytes: bool = True) -> dict[str, JsonValue]:
        value: dict[str, JsonValue] = {
            "schema": PRIVATE_BUNDLE_CANDIDATE_SCHEMA,
            "rule_id": PRIVATE_BUNDLE_RULE_ID,
            "starting_commit": self.starting_commit,
            "source_population_root": self.source_population_root,
            "canonical_population_root": self.canonical_population_root,
            "a3_dossier_root": self.a3_dossier_root,
            "a5_population_root": self.a5_population_root,
            "a6_batch_root": self.a6_batch_root,
            "occurrence_root": self.occurrence_root,
            "terminal_root": self.terminal_root,
            "before_byte_state_root": self.before_byte_state_root,
            "after_byte_state_root": self.after_byte_state_root,
            "receipts_root": self.receipts_root,
            "reference_graph": [item.to_canonical_dict() for item in self.reference_graph],
            "residual_ids": list(self.residual_ids),
            "nonclaim_ids": list(self.nonclaim_ids),
            "account_projection": self.account_projection,
            "authorizes_mutation": False,
            "replay_authorized": False,
            "publishes_claim": False,
        }
        if include_bytes:
            value["bundle_root"] = self.bundle_root
            value["bundle_byte_length"] = len(self.bundle_bytes)
        return value


@dataclass(frozen=True, slots=True)
class PrivateEvidenceBundleRefusalV1:
    """Typed private-preflight refusal; no partial candidate is emitted."""

    code: PrivateEvidenceBundleRefusalCode
    detail: str
    input_root: str | None = None
    refusal_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    publishes_claim: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not PrivateEvidenceBundleRefusalCode:
            raise PrivateEvidenceBundleError("refusal code is not registered")
        object.__setattr__(self, "detail", _text(self.detail, "detail"))
        if self.input_root is not None:
            object.__setattr__(self, "input_root", _hash(self.input_root, "input_root"))
        object.__setattr__(
            self,
            "refusal_id",
            canonical_json_hash(self.to_canonical_dict(include_id=False)),
        )

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        value: dict[str, JsonValue] = {
            "schema": PRIVATE_BUNDLE_REFUSAL_SCHEMA,
            "rule_id": PRIVATE_BUNDLE_RULE_ID,
            "code": self.code.value,
            "detail": self.detail,
            "input_root": self.input_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
            "publishes_claim": False,
        }
        if include_id:
            value["refusal_id"] = self.refusal_id
        return value


PrivateEvidenceBundleResult: TypeAlias = (
    PrivateEvidenceBundleCandidateV1 | PrivateEvidenceBundleRefusalV1
)


def _refuse(
    code: PrivateEvidenceBundleRefusalCode,
    detail: str,
    *,
    input_root: str | None = None,
) -> PrivateEvidenceBundleRefusalV1:
    return PrivateEvidenceBundleRefusalV1(
        code=code,
        detail=nfc(detail.strip())[:400] or code.value,
        input_root=input_root,
    )


def _receipt_projection(receipt: WriteReceipt) -> dict[str, JsonValue]:
    source_anchor = receipt.source_anchor
    return {
        "op_id": receipt.op_id,
        "helper": receipt.helper,
        "action": receipt.action,
        "bound_target_path": (
            [[kind, label] for kind, label in receipt.bound_target_path]
            if receipt.bound_target_path is not None
            else None
        ),
        "landed_primary_path": (
            [[kind, label] for kind, label in receipt.landed_primary_path]
            if receipt.landed_primary_path is not None
            else None
        ),
        "created_paths": [
            [[kind, label] for kind, label in path] for path in receipt.created_paths
        ],
        "replaced_paths": [
            [[kind, label] for kind, label in path] for path in receipt.replaced_paths
        ],
        "removed_paths": [
            [[kind, label] for kind, label in path] for path in receipt.removed_paths
        ],
        "consumed_paths": [
            [[kind, label] for kind, label in path] for path in receipt.consumed_paths
        ],
        "renumbered_paths": [
            [
                [[kind, label] for kind, label in from_path],
                [[kind, label] for kind, label in to_path],
            ]
            for from_path, to_path in receipt.renumbered_paths
        ],
        "recovery_rule_ids": list(receipt.recovery_rule_ids),
        "migration_rule_ids": list(receipt.migration_rule_ids),
        "fallback_rule_ids": list(receipt.fallback_rule_ids),
        "pre_hashes": dict(sorted(receipt.pre_hashes.items())),
        "post_hashes": dict(sorted(receipt.post_hashes.items())),
        "divergence_kind": (
            receipt.divergence_kind.value
            if receipt.divergence_kind is not None
            else None
        ),
        "source_anchor": source_anchor.as_jsonable() if source_anchor is not None else None,
    }


def _occurrence_root(account: FiOrdinaryOperationBatchClosed) -> str:
    rows = []
    for item in account.accounts:
        occurrence = item.occurrence
        rows.append(
            {
                "member_id": item.member_id,
                "operation_id": item.operation_id,
                "member_ordinal": occurrence.member_ordinal,
                "apply_sequence_ordinal": occurrence.apply_sequence_ordinal,
                "execution_subject_root": occurrence.execution_subject_root,
                "subject_leaf_hash": occurrence.subject_leaf_hash,
                "resolver_binding_account_leaf_hash": occurrence.resolver_binding_account_leaf_hash,
                "terminal_status": occurrence.terminal_status.value,
                "before_state_root": occurrence.before_state.snapshot_root,
                "after_state_root": (
                    occurrence.after_state.snapshot_root
                    if occurrence.after_state is not None
                    else None
                ),
                "crosswalk_root": item.crosswalk.crosswalk_root,
            }
        )
    return canonical_json_hash({"occurrences": rows})


def _terminal_root(account: FiOrdinaryOperationBatchClosed) -> str:
    return canonical_json_hash(
        {
            "terminals": [
                {
                    "operation_id": item.operation_id,
                    "status": item.occurrence.terminal_status.value,
                    "failed_record_count": len(item.occurrence.failed_records),
                    "finding_count": len(item.occurrence.findings),
                    "projection_residual_count": len(
                        item.occurrence.projection_residuals
                    ),
                }
                for item in account.accounts
            ]
        }
    )


def _account_projection(account: FiOrdinaryOperationBatchClosed) -> dict[str, JsonValue]:
    projection = account.to_canonical_dict()
    return {
        "schema": projection["schema"],
        "rule_id": projection["rule_id"],
        "dossier_id": projection["dossier_id"],
        "outer_population_root": projection["outer_population_root"],
        "batch_root": projection["batch_root"],
        "accounts": projection["accounts"],
        "continuity": projection["continuity"],
        "batch_before_state_root": projection["batch_before_state_root"],
        "batch_after_state_root": projection["batch_after_state_root"],
        "execution_mode": projection["execution_mode"],
        "atomicity_status": projection["atomicity_status"],
        "coverage": projection["coverage"],
        "authorizes_mutation": False,
        "replay_authorized": False,
    }


def build_private_evidence_bundle_from_replay(
    *,
    replay_result: ReplayResult,
    account_results: tuple[FiOrdinaryOperationBatchResult, ...],
    write_receipts: tuple[WriteReceipt, ...],
    starting_commit: str,
) -> PrivateEvidenceBundleResult:
    """Build RC2 from the real replay result and real A6 output sink."""

    if type(replay_result) is not ReplayResult:
        return _refuse(
            PrivateEvidenceBundleRefusalCode.INPUT_ROOT_MISSING,
            "the private preflight did not receive the exact ReplayResult owner",
        )
    try:
        commit = _commit(starting_commit)
    except PrivateEvidenceBundleError as error:
        return _refuse(PrivateEvidenceBundleRefusalCode.START_STATE_MISMATCH, str(error))
    if type(account_results) is not tuple or len(account_results) != 1:
        return _refuse(
            PrivateEvidenceBundleRefusalCode.REFERENCE_CLOSURE_FAILED,
            "the bounded witness must emit exactly one A6 batch result",
        )
    account_result = account_results[0]
    if type(account_result) is not FiOrdinaryOperationBatchClosed:
        batch_root = None
        if type(account_result) is FiOrdinaryOperationBatchIncomplete:
            batch_root = account_result.batch_root
        elif type(account_result) is FiOrdinaryOperationBatchRejected:
            batch_root = account_result.batch_root
        return _refuse(
            PrivateEvidenceBundleRefusalCode.REFERENCE_CLOSURE_FAILED,
            "the A6 result is not a closed two-member batch; refusal is retained",
            input_root=batch_root if type(batch_root) is str else None,
        )
    account = account_result
    if len(account.accounts) != 2:
        return _refuse(
            PrivateEvidenceBundleRefusalCode.REFERENCE_CLOSURE_FAILED,
            "the A6 closed account does not contain two singleton members",
            input_root=account.batch_root,
        )
    dossier = account.accounts[0].crosswalk.dossier
    if (
        dossier.amendment_id != FI_2026_87_AFFECTING_WORK_ID
        or dossier.source_population.affected_work_id != FI_2026_87_AFFECTED_WORK_ID
        or any(
            item.crosswalk.dossier.dossier_id != dossier.dossier_id
            for item in account.accounts
        )
    ):
        return _refuse(
            PrivateEvidenceBundleRefusalCode.REFERENCE_CLOSURE_FAILED,
            "A6 members are not the fixed 2026/87 to 2023/127 dossier",
            input_root=account.batch_root,
        )
    if type(write_receipts) is not tuple or any(
        type(receipt) is not WriteReceipt for receipt in write_receipts
    ):
        return _refuse(
            PrivateEvidenceBundleRefusalCode.RECEIPT_PARITY_FAILED,
            "write receipts must be an exact tuple of producer receipts",
            input_root=account.batch_root,
        )
    expected_operation_ids = tuple(item.operation_id for item in account.accounts)
    actual_operation_ids = tuple(receipt.op_id for receipt in write_receipts)
    if (
        len(write_receipts) != len(expected_operation_ids)
        or set(actual_operation_ids) != set(expected_operation_ids)
        or len(actual_operation_ids) != len(set(actual_operation_ids))
    ):
        return _refuse(
            PrivateEvidenceBundleRefusalCode.RECEIPT_PARITY_FAILED,
            "write receipts do not cover the two A6 operation ids exactly",
            input_root=account.batch_root,
        )
    if account.atomicity_status != "source_group_atomicity_unproved":
        return _refuse(
            PrivateEvidenceBundleRefusalCode.NONCLAIM_MISSING,
            "A6 account omitted its explicit source-group atomicity nonclaim",
            input_root=account.batch_root,
        )
    try:
        before_bytes = replay_result.ctx.base_xml_bytes
        after_bytes = replay_result.serialize_text().encode("utf-8")
        before_byte_state_root = _bytes_root(before_bytes, "before_bytes")
        after_byte_state_root = _bytes_root(after_bytes, "after_bytes")
        source_population_root = _hash(
            dossier.source_population.population_id,
            "source_population_root",
        )
        canonical_population_root = canonical_json_hash(
            {
                "canonical_members": [
                    member.to_canonical_dict() for member in dossier.canonical_members
                ]
            }
        )
        crosswalk_roots = tuple(
            sorted(item.crosswalk.crosswalk_root for item in account.accounts)
        )
        a5_population_root = canonical_json_hash(
            {"crosswalk_roots": list(crosswalk_roots)}
        )
        a3_dossier_root = _hash(dossier.dossier_id, "a3_dossier_root")
        occurrence_root = _occurrence_root(account)
        terminal_root = _terminal_root(account)
        receipts_root = canonical_json_hash(
            {
                "receipts": [
                    _receipt_projection(receipt)
                    for receipt in sorted(write_receipts, key=lambda item: item.op_id)
                ]
            }
        )
        residual_ids = tuple(
            sorted(
                {
                    *(residual.residual_id for residual in dossier.residuals),
                    *(
                        residual.residual_id
                        for residual in dossier.source_population.residuals
                    ),
                }
            )
        )
        nonclaim_ids = tuple(
            sorted(
                {
                    *(item.residual_id for item in dossier.nonblocking_diagnostics),
                    "FI.A6.SOURCE_GROUP_ATOMICITY_UNPROVED",
                    "FI.A6.SEQUENTIAL_NONATOMIC",
                }
            )
        )
        projection = _account_projection(account)
        references = tuple(
            PrivateEvidenceBundleReferenceV1(
                reference_kind=kind,
                reference_id=identifier,
                referenced_root=root,
            )
            for kind, identifier, root in (
                ("source_population", "fi:2026/87", source_population_root),
                ("canonical_population", "fi:2026/87", canonical_population_root),
                ("a3_dossier", dossier.dossier_id, a3_dossier_root),
                ("a5_population", dossier.dossier_id, a5_population_root),
                ("a6_batch", dossier.dossier_id, account.batch_root),
                ("occurrences", dossier.dossier_id, occurrence_root),
                ("terminals", dossier.dossier_id, terminal_root),
                ("before_byte_state", replay_result.ctx.id, before_byte_state_root),
                ("after_byte_state", replay_result.ctx.id, after_byte_state_root),
                ("receipts", dossier.dossier_id, receipts_root),
            )
        )
        candidate = PrivateEvidenceBundleCandidateV1(
            starting_commit=commit,
            source_population_root=source_population_root,
            canonical_population_root=canonical_population_root,
            a3_dossier_root=a3_dossier_root,
            a5_population_root=a5_population_root,
            a6_batch_root=account.batch_root,
            occurrence_root=occurrence_root,
            terminal_root=terminal_root,
            before_byte_state_root=before_byte_state_root,
            after_byte_state_root=after_byte_state_root,
            receipts_root=receipts_root,
            reference_graph=references,
            residual_ids=residual_ids,
            nonclaim_ids=nonclaim_ids,
            account_projection=projection,
        )
    except (PrivateEvidenceBundleError, TypeError, ValueError) as error:
        return _refuse(
            PrivateEvidenceBundleRefusalCode.REFERENCE_CLOSURE_FAILED,
            f"private bundle root construction failed: {error}",
            input_root=account.batch_root,
        )
    return candidate


def validate_private_evidence_bundle_candidate(
    candidate: PrivateEvidenceBundleCandidateV1,
) -> None:
    """Recompute a candidate before it is written or handed to a reviewer."""

    if type(candidate) is not PrivateEvidenceBundleCandidateV1:
        raise PrivateEvidenceBundleError("candidate must be exact PrivateEvidenceBundleCandidateV1")
    candidate._validate_projection()
    expected_bytes = canonical_json_bytes(candidate.to_canonical_dict(include_bytes=False))
    if expected_bytes != candidate.bundle_bytes:
        raise PrivateEvidenceBundleError("bundle bytes do not recompute from the candidate")
    if _bytes_root(candidate.bundle_bytes, "bundle_bytes") != candidate.bundle_root:
        raise PrivateEvidenceBundleError("bundle root does not recompute from exact bytes")
    expected_roots = {
        candidate.source_population_root,
        candidate.canonical_population_root,
        candidate.a3_dossier_root,
        candidate.a5_population_root,
        candidate.a6_batch_root,
        candidate.occurrence_root,
        candidate.terminal_root,
        candidate.before_byte_state_root,
        candidate.after_byte_state_root,
        candidate.receipts_root,
    }
    actual_roots = {item.referenced_root for item in candidate.reference_graph}
    if actual_roots != expected_roots:
        raise PrivateEvidenceBundleError(
            "reference graph is not closed over the candidate roots"
        )


def write_private_evidence_bundle(
    *,
    candidate: PrivateEvidenceBundleCandidateV1,
    path: Path,
) -> PrivateEvidenceBundleResult:
    """Atomically write one private bundle, returning a typed refusal on I/O."""

    try:
        validate_private_evidence_bundle_candidate(candidate)
        if not isinstance(path, Path):
            raise PrivateEvidenceBundleError("output path must be a pathlib Path")
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_bytes(candidate.bundle_bytes)
        os.replace(temporary, path)
    except (OSError, PrivateEvidenceBundleError) as error:
        return _refuse(
            PrivateEvidenceBundleRefusalCode.OUTPUT_WRITE_FAILED,
            f"private bundle output failed: {error}",
            input_root=(candidate.bundle_root if type(candidate) is PrivateEvidenceBundleCandidateV1 else None),
        )
    return candidate


def replay_and_preflight_fi_2026_87_2023_127(
    *,
    starting_commit: str,
    as_of: str = "",
) -> PrivateEvidenceBundleResult:
    """Run the real replay owner, then consume its real A6 output."""

    account_results: list[FiOrdinaryOperationBatchResult] = []
    receipts: list[WriteReceipt] = []
    from lawvm.finland.replay_entrypoint import replay_xml

    replay_result = replay_xml(
        request=ReplayXmlRequest(
            parent_id=FI_2026_87_AFFECTED_WORK_ID,
            mode="legal_pit",
            quiet=True,
            as_of=as_of,
        ),
        sinks=ReplayXmlSinks(
            ordinary_operation_account_results_out=account_results,
            write_receipts_out=receipts,
        ),
    )
    return build_private_evidence_bundle_from_replay(
        replay_result=replay_result,
        account_results=tuple(account_results),
        write_receipts=tuple(receipts),
        starting_commit=starting_commit,
    )


__all__ = [
    "PRIVATE_BUNDLE_CANDIDATE_SCHEMA",
    "PRIVATE_BUNDLE_REFUSAL_SCHEMA",
    "PRIVATE_BUNDLE_RULE_ID",
    "PrivateEvidenceBundleCandidateV1",
    "PrivateEvidenceBundleError",
    "PrivateEvidenceBundleReferenceV1",
    "PrivateEvidenceBundleRefusalCode",
    "PrivateEvidenceBundleRefusalV1",
    "PrivateEvidenceBundleResult",
    "build_private_evidence_bundle_from_replay",
    "replay_and_preflight_fi_2026_87_2023_127",
    "validate_private_evidence_bundle_candidate",
    "write_private_evidence_bundle",
]
