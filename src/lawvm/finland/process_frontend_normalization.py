"""Phase-2 frontend normalization wrapper for ``process_muutoslaki``.

This boundary keeps PEG/normalization output projection out of the process
orchestrator: normalized AmendmentOps, non-commence temporal events, observation
rows, and blocking findings are split once in a named phase object.
"""

from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Any, final
from collections.abc import Callable

from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    EffectRef,
    EffectRelation,
    append_unique_effect_lifecycle_events,
    append_unique_effect_refs,
    append_unique_effect_relations,
)
from lawvm.core.compile_result import StrictProfile
from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.phase_result import Finding
from lawvm.core.regex_recognition_coverage import RegexRecognitionCoverage
from lawvm.core.temporal import TemporalEvent
from lawvm.finland.johtolause import (
    ClauseParseResult,
)
from lawvm.finland.ops import AmendmentOp
from lawvm.finland.frontend_compile import _LegalOperationProduct, _amendment_op_value_root
from lawvm.finland.amendment_payload_lookup import (
    InlineAttachmentPayloadBinding,
    InlineAttachmentPayloadRefusal,
    InlineAttachmentPayloadResult,
)
from lawvm.finland.metadata import FinlandOperativeClauseSelection
from lawvm.finland.sibling_heading_handoff import (
    SiblingHeadingOffer,
    propose_sibling_heading_offers,
    retains_first_lowered_occurrence,
    same_act_sibling_headings,
)
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.statute import ReplayState
from lawvm.finland.temporal_rewrites import _normalize_frontend_temporal_events

if TYPE_CHECKING:
    from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
    from lawvm.finland.checked_transition_history_ingress import FinlandParentSourcePlanSlot
    from lawvm.finland.parser_denominator_receiving_check import FinlandParserDenominatorReceivingAgreement

@dataclass(frozen=True, slots=True)
class FrontendNormalizationResult:
    parse_result: ClauseParseResult
    original_legal_operation_product: _LegalOperationProduct
    ops: tuple[AmendmentOp, ...]
    normalized_operation_value_roots: tuple[str, ...]
    temporal_events: tuple[TemporalEvent, ...]
    source_effects: tuple[EffectRef, ...]
    effect_relations: tuple[EffectRelation, ...]
    effect_lifecycle_events: tuple[EffectLifecycleEvent, ...]
    elaboration_observations: tuple[dict[str, object], ...]
    process_findings: tuple[Finding, ...]
    canonical_stage_findings: tuple[Finding, ...]
    withheld_annex_effects: tuple[InlineAttachmentPayloadBinding, ...] = ()
    inline_attachment_payload_refusals: tuple[InlineAttachmentPayloadRefusal, ...] = ()
    sibling_heading_offers: tuple[SiblingHeadingOffer, ...] = ()


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParserPartitionDescendantContext:
    affected_work_id: str
    base_ir: IRNode = field(repr=False)
    live_ir: IRNode = field(repr=False)
    live_revision: int


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FrontendNormalizationCapture:
    """The normalizer's own ordered commitments, retained separately from an offer."""

    original_product: _LegalOperationProduct
    operation_occurrences: tuple[LegalOperation | AmendmentOp, ...]
    operation_value_roots: tuple[str, ...]
    source_slot: FinlandParentSourcePlanSlot | None
    source_revision: SourceWitnessRecord | None
    affecting_work_id: str
    context: ParserPartitionDescendantContext


@dataclass(slots=True)
class ProcessFrontendNormalizationContext:
    johto: str
    parse_result: ClauseParseResult
    source_model: AmendmentSourceModel
    state: Any
    base_ir: IRNode | None
    amendment_id: str
    source_title: str
    used_preamble_body_fallback: bool
    parent_id: str
    strict_profile: StrictProfile | None
    regex_recognition_coverage_out: list[RegexRecognitionCoverage] | None
    normalize_and_compile_ops: Callable[..., Any]
    amendment_metadata: Any = None
    source_revision: SourceWitnessRecord | None = None
    checked_clause: FinlandParserDenominatorReceivingAgreement | None = None
    normalization_capture_out: list[FrontendNormalizationCapture] | None = None
    partition_context: ParserPartitionDescendantContext | None = None
    source_slot: FinlandParentSourcePlanSlot | None = None

    def run(self) -> FrontendNormalizationResult:
        capture_out = self.normalization_capture_out
        context = self.partition_context
        if capture_out is not None and (
            type(context) is not ParserPartitionDescendantContext
            or type(self.state) is not ReplayState
            or context.base_ir is not self.base_ir
            or context.live_ir is not self.state.ir
            or context.live_revision != self.state.revision
        ):
            raise TypeError("normalization capture requires the actual input context")
        original_legal_operation_products: list[_LegalOperationProduct] = []
        inline_attachment_payloads: tuple[InlineAttachmentPayloadResult, ...] = ()
        sibling_heading_offers: tuple[SiblingHeadingOffer, ...] = ()
        compile_ops = self.normalize_and_compile_ops
        checked_clause = self.checked_clause
        if checked_clause is not None:
            def check_first_lowered_payloads(operations: tuple[LegalOperation, ...]) -> None:
                nonlocal inline_attachment_payloads, sibling_heading_offers
                selection = checked_clause.relation.selection
                if isinstance(selection, FinlandOperativeClauseSelection) and selection.composed_blocks:
                    inline_attachment_payloads = self.source_model.receive_inline_attachment_payloads(
                        source_revision=self.source_revision, clause=checked_clause, operations=operations,
                    )
                if self.source_revision is not None and self.source_model.source_bytes is not None:
                    sibling_heading_offers = propose_sibling_heading_offers(
                        self.parse_result, operations, self.source_model.source_bytes, self.source_revision,
                    )

            compile_ops = partial(compile_ops, check_first_lowered_payloads=check_first_lowered_payloads)
            if self.source_slot is not None:
                compile_ops = partial(compile_ops, offer_checked_part_section_scope=True)
        phase_result = self.source_model.normalize_and_compile_ops(
            compile_ops=compile_ops,
            johto=self.johto,
            master=self.state,
            base_ir=self.base_ir,
            amendment_id=self.amendment_id,
            source_title=self.source_title,
            used_preamble_body_fallback=self.used_preamble_body_fallback,
            parent_id=self.parent_id,
            strict_profile=self.strict_profile,
            parse_result=self.parse_result,
            regex_recognition_coverage_out=self.regex_recognition_coverage_out,
            amendment_metadata=self.amendment_metadata,
            legal_operation_product_out=original_legal_operation_products,
        )
        if len(original_legal_operation_products) != 1 or type(original_legal_operation_products[0]) is not _LegalOperationProduct:
            raise TypeError("frontend normalization requires exactly one original legal operation product")
        non_commence_events = tuple(
            event
            for event in phase_result.temporal_events
            if event.kind != "commence"
        )
        temporal_events = (
            _normalize_frontend_temporal_events(
                non_commence_events,
                amendment_id=self.amendment_id,
                target_statute=self.parent_id,
            )
            if non_commence_events
            else ()
        )
        source_effects: list[EffectRef] = []
        effect_relations: list[EffectRelation] = []
        lifecycle_events: list[EffectLifecycleEvent] = []
        append_unique_effect_refs(
            source_effects,
            phase_result.source_effects,
            subject="frontend normalization phase source effects",
        )
        append_unique_effect_relations(
            effect_relations,
            phase_result.effect_relations,
            subject="frontend normalization phase effect relations",
        )
        append_unique_effect_lifecycle_events(
            lifecycle_events,
            phase_result.effect_lifecycle_events,
            subject="frontend normalization phase lifecycle events",
        )
        findings = phase_result.findings()
        normalized_ops = tuple(phase_result.output)
        original_product = original_legal_operation_products[0]
        if checked_clause is not None:
            placements = same_act_sibling_headings(self.parse_result, original_product.operations)
            if placements:
                # Offer the sibling in its own lane. Keep the entire first
                # lowering; the partition must account for every exclusion.
                normalized_ops = tuple(
                    op for op in normalized_ops
                    if op.lo is None or not any(
                        retains_first_lowered_occurrence(placement.instruction, op.lo)
                        for placement in placements
                    )
                )
        operation_value_roots = tuple(_amendment_op_value_root(op) for op in normalized_ops)
        if capture_out is not None and context is not None:
            capture_out.append(
                FrontendNormalizationCapture(
                    original_product=original_product,
                    operation_occurrences=tuple(op.lo if op.lo is not None else op for op in normalized_ops),
                    operation_value_roots=operation_value_roots,
                    source_slot=self.source_slot,
                    source_revision=self.source_revision,
                    affecting_work_id=self.amendment_id,
                    context=context,
                )
            )
        return FrontendNormalizationResult(
            parse_result=self.parse_result,
            original_legal_operation_product=original_product,
            ops=normalized_ops,
            normalized_operation_value_roots=operation_value_roots,
            temporal_events=tuple(temporal_events),
            source_effects=tuple(source_effects),
            effect_relations=tuple(effect_relations),
            effect_lifecycle_events=tuple(lifecycle_events),
            elaboration_observations=tuple(
                {
                    **dict(finding.detail),
                    "kind": finding.kind,
                    "stage": finding.stage,
                    "source_statute": finding.source_statute or self.amendment_id,
                }
                for finding in findings
                if finding.role == "observation"
            ),
            process_findings=tuple(
                finding
                for finding in findings
                if finding.role in ("obligation", "violation")
            ),
            canonical_stage_findings=tuple(
                finding
                for finding in findings
                if finding.kind
                == "ELAB.TARGET_VERSION_SELECTOR_LANGUAGE_ADMITTED"
            ),
            withheld_annex_effects=tuple(
                payload for payload in inline_attachment_payloads
                if isinstance(payload, InlineAttachmentPayloadBinding)
            ),
            inline_attachment_payload_refusals=tuple(
                payload for payload in inline_attachment_payloads
                if isinstance(payload, InlineAttachmentPayloadRefusal)
            ),
            sibling_heading_offers=sibling_heading_offers,
        )
