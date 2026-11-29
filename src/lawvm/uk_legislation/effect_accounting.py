"""Source-effect conservation for the UK compile waist.

The UK bench already carries every effect feed row and every lowering
diagnostic, but that evidence was not previously reduced to the shared
``EffectLedger`` contract.  This module is the small, deterministic adapter at
that seam: each source effect receives exactly one typed disposition and every
emitted operation is tied back to a source effect witness.

This is accounting only.  It never creates an operation, changes a target, or
turns a residual into replay authority.  A missing witness is reported as a
violation rather than guessed from source prose.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Any
from collections.abc import Mapping, Sequence

from lawvm.core.ir import LegalOperation
from lawvm.core.replay_conservation import (
    EffectDisposition,
    EffectLedger,
    EffectReceipt,
    conservation_violations,
)
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.witness_sidecars import _witness_for_op
from lawvm.uk_legislation.uk_operation_account import (
    UKEffectBindingStatus,
    UKEffectOperationBinding,
    build_uk_effect_operation_bindings,
)

@dataclass(frozen=True, slots=True)
class UKEffectAccounting:
    """Typed source-effect ledger plus seam violations and group evidence."""

    ledger: EffectLedger
    violations: tuple[str, ...] = ()
    operation_bindings: tuple[UKEffectOperationBinding, ...] = ()
    group_observations: tuple[Mapping[str, Any], ...] = ()

    def __post_init__(self) -> None:
        if type(self.ledger) is not EffectLedger:
            raise TypeError("UK effect accounting ledger must be EffectLedger")
        if type(self.violations) is not tuple:
            raise TypeError("UK effect accounting violations must be a tuple")
        if any(type(violation) is not str or not violation.strip() for violation in self.violations):
            raise ValueError("UK effect accounting violations must contain non-empty text")
        if type(self.operation_bindings) is not tuple:
            raise TypeError("UK effect accounting operation_bindings must be a tuple")
        if any(
            type(binding) is not UKEffectOperationBinding
            for binding in self.operation_bindings
        ):
            raise TypeError(
                "UK effect accounting operation_bindings must contain UKEffectOperationBinding values"
            )
        if type(self.group_observations) is not tuple:
            raise TypeError("UK effect accounting group_observations must be a tuple")

    @property
    def clean(self) -> bool:
        return not self.violations

    @property
    def emitted_op_count(self) -> int:
        return self.ledger.emitted_op_total()

    def disposition_counts(self) -> dict[str, int]:
        return self.ledger.disposition_counts()



@dataclass(frozen=True, slots=True)
class UKEffectDiagnosticRouting:
    """Effect-scoped ledger diagnostics and retained group-level evidence."""

    effect_diagnostics: tuple[Mapping[str, Any], ...]
    group_observations: tuple[Mapping[str, Any], ...]


def route_uk_effect_diagnostics(
    diagnostics: Sequence[Mapping[str, Any]],
) -> UKEffectDiagnosticRouting:
    """Route only the named ordering finding away from per-effect accounting.

    Unknown, keyless, and nonblocking diagnostics stay effect-scoped, where the
    ledger accounts them or emits its normal unmatched-diagnostic refusal.
    """

    effect_diagnostics: list[Mapping[str, Any]] = []
    group_observations: list[Mapping[str, Any]] = []
    for diagnostic in diagnostics:
        if diagnostic.get("rule_id") == "uk_effect_source_provision_order_normalized":
            group_observations.append(diagnostic)
        else:
            effect_diagnostics.append(diagnostic)
    return UKEffectDiagnosticRouting(
        effect_diagnostics=tuple(effect_diagnostics),
        group_observations=tuple(group_observations),
    )

def build_uk_effect_accounting(
    *,
    unit_id: str,
    effects: Sequence[UKEffectRecord],
    ops: Sequence[LegalOperation],
    diagnostics: Sequence[Mapping[str, Any]],
    group_observations: Sequence[Mapping[str, Any]] = (),
    raw_by_artifact: Mapping[str, bytes] | None = None,
    require_independent_binding: bool = False,
) -> UKEffectAccounting:
    """Build the UK source-effect ledger at the compile boundary.

    Lowered operations use the typed UK witness sidecar.  A validated manual
    claim operation may not carry that sidecar, so it is admitted only when its
    typed ``op_id`` has exactly one source-effect prefix; ambiguous or missing
    prefixes remain violations.  Diagnostics are matched by the typed
    ``effect_id`` field, never by rescanning raw source text.
    """

    source_effect_ids: list[str] = []
    violations: list[str] = []
    forced_rejection_ids: set[str] = set()
    for index, effect in enumerate(effects):
        effect_id = str(effect.effect_id or "").strip()
        if not effect_id:
            effect_id = f"uk-effect-missing-id:{index}"
            violations.append(
                f"uk_effect_accounting_missing_effect_id:{effect_id}"
            )
            forced_rejection_ids.add(effect_id)
        source_effect_ids.append(effect_id)

    source_id_set = set(source_effect_ids)
    emitted_counts: Counter[str] = Counter()
    unwarranted_ops: list[str] = []
    for op in ops:
        effect_id = _effect_id_for_op(op, source_effect_ids)
        if effect_id is None:
            unwarranted_ops.append(op.op_id)
            continue
        if effect_id not in source_id_set:
            unwarranted_ops.append(op.op_id)
            violations.append(
                f"uk_effect_accounting_phantom_effect:{op.op_id}:{effect_id}"
            )
            continue
        emitted_counts[effect_id] += 1

    if unwarranted_ops:
        violations.append(
            "uk_effect_accounting_unwarranted_ops:" + ",".join(
                sorted(str(op_id) for op_id in unwarranted_ops)
            )
        )

    diagnostics_by_effect: dict[str, list[Mapping[str, Any]]] = {}
    unmatched_diagnostic_index = 0
    for diagnostic in diagnostics:
        effect_id = str(diagnostic.get("effect_id") or "").strip()
        if (
            effect_id
            and effect_id in source_id_set
            and effect_id not in forced_rejection_ids
        ):
            diagnostics_by_effect.setdefault(effect_id, []).append(diagnostic)
            continue
        positional_id = f"uk-diagnostic-unmatched:{unmatched_diagnostic_index}"
        unmatched_diagnostic_index += 1
        source_effect_ids.append(positional_id)
        source_id_set.add(positional_id)
        forced_rejection_ids.add(positional_id)
        violations.append(
            f"uk_effect_accounting_unmatched_diagnostic:{positional_id}"
        )

    receipts: list[EffectReceipt] = []
    for effect_id in source_effect_ids:
        if effect_id in forced_rejection_ids:
            finding_kind = (
                "uk_effect_accounting_missing_effect_id"
                if effect_id.startswith("uk-effect-missing-id:")
                else "uk_effect_accounting_unmatched_diagnostic"
            )
            receipts.append(
                EffectReceipt(
                    effect_id=effect_id,
                    disposition=EffectDisposition.TYPED_REJECTION,
                    finding_kind=finding_kind,
                )
            )
            continue
        op_count = emitted_counts.get(effect_id, 0)
        if op_count:
            receipts.append(
                EffectReceipt(
                    effect_id=effect_id,
                    disposition=EffectDisposition.OP_EMITTED,
                    op_count=op_count,
                    warrant=f"uk-effect:{effect_id}",
                )
            )
            continue

        matching = diagnostics_by_effect.get(effect_id, [])
        if matching:
            blocking = any(bool(row.get("blocking")) for row in matching)
            disposition = (
                EffectDisposition.TYPED_REJECTION
                if blocking
                else EffectDisposition.TYPED_OBSERVATION
            )
            finding_kind = _diagnostic_kind(matching)
        else:
            # Preserve the missing owner as a typed receipt while failing the gate.
            disposition = EffectDisposition.TYPED_REJECTION
            finding_kind = "uk_effect_accounting_missing_receipt"
            violations.append(f"uk_effect_accounting_silent_effect:{effect_id}")
        receipts.append(
            EffectReceipt(
                effect_id=effect_id,
                disposition=disposition,
                finding_kind=finding_kind,
            )
        )

    ledger = EffectLedger(
        unit_id=str(unit_id or ""),
        source_effect_ids=tuple(source_effect_ids),
        receipts=tuple(receipts),
    )
    violations.extend(conservation_violations(ledger))
    operation_bindings: tuple[UKEffectOperationBinding, ...] = ()
    if require_independent_binding:
        operation_bindings = build_uk_effect_operation_bindings(
            effects=effects,
            ops=ops,
            raw_by_artifact=raw_by_artifact,
        )
        for binding in operation_bindings:
            if binding.status is not UKEffectBindingStatus.BOUND:
                violations.append(
                    f"uk_effect_accounting_unbound_operation:{binding.op_id}:"
                    f"{binding.reason_code}"
                )
    return UKEffectAccounting(
        ledger=ledger,
        violations=tuple(violations),
        operation_bindings=operation_bindings,
        group_observations=tuple(group_observations),
    )


def _diagnostic_kind(rows: Sequence[Mapping[str, Any]]) -> str:
    for row in rows:
        rule_id = str(row.get("rule_id") or "")
        if rule_id:
            return rule_id
    return "uk_effect_accounting_typed_diagnostic"


def _effect_id_for_op(
    op: LegalOperation,
    source_effect_ids: Sequence[str],
) -> str | None:
    witness = _witness_for_op(op)
    if witness is not None and witness.effect_witness.effect_id:
        return str(witness.effect_witness.effect_id)
    op_id = str(op.op_id or "")
    matches = [
        effect_id
        for effect_id in source_effect_ids
        if op_id == effect_id or op_id.startswith(effect_id + "_")
    ]
    if len(matches) == 1:
        return matches[0]
    return None


__all__ = [
    "UKEffectAccounting",
    "UKEffectDiagnosticRouting",
    "build_uk_effect_accounting",
    "route_uk_effect_diagnostics",
]
