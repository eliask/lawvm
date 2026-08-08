from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lawvm.core.ir import IRNode, LegalAddress, OperationSource, StructuralAction


@dataclass(frozen=True)
class UKApplicabilityWitness:
    effective_date: Optional[str]
    in_force_dates: tuple[str, ...]
    requires_applied: bool
    applied: bool
    effect_type_raw: str


@dataclass(frozen=True)
class UKEffectWitness:
    effect_id: str
    affected_provisions_raw: str
    affecting_provisions_raw: str
    effect_type_raw: str
    comments_raw: str
    authority_layer: str
    applicability: UKApplicabilityWitness


@dataclass(frozen=True)
class UKProvisionExtractionWitness:
    effect_id: str
    authority_layer: str
    extracted_tag: Optional[str]
    extracted_text: str
    extracted_source_present: bool
    metadata_fallback_used: bool
    extraction_failure_kind: Optional[str]


@dataclass(frozen=True)
class UKTargetExpansionWitness:
    original_ref: str
    expanded_refs: tuple[str, ...]
    expansion_source: str


@dataclass(frozen=True)
class UKTextRewriteSpec:
    primary_match: Optional[str]
    primary_replacement: Optional[str]
    alternatives: tuple[tuple[str, str], ...]
    occurrence: int
    rewrite_source: str
    end_occurrence: int = 0


@dataclass(frozen=True)
class UKInsertionAnchorWitness:
    preceding_eid: Optional[str]
    anchor_source: str
    following_eid: Optional[str] = None


@dataclass(frozen=True, slots=True)
class UKStructuredTailSubstitutionWitness:
    """Typed source proof for trimming a parent before child replay.

    The source parser owns the quoted anchor and range semantics.  Replay may
    consume this carrier, but must not reconstruct it from ``OperationSource``
    text (AGENTS.md §1.12).
    """

    trim_selector: str
    source_anchor: str
    trim_mode: str

    def __post_init__(self) -> None:
        if type(self.trim_selector) is not str or not self.trim_selector:
            raise ValueError("structured-tail trim_selector must be a non-empty str")
        if type(self.source_anchor) is not str or not self.source_anchor:
            raise ValueError("structured-tail source_anchor must be a non-empty str")
        if type(self.trim_mode) is not str or self.trim_mode not in {
            "from_quoted_text_to_end",
            "after_quoted_text_to_end",
        }:
            raise ValueError(
                "structured-tail trim_mode must be a recognized quoted-tail mode"
            )


@dataclass(frozen=True)
class UKLoweredOperationWitness:
    op_id: str
    sequence: int
    action: StructuralAction
    target: LegalAddress
    payload: Optional[IRNode]
    source: OperationSource
    effect_witness: UKEffectWitness
    extraction_witness: UKProvisionExtractionWitness
    target_expansion_witness: UKTargetExpansionWitness
    text_rewrite_witness: Optional[UKTextRewriteSpec]
    insertion_anchor_witness: Optional[UKInsertionAnchorWitness]
    structured_tail_witness: Optional[UKStructuredTailSubstitutionWitness] = None
