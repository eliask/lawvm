"""Typed admission for source-owned UK savings-qualified repeals.

The UK effects feed carries ``ukm:Savings`` references on many ordinary
repeal/omission rows.  A savings reference is an applicability witness; it is
not, by itself, a reason to retain the *statutory text*.  This module owns the
small admission seam that can be proved from the already-typed lowering result:

* the affecting source element was actually acquired;
* lowering produced only structural ``REPEAL`` operations or bounded
  ``TEXT_PATCH`` deletes; and
* every operation has the normal source witness and no replacement payload,
  destination, or anchor that could widen the mutation.

The module never scans amendment prose to decide an action.  The action and
target are owned by the canonical UK lowering pipeline; this validator only
checks the typed operation shape and records the savings reference as a
non-textual evidence rider.  Anything else remains on the existing blocking
frontier.
"""

from dataclasses import dataclass
from collections.abc import Mapping, Sequence

from lxml import etree as ET

from lawvm.core.ir import LegalOperation
from lawvm.core.semantic_types import FacetKind, StructuralAction, TextPatchKindEnum
from lawvm.uk_legislation.canonicalize import UK_PROVISION_CONTAINER_KINDS
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.provenance_notes import _schedule_list_entry_repeal_selector

UK_SAVINGS_REPEAL_ADMITTED_RULE_ID = (
    "uk_effect_savings_reference_text_repeal_admitted"
)
UK_SAVINGS_REPEAL_REJECTED_RULE_ID = (
    "uk_effect_savings_reference_text_repeal_rejected"
)

_WHOLE_TARGET_REPEAL_EFFECT_TYPES = frozenset(
    {"repealed", "entry repealed", "repealed in part", "omitted", "entry omitted"}
)


@dataclass(frozen=True, slots=True)
class UKSavingsRepealAdmission:
    """Deterministic result of the typed savings-repeal admission check."""

    applicable: bool
    admitted: bool
    rule_id: str
    reason_code: str
    reason: str
    operation_count: int
    operation_kinds: tuple[str, ...] = ()
    source_bound: bool = False


def has_schedule_savings_reference(effect: UKEffectRecord) -> bool:
    """Return whether the effect carries an explicit schedule savings witness."""

    return any(
        str(reference.get("ref") or "").strip().lower().startswith("schedule-")
        for reference in effect.savings_references
    )


def is_source_owned_savings_repeal_candidate(
    effect: UKEffectRecord,
    extracted_el: ET._Element | None,
) -> bool:
    """Return whether the row is eligible for the source-owned dry-run lane.

    This is deliberately a closed-world feed vocabulary check plus source
    presence.  It does not inspect source prose; semantic action inference has
    already happened in the UK lowering owner.
    """

    effect_type = " ".join(str(effect.effect_type or "").strip().lower().split())
    return (
        has_schedule_savings_reference(effect)
        and effect_type in _WHOLE_TARGET_REPEAL_EFFECT_TYPES
        and extracted_el is not None
    )


def _diagnostic_is_blocking(row: Mapping[str, object]) -> bool:
    value = row.get("blocking")
    return value is True or str(value).strip().lower() == "true"


def _operation_kind(op: LegalOperation) -> str:
    if op.action is StructuralAction.REPEAL:
        return "repeal"
    if op.action is StructuralAction.TEXT_PATCH and op.text_patch is not None:
        return f"text_patch:{op.text_patch.kind.value}"
    return op.action.value


def _saved_container(op: LegalOperation) -> str:
    """Return the enclosing legislative unit an unconditional repeal would erase."""
    if op.action is not StructuralAction.REPEAL:
        return ""
    target = op.target
    if target.special is FacetKind.WHOLE_ACT:
        return "whole Act"
    if target.special not in (None, FacetKind.NONE) or not target.path:
        return ""
    kind = target.path[-1][0]
    return kind if kind == "schedule" or kind in UK_PROVISION_CONTAINER_KINDS else ""


def validate_source_owned_savings_repeal(
    effect: UKEffectRecord,
    operations: Sequence[LegalOperation],
    *,
    extracted_el: ET._Element | None,
    extracted_text: str | None,
    diagnostics: Sequence[Mapping[str, object]] = (),
) -> UKSavingsRepealAdmission:
    """Validate a source-owned savings repeal candidate.

    The validator authorizes no new legal meaning.  It accepts only the typed
    operation families whose mutation boundary is already explicit in the
    operation carrier.  A blocking diagnostic from the canonical lowering path
    always wins and keeps the row withheld.
    """

    if effect.savings_references:
        for op in operations:
            if container := _saved_container(op):
                if _schedule_list_entry_repeal_selector(op) is not None:
                    reason_code = "list_entry_repeal_requires_savings_scope"
                    subject = f"the selected entry in {op.target}"
                else:
                    reason_code = ("schedule_structural_repeal_requires_savings_scope"
                                   if container == "schedule" else "container_repeal_requires_savings_scope")
                    subject = str(op.target)
                return UKSavingsRepealAdmission(
                    applicable=True,
                    admitted=False,
                    rule_id=UK_SAVINGS_REPEAL_REJECTED_RULE_ID,
                    reason_code=reason_code,
                    reason=(f"The cited saving may keep {subject} in force. "
                            "Its application must be resolved before this repeal."),
                    operation_count=len(operations),
                    operation_kinds=tuple(_operation_kind(item) for item in operations),
                    source_bound=extracted_el is not None,
                )

    if not is_source_owned_savings_repeal_candidate(effect, extracted_el):
        return UKSavingsRepealAdmission(
            applicable=False,
            admitted=False,
            rule_id=UK_SAVINGS_REPEAL_REJECTED_RULE_ID,
            reason_code="not_source_owned_savings_repeal_candidate",
            reason="The effect is outside the closed source-owned savings repeal family.",
            operation_count=len(operations),
            source_bound=extracted_el is not None and bool(str(extracted_text or "").strip()),
        )

    blocking = tuple(row for row in diagnostics if _diagnostic_is_blocking(row))
    if blocking:
        return UKSavingsRepealAdmission(
            applicable=True,
            admitted=False,
            rule_id=UK_SAVINGS_REPEAL_REJECTED_RULE_ID,
            reason_code="canonical_lowering_blocking_diagnostic",
            reason=(
                "The canonical UK lowering path emitted a blocking diagnostic; "
                "the savings-qualified mutation remains withheld."
            ),
            operation_count=len(operations),
            operation_kinds=tuple(_operation_kind(op) for op in operations),
            source_bound=True,
        )

    if not operations:
        return UKSavingsRepealAdmission(
            applicable=True,
            admitted=False,
            rule_id=UK_SAVINGS_REPEAL_REJECTED_RULE_ID,
            reason_code="no_typed_repeal_operation",
            reason=(
                "The source was acquired but lowering produced no typed repeal "
                "operation; the savings-qualified row stays on the blocking frontier."
            ),
            operation_count=0,
            source_bound=True,
        )

    kinds = tuple(_operation_kind(op) for op in operations)
    for op in operations:
        if op.source is None or str(op.source.statute_id or "") != effect.affecting_act_id:
            return UKSavingsRepealAdmission(
                applicable=True,
                admitted=False,
                rule_id=UK_SAVINGS_REPEAL_REJECTED_RULE_ID,
                reason_code="operation_source_witness_missing_or_mismatched",
                reason=(
                    "Every admitted operation must retain the affecting-act source "
                    "witness; a missing or mismatched witness leaves the row withheld."
                ),
                operation_count=len(operations),
                operation_kinds=kinds,
                source_bound=True,
            )
        if op.payload is not None or op.destination is not None or op.anchor is not None:
            return UKSavingsRepealAdmission(
                applicable=True,
                admitted=False,
                rule_id=UK_SAVINGS_REPEAL_REJECTED_RULE_ID,
                reason_code="replacement_payload_or_widening_carrier_present",
                reason=(
                    "A savings-qualified repeal may enter this lane only when the "
                    "typed operation carries no replacement payload, destination, "
                    "or anchor that could widen the mutation boundary."
                ),
                operation_count=len(operations),
                operation_kinds=kinds,
                source_bound=True,
            )
        if op.action is StructuralAction.REPEAL:
            continue
        if (
            op.action is StructuralAction.TEXT_PATCH
            and op.text_patch is not None
            and op.text_patch.kind is TextPatchKindEnum.DELETE
        ):
            continue
        return UKSavingsRepealAdmission(
            applicable=True,
            admitted=False,
            rule_id=UK_SAVINGS_REPEAL_REJECTED_RULE_ID,
            reason_code="operation_family_not_bounded_repeal",
            reason=(
                "The typed lowering result contains an operation outside the "
                "structural repeal or text-delete families; it cannot be admitted "
                "past a savings qualification without a narrower proof."
            ),
            operation_count=len(operations),
            operation_kinds=kinds,
            source_bound=True,
        )

    return UKSavingsRepealAdmission(
        applicable=True,
        admitted=True,
        rule_id=UK_SAVINGS_REPEAL_ADMITTED_RULE_ID,
        reason_code="source_bound_typed_repeal_operation",
        reason=(
            "The affecting source was acquired and canonical lowering produced "
            "only source-witnessed structural repeal/text-delete operations. "
            "The savings reference is retained as applicability evidence; it does "
            "not widen or suppress the proved text mutation."
        ),
        operation_count=len(operations),
        operation_kinds=kinds,
        source_bound=True,
    )


__all__ = [
    "UKSavingsRepealAdmission",
    "UK_SAVINGS_REPEAL_ADMITTED_RULE_ID",
    "UK_SAVINGS_REPEAL_REJECTED_RULE_ID",
    "has_schedule_savings_reference",
    "is_source_owned_savings_repeal_candidate",
    "validate_source_owned_savings_repeal",
]
