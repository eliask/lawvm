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

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Mapping, Sequence

from lawvm.core.ir import IRStatute, LegalOperation
from lawvm.core.mutation_boundary import TreePaths
from lawvm.core.provenance import SourceAnchor
from lawvm.core.statute_tree_paths import diff_ir_statute_paths_identity_pruned
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.uk_legislation.effects import UKEffectRecord


class UKEffectBindingStatus(str, Enum):
    """Closed result set for an independently checked effect/op relation."""

    BOUND = "bound"
    MISSING = "missing"
    AMBIGUOUS = "ambiguous"
    MISMATCHED = "mismatched"
    UNVERIFIED = "unverified"


class UKApplyTerminalStatus(str, Enum):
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
        """Compatibility view; the terminal status is namespaced on the carrier."""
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

    @property
    def complete(self) -> bool:
        return self.input_count == len(self.terminals) and not self.violations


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


def _effect_semantic_digest(effect: UKEffectRecord) -> str:
    """Hash all typed effect-row fields except the producer-assigned effect id."""

    row = asdict(effect)
    row.pop("effect_id", None)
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
        if terminal.status is UKApplyTerminalStatus.LANDED:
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
    "UKSourceEffectOccurrence",
    "build_uk_apply_terminal_account",
    "build_uk_effect_operation_bindings",
    "changed_paths_for_transition",
    "uk_statute_root_hash",
]
