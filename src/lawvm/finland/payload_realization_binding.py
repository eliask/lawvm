"""Typed FI-effect to payload-language realization bindings.

The Finnish effect target and a parallel-expression source coordinate are
deliberately different carriers.  A binding is a source/evidence fact
consumed by payload lookup; it cannot retarget a legal operation or mint
replay authority.  The original FI–SV rule identifier is retained as the
stable serialized identifier for existing dossiers; the carrier itself is
language-neutral and validates the open expression language tag.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from lawvm.core.expression_account import ExpressionAddressRef
from lawvm.core.ir import LegalAddress
from lawvm.core.source_witness import DigestWitness
from lawvm.contracts import WireValue
from lawvm.finland.helpers import canonical_structural_address


# The generic rule owns the shared FI→parallel-expression waist.  Keep the
# former FI–SV identifier accepted for dossier compatibility, but do not make
# it the default for newly emitted bindings.
FI_PAYLOAD_BINDING_RULE_ID = "fi.payload_realization_binding.v1"
FI_SV_PAYLOAD_BINDING_RULE_ID = "fi.sv.payload_realization_binding.v1"


class PayloadRealizationRelation(StrEnum):
    """Closed source-coordinate relation vocabulary."""

    IDENTICAL_ADDRESS = "IDENTICAL_ADDRESS"
    WHOLE_UNIT_REALIZATION = "WHOLE_UNIT_REALIZATION"
    SOURCE_ADDRESS_ALIAS = "SOURCE_ADDRESS_ALIAS"
    SPLIT = "SPLIT"
    MERGE = "MERGE"
    INTRO_BODY_RELAYOUT = "INTRO_BODY_RELAYOUT"
    DIFFERENT_LIST_SEGMENTATION = "DIFFERENT_LIST_SEGMENTATION"
    AMBIGUOUS = "AMBIGUOUS"


class PayloadRealizationBindingStatus(StrEnum):
    """Whether the source selector has passed its deterministic validator."""

    PROVED = "PROVED"
    MISSING = "MISSING"
    AMBIGUOUS = "AMBIGUOUS"
    CONTRADICTION = "CONTRADICTION"
    UNRESOLVED = "UNRESOLVED"


@dataclass(frozen=True, slots=True)
class PayloadRealizationBinding:
    """One exact FI effect occurrence to one payload-expression selector."""

    effect_occurrence_id: str
    legal_target: LegalAddress
    payload_expression_ref: ExpressionAddressRef
    payload_source_address: LegalAddress
    payload_source_unit_id: str
    relation: PayloadRealizationRelation
    binding_status: PayloadRealizationBindingStatus
    payload_subtree_digest: DigestWitness | None = None
    proof_refs: tuple[str, ...] = ()
    blocking_residual: str = ""
    validator_rule_id: str = FI_PAYLOAD_BINDING_RULE_ID

    def __post_init__(self) -> None:
        for field_name in ("effect_occurrence_id", "payload_source_unit_id"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if type(self.legal_target) is not LegalAddress:
            raise TypeError("legal_target must be LegalAddress")
        if type(self.payload_source_address) is not LegalAddress:
            raise TypeError("payload_source_address must be LegalAddress")
        if canonical_structural_address(self.legal_target) != self.legal_target:
            raise ValueError("legal_target must use canonical structural labels")
        if canonical_structural_address(self.payload_source_address) != self.payload_source_address:
            raise ValueError("payload_source_address must use canonical structural labels")
        if not self.payload_expression_ref.expression.language.value:
            raise ValueError("payload_expression_ref must identify a payload expression")
        if type(self.relation) is not PayloadRealizationRelation:
            raise TypeError("relation must be PayloadRealizationRelation")
        if type(self.binding_status) is not PayloadRealizationBindingStatus:
            raise TypeError("binding_status must be PayloadRealizationBindingStatus")
        if type(self.proof_refs) is not tuple or any(
            type(item) is not str or not item.strip() for item in self.proof_refs
        ):
            raise TypeError("proof_refs must be a tuple of non-empty strings")
        if len(self.blocking_residual) > 400:
            raise ValueError("blocking_residual must be at most 400 characters")
        if self.validator_rule_id not in {
            FI_PAYLOAD_BINDING_RULE_ID,
            FI_SV_PAYLOAD_BINDING_RULE_ID,
        }:
            raise ValueError("unregistered FI payload binding rule")
        if self.binding_status is PayloadRealizationBindingStatus.PROVED:
            if self.relation in {
                PayloadRealizationRelation.AMBIGUOUS,
                PayloadRealizationRelation.SPLIT,
                PayloadRealizationRelation.MERGE,
            }:
                raise ValueError("a proved binding cannot carry an unresolved relation")
            if not self.proof_refs:
                raise ValueError("a proved binding requires proof references")
            if self.payload_subtree_digest is None:
                raise ValueError("a proved binding requires a payload subtree digest")

    @property
    def replay_authorized(self) -> bool:
        """Evidence firewall: a binding is never a replay capability."""

        return False

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "rule_id": self.validator_rule_id,
            "effect_occurrence_id": self.effect_occurrence_id,
            "legal_target": str(self.legal_target),
            "legal_target_path": [list(segment) for segment in self.legal_target.path],
            "payload_expression": self.payload_expression_ref.expression.derived_id(),
            "payload_source_address": str(self.payload_source_address),
            "payload_source_address_path": [
                list(segment) for segment in self.payload_source_address.path
            ],
            "payload_source_unit_id": self.payload_source_unit_id,
            "binding_ref": (
                f"{self.validator_rule_id}:{self.effect_occurrence_id}:"
                f"{self.payload_source_unit_id}"
            ),
            "relation": self.relation.value,
            "binding_status": self.binding_status.value,
            "payload_subtree_digest": (
                self.payload_subtree_digest.to_dict()
                if self.payload_subtree_digest is not None
                else None
            ),
            "proof_refs": list(self.proof_refs),
            "blocking_residual": self.blocking_residual,
            "replay_authorized": False,
        }


__all__ = [
    "FI_PAYLOAD_BINDING_RULE_ID",
    "FI_SV_PAYLOAD_BINDING_RULE_ID",
    "PayloadRealizationBinding",
    "PayloadRealizationBindingStatus",
    "PayloadRealizationRelation",
]
