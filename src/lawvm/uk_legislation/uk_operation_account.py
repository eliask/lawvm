"""Independent UK operation crosswalks and apply terminal accounting.

The UK effects feed and the lowered operation stream are deliberately separate
evidence planes.  ``group_id``/``effect_id`` is useful for locating a candidate
row, but it is producer-composed and is never the proof of the relation.  This
module supplies the small, typed seam needed by the R9a packet:

* recompute an effect-row digest from the row's semantic fields (excluding its
  producer id);
* bind an operation to exactly one row using independently checked affecting-act
  identity, target reference, action family, and a re-verified source anchor;
* retain an explicit unbound/ambiguous/mismatched result instead of guessing;
* account for every input operation with one actual apply terminal.

The carriers are observation/evidence only.  They never authorize replay and
the physical ``WriteReceipt`` remains owned by the existing apply seam.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, cast
from collections.abc import Mapping, Sequence

from lawvm.core.ir import IRStatute, LegalAddress, LegalOperation
from lawvm.core.mutation_boundary import TreePaths
from lawvm.core.operation_calculus import (
    OperationIdentityProjection,
    project_operation_identity,
)
from lawvm.core.provenance import SourceAnchor
from lawvm.core.statute_tree_paths import diff_ir_statute_paths_identity_pruned
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.substrate.canonical_json import JsonValue, semantic_hash
from lawvm.uk_legislation.effects import UKEffectRecord

class UKEffectBindingStatus(StrEnum):
    """Closed result set for an independently checked effect/op relation."""

    BOUND = "bound"
    MISSING = "missing"
    AMBIGUOUS = "ambiguous"
    MISMATCHED = "mismatched"
    UNVERIFIED = "unverified"


class UKApplyTerminalStatus(StrEnum):
    """Actual result of one normal-batch apply attempt."""

    LANDED = "landed"
    NO_WRITE = "no_write"
    REJECTED = "rejected"
    EXCEPTION = "exception"


@dataclass(frozen=True, slots=True)
class UKSourceEffectOccurrence:
    """One source effect row joined to an exact operation source anchor."""

    effect_digest: str
    effect_id: str
    source_artifact_id: str
    source_anchor: SourceAnchor | None
    anchor_verified: bool
    anchor_reason_code: str

    def __post_init__(self) -> None:
        if not self.effect_digest.startswith("sha256:"):
            raise ValueError("effect_digest must be a sha256-prefixed digest")
        if not self.effect_id.strip():
            raise ValueError("effect_id must be non-empty")
        if self.source_anchor is not None and type(self.source_anchor) is not SourceAnchor:
            raise TypeError("source_anchor must be SourceAnchor or None")
        if type(self.anchor_verified) is not bool:
            raise TypeError("anchor_verified must be bool")
        if not self.anchor_reason_code.strip():
            raise ValueError("anchor_reason_code must be non-empty")


@dataclass(frozen=True, slots=True)
class UKEffectOperationBinding:
    """Independent source-effect ↔ canonical-operation relation."""

    op_id: str
    effect_digest: str | None
    effect_id: str | None
    binding_status: UKEffectBindingStatus
    reason_code: str
    candidate_count: int
    occurrence: UKSourceEffectOccurrence | None = None

    @property
    def status(self) -> UKEffectBindingStatus:
        """Compatibility view; the binding status is namespaced on the carrier."""
        return self.binding_status

    def __post_init__(self) -> None:
        if not self.op_id.strip():
            raise ValueError("op_id must be non-empty")
        if self.effect_digest is not None and not self.effect_digest.startswith("sha256:"):
            raise ValueError("effect_digest must be sha256-prefixed or None")
        if self.effect_id is not None and not self.effect_id.strip():
            raise ValueError("effect_id must be non-empty when present")
        if type(self.binding_status) is not UKEffectBindingStatus:
            raise TypeError("status must be UKEffectBindingStatus")
        if not self.reason_code.strip():
            raise ValueError("reason_code must be non-empty")
        if type(self.candidate_count) is not int or self.candidate_count < 0:
            raise ValueError("candidate_count must be a non-negative int")
        if self.occurrence is not None:
            if self.effect_id != self.occurrence.effect_id:
                raise ValueError("binding effect_id must match its occurrence")
            if self.effect_digest != self.occurrence.effect_digest:
                raise ValueError("binding effect_digest must match its occurrence")
        if self.binding_status is UKEffectBindingStatus.BOUND:
            if self.occurrence is None or not self.occurrence.anchor_verified:
                raise ValueError("BOUND binding requires a verified source occurrence")


@dataclass(frozen=True, slots=True)
class UKApplyTerminal:
    """One total, actual terminal for one input operation."""

    input_index: int
    op_id: str
    terminal_status: UKApplyTerminalStatus
    before_root: str
    after_root: str
    changed_paths: TreePaths = ()
    write_receipt: WriteReceipt | None = None
    reason_code: str = ""
    exception_type: str = ""
    exception_detail: str = ""

    @property
    def status(self) -> UKApplyTerminalStatus:
        """Compatibility view; terminal status is namespaced on the carrier."""
        return self.terminal_status

    def __post_init__(self) -> None:
        if type(self.input_index) is not int or self.input_index < 0:
            raise ValueError("input_index must be a non-negative int")
        if not self.op_id.strip():
            raise ValueError("op_id must be non-empty")
        if type(self.terminal_status) is not UKApplyTerminalStatus:
            raise TypeError("status must be UKApplyTerminalStatus")
        for name in ("before_root", "after_root"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value:
                raise ValueError(f"{name} must be a non-empty root hash")
        if type(self.changed_paths) is not tuple:
            raise TypeError("changed_paths must be a tuple")
        if self.terminal_status is UKApplyTerminalStatus.LANDED:
            if self.write_receipt is None:
                raise ValueError("LANDED terminal requires its apply-owned receipt")
            if self.before_root == self.after_root:
                raise ValueError("LANDED terminal must change the root")
            if not self.changed_paths:
                raise ValueError("LANDED terminal requires changed paths")
            if self.reason_code:
                raise ValueError("LANDED terminal cannot carry a rejection reason")
        else:
            if not self.reason_code.strip():
                raise ValueError("non-landed terminal requires a typed reason_code")
            if self.terminal_status is UKApplyTerminalStatus.NO_WRITE:
                if self.before_root != self.after_root or self.changed_paths:
                    raise ValueError("NO_WRITE terminal must preserve the root")
                if self.write_receipt is not None:
                    raise ValueError("NO_WRITE terminal cannot carry a receipt")
            if self.terminal_status is UKApplyTerminalStatus.EXCEPTION:
                if not self.exception_type.strip() or not self.exception_detail.strip():
                    raise ValueError("EXCEPTION terminal requires bounded exception detail")


@dataclass(frozen=True, slots=True)
class UKApplyTerminalAccount:
    """Validation result for a complete input-operation terminal partition."""

    input_count: int
    terminals: tuple[UKApplyTerminal, ...]
    violations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.input_count) is not int or self.input_count < 0:
            raise ValueError("input_count must be a non-negative int")
        if type(self.terminals) is not tuple:
            raise TypeError("terminals must be a tuple")
        if any(type(terminal) is not UKApplyTerminal for terminal in self.terminals):
            raise TypeError("terminals must contain exact UKApplyTerminal values")
        if type(self.violations) is not tuple:
            raise TypeError("violations must be a tuple")
        if any(type(code) is not str or not code.strip() for code in self.violations):
            raise TypeError("violations must contain non-empty strings")

    @property
    def complete(self) -> bool:
        return self.input_count == len(self.terminals) and not self.violations


class UKOperationAccountRowStatus(StrEnum):
    """Status of one composed UK operation/effect/terminal evidence row."""

    QUALIFIED = "qualified"
    RESIDUAL = "residual"


@dataclass(frozen=True, slots=True)
class UKOperationAccountRow:
    """One operation row in the composed, observation-only UK account.

    ``input_index`` is execution-order evidence only.  It is never used as an
    operation identity or as a binding key: the intrinsic identity projection,
    effect occurrence, and apply terminal carry the semantic relation.
    """

    input_index: int
    op_id: str
    operation_identity: OperationIdentityProjection
    binding: UKEffectOperationBinding
    terminal: UKApplyTerminal | None
    row_status: UKOperationAccountRowStatus
    reason_codes: tuple[str, ...] = ()

    replay_authorized: ClassVar[bool] = False

    def to_projection(self) -> JsonValue:
        """Return the complete typed row projection for downstream audits.

        The operation-account row remains the canonical source of this
        evidence.  Read-only portfolios may carry this projection, but they
        must not reconstruct a row from its producer id or a residual code.
        """

        return _operation_account_row_projection(self)

    def __post_init__(self) -> None:
        if type(self.input_index) is not int or self.input_index < 0:
            raise ValueError("input_index must be a non-negative int")
        if type(self.op_id) is not str or not self.op_id.strip():
            raise ValueError("op_id must be non-empty text")
        if type(self.operation_identity) is not OperationIdentityProjection:
            raise TypeError("operation_identity must be OperationIdentityProjection")
        if type(self.binding) is not UKEffectOperationBinding:
            raise TypeError("binding must be UKEffectOperationBinding")
        if self.terminal is not None and type(self.terminal) is not UKApplyTerminal:
            raise TypeError("terminal must be UKApplyTerminal or None")
        if type(self.row_status) is not UKOperationAccountRowStatus:
            raise TypeError("row_status must be UKOperationAccountRowStatus")
        if type(self.reason_codes) is not tuple or any(
            type(code) is not str or not code.strip() for code in self.reason_codes
        ):
            raise TypeError("reason_codes must be a tuple of non-empty strings")
        if self.row_status is UKOperationAccountRowStatus.QUALIFIED and self.reason_codes:
            raise ValueError("a qualified row cannot carry residual reason codes")
        if self.row_status is UKOperationAccountRowStatus.QUALIFIED:
            if self.binding.binding_status is not UKEffectBindingStatus.BOUND:
                raise ValueError("a qualified row requires a bound effect relation")
            if self.terminal is None:
                raise ValueError("a qualified row requires an actual terminal")
            if self.operation_identity.residuals:
                raise ValueError("a qualified row requires resolved operation identity")
            if self.binding.op_id != self.op_id or self.terminal.op_id != self.op_id:
                raise ValueError("a qualified row requires one operation id across all owners")
            occurrence = self.binding.occurrence
            identity_occurrence = self.operation_identity.occurrence_body
            if occurrence is None or identity_occurrence is None:
                raise ValueError("a qualified row requires a source occurrence identity")
            if occurrence.source_artifact_id != identity_occurrence.source_artifact_id:
                raise ValueError("qualified row occurrence artifact differs from identity")
            anchor = occurrence.source_anchor
            if anchor is None:
                raise ValueError("a qualified row requires its verified source anchor")
            if identity_occurrence.source_span != (
                anchor.byte_offset,
                anchor.byte_offset + anchor.byte_len,
            ):
                raise ValueError("qualified row occurrence span differs from source anchor")
            if identity_occurrence.source_quote_hash != anchor.quote_hash:
                raise ValueError("qualified row occurrence quote differs from source anchor")


@dataclass(frozen=True, slots=True)
class UKOperationAccountEvidence:
    """Composed UK source/effect/operation/apply evidence, never authority.

    The account is qualified only when every input operation has a resolved
    intrinsic identity, one independently checked source-effect relation, and
    one apply-owned terminal, and the terminal account has no violations.
    A qualified account says that the evidence planes compose; it does not say
    that any operation is authorized, nor that a write landed.
    """

    input_count: int
    rows: tuple[UKOperationAccountRow, ...]
    terminal_account: UKApplyTerminalAccount
    violations: tuple[str, ...] = ()

    schema: ClassVar[str] = "lawvm.uk.operation_account.observation.v1"
    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.input_count) is not int or self.input_count < 0:
            raise ValueError("input_count must be a non-negative int")
        if type(self.rows) is not tuple or any(
            type(row) is not UKOperationAccountRow for row in self.rows
        ):
            raise TypeError("rows must contain exact UKOperationAccountRow values")
        if type(self.terminal_account) is not UKApplyTerminalAccount:
            raise TypeError("terminal_account must be UKApplyTerminalAccount")
        indices = tuple(row.input_index for row in self.rows)
        if indices != tuple(sorted(indices)) or len(set(indices)) != len(indices):
            raise ValueError("rows must be canonically ordered by unique input_index")
        if type(self.violations) is not tuple or any(
            type(code) is not str or not code.strip() for code in self.violations
        ):
            raise TypeError("violations must be a tuple of non-empty strings")

    @property
    def complete(self) -> bool:
        """Whether every input has a retained row, independent of qualification."""

        return self.input_count == len(self.rows) and tuple(
            row.input_index for row in self.rows
        ) == tuple(range(self.input_count))

    @property
    def qualified(self) -> bool:
        """Whether the composed evidence closes without any residual."""

        return (
            self.complete
            and self.terminal_account.complete
            and self.terminal_account.input_count == self.input_count
            and not self.violations
            and all(row.row_status is UKOperationAccountRowStatus.QUALIFIED for row in self.rows)
            and all(
                row.terminal is not None
                and next(
                    (
                        terminal
                        for terminal in self.terminal_account.terminals
                        if terminal.input_index == row.input_index
                    ),
                    None,
                )
                == row.terminal
                for row in self.rows
            )
        )

    def to_projection(self) -> dict[str, JsonValue]:
        """Return a canonical read-only projection for evidence storage/tests."""

        body: dict[str, JsonValue] = {
            "schema": self.schema,
            "input_count": self.input_count,
            "rows": [_operation_account_row_projection(row) for row in self.rows],
            "terminal_account": _terminal_account_projection(self.terminal_account),
            "violations": list(self.violations),
            "replay_authorized": False,
            "authorizes_mutation": False,
        }
        return body

    @property
    def evidence_digest(self) -> str:
        """Content digest of the account projection, excluding no self-hash field."""

        return semantic_hash(self.to_projection())


@dataclass(frozen=True, slots=True)
class _UKE1WitnessSpec:
    """The fixed, non-caller-selectable first UK E1 witness profile."""

    effect_id: str
    action: str
    target: LegalAddress
    terminal_status: UKApplyTerminalStatus


_UK_E1_WITNESS_SPECS: tuple[_UKE1WitnessSpec, ...] = (
    _UKE1WitnessSpec(
        effect_id="key-61b275bd46eec7b3bcca117ab365a3fc",
        action="insert",
        target=LegalAddress(path=(("section", "23a"),)),
        terminal_status=UKApplyTerminalStatus.LANDED,
    ),
    _UKE1WitnessSpec(
        # The original R9a no-write candidate (key-a697...) now lands after
        # the typed appropriate-place definition carrier was repaired.  Keep
        # this profile's negative witness on the current production account:
        # the independently bound omitted-child operation below remains a
        # source-anchored, terminal NO_WRITE and therefore exercises the
        # conserved negative lane without freezing a superseded replay result.
        effect_id="key-b7ea0bd65f52b7891ee6f381fb46be32",
        action="text_patch",
        target=LegalAddress(
            path=(("schedule", "1"),),
            root="supplements",
        ),
        terminal_status=UKApplyTerminalStatus.NO_WRITE,
    ),
)


@dataclass(frozen=True, slots=True)
class UKE1WitnessQualification:
    """Qualification of exactly the two named UK E1 production witnesses.

    This is a read-only projection over one complete normal-batch account.  It
    never reruns selected operations, treats the selected rows as the input
    universe, or grants replay authority.  Residual rows outside the fixed
    profile remain counted in ``unselected_account_residual_count`` and do not
    become silently qualified by this narrow proposition.
    """

    account_digest: str
    input_count: int
    witness_rows: tuple[UKOperationAccountRow, ...]
    unselected_account_residual_count: int
    residuals: tuple[str, ...] = ()

    schema: ClassVar[str] = "lawvm.uk.operation_account.e1.two_witness.v1"
    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.account_digest) is not str or not self.account_digest.startswith("sha256:"):
            raise ValueError("account_digest must be a sha256-prefixed digest")
        if type(self.input_count) is not int or self.input_count < 0:
            raise ValueError("input_count must be a non-negative int")
        if type(self.witness_rows) is not tuple or any(
            type(row) is not UKOperationAccountRow for row in self.witness_rows
        ):
            raise TypeError("witness_rows must contain exact UKOperationAccountRow values")
        if type(self.unselected_account_residual_count) is not int or self.unselected_account_residual_count < 0:
            raise ValueError("unselected_account_residual_count must be a non-negative int")
        if type(self.residuals) is not tuple or any(
            type(code) is not str or not code.strip() for code in self.residuals
        ):
            raise TypeError("residuals must be a tuple of non-empty strings")

    @property
    def qualified(self) -> bool:
        """Whether both fixed witnesses close without a profile residual."""

        if len(self.witness_rows) != len(_UK_E1_WITNESS_SPECS) or self.residuals:
            return False
        input_indices = tuple(row.input_index for row in self.witness_rows)
        if (
            len(set(input_indices)) != len(input_indices)
            or self.input_count < len(_UK_E1_WITNESS_SPECS)
            or any(index >= self.input_count for index in input_indices)
        ):
            return False
        for row, spec in zip(self.witness_rows, _UK_E1_WITNESS_SPECS, strict=True):
            if row.row_status is not UKOperationAccountRowStatus.QUALIFIED:
                return False
            if row.binding.effect_id != spec.effect_id:
                return False
            if row.operation_identity.effect_body.action != spec.action:
                return False
            if row.operation_identity.effect_body.target != spec.target:
                return False
            terminal = row.terminal
            if terminal is None or terminal.terminal_status is not spec.terminal_status:
                return False
        return True

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "profile": "uk_r9b_two_named_witnesses_e1",
            "account_digest": self.account_digest,
            "input_count": self.input_count,
            "witness_effect_ids": [spec.effect_id for spec in _UK_E1_WITNESS_SPECS],
            "witness_rows": [
                _operation_account_row_projection(row) for row in self.witness_rows
            ],
            "unselected_account_residual_count": self.unselected_account_residual_count,
            "residuals": list(self.residuals),
            "qualified": self.qualified,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }

    @property
    def evidence_digest(self) -> str:
        return semantic_hash(self.to_projection())


def _path_projection(path: tuple[tuple[str, str], ...]) -> JsonValue:
    return cast(JsonValue, [[kind, label] for kind, label in path])


def _anchor_projection(anchor: SourceAnchor | None) -> JsonValue | None:
    if anchor is None:
        return None
    return cast(JsonValue, anchor.as_jsonable())


def _receipt_projection(receipt: WriteReceipt | None) -> JsonValue | None:
    if receipt is None:
        return None
    return cast(
        JsonValue,
        {
            "op_id": receipt.op_id,
            "helper": receipt.helper,
            "action": receipt.action,
            "bound_target_path": (
                _path_projection(receipt.bound_target_path)
                if receipt.bound_target_path is not None
                else None
            ),
            "landed_primary_path": (
                _path_projection(receipt.landed_primary_path)
                if receipt.landed_primary_path is not None
                else None
            ),
            "declared_footprint": [
                _path_projection(path) for path in receipt.declared_footprint
            ],
            "recovery_rule_ids": list(receipt.recovery_rule_ids),
            "migration_rule_ids": list(receipt.migration_rule_ids),
            "fallback_rule_ids": list(receipt.fallback_rule_ids),
            "pre_hashes": dict(receipt.pre_hashes),
            "post_hashes": dict(receipt.post_hashes),
            "source_anchor": _anchor_projection(receipt.source_anchor),
        },
    )


def _terminal_projection(terminal: UKApplyTerminal) -> JsonValue:
    return cast(
        JsonValue,
        {
            "input_index": terminal.input_index,
            "op_id": terminal.op_id,
            "terminal_status": terminal.terminal_status.value,
            "before_root": terminal.before_root,
            "after_root": terminal.after_root,
            "changed_paths": [_path_projection(path) for path in terminal.changed_paths],
            "write_receipt": _receipt_projection(terminal.write_receipt),
            "reason_code": terminal.reason_code,
            "exception_type": terminal.exception_type,
            "exception_detail": terminal.exception_detail,
        },
    )


def _terminal_account_projection(account: UKApplyTerminalAccount) -> JsonValue:
    return cast(
        JsonValue,
        {
            "input_count": account.input_count,
            "terminals": [_terminal_projection(terminal) for terminal in account.terminals],
            "violations": list(account.violations),
            "complete": account.complete,
        },
    )


def _binding_projection(binding: UKEffectOperationBinding) -> JsonValue:
    occurrence = binding.occurrence
    return cast(
        JsonValue,
        {
            "op_id": binding.op_id,
            "effect_digest": binding.effect_digest,
            "effect_id": binding.effect_id,
            "binding_status": binding.binding_status.value,
            "reason_code": binding.reason_code,
            "candidate_count": binding.candidate_count,
            "occurrence": (
                {
                    "effect_digest": occurrence.effect_digest,
                    "effect_id": occurrence.effect_id,
                    "source_artifact_id": occurrence.source_artifact_id,
                    "source_anchor": _anchor_projection(occurrence.source_anchor),
                    "anchor_verified": occurrence.anchor_verified,
                    "anchor_reason_code": occurrence.anchor_reason_code,
                }
                if occurrence is not None
                else None
            ),
        },
    )


def _operation_account_row_projection(row: UKOperationAccountRow) -> JsonValue:
    return cast(
        JsonValue,
        {
            "input_index": row.input_index,
            "op_id": row.op_id,
            "operation_identity": row.operation_identity.to_projection(),
            "binding": _binding_projection(row.binding),
            "terminal": (
                _terminal_projection(row.terminal) if row.terminal is not None else None
            ),
            "row_status": row.row_status.value,
            "reason_codes": list(row.reason_codes),
        },
    )


def _identity_anchor_mismatch(
    *,
    identity: OperationIdentityProjection,
    operation: LegalOperation,
    binding: UKEffectOperationBinding,
) -> tuple[str, ...]:
    """Cross-check the independent binding occurrence against core identity."""

    reasons: list[str] = []
    occurrence = binding.occurrence
    identity_occurrence = identity.occurrence_body
    source = operation.source
    if occurrence is None or identity_occurrence is None or source is None:
        return tuple(reasons)
    anchor = source.source_anchor
    if anchor is None:
        return tuple(reasons)
    if occurrence.source_artifact_id != identity_occurrence.source_artifact_id:
        reasons.append("uk_operation_account_occurrence_artifact_identity_mismatch")
    if occurrence.source_artifact_id != anchor.source_artifact_id:
        reasons.append("uk_operation_account_occurrence_artifact_source_mismatch")
    if occurrence.source_anchor != anchor:
        reasons.append("uk_operation_account_occurrence_anchor_source_mismatch")
    expected_span = (anchor.byte_offset, anchor.byte_offset + anchor.byte_len)
    if identity_occurrence.source_span != expected_span:
        reasons.append("uk_operation_account_occurrence_span_identity_mismatch")
    if identity_occurrence.source_quote_hash != anchor.quote_hash:
        reasons.append("uk_operation_account_occurrence_quote_identity_mismatch")
    return tuple(reasons)


def build_uk_operation_account_evidence(
    *,
    effects: Sequence[UKEffectRecord],
    ops: Sequence[LegalOperation],
    terminals: Sequence[UKApplyTerminal],
    raw_by_artifact: Mapping[str, bytes] | None = None,
) -> UKOperationAccountEvidence:
    """Compose independent source/effect, core-identity, and apply terminals.

    The function is a checker over already-owned outputs.  It never invokes
    replay and never uses ``op_id``/ordinal as semantic identity.  Missing or
    duplicate terminal positions remain in the terminal account and produce a
    residual row/account rather than being repaired by positional guessing.
    """

    ops_tuple = tuple(ops)
    bindings = build_uk_effect_operation_bindings(
        effects=effects,
        ops=ops_tuple,
        raw_by_artifact=raw_by_artifact,
    )
    terminal_account = build_uk_apply_terminal_account(
        input_ops=ops_tuple,
        terminals=terminals,
    )
    violations: list[str] = list(terminal_account.violations)
    terminal_by_index: dict[int, UKApplyTerminal] = {}
    duplicate_terminal_indices: set[int] = set()
    for terminal in terminal_account.terminals:
        if terminal.input_index in terminal_by_index:
            duplicate_terminal_indices.add(terminal.input_index)
            continue
        terminal_by_index[terminal.input_index] = terminal
    for index in sorted(duplicate_terminal_indices):
        violations.append(f"uk_operation_account_duplicate_terminal_index:{index}")

    rows: list[UKOperationAccountRow] = []
    for index, operation in enumerate(ops_tuple):
        identity = project_operation_identity(operation)
        binding = bindings[index]
        terminal = terminal_by_index.get(index)
        reasons: list[str] = []
        reasons.extend(
            f"uk_operation_account_identity_residual:{item.code}"
            for item in identity.residuals
        )
        if binding.binding_status is not UKEffectBindingStatus.BOUND:
            reasons.append(f"uk_operation_account_binding:{binding.reason_code}")
        reasons.extend(
            _identity_anchor_mismatch(
                identity=identity,
                operation=operation,
                binding=binding,
            )
        )
        if binding.op_id != operation.op_id:
            reasons.append("uk_operation_account_binding_op_id_mismatch")
        if terminal is None:
            reasons.append("uk_operation_account_terminal_missing")
        elif terminal.op_id != operation.op_id:
            reasons.append("uk_operation_account_terminal_op_id_mismatch")
        row_status = (
            UKOperationAccountRowStatus.QUALIFIED
            if not reasons
            else UKOperationAccountRowStatus.RESIDUAL
        )
        reason_tuple = tuple(dict.fromkeys(reasons))
        row = UKOperationAccountRow(
            input_index=index,
            op_id=operation.op_id,
            operation_identity=identity,
            binding=binding,
            terminal=terminal,
            row_status=row_status,
            reason_codes=reason_tuple,
        )
        rows.append(row)
        violations.extend(f"row:{index}:{code}" for code in reason_tuple)

    return UKOperationAccountEvidence(
        input_count=len(ops_tuple),
        rows=tuple(rows),
        terminal_account=terminal_account,
        violations=tuple(dict.fromkeys(violations)),
    )


def qualify_uk_e1_two_witnesses(
    account: UKOperationAccountEvidence,
) -> UKE1WitnessQualification:
    """Check the fixed two-witness UK E1 profile over a full batch account.

    The profile is intentionally not caller-configurable.  A caller supplies
    the already-composed full account; this function only rechecks the fixed
    effect ids, intrinsic action/target projection and apply-owned terminal
    status.  Any missing, duplicate, mismatched or non-qualified row remains a
    typed residual.  Rows outside the profile are counted, not selected away.
    """

    if type(account) is not UKOperationAccountEvidence:
        raise TypeError("account must be exactly UKOperationAccountEvidence")

    residuals: list[str] = []
    if not account.complete:
        residuals.append("uk_e1_witness_account_incomplete")
    if not account.terminal_account.complete:
        residuals.append("uk_e1_witness_terminal_account_incomplete")

    selected: list[UKOperationAccountRow] = []
    selected_indices: set[int] = set()
    for spec in _UK_E1_WITNESS_SPECS:
        matches = tuple(
            row for row in account.rows if row.binding.effect_id == spec.effect_id
        )
        if not matches:
            residuals.append(f"uk_e1_witness_missing:{spec.effect_id}")
            continue
        if len(matches) != 1:
            residuals.append(
                f"uk_e1_witness_duplicate:{spec.effect_id}:{len(matches)}"
            )
            continue
        row = matches[0]
        selected.append(row)
        selected_indices.add(row.input_index)
        if row.row_status is not UKOperationAccountRowStatus.QUALIFIED:
            residuals.append(f"uk_e1_witness_row_residual:{spec.effect_id}")
        if row.operation_identity.effect_body.action != spec.action:
            residuals.append(f"uk_e1_witness_action_mismatch:{spec.effect_id}")
        if row.operation_identity.effect_body.target != spec.target:
            residuals.append(f"uk_e1_witness_target_mismatch:{spec.effect_id}")
        terminal = row.terminal
        if terminal is None:
            residuals.append(f"uk_e1_witness_terminal_missing:{spec.effect_id}")
        elif terminal.terminal_status is not spec.terminal_status:
            residuals.append(f"uk_e1_witness_terminal_status_mismatch:{spec.effect_id}")

    unselected_account_residual_count = sum(
        row.row_status is UKOperationAccountRowStatus.RESIDUAL
        and row.input_index not in selected_indices
        for row in account.rows
    )
    return UKE1WitnessQualification(
        account_digest=account.evidence_digest,
        input_count=account.input_count,
        witness_rows=tuple(selected),
        unselected_account_residual_count=unselected_account_residual_count,
        residuals=tuple(dict.fromkeys(residuals)),
    )


def uk_statute_root_hash(statute: IRStatute) -> str:
    """Return a deterministic root over body and supplements, not a projection."""

    if type(statute) is not IRStatute:
        raise TypeError("statute must be exactly IRStatute")
    body_hash = structural_subtree_hash(statute.body)
    supplement_hashes = tuple(structural_subtree_hash(node) for node in statute.supplements)
    payload = json.dumps(
        {"body": body_hash, "supplements": supplement_hashes},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _uk_effect_record_semantic_digest_row(effect: UKEffectRecord) -> dict[str, JsonValue]:
    """Explicit wire map for semantic digest (all fields except ``effect_id``)."""

    return {
        "effect_type": effect.effect_type,
        "applied": effect.applied,
        "requires_applied": effect.requires_applied,
        "modified": effect.modified,
        "affected_uri": effect.affected_uri,
        "affected_class": effect.affected_class,
        "affected_year": effect.affected_year,
        "affected_number": effect.affected_number,
        "affected_provisions": effect.affected_provisions,
        "affecting_uri": effect.affecting_uri,
        "affecting_class": effect.affecting_class,
        "affecting_year": effect.affecting_year,
        "affecting_number": effect.affecting_number,
        "affecting_provisions": effect.affecting_provisions,
        "affecting_title": effect.affecting_title,
        "in_force_dates": effect.in_force_dates,
        "metadata_only": effect.metadata_only,
        "comments": effect.comments,
        "affected_title": effect.affected_title,
        "savings_references": effect.savings_references,
        "affected_extent": effect.affected_extent,
        "affecting_effects_extent": effect.affecting_effects_extent,
        "affecting_territorial_application": effect.affecting_territorial_application,
        "source_payload_provision": effect.source_payload_provision,
        "source_table_column_recovery_rule_id": effect.source_table_column_recovery_rule_id,
        "source_table_column_recovery": [
            item.to_dict() for item in effect.source_table_column_recovery
        ],
    }


def _effect_semantic_digest(effect: UKEffectRecord) -> str:
    """Hash all typed effect-row fields except the producer-assigned effect id."""

    row = _uk_effect_record_semantic_digest_row(effect)
    payload = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _normal_tokens(value: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def _target_reference_matches(effect: UKEffectRecord, op: LegalOperation) -> bool:
    if not op.target.path:
        return False
    target_label = str(op.target.path[-1][1] or "")
    target_tokens = _normal_tokens(target_label)
    effect_tokens = _normal_tokens(effect.affected_provisions)
    if not target_tokens or not effect_tokens:
        return False
    # The final cited label is the stable crosswalk discriminator.  We do not
    # claim that the whole feed prose is a canonical address; a mismatch is
    # retained as evidence instead of being repaired by a broad search.
    return target_tokens[-1] in effect_tokens


def _action_family_matches(effect: UKEffectRecord, op: LegalOperation) -> bool:
    effect_type = str(effect.effect_type or "").casefold()
    action = op.action.value.casefold()
    # The UK feed uses ``word(s) inserted/added`` for two lowering families:
    # a textual patch and, for some structured payloads, a real INSERT.  Keep
    # that source-owned distinction explicit instead of treating the word
    # ``inserted`` as proof of the structural action.  The operation account
    # only checks the already-typed operation family; it never lowers or
    # authorizes either action.
    if any(
        marker in effect_type
        for marker in ("word inserted", "words inserted", "word added", "words added")
    ):
        return action in {"insert", "text_patch"}
    if any(word in effect_type for word in ("repeal", "repealed", "omitted", "omit")):
        return action == "repeal"
    if any(word in effect_type for word in ("substitut", "replac", "word changed")):
        return action in {"replace", "text_patch"}
    if any(word in effect_type for word in ("insert", "added")):
        return action == "insert"
    return True


def _verify_source_anchor(
    anchor: SourceAnchor | None,
    *,
    expected_artifact_id: str,
    raw_by_artifact: Mapping[str, bytes] | None,
) -> tuple[bool, str]:
    if anchor is None:
        return False, "uk_effect_operation_binding_source_anchor_missing"
    if anchor.source_artifact_id != expected_artifact_id:
        return False, "uk_effect_operation_binding_source_artifact_mismatch"
    if raw_by_artifact is None:
        return False, "uk_effect_operation_binding_source_anchor_unverified"
    raw_bytes = raw_by_artifact.get(anchor.source_artifact_id)
    if raw_bytes is None:
        return False, "uk_effect_operation_binding_source_artifact_unavailable"
    end = anchor.byte_offset + anchor.byte_len
    if anchor.byte_offset < 0 or end > len(raw_bytes):
        return False, "uk_effect_operation_binding_source_anchor_range_invalid"
    quoted = raw_bytes[anchor.byte_offset:end]
    digest = "sha256:" + hashlib.sha256(quoted).hexdigest()
    if digest != anchor.quote_hash:
        return False, "uk_effect_operation_binding_source_anchor_quote_mismatch"
    return True, "uk_effect_operation_binding_source_anchor_verified"


def build_uk_effect_operation_bindings(
    *,
    effects: Sequence[UKEffectRecord],
    ops: Sequence[LegalOperation],
    raw_by_artifact: Mapping[str, bytes] | None = None,
) -> tuple[UKEffectOperationBinding, ...]:
    """Build a fail-closed, independently checked effect/op crosswalk.

    ``group_id`` and the witness sidecar are intentionally not used as proof.
    They may help a caller inspect a producer's proposed relation, but the
    binding below is derived from the effect row, operation source statute,
    target label, action family, and the byte-level anchor carried by the op.
    """

    bindings: list[UKEffectOperationBinding] = []
    for op in ops:
        source = op.source
        if source is None or not source.statute_id:
            bindings.append(
                UKEffectOperationBinding(
                    op_id=op.op_id,
                    effect_digest=None,
                    effect_id=None,
                    binding_status=UKEffectBindingStatus.MISSING,
                    reason_code="uk_effect_operation_binding_source_missing",
                    candidate_count=0,
                )
            )
            continue
        candidates = tuple(
            effect
            for effect in effects
            if effect.affecting_act_id == source.statute_id
            and _target_reference_matches(effect, op)
            and _action_family_matches(effect, op)
        )
        if not candidates:
            bindings.append(
                UKEffectOperationBinding(
                    op_id=op.op_id,
                    effect_digest=None,
                    effect_id=None,
                    binding_status=UKEffectBindingStatus.MISSING,
                    reason_code="uk_effect_operation_binding_effect_missing",
                    candidate_count=0,
                )
            )
            continue
        if len(candidates) != 1:
            bindings.append(
                UKEffectOperationBinding(
                    op_id=op.op_id,
                    effect_digest=None,
                    effect_id=None,
                    binding_status=UKEffectBindingStatus.AMBIGUOUS,
                    reason_code="uk_effect_operation_binding_effect_ambiguous",
                    candidate_count=len(candidates),
                )
            )
            continue
        effect = candidates[0]
        digest = _effect_semantic_digest(effect)
        anchor = source.source_anchor
        verified, reason_code = _verify_source_anchor(
            anchor,
            expected_artifact_id=effect.affecting_act_id,
            raw_by_artifact=raw_by_artifact,
        )
        occurrence = UKSourceEffectOccurrence(
            effect_digest=digest,
            effect_id=effect.effect_id,
            source_artifact_id=effect.affecting_act_id,
            source_anchor=anchor,
            anchor_verified=verified,
            anchor_reason_code=reason_code,
        )
        status = UKEffectBindingStatus.BOUND if verified else (
            UKEffectBindingStatus.UNVERIFIED
            if anchor is not None
            else UKEffectBindingStatus.MISSING
        )
        bindings.append(
            UKEffectOperationBinding(
                op_id=op.op_id,
                effect_digest=digest,
                effect_id=effect.effect_id,
                binding_status=status,
                reason_code=reason_code,
                candidate_count=1,
                occurrence=occurrence,
            )
        )
    return tuple(bindings)


def build_uk_apply_terminal_account(
    *,
    input_ops: Sequence[LegalOperation],
    terminals: Sequence[UKApplyTerminal],
) -> UKApplyTerminalAccount:
    """Validate one terminal per input position without treating ids as keys.

    The checks here are deliberately cross-record evidence checks.  They do
    not authorize a write: the apply seam has already produced the terminal
    and receipt.  They catch the falsifier classes that a positional account
    otherwise cannot see (receipt/op swap, source-anchor swap, foreign root
    chain, and a receipt footprint unrelated to the observed changed paths).
    """

    violations: list[str] = []
    ordered = tuple(sorted(terminals, key=lambda terminal: terminal.input_index))
    if len(ordered) != len(input_ops):
        violations.append("uk_apply_terminal_account_cardinality_mismatch")
    expected_indices = tuple(range(len(input_ops)))
    actual_indices = tuple(terminal.input_index for terminal in ordered)
    if actual_indices != expected_indices:
        violations.append("uk_apply_terminal_account_input_positions_mismatch")
    for index, terminal in enumerate(ordered):
        if index < len(input_ops) and terminal.op_id != input_ops[index].op_id:
            violations.append(f"uk_apply_terminal_account_op_id_mismatch:{index}")
        if index >= len(input_ops):
            continue
        operation = input_ops[index]
        if terminal.terminal_status is UKApplyTerminalStatus.LANDED:
            receipt = terminal.write_receipt
            if receipt is None:
                # The terminal constructor already rejects this shape; keep
                # the account diagnostic explicit if a future carrier widens.
                violations.append(f"uk_apply_terminal_account_receipt_missing:{index}")
                continue
            if receipt.op_id != terminal.op_id:
                violations.append(f"uk_apply_terminal_account_receipt_op_id_mismatch:{index}")
            expected_anchor = operation.source.source_anchor if operation.source is not None else None
            if receipt.source_anchor != expected_anchor:
                violations.append(f"uk_apply_terminal_account_receipt_source_anchor_mismatch:{index}")
            footprint = receipt.declared_footprint
            if not footprint or not any(
                _paths_related(changed, declared)
                for changed in terminal.changed_paths
                for declared in footprint
            ):
                violations.append(f"uk_apply_terminal_account_changed_footprint_mismatch:{index}")

    # A normal batch is sequential.  Every terminal must consume the root
    # emitted by its predecessor, including no-write, preparation-rejected,
    # and unattempted-tail rows.  This is an evidence integrity check, not a
    # substitute for recomputing the roots from state.
    for index, (previous, current) in enumerate(zip(ordered, ordered[1:], strict=False)):
        if previous.after_root != current.before_root:
            violations.append(f"uk_apply_terminal_account_root_chain_mismatch:{index + 1}")
    return UKApplyTerminalAccount(
        input_count=len(input_ops),
        terminals=ordered,
        violations=tuple(dict.fromkeys(violations)),
    )


def _paths_related(left: tuple[tuple[str, str], ...], right: tuple[tuple[str, str], ...]) -> bool:
    """Return whether two typed tree paths overlap by ancestor/descendant."""

    return (
        left == right
        or (len(left) <= len(right) and right[: len(left)] == left)
        or (len(right) <= len(left) and left[: len(right)] == right)
    )


def changed_paths_for_transition(before: IRStatute, after: IRStatute) -> TreePaths:
    """Expose the identity-pruned core diff for terminal construction/tests."""

    return diff_ir_statute_paths_identity_pruned(before, after)


__all__ = [
    "UKApplyTerminal",
    "UKApplyTerminalAccount",
    "UKApplyTerminalStatus",
    "UKEffectBindingStatus",
    "UKEffectOperationBinding",
    "UKE1WitnessQualification",
    "UKOperationAccountEvidence",
    "UKOperationAccountRow",
    "UKOperationAccountRowStatus",
    "UKSourceEffectOccurrence",
    "build_uk_apply_terminal_account",
    "build_uk_effect_operation_bindings",
    "build_uk_operation_account_evidence",
    "changed_paths_for_transition",
    "qualify_uk_e1_two_witnesses",
    "uk_statute_root_hash",
]
