"""Finland amendment source model.

This module is the first IR-frontier boundary for amendment bodies.  It keeps
the parsed XML root as the acquisition witness, but owns the derived body
indexes and payload surfaces so later compiler phases do not independently
walk and reinterpret the same XML tree.
"""

import datetime as dt
import copy
import hashlib
import re
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal

import lxml.etree as etree

from lawvm.core.coverage import CoverageIgnoredUnit, CoverageUnit
from lawvm.core.expression_account import (
    ExpressionAddressRef,
    LanguageTag,
    LegalExpressionRef,
)
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.payload_surface import TargetUnitKind
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.core.source_witness import DigestWitness
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.contracts import WireValue
from lawvm.finland.body_coverage import BodyCoveragePayloadRef, extract_body_coverage
from lawvm.finland.body_pairing import (
    ObservedBodyUnit,
    ObservedBodyInventoryWithWrapperFacts,
    ObservedBodyWrapperFacts,
    _body_with_orphan_subsections_attached,
    build_observed_body_inventory,
    build_observed_body_inventory_with_wrapper_facts,
)
from lawvm.finland.source_structure_artifact import FiSourceStructureArtifactV0
from lawvm.finland.effective_date_authority import (
    FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
    FI_TYPED_ENTRY_INTO_FORCE_STEP,
    FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP,
    EffectiveDateAuthoritySourceBindingError,
    CrossActCommencementChange,
    FixedEntryIntoForceAuthority,
    FixedEntryIntoForceQualification,
    FixedEntryIntoForceQualificationStatus,
    qualify_entry_into_force_authority_with_cross_source_trigger,
    validate_legacy_compatibility_temporal_result,
)
from lawvm.finland.corrigendum import AmendmentSourceCorrectionEvidence
from lawvm.finland.helpers import (
    _fi_label_postprocessor,
    _normalize_source_part_num,
    _normalize_source_section_num,
    _norm_num_token,
    _norm_row_anchor_text,
    canonical_structural_address,
    canonical_structural_label,
)
from lawvm.finland.xml_ir import fi_xml_to_ir_node
from lawvm.finland.language import finland_sid_to_work_ref
from lawvm.finland.source_language import (
    SourceExpressionLanguageWitness,
    source_expression_language_witness,
)
from lawvm.finland.source_normalization_kinds import (
    FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR,
    EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_SPLIT_RULE_ATTR,
    EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR,
)
from lawvm.finland.payload_realization_binding import (
    PayloadRealizationBinding,
    PayloadRealizationBindingStatus,
    PayloadRealizationRelation,
)
from lawvm.finland.johtolause_supplements import (
    supplemented_fi_effect_target_evidence,
)
from lawvm.finland.swedish_source_reference import (
    SwedishSourceReference,
    SwedishSourceReferenceParse,
    parse_swedish_source_references,
)
from lawvm.finland.structural_source import finlex_part_label_from_cross_heading

FI_PAYLOAD_BINDING_CONTAINER_CONTEXT_RULE_ID = (
    "fi.payload_binding.container_context.v1"
)
FI_PAYLOAD_BINDING_UNSCOPED_SCOPE_RULE_ID = (
    "fi.payload_binding.unscoped_scope_reconciled.v1"
)
FI_EFFECT_TARGET_SCOPE_DEDUP_RULE_ID = (
    "fi.effect_target.scope_deduplication.v1"
)
FI_EFFECT_TARGET_SCOPE_DEDUP_PROOF_REF = (
    "fi_effect_target_scoped_canonical_witness"
)
FI_EFFECT_TARGET_RENUMBER_SCOPE_RULE_ID = (
    "fi.effect_target.jolloin_renumber_scope_preservation.v1"
)
FI_EFFECT_TARGET_RENUMBER_SCOPE_PROOF_REF = (
    "fi_jolloin_renumber_scoped_candidates_preserved"
)
EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID = (
    "fi.expression_payload.operation_structure_projection.v1"
)
EXPRESSION_PAYLOAD_SUBSECTION_BOUNDARY_PROJECTION_RULE_ID = (
    "fi.expression_payload.subsection_boundary_projection.v1"
)
EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_PROJECTION_RULE_ID = (
    "fi.expression_payload.nested_numeric_subsection_projection.v1"
)
EXPRESSION_PAYLOAD_UNLABELLED_SUBSECTION_PROJECTION_RULE_ID = (
    "fi.expression_payload.unlabelled_subsection_target_projection.v1"
)
EXPRESSION_PAYLOAD_POSITIONAL_WRAP_UP_PROJECTION_RULE_ID = (
    "fi.expression_payload.positional_wrap_up_projection.v1"
)
EXPRESSION_PAYLOAD_POSITIONAL_STRUCTURAL_RECONCILIATION_RULE_ID = (
    "fi.expression_payload.positional_structural_reconciliation.v1"
)
EXPRESSION_PAYLOAD_TERMINAL_CONTENT_RECONCILIATION_RULE_ID = (
    "fi.expression_payload.terminal_content_reconciliation.v1"
)
EXPRESSION_PAYLOAD_TERMINAL_CONTENT_RECONCILIATION_PROOF_REF = (
    "fi_sv_terminal_content_fragment_reconciled"
)
EXPRESSION_PAYLOAD_TERMINAL_CONTENT_COUNT_PROOF_REF = (
    "fi_operation_terminal_content_count_proved"
)
EXPRESSION_PAYLOAD_SOURCE_STRUCTURE_RECONCILIATION_RULE_ID = (
    "fi.expression_payload.source_structure_reconciliation.v1"
)
EXPRESSION_PAYLOAD_SOURCE_STRUCTURE_RECONCILIATION_PROOF_REF = (
    "fi_sv_source_structure_reconciled"
)
EXPRESSION_PAYLOAD_WHOLE_SECTION_POSITIONAL_PROJECTION_RULE_ID = (
    "fi.expression_payload.whole_section_positional_structure_projection.v1"
)
EXPRESSION_PAYLOAD_TERMINAL_OMISSION_BOUNDARY_RECONCILIATION_PROOF_REF = (
    "fi_sv_terminal_omission_boundary_reconciled"
)
EXPRESSION_PAYLOAD_POSITIONAL_INTRO_CONTENT_RECONCILIATION_PROOF_REF = (
    "fi_sv_positional_intro_content_reconciled"
)
EXPRESSION_PAYLOAD_SECTION_OMISSION_BOUNDARY_RECONCILIATION_PROOF_REF = (
    "fi_sv_section_omission_boundary_reconciled"
)
EXPRESSION_PAYLOAD_LETTERED_TAIL_RECONCILIATION_PROOF_REF = (
    "fi_sv_lettered_tail_subparagraph_reconciled"
)
EXPRESSION_PAYLOAD_LETTERED_TAIL_INTRO_RECONCILIATION_PROOF_REF = (
    "fi_sv_lettered_tail_intro_reconciled"
)
EXPRESSION_PAYLOAD_CONTENT_PARAGRAPH_RECONCILIATION_PROOF_REF = (
    "fi_sv_content_paragraph_reconciled"
)
EXPRESSION_PAYLOAD_POSITIONAL_PARAGRAPH_RECONCILIATION_PROOF_REF = (
    "fi_sv_positional_paragraph_reconciled"
)
EXPRESSION_PAYLOAD_NESTED_NUMERIC_TARGET_RELABEL_PROOF_REF = (
    "fi_expression_payload_nested_numeric_target_relabel.v1"
)
EXPRESSION_PAYLOAD_EFFECT_TARGET_DESCENDANT_SEQUENCE_PROOF_REF = (
    "fi_effect_target_descendant_label_sequence_proved"
)
EXPRESSION_PAYLOAD_EXACT_STRUCTURE_PROJECTION_RULE_ID = (
    "fi.expression_payload.exact_structure_projection.v1"
)
EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR = (
    "lawvm_expression_payload_projection"
)
# A leading-clause operation may explicitly target the cross-heading that
# precedes a body section even when that section is not carried in the
# amendment payload.  This is a source-shape proof, not a generic missing-node
# fallback: the FI and payload trees must each expose one matching candidate.
FI_PRECEDING_CROSS_HEADING_PAYLOAD_RULE_ID = (
    "fi.payload.preceding_cross_heading.v1"
)
FI_PRECEDING_CROSS_HEADING_SECTION_CARRIER_RULE_ID = (
    "fi.payload.preceding_cross_heading.section_heading_carrier.v1"
)


def _expression_payload_projection_attrs(
    attrs: Mapping[str, object],
    *,
    strip_fi_split_witness: bool = False,
) -> dict[str, object]:
    """Attach the one registered paired-expression projection marker.

    Source-normalization witnesses stay on the source plane.  Projection
    carriers use the generic marker consumed by the replay-history validator;
    the selected structural sub-rule remains in ``ExpressionPayloadStructureProjection``
    and its proof references.
    """

    projected = dict(attrs)
    if strip_fi_split_witness:
        projected.pop(FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR, None)
    projected[EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR] = (
        EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID
    )
    return projected


def strip_expression_payload_projection_markers(node: IRNode) -> IRNode:
    """Remove elaboration-only paired-expression markers at publication.

    The marker is a typed proof carrier between source elaboration, apply, and
    timeline export.  It is not legal text-state metadata and must not survive
    into a replay fold, ``ProvisionTimeline``, or materialized user output.
    """

    projected, _changed = _strip_expression_payload_projection_markers(node)
    return projected


def _strip_expression_payload_projection_markers(
    node: IRNode,
) -> tuple[IRNode, bool]:
    """Return a marker-free node and whether its subtree changed.

    Publication runs once per amendment and most state roots contain no
    expression-lane marker at all.  Keep the no-marker path allocation-free:
    the old implementation copied every child tuple and attrs mapping before
    checking whether anything changed.  The explicit change bit mirrors the
    native source-witness projection and rebuilds only paths that actually
    carry the elaboration marker.  No cache or source/state root is retained.
    """

    projected_children: list[IRNode] | None = None
    for index, child in enumerate(node.children):
        projected_child, child_changed = _strip_expression_payload_projection_markers(
            child
        )
        if child_changed:
            if projected_children is None:
                projected_children = list(node.children)
            projected_children[index] = projected_child

    strips_local_marker = (
        EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR in node.attrs
    )
    if not strips_local_marker and projected_children is None:
        return node, False

    if strips_local_marker:
        attrs = dict(node.attrs)
        attrs.pop(EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR, None)
    else:
        attrs = node.attrs
    children = (
        tuple(projected_children)
        if projected_children is not None
        else node.children
    )
    return (
        replace(node, attrs=attrs, children=children),
        True,
    )

if TYPE_CHECKING:
    from lawvm.core.compile_result import StrictProfile
    from lawvm.core.ir import LegalOperation
    from lawvm.core.phase_result import PhaseResult
    from lawvm.core.regex_recognition_coverage import RegexRecognitionCoverage
    from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
    from lawvm.finland.metadata import (
        CommencementExpiryOverride,
        ScopedCommencementOverrides,
        SeparateCommencementLawWitness,
        TemporarySectionExpiryOverride,
    )
    from lawvm.finland.amendment_chapter_precreate import (
        PrecreateApplyChaptersResult,
        PrecreatedChaptersResult,
        SourceChapter,
        SourcePseudoChapter,
    )
    from lawvm.finland.frontend_compile import _AmendmentTreeMetadata, _LegalOperationProduct
    from lawvm.finland.amendment_payload_lookup import InlineAttachmentPayloadBinding, InlineAttachmentPayloadResult
    from lawvm.finland.ops import AmendmentOp, ResolvedOp
    from lawvm.finland.parser_denominator_receiving_check import FinlandParserDenominatorReceivingAgreement
    from lawvm.finland.statute import ReplayState
    from lawvm.finland.uncovered_recovery_context import UncoveredRecoveryContext
    from lawvm.finland.vts import VtsSkippedTarget


@dataclass(frozen=True, slots=True)
class SourceUnitLookup:
    """A normalized source-body lookup key."""

    unit_kind: str
    label: str
    chapter: str | None = None
    part: str | None = None


@dataclass(frozen=True, slots=True)
class SourceBodyUnitQuery:
    """A typed source-body unit query over the observed source inventory."""

    unit_kind: str
    label: str
    chapter: str | None = None
    part: str | None = None


@dataclass(frozen=True, slots=True)
class SourceBodyWrapperScopeQuery:
    """A normalized query for one source XML-wrapper scope fact."""

    target_norm: str
    target_chapter: str | None = None
    target_part: str | None = None


@dataclass(frozen=True, slots=True)
class SourceBodyLookupResult:
    """Typed verdict for a source-body inventory lookup."""

    lookup_status: Literal["unique", "missing", "ambiguous"]
    query: SourceBodyUnitQuery
    candidates: tuple[ObservedBodyUnit, ...]

    @property
    def unique_unit(self) -> ObservedBodyUnit | None:
        if self.lookup_status != "unique":
            return None
        return self.candidates[0]


@dataclass(frozen=True, slots=True)
class SourcePayloadLookupResult:
    """Typed payload lookup verdict for a source-body target."""

    lookup_status: Literal["unique", "missing", "ambiguous"]
    query: SourceBodyUnitQuery
    body_lookup_status: Literal["unique", "missing", "ambiguous"]
    body_candidates: tuple[ObservedBodyUnit, ...]
    payload_basis: Literal[
        "body_inventory",
        "coverage_payload_ref",
        "sectionless_body_root",
        "flat_dotted_body",
        "preceding_cross_heading",
        "none",
    ]
    payload_ir: IRNode | None
    cross_heading_ir: IRNode | None
    payload_binding: PayloadRealizationBinding | None = None


@dataclass(frozen=True, slots=True)
class _PayloadBindingCandidate:
    """One source-reference candidate after typed inventory resolution."""

    reference: SwedishSourceReference
    base_address: LegalAddress
    source_unit: ObservedBodyUnit
    payload_ir: IRNode | None
    cross_heading_ir: IRNode | None


@dataclass(frozen=True, slots=True)
class _PrecedingCrossHeadingCandidate:
    """One uniquely recoverable cross-heading source shape.

    ``container_key`` identifies the immediate XML container (including a
    named ``hcontainer`` wrapper where present).  ``source_address`` is the
    following section's structural address and is evidence for the payload
    alias; it is never used as the FI operation target.
    """

    container_key: tuple[tuple[str, str], ...]
    source_address: LegalAddress
    cross_heading: etree._Element
    following_section_label: str


def _preceding_cross_heading_section_payload(
    *,
    target_label: str,
    cross_heading: IRNode,
) -> IRNode:
    """Build the typed section carrier for a heading-only source shape.

    The cross-heading is the only Swedish body text witnessed by this source
    shape.  The section label and number are taken from the already-resolved FI
    effect target so the carrier supplies no guessed legal scope or prose.  The
    original ``cross_heading`` remains on the lookup result as source evidence;
    this section is merely the payload IR required by the heading-facet apply
    seam.
    """

    heading = IRNode(
        kind=IRNodeKind.HEADING,
        label=cross_heading.label,
        text=cross_heading.text,
        attrs=dict(cross_heading.attrs),
        children=cross_heading.children,
    )
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=target_label,
        attrs={},
        children=(
            IRNode(
                kind=IRNodeKind.NUM,
                label=target_label,
                text=f"{target_label} §",
            ),
            heading,
        ),
    )


@dataclass(frozen=True, slots=True)
class _FIEffectTargetProof:
    """Typed proof that the FI ClauseAST owns one payload lookup target."""

    target_proof_status: Literal["exact", "scope_reconciled", "missing"]
    matched_targets: tuple[LegalAddress, ...] = ()
    body_scope_reconciled: bool = False
    witness_refs: tuple[str, ...] = ()

    @property
    def proved(self) -> bool:
        return self.target_proof_status != "missing"

    @property
    def proof_refs(self) -> tuple[str, ...]:
        base_refs = self.witness_refs or ("fi_clause_ast_target",)
        if self.target_proof_status == "exact":
            return base_refs
        if self.target_proof_status == "scope_reconciled":
            refs = list(base_refs)
            refs.append(
                "fi_clause_ast_target_scope_reconciled"
                if "fi_clause_ast_target" in base_refs
                else "fi_supplemented_target_scope_reconciled"
            )
            if self.body_scope_reconciled:
                refs.append("fi_operation_body_target_scope_reconciled")
            return tuple(refs)
        return ()


@dataclass(frozen=True, slots=True)
class _FIEffectTargetEvidence:
    """One source-owned FI target plus its typed proof references."""

    address: LegalAddress
    proof_refs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _ExpressionSubsectionTargetResolution:
    """One typed subsection target lookup shared by expression projectors.

    The result is source evidence only.  It keeps the expected coordinate and
    the matched ClauseAST targets together so shape-specific projectors cannot
    silently drift into separate LegalAddress lookup rules.
    """

    expected_target: LegalAddress
    matched_targets: tuple[LegalAddress, ...]
    scope_reconciled: bool

    @property
    def unique(self) -> bool:
        return len(self.matched_targets) == 1

    @property
    def residual(self) -> str:
        if self.matched_targets:
            return "FI ClauseAST proves multiple named subsection targets"
        return "FI ClauseAST does not prove one named subsection target"


@dataclass(frozen=True, slots=True)
class ExpressionRowAnchorAlias:
    """One source-proven row-anchor correspondence across paired expressions.

    The alias is a bounded payload-source witness, not a translation table and
    not a legal address.  It is admitted only when the FI and payload-language
    table rows share a unique exact non-anchor signature (or an exact anchor),
    then is consumed solely by the named-row lowering seam.
    """

    operation_anchor: str
    payload_anchor: str
    match_kind: Literal["exact_anchor", "shared_tail_signature"]
    shared_tail_signature: tuple[str, ...] = ()

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "operation_anchor": self.operation_anchor,
            "payload_anchor": self.payload_anchor,
            "match_kind": self.match_kind,
            "shared_tail_signature": list(self.shared_tail_signature),
        }


@dataclass(frozen=True, slots=True)
class ExpressionPayloadStructureProjection:
    """Typed result of pairing payload prose with operation-owned structure.

    The projection is a source/elaboration product, never a second replay
    kernel: FI operation structure supplies the authorized hierarchy and the
    paired body supplies only the Swedish (or other payload-language) text.
    ``unresolved`` keeps a candidate shape visible without changing payload
    state; only ``proved`` carries a projected IR node.
    """

    projection_status: Literal["not_applicable", "proved", "unresolved"]
    projection_rule_id: str = EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID
    payload_ir: IRNode | None = None
    target_subsection: str = ""
    operation_source_address: LegalAddress | None = None
    payload_source_address: LegalAddress | None = None
    proof_refs: tuple[str, ...] = ()
    before_shape: tuple[str, ...] = ()
    after_shape: tuple[str, ...] = ()
    residual: str = ""

    @property
    def status(self) -> str:
        """Compatibility view for consumers predating the namespaced field."""
        return self.projection_status

    @property
    def proved(self) -> bool:
        return self.projection_status == "proved" and self.payload_ir is not None

    def as_detail(self) -> dict[str, WireValue]:
        return {
            "rule_id": self.projection_rule_id,
            "projection_status": self.projection_status,
            "target_subsection": self.target_subsection,
            "operation_source_address": (
                str(self.operation_source_address)
                if self.operation_source_address is not None
                else ""
            ),
            "payload_source_address": (
                str(self.payload_source_address)
                if self.payload_source_address is not None
                else ""
            ),
            "proof_refs": list(self.proof_refs),
            "before_shape": list(self.before_shape),
            "after_shape": list(self.after_shape),
            "residual": self.residual,
            "strict_disposition": (
                "record_exact_typed_structure"
                if self.proved
                else "record_and_require_adjudication"
                if self.projection_status == "unresolved"
                else "record"
            ),
        }


@dataclass(frozen=True, slots=True)
class _LetteredTailProjection:
    """Result of the shared FI/SV lettered-tail shape recognizer.

    The two expression-payload seams differ only in their surrounding
    section/subsection transport.  Their lettered paragraph ownership is one
    source-language construction, so it must have one recognizer and one
    typed projection result rather than two drifting copies.
    """

    projection_status: Literal["not_applicable", "proved", "unresolved"]
    projected_children: tuple[IRNode, ...] = ()
    payload_parent_omission_consumed: bool = False
    intro_preserved: bool = False
    residual: str = ""

    @property
    def status(self) -> Literal["not_applicable", "proved", "unresolved"]:
        """Compatibility view for existing expression-lane callers/tests."""

        return self.projection_status


def _project_lettered_tail_children(
    operation_children: tuple[IRNode, ...],
    payload_children: tuple[IRNode, ...],
    *,
    require_parent_intro: bool,
    require_parent_num: bool,
    allow_payload_parent_omission: bool,
) -> _LetteredTailProjection:
    """Project one FI lettered paragraph tail onto Swedish body children.

    FI supplies paragraph/subparagraph identity and ``NUM`` carriers; the
    paired payload supplies body text.  This helper is deliberately ignorant
    of section targets and omission-boundary transport, which remain owned by
    the two callers.  It therefore cannot resolve a LegalAddress or create a
    sibling outside the already-proved FI child sequence.
    """

    operation_paragraphs = tuple(
        child for child in operation_children if child.kind is IRNodeKind.PARAGRAPH
    )
    payload_paragraphs = tuple(
        child for child in payload_children if child.kind is IRNodeKind.PARAGRAPH
    )
    operation_intros = tuple(
        child for child in operation_children if child.kind is IRNodeKind.INTRO
    )
    payload_intros = tuple(
        child for child in payload_children if child.kind is IRNodeKind.INTRO
    )
    operation_omissions = tuple(
        child for child in operation_children if child.kind is IRNodeKind.OMISSION
    )
    payload_omissions = tuple(
        child for child in payload_children if child.kind is IRNodeKind.OMISSION
    )
    basic_shape = (
        len(operation_intros) == len(payload_intros) == 1
        and len(operation_paragraphs) > len(payload_paragraphs) >= 2
        and len(operation_omissions) == 1
        and operation_children[-1] is operation_omissions[0]
        and len(payload_omissions) <= 1
        and (
            not payload_omissions
            or payload_children[-1] is payload_omissions[0]
        )
        and all(
            child.kind in {IRNodeKind.INTRO, IRNodeKind.PARAGRAPH, IRNodeKind.OMISSION}
            for child in operation_children
        )
        and all(
            child.kind in {IRNodeKind.INTRO, IRNodeKind.PARAGRAPH, IRNodeKind.OMISSION}
            for child in payload_children
        )
        and tuple(str(child.label or "") for child in payload_paragraphs)
        == tuple(
            str(child.label or "")
            for child in operation_paragraphs[: len(payload_paragraphs)]
        )
    )
    if not basic_shape:
        return _LetteredTailProjection(projection_status="not_applicable")

    operation_labels = tuple(
        _norm_num_token(str(child.label or "")) for child in operation_paragraphs
    )
    payload_labels = tuple(
        _norm_num_token(str(child.label or "")) for child in payload_paragraphs
    )
    if (
        len(set(operation_labels)) != len(operation_labels)
        or len(set(payload_labels)) != len(payload_labels)
    ):
        return _LetteredTailProjection(
            projection_status="unresolved",
            residual="lettered paragraph labels are duplicated after normalization",
        )

    parent_operation = operation_paragraphs[len(payload_paragraphs) - 1]
    parent_payload = payload_paragraphs[-1]
    operation_nested = tuple(
        child
        for child in parent_operation.children
        if child.kind is IRNodeKind.SUBPARAGRAPH
    )
    payload_nested = tuple(
        child
        for child in parent_payload.children
        if child.kind is IRNodeKind.SUBPARAGRAPH
    )
    operation_parent_intros = tuple(
        child
        for child in parent_operation.children
        if child.kind is IRNodeKind.INTRO
    )
    payload_parent_intros = tuple(
        child
        for child in parent_payload.children
        if child.kind is IRNodeKind.INTRO
    )
    operation_tail = operation_paragraphs[len(payload_paragraphs) :]
    payload_parent_omissions = tuple(
        child
        for child in parent_payload.children
        if child.kind is IRNodeKind.OMISSION
    )
    operation_parent_nums = tuple(
        child
        for child in parent_operation.children
        if child.kind is IRNodeKind.NUM
    )
    payload_parent_nums = tuple(
        child
        for child in parent_payload.children
        if child.kind is IRNodeKind.NUM
    )
    allowed_parent_kinds = {IRNodeKind.INTRO, IRNodeKind.SUBPARAGRAPH}
    if require_parent_num:
        allowed_parent_kinds.add(IRNodeKind.NUM)
    allowed_payload_parent_kinds = set(allowed_parent_kinds)
    if allow_payload_parent_omission:
        allowed_payload_parent_kinds.add(IRNodeKind.OMISSION)
    if (
        len(payload_nested) != len(operation_nested) + len(operation_tail)
        or len(operation_parent_intros) != len(payload_parent_intros)
        or (require_parent_intro and len(operation_parent_intros) != 1)
        or len(operation_parent_intros) > 1
        or len(payload_parent_intros) > 1
        or len(payload_parent_omissions) > 1
        or (
            payload_parent_omissions
            and (
                not allow_payload_parent_omission
                or parent_payload.children[-1] is not payload_parent_omissions[0]
            )
        )
        or any(child.kind not in allowed_parent_kinds for child in parent_operation.children)
        or any(
            child.kind not in allowed_payload_parent_kinds
            for child in parent_payload.children
        )
        or (
            require_parent_num
            and (
                len(operation_parent_nums) != 1
                or len(payload_parent_nums) != 1
                or _norm_num_token(str(operation_parent_nums[0].label or ""))
                != _norm_num_token(str(payload_parent_nums[0].label or ""))
            )
        )
    ):
        return _LetteredTailProjection(
            projection_status="unresolved",
            residual="lettered parent intro, NUM, or tail is not structurally typed",
        )

    operation_nested_labels = tuple(
        _norm_num_token(str(child.label or "")) for child in operation_nested
    )
    payload_nested_labels = tuple(
        _norm_num_token(str(child.label or "")) for child in payload_nested
    )
    operation_tail_labels = tuple(
        _norm_num_token(str(child.label or "")) for child in operation_tail
    )
    if (
        payload_nested_labels[: len(operation_nested_labels)]
        != operation_nested_labels
        or payload_nested_labels[len(operation_nested_labels) :]
        != operation_tail_labels
        or len(set(operation_nested_labels + operation_tail_labels))
        != len(operation_nested_labels + operation_tail_labels)
    ):
        return _LetteredTailProjection(
            projection_status="unresolved",
            residual="lettered parent nested labels are not aligned",
        )

    def num_content_parts(node: IRNode) -> tuple[IRNode, IRNode] | None:
        nums = tuple(child for child in node.children if child.kind is IRNodeKind.NUM)
        contents = tuple(
            child for child in node.children if child.kind is IRNodeKind.CONTENT
        )
        if (
            len(nums) != 1
            or len(contents) != 1
            or any(
                child.kind not in {IRNodeKind.NUM, IRNodeKind.CONTENT}
                for child in node.children
            )
            or not irnode_to_text(contents[0]).strip()
        ):
            return None
        return nums[0], contents[0]

    projected_nested: dict[str, IRNode] = {}
    for operation_node, payload_node in zip(
        operation_nested,
        payload_nested[: len(operation_nested)],
        strict=True,
    ):
        operation_parts = num_content_parts(operation_node)
        payload_parts = num_content_parts(payload_node)
        if (
            operation_node.kind is not IRNodeKind.SUBPARAGRAPH
            or payload_node.kind is not IRNodeKind.SUBPARAGRAPH
            or operation_parts is None
            or payload_parts is None
            or _norm_num_token(str(operation_node.label or ""))
            != _norm_num_token(str(payload_node.label or ""))
        ):
            return _LetteredTailProjection(
                projection_status="unresolved",
                residual="lettered nested subparagraph is not aligned",
            )
        projected_nested[_norm_num_token(str(operation_node.label or ""))] = IRNode(
            kind=IRNodeKind.SUBPARAGRAPH,
            label=operation_node.label,
            text=operation_node.text,
            attrs=_expression_payload_projection_attrs(operation_node.attrs),
            children=(operation_parts[0], payload_parts[1]),
        )

    projected_parent_children: list[IRNode] = []
    for child in parent_operation.children:
        if child.kind is IRNodeKind.NUM:
            projected_parent_children.append(child)
        elif child.kind is IRNodeKind.INTRO:
            if not payload_parent_intros:
                return _LetteredTailProjection(
                    projection_status="unresolved",
                    residual="lettered parent intro is not retained",
                )
            projected_parent_children.append(
                IRNode(
                    kind=IRNodeKind.INTRO,
                    label=child.label,
                    text=payload_parent_intros[0].text,
                    attrs=_expression_payload_projection_attrs(child.attrs),
                    children=payload_parent_intros[0].children,
                )
            )
        elif child.kind is IRNodeKind.SUBPARAGRAPH:
            nested = projected_nested.get(_norm_num_token(str(child.label or "")))
            if nested is None:
                return _LetteredTailProjection(
                    projection_status="unresolved",
                    residual="lettered operation subparagraph is not retained",
                )
            projected_parent_children.append(nested)
    projected_parent = IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label=parent_operation.label,
        text=parent_operation.text,
        attrs=_expression_payload_projection_attrs(parent_operation.attrs),
        children=tuple(projected_parent_children),
    )

    projected_prefix: dict[str, IRNode] = {}
    for operation_node, payload_node in zip(
        operation_paragraphs[: len(payload_paragraphs)],
        payload_paragraphs,
        strict=True,
    ):
        if operation_node is parent_operation:
            projected_prefix[_norm_num_token(str(operation_node.label or ""))] = (
                projected_parent
            )
            continue
        operation_parts = num_content_parts(operation_node)
        payload_parts = num_content_parts(payload_node)
        if operation_parts is None or payload_parts is None:
            return _LetteredTailProjection(
                projection_status="unresolved",
                residual="lettered item is not a typed NUM/CONTENT carrier",
            )
        projected_prefix[_norm_num_token(str(operation_node.label or ""))] = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label=operation_node.label,
            text=operation_node.text,
            attrs=_expression_payload_projection_attrs(operation_node.attrs),
            children=(operation_parts[0], payload_parts[1]),
        )

    projected_tail: dict[str, IRNode] = {}
    for operation_node, payload_node in zip(
        operation_tail,
        payload_nested[len(operation_nested) :],
        strict=True,
    ):
        operation_parts = num_content_parts(operation_node)
        payload_parts = num_content_parts(payload_node)
        if operation_parts is None or payload_parts is None:
            return _LetteredTailProjection(
                projection_status="unresolved",
                residual="lettered tail item is not a typed NUM/CONTENT carrier",
            )
        projected_tail[_norm_num_token(str(operation_node.label or ""))] = IRNode(
            kind=IRNodeKind.PARAGRAPH,
            label=operation_node.label,
            text=operation_node.text,
            attrs=_expression_payload_projection_attrs(operation_node.attrs),
            children=(operation_parts[0], payload_parts[1]),
        )

    projected_children: list[IRNode] = []
    for operation_child in operation_children:
        if operation_child.kind is IRNodeKind.INTRO:
            projected_children.append(
                IRNode(
                    kind=IRNodeKind.INTRO,
                    label=operation_child.label,
                    text=payload_intros[0].text,
                    attrs=_expression_payload_projection_attrs(operation_child.attrs),
                    children=payload_intros[0].children,
                )
            )
        elif operation_child.kind is IRNodeKind.PARAGRAPH:
            key = _norm_num_token(str(operation_child.label or ""))
            projected = projected_prefix.get(key)
            if projected is None:
                projected = projected_tail.get(key)
            if projected is None:
                return _LetteredTailProjection(
                    projection_status="unresolved",
                    residual="lettered operation paragraph is not retained",
                )
            projected_children.append(projected)
        elif operation_child.kind is IRNodeKind.OMISSION:
            projected_children.append(operation_child)
        else:
            return _LetteredTailProjection(
                projection_status="unresolved",
                residual="lettered subsection contains unsupported child",
            )

    return _LetteredTailProjection(
        projection_status="proved",
        projected_children=tuple(projected_children),
        payload_parent_omission_consumed=bool(payload_parent_omissions),
        intro_preserved=bool(payload_parent_intros),
    )


@dataclass(frozen=True, slots=True)
class SourcePayloadTextLookupResult:
    """Typed text lookup verdict for source payload text consumers."""

    lookup_status: Literal["unique", "missing", "ambiguous"]
    query: SourceBodyUnitQuery
    payload_lookup_status: Literal["unique", "missing", "ambiguous"]
    payload_basis: Literal[
        "body_inventory",
        "coverage_payload_ref",
        "sectionless_body_root",
        "flat_dotted_body",
        "preceding_cross_heading",
        "none",
    ]
    text: str


@dataclass(slots=True)
class _SourcePayloadIrEntry:
    """Lazy converted source payload for one source-body unit id."""

    muutos_tree: etree._Element
    kind: str
    label: str
    el: etree._Element
    expression_payload: bool = False
    # Optional content-addressed identity for the detached payload cache.
    # The key contains no XML object; it is assigned by the deterministic
    # source walk from the artifact digest, expression lane, and stable entry
    # ordinal.  ``None`` keeps callers without source bytes on the incumbent
    # root-local lazy path.
    detached_cache_key: _SourcePayloadIrEntryCacheKey | None = None
    _payload: tuple[IRNode | None, IRNode | None] | None = None

    def resolve(self) -> tuple[IRNode | None, IRNode | None]:
        if self._payload is None:
            if self.detached_cache_key is not None:
                cached = _source_payload_ir_entry_cache.get(self.detached_cache_key)
                if cached is not None:
                    _source_payload_ir_entry_cache.move_to_end(self.detached_cache_key)
                    self._payload = cached
                    return cached
            from lawvm.finland.amendment_payload_lookup import (
                _find_muutos_ir,
                _payload_ir_from_muutos_node,
            )

            if self.kind == "chapter" and (
                _xml_localname(self.el) != "chapter" or _chapter_contains_pseudo_markers(self.el)
            ):
                self._payload = _find_muutos_ir(
                    self.muutos_tree,
                    target_unit_kind=self.kind,
                    target_norm=self.label,
                )
                if self._payload[0] is None and _xml_localname(self.el) == "section":
                    if self.expression_payload:
                        marker_ir, cross_ir = _payload_ir_from_muutos_node(
                            self.el,
                            target_unit_kind="section",
                            target_norm=self.label,
                            preserve_positional_label_witness=True,
                        )
                    else:
                        marker_ir, cross_ir = _payload_ir_from_muutos_node(
                            self.el,
                            target_unit_kind="section",
                            target_norm=self.label,
                        )
                    marker_children = (
                        tuple(
                            child
                            for child in marker_ir.children
                            if child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING}
                        )
                        if marker_ir is not None
                        else ()
                    )
                    if marker_children:
                        self._payload = (
                            IRNode(
                                kind=IRNodeKind.CHAPTER,
                                label=self.label,
                                children=marker_children,
                            ),
                            cross_ir,
                        )
            else:
                if self.expression_payload:
                    self._payload = _payload_ir_from_muutos_node(
                        self.el,
                        target_unit_kind=self.kind,
                        target_norm=self.label,
                        preserve_positional_label_witness=True,
                    )
                else:
                    self._payload = _payload_ir_from_muutos_node(
                        self.el,
                        target_unit_kind=self.kind,
                        target_norm=self.label,
                    )
            if self.expression_payload:
                payload, cross_heading = self._payload
                self._payload = (
                    _mark_expression_payload_positional_witness(payload),
                    _mark_expression_payload_positional_witness(cross_heading),
                )
            if self.detached_cache_key is not None:
                _source_payload_ir_entry_cache[self.detached_cache_key] = self._payload
                _source_payload_ir_entry_cache.move_to_end(self.detached_cache_key)
                while len(_source_payload_ir_entry_cache) > _SOURCE_PAYLOAD_IR_ENTRY_CACHE_MAX:
                    _source_payload_ir_entry_cache.popitem(last=False)
        return self._payload


def _mark_expression_payload_positional_witness(node: IRNode | None) -> IRNode | None:
    """Discriminate paired-expression positional labels from native guesses.

    ``fi_xml_to_ir_node`` uses the same source-order marker for native and
    separately acquired expression bodies.  The marker below is source-plane
    metadata only; replay projection may admit the generic label as a witness
    only when this explicit expression-payload discriminator is present.
    """

    if node is None:
        return None
    return _mark_expression_payload_positional_witness_node(node)


def _mark_expression_payload_positional_witness_node(node: IRNode) -> IRNode:
    marked_children = tuple(
        _mark_expression_payload_positional_witness_node(child)
        for child in node.children
    )
    attrs = dict(node.attrs)
    if "lawvm_source_positional_label" in attrs:
        attrs[EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR] = True
    if attrs == dict(node.attrs) and all(
        child is original
        for child, original in zip(marked_children, node.children, strict=True)
    ):
        return node
    return IRNode(
        kind=node.kind,
        label=node.label,
        text=node.text,
        attrs=attrs,
        children=marked_children,
    )


@dataclass(frozen=True, slots=True)
class SourcePayloadIrIndex:
    """Converted source payloads addressable by current transitional unit ids."""

    observed_entries_by_unit_id: dict[str, _SourcePayloadIrEntry]
    coverage_entries_by_unit_id: dict[str, _SourcePayloadIrEntry]

    def observed_payload(self, unit_id: str) -> tuple[IRNode | None, IRNode | None]:
        entry = self.observed_entries_by_unit_id.get(unit_id)
        return entry.resolve() if entry is not None else (None, None)

    def coverage_payload(self, unit_id: str) -> tuple[IRNode | None, IRNode | None]:
        entry = self.coverage_entries_by_unit_id.get(unit_id)
        return entry.resolve() if entry is not None else (None, None)

    @property
    def observed_by_unit_id(self) -> dict[str, tuple[IRNode | None, IRNode | None]]:
        """Compatibility view for callers that still expect eager payload maps."""
        return {
            unit_id: entry.resolve()
            for unit_id, entry in self.observed_entries_by_unit_id.items()
        }

    @property
    def coverage_by_unit_id(self) -> dict[str, tuple[IRNode | None, IRNode | None]]:
        """Compatibility view for callers that still expect eager payload maps."""
        return {
            unit_id: entry.resolve()
            for unit_id, entry in self.coverage_entries_by_unit_id.items()
        }


@dataclass(frozen=True, slots=True)
class SourceMetadataSurface:
    """Model-owned source metadata facts derived during the XML adapter phase."""

    source_issue_date: dt.date | None
    source_title: str
    effective_date: dt.date | None
    effective_date_step: str
    expiry_date: dt.date | None
    source_language_witness: SourceExpressionLanguageWitness | None
    effective_date_qualification: FixedEntryIntoForceQualification | None = None

    def __post_init__(self) -> None:
        if (
            self.source_language_witness is not None
            and type(self.source_language_witness)
            is not SourceExpressionLanguageWitness
        ):
            raise TypeError(
                "source metadata language witness has the wrong carrier type"
            )
        _validate_effective_date_qualification(
            self.effective_date,
            self.effective_date_step,
            self.effective_date_qualification,
        )


@dataclass(frozen=True, slots=True)
class SourceMetadataSeed:
    """Precomputed non-mutating source metadata facts from amendment selection."""

    source_issue_date: dt.date | None
    source_title: str
    effective_date: dt.date | None
    effective_date_step: str
    effective_date_qualification: FixedEntryIntoForceQualification | None = None
    source_correction_evidence: AmendmentSourceCorrectionEvidence | None = None
    rejected_source_correction_evidence: AmendmentSourceCorrectionEvidence | None = None

    def __post_init__(self) -> None:
        _validate_effective_date_qualification(
            self.effective_date,
            self.effective_date_step,
            self.effective_date_qualification,
        )
        if (
            self.source_correction_evidence is not None
            and type(self.source_correction_evidence)
            is not AmendmentSourceCorrectionEvidence
        ):
            raise TypeError("metadata seed correction evidence must be exact carrier")
        if (
            self.rejected_source_correction_evidence is not None
            and type(self.rejected_source_correction_evidence)
            is not AmendmentSourceCorrectionEvidence
        ):
            raise TypeError(
                "metadata seed rejected correction evidence must be exact carrier"
            )
        if (
            self.source_correction_evidence is not None
            and self.rejected_source_correction_evidence is not None
        ):
            raise ValueError("a source correction cannot be both applied and rejected")


def _validate_effective_date_qualification(
    effective_date: dt.date | None,
    effective_step: str,
    qualification: FixedEntryIntoForceQualification | None,
) -> None:
    if qualification is None:
        if effective_step in {
            FI_TYPED_ENTRY_INTO_FORCE_STEP,
            FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP,
            FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP,
        }:
            raise ValueError("typed effective-date step requires its qualification carrier")
        return
    if type(qualification) is not FixedEntryIntoForceQualification:
        raise TypeError("effective-date qualification must be exact carrier type")
    status = qualification.qualification_status
    if status is FixedEntryIntoForceQualificationStatus.QUALIFIED:
        authority = qualification.authority
        trigger = qualification.cross_source_commencement_trigger
        if authority is not None:
            expected_step = FI_TYPED_ENTRY_INTO_FORCE_STEP
            authority_date = authority.effective_date
        elif trigger is not None:
            expected_step = FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP
            authority_date = trigger.effective_date
        else:
            raise ValueError("qualified effective-date result lost its authority")
        if effective_step != expected_step:
            raise ValueError("qualified effective-date result requires its typed step")
        if effective_date != authority_date:
            raise ValueError("qualified effective-date result disagrees with date")
    elif status is FixedEntryIntoForceQualificationStatus.UNRESOLVED:
        if effective_step != FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP:
            raise ValueError("unresolved effective-date result requires unresolved step")
        if effective_date is not None:
            raise ValueError("unresolved effective-date result cannot carry a date")
    elif status is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_METADATA:
        if effective_step != "metadata" or effective_date is None:
            raise ValueError("metadata-deferred qualification requires metadata date")
    elif (
        status
        is FixedEntryIntoForceQualificationStatus.DEFERRED_TO_LEGACY_COMPATIBILITY
    ):
        validate_legacy_compatibility_temporal_result(
            qualification,
            effective_date=effective_date,
            effective_step=effective_step,
        )
    elif effective_step in {
        FI_TYPED_ENTRY_INTO_FORCE_STEP,
        FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP,
    }:
        raise ValueError("absent qualification cannot carry a typed step")


@dataclass(frozen=True, slots=True)
class SourceBodyInventoryIndex:
    """Normalized indexes over observed source-body units."""

    units_by_lookup_key: dict[
        tuple[str, str, str | None, str | None],
        tuple[ObservedBodyUnit, ...],
    ]
    section_scopes_by_label: dict[str, frozenset[tuple[str | None, str | None]]]
    section_parts_by_label: dict[str, frozenset[str | None]]
    section_chapters_by_label: dict[str, frozenset[str]]
    section_chapters_by_label_part: dict[tuple[str, str | None], frozenset[str]]
    first_section_chapter_by_label: dict[str, str]
    pseudo_chapter_labels: frozenset[str]
    real_chapter_labels: frozenset[str]


@dataclass(frozen=True, slots=True)
class SourceBodySectionWrapperIndex:
    """XML-wrapper section scope facts owned by the source-model adapter."""

    section_scopes_by_label: dict[str, frozenset[tuple[str | None, str | None]]]
    section_parts_by_label: dict[str, frozenset[str | None]]
    section_chapters_by_label: dict[str, frozenset[str]]
    section_chapters_by_label_part: dict[tuple[str, str | None], frozenset[str]]


@dataclass(frozen=True, slots=True)
class _SourceMetadataSurfaceCacheKey:
    """Content/source identity for one unseeded metadata surface."""

    source_ref: str
    source_sha256: str


@dataclass(frozen=True, slots=True)
class _SourcePayloadIrEntryCacheKey:
    """Content identity for one detached payload IR entry.

    The ordinal is the deterministic source-walk position within one exact
    artifact/language lane.  Keeping it in a named carrier makes the cache
    identity explicit without treating field order as semantic authority.
    """

    source_sha256: str
    expression_payload: bool
    entry_ordinal: int


# The wrapper index is a detached source-stage projection: its values contain
# only normalized labels and immutable sets, never an XML element or parsed
# root.  A replay can construct several source models for the same corrected
# artifact (notably cited-version scope queries), so reuse the projection by
# intrinsic content identity.  This cache is deliberately bounded and is
# cleared at the FI replay boundary; it is not a process-lifetime source-root
# cache.
_SOURCE_BODY_WRAPPER_INDEX_CACHE_MAX = 256
_source_body_wrapper_index_cache: OrderedDict[
    str,
    SourceBodySectionWrapperIndex,
] = OrderedDict()
# The inventory and its normalized lookup index are root-free typed facts.  A
# replay can construct several source models for the same corrected artifact
# while lifting cited-version scopes; retain these facts by the exact payload
# content digest so the XML walk and index construction happen once.  The
# cache is bounded and belongs to the detached replay lifetime; it is never a
# process-lifetime source-root cache.
_SOURCE_BODY_INVENTORY_CACHE_MAX = 256
_source_body_inventory_cache: OrderedDict[
    str,
    ObservedBodyInventoryWithWrapperFacts,
] = OrderedDict()
# Cited-scope wrapper queries need structural ancestry but not section prose.
# Keep this narrower layer separately from the payload inventory so the query
# path can avoid materializing full section text while the ordinary source
# model retains its existing text witness cache.
_SOURCE_BODY_STRUCTURE_CACHE_MAX = 256
_source_body_structure_cache: OrderedDict[
    str,
    FiSourceStructureArtifactV0,
] = OrderedDict()
_source_body_inventory_index_cache: OrderedDict[
    str,
    SourceBodyInventoryIndex,
] = OrderedDict()
_SOURCE_METADATA_SURFACE_CACHE_MAX = 256
# Metadata surfaces are immutable, root-free carriers.  Their cache therefore
# follows the detached projection lifetime rather than the per-amendment XML
# root lifetime below; the replay boundary still clears it explicitly.
_source_metadata_surface_cache: OrderedDict[
    _SourceMetadataSurfaceCacheKey,
    "SourceMetadataSurface",
] = OrderedDict()
# Resolved payload IR is immutable and detached from lxml roots, so repeated
# source models for the same exact artifact can share it safely.  The cache is
# still replay-local (cleared below) and bounded because a single large replay
# may touch many distinct source artifacts.
_SOURCE_PAYLOAD_IR_ENTRY_CACHE_MAX = 4096
_source_payload_ir_entry_cache: OrderedDict[
    _SourcePayloadIrEntryCacheKey,
    tuple[IRNode | None, IRNode | None],
] = OrderedDict()
_SOURCE_PAYLOAD_IR_DIGEST_SEEN_MAX = 4096
_source_payload_ir_digest_seen: OrderedDict[tuple[str, bool], int] = OrderedDict()


def clear_source_model_caches() -> None:
    """Release detached source projections at the replay lifecycle boundary."""

    clear_source_model_root_caches()
    clear_source_model_detached_caches()


def clear_source_model_root_caches() -> None:
    """Release projections whose values or keys belong to one source root."""

    _source_body_wrapper_index_cache.clear()


def clear_source_model_detached_caches() -> None:
    """Release bounded root-free payload projections at the replay boundary."""

    _source_metadata_surface_cache.clear()
    _source_payload_ir_entry_cache.clear()
    _source_payload_ir_digest_seen.clear()
    _source_body_inventory_cache.clear()
    _source_body_structure_cache.clear()
    _source_body_inventory_index_cache.clear()


def _wrapper_index_from_facts(
    facts: ObservedBodyWrapperFacts,
) -> SourceBodySectionWrapperIndex:
    """Adapt the body-pairing walk's wrapper facts to the source-model waist."""
    return SourceBodySectionWrapperIndex(
        section_scopes_by_label=facts.section_scopes_by_label,
        section_parts_by_label=facts.section_parts_by_label,
        section_chapters_by_label=facts.section_chapters_by_label,
        section_chapters_by_label_part=facts.section_chapters_by_label_part,
    )


def _xml_localname(el: etree._Element) -> str:
    tag = el.tag
    if isinstance(tag, str):
        return tag.rsplit("}", 1)[-1]
    return ""


def _xml_num_text(el: etree._Element) -> str | None:
    num_el = el.find("{*}num")
    if num_el is None:
        num_el = el.find("num")
    if num_el is None or not num_el.text:
        return None
    return num_el.text.strip()


def _source_body_root(muutos_tree: etree._Element) -> etree._Element | None:
    """Return the source body without widening the XML search surface."""

    if _xml_localname(muutos_tree) == "body":
        return muutos_tree
    body = muutos_tree.find(".//{*}body")
    if body is not None:
        return body
    return muutos_tree.find(".//body")


def _preceding_cross_heading_candidates(
    muutos_tree: etree._Element,
) -> tuple[_PrecedingCrossHeadingCandidate, ...]:
    """Find named, source-shaped preceding cross-heading candidates.

    A candidate is deliberately narrow. A container with one cross-heading
    may place it before a later section; a container with several headings is
    eligible only when exactly one lies before the first direct section. No
    text, ordinal, or sibling from another container fills the gap.
    """

    body = _source_body_root(muutos_tree)
    if body is None:
        return ()

    candidates: list[_PrecedingCrossHeadingCandidate] = []

    def walk(
        parent: etree._Element,
        structural_path: tuple[tuple[str, str], ...],
    ) -> None:
        direct_children = tuple(parent)
        cross_heading_indices = tuple(
            index
            for index, child in enumerate(direct_children)
            if _xml_localname(child) == "crossHeading"
        )
        section_children = tuple(
            (index, child, _normalize_source_section_num(_xml_num_text(child) or ""))
            for index, child in enumerate(direct_children)
            if (
                _xml_localname(child) == "section"
                and _xml_num_text(child)
                and not _norm_num_token(_xml_num_text(child) or "").endswith(
                    ("luku", "kap")
                )
                and _normalize_source_section_num(_xml_num_text(child) or "")
            )
        )
        if cross_heading_indices and section_children:
            if len(cross_heading_indices) == 1:
                selected_indices = cross_heading_indices
            else:
                first_section_index = min(
                    index for index, _child, _label in section_children
                )
                selected_indices = tuple(
                    index
                    for index in cross_heading_indices
                    if index < first_section_index
                )
            if len(selected_indices) == 1:
                selected_index = selected_indices[0]
                following = tuple(
                    (index, child, label)
                    for index, child, label in section_children
                    if index > selected_index
                )
                if following:
                    _following_index, _following_section, following_label = following[0]
                    container_key = structural_path
                    if _xml_localname(parent) == "hcontainer":
                        container_key = (
                            *structural_path,
                            ("hcontainer", parent.get("name") or ""),
                        )
                    candidates.append(
                        _PrecedingCrossHeadingCandidate(
                            container_key=container_key,
                            source_address=LegalAddress(
                                path=(*structural_path, ("section", following_label))
                            ),
                            cross_heading=direct_children[selected_index],
                            following_section_label=following_label,
                        )
                    )

        for child in direct_children:
            kind = _xml_localname(child)
            child_path = structural_path
            if kind == "part":
                part_label = _normalize_source_part_num(_xml_num_text(child) or "")
                if part_label:
                    child_path = (*structural_path, ("part", part_label))
            elif kind == "chapter":
                chapter_label = canonical_structural_label(
                    "chapter", _norm_num_token(_xml_num_text(child) or "")
                )
                if chapter_label:
                    child_path = (*structural_path, ("chapter", chapter_label))
            walk(child, child_path)

    walk(body, ())
    return tuple(candidates)


def _is_pseudo_chapter_marker(el: etree._Element) -> bool:
    """Return true for section-shaped source markers such as ``16 b luku``."""
    return _xml_localname(el) == "section" and bool(
        _norm_num_token(_xml_num_text(el) or "").endswith(("luku", "kap"))
    )


def _chapter_contains_pseudo_markers(el: etree._Element) -> bool:
    return any(_is_pseudo_chapter_marker(child) for child in el)


def _source_body_inventory_index(
    inventory: tuple[ObservedBodyUnit, ...],
) -> SourceBodyInventoryIndex:
    """Build normalized lookup indexes without collapsing ambiguous units."""
    by_key_lists: dict[
        tuple[str, str, str | None, str | None],
        list[ObservedBodyUnit],
    ] = {}
    scope_sets: dict[str, set[tuple[str | None, str | None]]] = {}
    part_sets: dict[str, set[str | None]] = {}
    chapter_sets: dict[str, set[str]] = {}
    chapter_sets_by_part: dict[tuple[str, str | None], set[str]] = {}
    first_chapter: dict[str, str] = {}
    pseudo_chapters: set[str] = set()
    real_chapters: set[str] = set()

    for unit in inventory:
        kind = str(unit.kind or "")
        label = _norm_num_token(unit.label)
        chapter = (
            canonical_structural_label("chapter", unit.chapter_label)
            if unit.chapter_label
            else None
        )
        part = _norm_num_token(unit.part_label) if unit.part_label else None
        keys = {
            (kind, label, None, None),
            (kind, label, chapter, None),
            (kind, label, None, part),
            (kind, label, chapter, part),
        }
        for key in keys:
            by_key_lists.setdefault(key, []).append(unit)

        if kind == "section":
            scope_sets.setdefault(label, set()).add((part, chapter))
            part_sets.setdefault(label, set()).add(part)
            if chapter is not None:
                chapter_sets.setdefault(label, set()).add(chapter)
                chapter_sets_by_part.setdefault((label, part), set()).add(chapter)
            if chapter is not None and label not in first_chapter:
                first_chapter[label] = unit.chapter_label
        elif kind == "chapter":
            if unit.source_tag == "section":
                pseudo_chapters.add(label)
            elif unit.source_tag == "chapter":
                real_chapters.add(label)

    return SourceBodyInventoryIndex(
        units_by_lookup_key={key: tuple(units) for key, units in by_key_lists.items()},
        section_scopes_by_label={
            label: frozenset(scopes) for label, scopes in scope_sets.items()
        },
        section_parts_by_label={
            label: frozenset(parts) for label, parts in part_sets.items()
        },
        section_chapters_by_label={
            label: frozenset(chapters) for label, chapters in chapter_sets.items()
        },
        section_chapters_by_label_part={
            key: frozenset(chapters)
            for key, chapters in chapter_sets_by_part.items()
        },
        first_section_chapter_by_label=first_chapter,
        pseudo_chapter_labels=frozenset(pseudo_chapters),
        real_chapter_labels=frozenset(real_chapters),
    )


def _source_body_section_wrapper_index(
    muutos_tree: etree._Element,
) -> SourceBodySectionWrapperIndex:
    """Build source-body section scope facts from XML wrapper ancestry once.

    The old implementation selected every section with XPath and then walked
    its ancestors separately to recover the nearest ``part`` and ``chapter``.
    That repeats the same XML edges for deeply nested amendment bodies.  A
    single structural walk carries those two nearest-wrapper facts downward;
    the emitted sets are intentionally identical, including malformed wrapper
    numbers (the nearest malformed wrapper owns ``None`` rather than silently
    falling back to an outer wrapper).
    """
    body = muutos_tree if _xml_localname(muutos_tree) == "body" else muutos_tree.find(".//{*}body")
    if body is None:
        body = muutos_tree.find(".//body")
    if body is None:
        return SourceBodySectionWrapperIndex(
            section_scopes_by_label={},
            section_parts_by_label={},
            section_chapters_by_label={},
            section_chapters_by_label_part={},
        )

    scope_sets: dict[str, set[tuple[str | None, str | None]]] = {}
    part_sets: dict[str, set[str | None]] = {}
    chapter_sets: dict[str, set[str]] = {}
    chapter_sets_by_part: dict[tuple[str, str | None], set[str]] = {}
    def _walk(
        parent: etree._Element,
        nearest_part: str | None,
        nearest_chapter: str | None,
    ) -> None:
        for child in parent:
            kind = _xml_localname(child)
            part = nearest_part
            chapter = nearest_chapter
            if kind == "part":
                raw_part = _xml_num_text(child)
                # A malformed nearest wrapper deliberately shadows an outer
                # valid wrapper, matching the former parent walk's fail-closed
                # return on the first ``part`` ancestor.
                part = (
                    _normalize_source_part_num(raw_part) or None
                    if raw_part
                    else None
                )
            elif kind == "chapter":
                raw_chapter = _xml_num_text(child)
                chapter = (
                    canonical_structural_label("chapter", raw_chapter) or None
                    if raw_chapter
                    else None
                )
            if kind == "section":
                raw_num = _xml_num_text(child)
                section_label = (
                    _normalize_source_section_num(raw_num) if raw_num else ""
                )
                if section_label:
                    scope_sets.setdefault(section_label, set()).add((part, chapter))
                    part_sets.setdefault(section_label, set()).add(part)
                    if chapter is not None:
                        chapter_sets.setdefault(section_label, set()).add(chapter)
                        chapter_sets_by_part.setdefault(
                            (section_label, part), set()
                        ).add(chapter)
            _walk(child, part, chapter)

    _walk(body, None, None)

    return SourceBodySectionWrapperIndex(
        section_scopes_by_label={
            label: frozenset(scopes) for label, scopes in scope_sets.items()
        },
        section_parts_by_label={
            label: frozenset(parts) for label, parts in part_sets.items()
        },
        section_chapters_by_label={
            label: frozenset(chapters) for label, chapters in chapter_sets.items()
        },
        section_chapters_by_label_part={
            key: frozenset(chapters)
            for key, chapters in chapter_sets_by_part.items()
        },
    )


def _source_payload_ir_index(
    muutos_tree: etree._Element,
    *,
    expression_payload: bool = False,
    detached_cache_prefix: tuple[str, bool] | None = None,
    body_view: etree._Element | None = None,
) -> SourcePayloadIrIndex:
    """Return converted payload IR keyed by observed and coverage unit ids."""
    if body_view is not None:
        body = body_view
    else:
        body = (
            muutos_tree
            if _xml_localname(muutos_tree) == "body"
            else muutos_tree.find(".//{*}body")
        )
        if body is None:
            body = muutos_tree.find(".//body")
    if body is None:
        return SourcePayloadIrIndex(observed_entries_by_unit_id={}, coverage_entries_by_unit_id={})
    if body_view is None:
        body = _body_with_orphan_subsections_attached(body)
    observed_payloads: dict[str, _SourcePayloadIrEntry] = {}
    coverage_payloads: dict[str, _SourcePayloadIrEntry] = {}
    seen_observed_ids: set[str] = set()
    seen_coverage_ids: set[str] = set()
    next_detached_entry_ordinal = 0

    def next_observed_id(kind: str, label: str, chapter_label: str) -> str:
        base_id = f"{kind}:{chapter_label}/{label}" if chapter_label else f"{kind}:{label}"
        unit_id = base_id
        counter = 1
        while unit_id in seen_observed_ids:
            unit_id = f"{base_id}#{counter}"
            counter += 1
        seen_observed_ids.add(unit_id)
        return unit_id

    def next_coverage_id(kind: str, label: str, chapter_label: str | None) -> str:
        base_id = f"{kind}_{label}"
        if chapter_label:
            base_id = f"{kind}_{chapter_label}_{label}"
        unit_id = base_id
        counter = 1
        while unit_id in seen_coverage_ids:
            unit_id = f"{base_id}_{counter}"
            counter += 1
        seen_coverage_ids.add(unit_id)
        return unit_id

    def append_payload(
        kind: str,
        label: str,
        chapter_label: str,
        el: etree._Element,
        *,
        include_observed: bool = True,
        include_coverage: bool = True,
    ) -> None:
        nonlocal next_detached_entry_ordinal
        detached_cache_key = (
            _SourcePayloadIrEntryCacheKey(
                source_sha256=detached_cache_prefix[0],
                expression_payload=detached_cache_prefix[1],
                entry_ordinal=next_detached_entry_ordinal,
            )
            if detached_cache_prefix is not None
            else None
        )
        next_detached_entry_ordinal += 1
        payload = _SourcePayloadIrEntry(
            muutos_tree=muutos_tree,
            kind=kind,
            label=label,
            el=el,
            expression_payload=expression_payload,
            detached_cache_key=detached_cache_key,
        )
        if include_observed:
            observed_payloads[next_observed_id(kind, label, chapter_label)] = payload
        if include_coverage:
            coverage_payloads[next_coverage_id(kind, label, chapter_label or None)] = payload

    def walk_children(parent: etree._Element, active_chapter: str = "") -> None:
        current_chapter = active_chapter
        for child in parent:
            kind = _xml_localname(child)
            if kind == "crossHeading":
                part_label = finlex_part_label_from_cross_heading(child)
                if part_label:
                    append_payload(
                        "part",
                        part_label,
                        "",
                        child,
                        include_coverage=False,
                    )
                    current_chapter = ""
                    continue
            if kind == "part":
                raw_num = _xml_num_text(child)
                if raw_num:
                    part_label = _normalize_source_part_num(raw_num)
                    if part_label:
                        append_payload("part", part_label, "", child, include_coverage=False)
                        walk_children(child, active_chapter="")
                        current_chapter = active_chapter
                        continue
            if kind == "chapter":
                raw_num = _xml_num_text(child)
                if raw_num:
                    chapter_label = canonical_structural_label(
                        "chapter", _norm_num_token(raw_num)
                    )
                    if chapter_label:
                        append_payload("chapter", chapter_label, "", child)
                        walk_children(child, chapter_label)
                        current_chapter = active_chapter
                        continue
            if kind == "section":
                raw_num = _xml_num_text(child)
                if raw_num:
                    if _norm_num_token(raw_num).endswith(("luku", "kap")):
                        pseudo_chapter = canonical_structural_label(
                            "chapter", _norm_num_token(raw_num)
                        )
                        if pseudo_chapter:
                            append_payload("chapter", pseudo_chapter, "", child)
                            walk_children(child, pseudo_chapter)
                            current_chapter = pseudo_chapter
                            continue
                    section_label = _normalize_source_section_num(raw_num)
                    if section_label:
                        append_payload("section", section_label, current_chapter, child)
                        walk_children(child, current_chapter)
                        continue
            if kind == "article":
                raw_num = _xml_num_text(child)
                if raw_num:
                    article_label = _norm_num_token(raw_num)
                    if article_label:
                        append_payload(
                            "article",
                            article_label,
                            current_chapter,
                            child,
                            include_observed=False,
                        )
            walk_children(child, current_chapter)

    walk_children(body)
    return SourcePayloadIrIndex(
        observed_entries_by_unit_id=observed_payloads,
        coverage_entries_by_unit_id=coverage_payloads,
    )


def content_digest_witness(source_bytes: bytes) -> DigestWitness:
    """Return the content-addressed sha256 ``DigestWitness`` for source bytes.

    The digest is computed from the actual artifact bytes — never from a name,
    id, or locator — so two acquisitions agree iff their bytes agree.
    """
    if not isinstance(source_bytes, bytes | bytearray):
        raise TypeError(
            "content_digest_witness requires source bytes, "
            f"got {type(source_bytes).__name__}"
        )
    digest = hashlib.sha256(bytes(source_bytes)).hexdigest()
    if not digest:  # pragma: no cover - hashlib always yields a hex digest
        raise ValueError("content digest could not be computed for source bytes")
    return DigestWitness(digest_algorithm="sha256", digest=digest)


@dataclass(slots=True)
class AmendmentSourceModel:
    """Cached read-only projections over one Finland amendment source tree.

    ``source_digest`` is the intrinsic content identity of ``source_bytes``
    (sha256 of the actual artifact bytes, never derived from ``source_ref`` or
    any name/id). It is bound at construction and is present whenever the carried
    bytes are present, so downstream witnesses can prove identity from a content
    hash rather than reconstructing it from a name.

    ``pre_correction_digest`` is the content digest of the bytes *before*
    ``_apply_source_corrections`` ran, set only when a correction actually
    changed the bytes. Together with ``source_digest`` it forms a pre/post pair
    so that a source correction is itself witnessed.
    """

    muutos_tree: etree._Element
    source_ref: str = ""
    source_bytes: bytes | None = None
    source_digest: DigestWitness | None = None
    pre_correction_digest: DigestWitness | None = None
    metadata_seed: SourceMetadataSeed | None = None
    # Optional parallel-expression body.  ``muutos_tree`` remains the
    # operation/metadata witness (Finnish in the FI-SV lane); payload-facing
    # indexes and compiler projections read this separate body tree.
    payload_tree: etree._Element | None = None
    payload_source_bytes: bytes | None = None
    # The payload language is explicit evidence at the paired-expression
    # seam.  It is not inferred from a lane name and is never used to alter
    # Finnish effect semantics.
    payload_language: LanguageTag | None = None
    payload_source_digest: DigestWitness | None = None
    payload_pre_correction_digest: DigestWitness | None = None
    _expression_row_anchor_alias_cache: dict[
        SourceUnitLookup, tuple[ExpressionRowAnchorAlias, ...]
    ] = field(default_factory=dict, init=False, repr=False)
    _payload_binding_cache: dict[SourceUnitLookup, PayloadRealizationBinding] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _swedish_source_reference_parse_cache: SwedishSourceReferenceParse | None = field(
        default=None,
        init=False,
        repr=False,
    )
    # The paired payload tree is owned by this one source model. Keep the
    # parser-facing clause beside the recognizer cache so repeated
    # binding/evidence probes do not rescan the same lxml root. This is a
    # per-amendment cache only; it carries no replay authority and cannot
    # retain source roots across the replay cache boundary.
    _payload_johtolause_cache: str | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _swedish_payload_binding_candidates_cache: tuple[
        _PayloadBindingCandidate, ...
    ] | None = field(default=None, init=False, repr=False)
    _fi_effect_targets_cache: tuple[LegalAddress, ...] | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _fi_effect_target_evidence_cache: tuple[_FIEffectTargetEvidence, ...] | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _body_lookup_cache: dict[SourceBodyUnitQuery, SourceBodyLookupResult] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _body_section_scope_cache: dict[
        SourceBodyUnitQuery,
        tuple[str | None, str | None] | None,
    ] = field(default_factory=dict, init=False, repr=False)
    _body_section_wrapper_scope_cache: dict[
        SourceBodyWrapperScopeQuery,
        tuple[str | None, str | None] | None,
    ] = field(default_factory=dict, init=False, repr=False)
    _body_real_chapter_section_labels_cache: dict[str, tuple[str, ...]] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _payload_body_with_orphans_cache: etree._Element | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _payload_body_with_orphans_initialized: bool = field(
        default=False,
        init=False,
        repr=False,
    )
    _scoped_commencement_cache: tuple[str, "ScopedCommencementOverrides"] | None = field(
        default=None, init=False, repr=False,
    )
    _scoped_commencement_payload_tree: etree._Element | None = field(
        default=None, init=False, repr=False,
    )

    def __post_init__(self) -> None:
        # Intrinsic content identity: present whenever bytes are present.
        # content_digest_witness fails loud if a digest cannot be computed.
        if self.source_bytes is not None and self.source_digest is None:
            self.source_digest = content_digest_witness(self.source_bytes)
        if (
            self.payload_source_bytes is not None
            and self.payload_source_digest is None
        ):
            self.payload_source_digest = content_digest_witness(
                self.payload_source_bytes
            )
        if self.payload_tree is not None and self.payload_language is None:
            raise ValueError("payload_tree requires an explicit payload_language")
        if self.payload_tree is None and self.payload_language is not None:
            raise ValueError("payload_language requires a payload_tree")
    _observed_body_inventory: tuple[ObservedBodyUnit, ...] | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _operation_body_inventory: tuple[ObservedBodyUnit, ...] | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _body_inventory_index_cache: SourceBodyInventoryIndex | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _body_section_wrapper_index_cache: SourceBodySectionWrapperIndex | None = field(
        default=None,
        init=False,
        repr=False,
    )
    # The operation expression is a separate structural witness in a paired
    # lane.  Keep its wrapper index distinct from the payload-language index:
    # Swedish text may flatten or editorially reshape a body while Finnish
    # operation structure still owns the chapter/part containment used for
    # target binding.
    _operation_body_section_wrapper_index_cache: SourceBodySectionWrapperIndex | None = field(
        default=None,
        init=False,
        repr=False,
    )
    # Row-anchor reconciliation repeatedly resolves operation-language
    # sections by label and structural scope.  Index the immutable source
    # elements once per source model so the lookup remains exact without an
    # O(number-of-sections) XML walk for every alias probe.  The elements are
    # already owned by this model; the cache adds no process-wide root
    # retention and carries no replay authority.
    _operation_section_index_cache: dict[
        SourceUnitLookup, tuple[etree._Element, ...]
    ] | None = field(default=None, init=False, repr=False)
    _coverage_units: tuple[CoverageUnit, ...] | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _coverage_ignored_units: tuple[CoverageIgnoredUnit, ...] | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _coverage_units_by_payload_ref_id_cache: dict[str, tuple[CoverageUnit, ...]] | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _source_payload_ir_index_cache: SourcePayloadIrIndex | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _payload_body_with_orphans_cache: etree._Element | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _payload_body_with_orphans_initialized: bool = field(
        default=False,
        init=False,
        repr=False,
    )
    _payload_ir_cache: dict[SourceUnitLookup, SourcePayloadLookupResult] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _preceding_cross_heading_payload_cache: dict[
        SourceUnitLookup, SourcePayloadLookupResult
    ] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    # Sectionless-root recovery is a distinct source shape, not ordinary body
    # inventory membership. Keep its cache separate so a successful recovery
    # can never make ``lookup_payload_ir`` report a structural body node that
    # the source did not contain.
    _sectionless_body_payload_ir_cache: dict[
        SourceUnitLookup, SourcePayloadLookupResult
    ] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _section_payload_text_cache: dict[SourceUnitLookup, SourcePayloadTextLookupResult] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _source_chapters_cache: tuple["SourceChapter", ...] | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _source_pseudo_chapters_cache: tuple["SourcePseudoChapter", ...] | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _amendment_metadata_cache: dict[str, "_AmendmentTreeMetadata"] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _metadata_surface_cache: SourceMetadataSurface | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _text_cache: str | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _preamble_text_cache: str | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _text_lower_cache: str | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _source_xml_bytes_cache: bytes | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _operative_body_repeal_candidate_cache: str | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _has_body_cache: bool | None = field(
        default=None,
        init=False,
        repr=False,
    )
    _has_eid_free_body_sections_cache: bool | None = field(
        default=None,
        init=False,
        repr=False,
    )

    @classmethod
    def from_tree(
        cls,
        muutos_tree: etree._Element,
        *,
        source_ref: str = "",
        source_bytes: bytes | None = None,
        pre_correction_bytes: bytes | None = None,
        metadata_seed: SourceMetadataSeed | None = None,
        payload_tree: etree._Element | None = None,
        payload_source_bytes: bytes | None = None,
        payload_language: LanguageTag | None = None,
        payload_pre_correction_bytes: bytes | None = None,
    ) -> "AmendmentSourceModel":
        """Build a source model and bind intrinsic content digests.

        ``source_bytes`` are the post-correction artifact bytes; their sha256
        becomes ``source_digest``. ``pre_correction_bytes`` are the bytes as
        acquired *before* ``_apply_source_corrections``; when they differ from
        ``source_bytes`` their digest is bound as ``pre_correction_digest`` so a
        correction is witnessed as a content change, not just a name.
        """
        pre_correction_digest: DigestWitness | None = None
        if (
            pre_correction_bytes is not None
            and source_bytes is not None
            and pre_correction_bytes != source_bytes
        ):
            pre_correction_digest = content_digest_witness(pre_correction_bytes)
        payload_pre_correction_digest: DigestWitness | None = None
        if (
            payload_pre_correction_bytes is not None
            and payload_source_bytes is not None
            and payload_pre_correction_bytes != payload_source_bytes
        ):
            payload_pre_correction_digest = content_digest_witness(
                payload_pre_correction_bytes
            )
        return cls(
            muutos_tree=muutos_tree,
            source_ref=source_ref,
            source_bytes=source_bytes,
            pre_correction_digest=pre_correction_digest,
            metadata_seed=metadata_seed,
            payload_tree=payload_tree,
            payload_source_bytes=payload_source_bytes,
            payload_language=payload_language,
            payload_pre_correction_digest=payload_pre_correction_digest,
        )

    @property
    def _payload_muutos_tree(self) -> etree._Element:
        """Return the body-bearing expression tree owned by this model."""
        if self.payload_tree is not None:
            return self.payload_tree
        reading = self.scoped_commencement_effective_overrides(self.source_ref)
        unit = reading.source_unit
        if reading.refusals or unit is None or unit.payload_section is None:
            return self.muutos_tree
        if self._scoped_commencement_payload_tree is None:
            detached = copy.deepcopy(self.muutos_tree)
            matched = detached.findall(unit.source_locator)
            if len(matched) != 1:
                raise RuntimeError("FI_SCOPED_COMMENCEMENT_PAYLOAD_SOURCE_CHANGED")
            trailer = matched[0]
            parent = trailer.getparent()
            if parent is None:
                raise RuntimeError("FI_SCOPED_COMMENCEMENT_PAYLOAD_SOURCE_CHANGED")
            parent.remove(trailer)
            self._scoped_commencement_payload_tree = detached
        return self._scoped_commencement_payload_tree

    def _payload_body_with_orphans(self) -> etree._Element | None:
        """Return the model-local read-only body view used by payload indexes.

        Orphan-subsection attachment is a structural source projection, not a
        legal-state mutation.  Keep its (possibly detached) result on this
        source model so inventory, wrapper facts, and payload IR all consume
        the same view.  The cache is deliberately model-local: it cannot keep
        a source root alive after the model itself is released and it never
        becomes a shared replay authority.
        """
        if not self._payload_body_with_orphans_initialized:
            payload_tree = self._payload_muutos_tree
            body = (
                payload_tree
                if _xml_localname(payload_tree) == "body"
                else payload_tree.find(".//{*}body")
            )
            self._payload_body_with_orphans_cache = (
                _body_with_orphan_subsections_attached(body)
                if body is not None
                else None
            )
            self._payload_body_with_orphans_initialized = True
        return self._payload_body_with_orphans_cache

    def _body_inventory_content_digest(self) -> str | None:
        """Return the exact digest for the tree owned by body indexes."""

        if self.payload_tree is not None:
            return (
                self.payload_source_digest.digest
                if self.payload_source_digest is not None
                else None
            )
        return self.source_digest.digest if self.source_digest is not None else None

    def _cached_body_inventory(
        self,
    ) -> ObservedBodyInventoryWithWrapperFacts:
        """Return the model's root-free body inventory and wrapper facts.

        The detached cache is keyed by the payload tree's content digest, not
        by an XML object or source reference.  ``ObservedBodyUnit`` and the
        wrapper facts contain only normalized strings, tuples, and frozensets;
        they therefore remain valid when a later source model owns a distinct
        parsed root for the same bytes.  Models without bytes retain the
        incumbent root-local path and cannot enter this cache.
        """

        digest = self._body_inventory_content_digest()
        if digest is not None:
            cached = _source_body_inventory_cache.get(digest)
            if cached is not None:
                _source_body_inventory_cache.move_to_end(digest)
                self._observed_body_inventory = cached.inventory
                return cached

        combined = build_observed_body_inventory_with_wrapper_facts(
            self._payload_muutos_tree,
            include_non_section_source_text=False,
            _body_view=self._payload_body_with_orphans(),
        )
        self._observed_body_inventory = combined.inventory
        if digest is not None:
            _source_body_inventory_cache[digest] = combined
            _source_body_inventory_cache.move_to_end(digest)
            while len(_source_body_inventory_cache) > _SOURCE_BODY_INVENTORY_CACHE_MAX:
                _source_body_inventory_cache.popitem(last=False)
        return combined

    def _cached_body_structure(self) -> FiSourceStructureArtifactV0:
        """Return the text-free structure layer for wrapper-only consumers.

        This path is intentionally separate from ``_cached_body_inventory``.
        Payload/source-witness checks need section prose and keep the existing
        inventory cache; cited-scope ancestry needs only labels and wrapper
        facts.  The artifact is keyed by exact payload bytes and carries no
        XML root, so it is safe to share across call-local source models.
        """

        digest = self._body_inventory_content_digest()
        if digest is None:
            raise ValueError(
                "text-free source structure requires an exact payload digest"
            )
        cached = _source_body_structure_cache.get(digest)
        if cached is not None:
            _source_body_structure_cache.move_to_end(digest)
            return cached
        cached_inventory = _source_body_inventory_cache.get(digest)
        if cached_inventory is not None:
            _source_body_inventory_cache.move_to_end(digest)
            artifact = FiSourceStructureArtifactV0.from_inventory_with_text_projection(
                source_sha256=f"sha256:{digest}",
                inventory=cached_inventory,
            )
        else:
            combined = build_observed_body_inventory_with_wrapper_facts(
                self._payload_muutos_tree,
                include_non_section_source_text=False,
                include_section_source_text=False,
                _body_view=self._payload_body_with_orphans(),
            )
            artifact = FiSourceStructureArtifactV0.from_inventory(
                source_sha256=f"sha256:{digest}",
                inventory=combined,
            )
        _source_body_structure_cache[digest] = artifact
        _source_body_structure_cache.move_to_end(digest)
        while len(_source_body_structure_cache) > _SOURCE_BODY_STRUCTURE_CACHE_MAX:
            _source_body_structure_cache.popitem(last=False)
        return artifact

    def body_structure_wrapper_index(self) -> SourceBodySectionWrapperIndex:
        """Return wrapper ancestry from the text-free structure layer.

        This is an explicit narrow API for cited-scope queries.  Ordinary
        source compilation continues to use ``_body_section_wrapper_index``
        because it may subsequently need section prose from the same model;
        choosing this method is therefore a caller-owned declaration that no
        text witness is required.
        """

        digest = self._body_inventory_content_digest()
        if digest is None:
            raise ValueError(
                "text-free source structure requires an exact payload digest"
            )
        cached = _source_body_wrapper_index_cache.get(digest)
        if cached is not None:
            _source_body_wrapper_index_cache.move_to_end(digest)
            return cached
        structure = self._cached_body_structure()
        index = _wrapper_index_from_facts(
            structure.to_inventory_with_wrapper_facts().wrapper_facts
        )
        _source_body_wrapper_index_cache[digest] = index
        _source_body_wrapper_index_cache.move_to_end(digest)
        while len(_source_body_wrapper_index_cache) > _SOURCE_BODY_WRAPPER_INDEX_CACHE_MAX:
            _source_body_wrapper_index_cache.popitem(last=False)
        return index

    def compiler_tree(self) -> etree._Element:
        """Return the read-only FI-johto/payload compatibility projection.

        The operation tree remains the source/metadata witness.  Only the body
        subtree is projected from ``payload_tree``.  This adapter exists for
        legacy/debug callers that explicitly need one XML view; production
        operation compilation must use ``muutos_tree`` plus the typed payload
        lookup methods, and therefore must not call this method.
        """
        if self.payload_tree is None:
            return self.muutos_tree
        from lawvm.finland.expression_lane import FinlandExpressionLane

        # The lane's structural projection is intentionally pure and returns a
        # fresh tree, so callers cannot mutate either parsed source witness.
        from lawvm.finland.language import FinlandExpressionLanguage

        try:
            payload_language = FinlandExpressionLanguage(
                self.payload_language.value
                if self.payload_language is not None
                else ""
            )
        except ValueError as exc:
            raise ValueError(
                "FI payload compiler projection requires a registered Finlex "
                f"payload language, got {self.payload_language!r}"
            ) from exc
        lane = FinlandExpressionLane.fi_johtolause_payload_body(
            payload_language=payload_language,
        )
        operation_bytes = self.source_xml_bytes()
        payload_bytes = (
            self.payload_source_bytes
            if self.payload_source_bytes is not None
            else etree.tostring(self.payload_tree, encoding="utf-8")
        )
        pair = lane.source_pair_from_bytes(
            self.source_ref,
            operation_bytes=operation_bytes,
            payload_bytes=payload_bytes,
        )
        return parse_corpus_xml(lane.compose_document_bytes(pair))

    @property
    def has_body(self) -> bool:
        if self._has_body_cache is None:
            self._has_body_cache = self._payload_muutos_tree.find(".//{*}body") is not None
        return self._has_body_cache

    def has_eid_free_body_sections(self) -> bool:
        """Return True when the source body has sections and none carry eIds."""
        if self._has_eid_free_body_sections_cache is None:
            sections = self._payload_muutos_tree.findall(".//{*}section")
            self._has_eid_free_body_sections_cache = bool(sections) and not any(
                section.get("eId") for section in sections
            )
        return self._has_eid_free_body_sections_cache

    def observed_body_inventory(self) -> tuple[ObservedBodyUnit, ...]:
        """Return cached body-pairing inventory units."""
        if self._observed_body_inventory is None:
            return self._cached_body_inventory().inventory
        return self._observed_body_inventory

    def _body_inventory_index(self) -> SourceBodyInventoryIndex:
        if self._body_inventory_index_cache is None:
            digest = self._body_inventory_content_digest()
            if digest is not None:
                cached = _source_body_inventory_index_cache.get(digest)
                if cached is not None:
                    _source_body_inventory_index_cache.move_to_end(digest)
                    self._body_inventory_index_cache = cached
            if self._body_inventory_index_cache is None:
                self._body_inventory_index_cache = _source_body_inventory_index(
                    self.observed_body_inventory()
                )
                if digest is not None:
                    _source_body_inventory_index_cache[digest] = (
                        self._body_inventory_index_cache
                    )
                    _source_body_inventory_index_cache.move_to_end(digest)
                    while (
                        len(_source_body_inventory_index_cache)
                        > _SOURCE_BODY_INVENTORY_CACHE_MAX
                    ):
                        _source_body_inventory_index_cache.popitem(last=False)
        return self._body_inventory_index_cache

    def _body_section_wrapper_index(self) -> SourceBodySectionWrapperIndex:
        if self._body_section_wrapper_index_cache is None:
            digest = self._body_inventory_content_digest()
            # Only source bytes whose expression owns the payload tree may
            # enter the detached cache.  When a paired payload tree has no
            # carried bytes, the operation bytes describe a different
            # expression and therefore cannot key this projection.
            if digest is not None:
                cached = _source_body_wrapper_index_cache.get(digest)
                if cached is not None:
                    _source_body_wrapper_index_cache.move_to_end(digest)
                    self._body_section_wrapper_index_cache = cached
                    cached_inventory = _source_body_inventory_cache.get(digest)
                    if cached_inventory is not None:
                        _source_body_inventory_cache.move_to_end(digest)
                        self._observed_body_inventory = cached_inventory.inventory
                    return cached
            if digest is not None:
                cached_inventory = _source_body_inventory_cache.get(digest)
                if cached_inventory is not None:
                    _source_body_inventory_cache.move_to_end(digest)
                    self._observed_body_inventory = cached_inventory.inventory
                    self._body_section_wrapper_index_cache = _wrapper_index_from_facts(
                        cached_inventory.wrapper_facts
                    )
                    return self._body_section_wrapper_index_cache
            combined = build_observed_body_inventory_with_wrapper_facts(
                self._payload_muutos_tree,
                include_non_section_source_text=False,
                _body_view=self._payload_body_with_orphans(),
            )
            self._observed_body_inventory = combined.inventory
            index = _wrapper_index_from_facts(combined.wrapper_facts)
            self._body_section_wrapper_index_cache = index
            if digest is not None:
                _source_body_wrapper_index_cache[digest] = index
                _source_body_wrapper_index_cache.move_to_end(digest)
                while len(_source_body_wrapper_index_cache) > _SOURCE_BODY_WRAPPER_INDEX_CACHE_MAX:
                    _source_body_wrapper_index_cache.popitem(last=False)
                _source_body_inventory_cache[digest] = combined
                _source_body_inventory_cache.move_to_end(digest)
                while len(_source_body_inventory_cache) > _SOURCE_BODY_INVENTORY_CACHE_MAX:
                    _source_body_inventory_cache.popitem(last=False)
        return self._body_section_wrapper_index_cache

    def _operation_body_section_wrapper_index(self) -> SourceBodySectionWrapperIndex:
        """Return the operation-language structural wrapper index.

        ``_body_section_wrapper_index`` intentionally follows the selected
        payload expression for payload lookup.  This parallel index is the
        FI-owned structural waist for paired expressions and is never used to
        select Swedish prose.
        """
        if self._operation_body_section_wrapper_index_cache is None:
            self._operation_body_section_wrapper_index_cache = _source_body_section_wrapper_index(
                self.muutos_tree
            )
        return self._operation_body_section_wrapper_index_cache

    def body_coverage_units(
        self,
        *,
        ignored_units_out: list[CoverageIgnoredUnit] | None = None,
    ) -> tuple[CoverageUnit, ...]:
        """Return cached operative body coverage units.

        ``ignored_units_out`` preserves the legacy API's side channel while the
        cached model keeps the canonical ignored-unit tuple.
        """
        if self._coverage_units is None or self._coverage_ignored_units is None:
            ignored_units: list[CoverageIgnoredUnit] = []
            self._coverage_units = tuple(
                extract_body_coverage(
                    self._payload_muutos_tree,
                    ignored_units_out=ignored_units,
                )
            )
            self._coverage_ignored_units = tuple(ignored_units)
        if ignored_units_out is not None:
            ignored_units_out.extend(self._coverage_ignored_units)
        return self._coverage_units

    def _coverage_units_by_payload_ref_id(self) -> dict[str, tuple[CoverageUnit, ...]]:
        if self._coverage_units_by_payload_ref_id_cache is None:
            grouped: dict[str, list[CoverageUnit]] = {}
            for unit in self.body_coverage_units():
                payload_ref = unit.payload_ref
                if isinstance(payload_ref, BodyCoveragePayloadRef):
                    grouped.setdefault(payload_ref.unit_id, []).append(unit)
            self._coverage_units_by_payload_ref_id_cache = {
                unit_id: tuple(units) for unit_id, units in grouped.items()
            }
        return self._coverage_units_by_payload_ref_id_cache

    def body_section_scope(
        self,
        target_norm: str,
    ) -> tuple[str | None, str | None] | None:
        """Return the unique observed body (part, chapter) scope for a section."""
        wanted = _norm_num_token(target_norm)
        query = SourceBodyUnitQuery(unit_kind="section", label=wanted)
        if query in self._body_section_scope_cache:
            return self._body_section_scope_cache[query]
        scopes_by_label = self._body_inventory_index().section_scopes_by_label
        scopes = (
            scopes_by_label[wanted] if wanted in scopes_by_label else frozenset()
        )
        result = next(iter(scopes)) if len(scopes) == 1 else None
        self._body_section_scope_cache[query] = result
        return result

    def body_section_chapter(self, target_norm: str) -> str | None:
        """Return the observed body chapter label for a section, if any."""
        scope = self.body_section_scope(target_norm)
        if scope is None:
            return None
        _part, chapter = scope
        return chapter

    def first_body_section_chapter(self, target_norm: str) -> str | None:
        """Return the first observed chapter containing a source body section."""
        wanted = _norm_num_token(target_norm)
        return self._body_inventory_index().first_section_chapter_by_label.get(wanted)

    def body_has_pseudo_chapter_marker(self, chapter_label: str) -> bool:
        """Return True if the observed body has a section-shaped chapter marker."""
        wanted = canonical_structural_label("chapter", chapter_label)
        return wanted in self._body_inventory_index().pseudo_chapter_labels

    def body_has_real_chapter_container(self, chapter_label: str) -> bool:
        """Return True if the observed body has a real chapter container."""
        wanted = canonical_structural_label("chapter", chapter_label)
        return wanted in self._body_inventory_index().real_chapter_labels

    def body_real_chapter_section_labels(self, chapter_label: str) -> tuple[str, ...]:
        """Return section labels observed under one real source chapter wrapper."""
        wanted = canonical_structural_label("chapter", chapter_label)
        cached = self._body_real_chapter_section_labels_cache.get(wanted)
        if cached is not None:
            return cached
        if wanted not in self._body_inventory_index().real_chapter_labels:
            self._body_real_chapter_section_labels_cache[wanted] = ()
            return ()
        labels: list[str] = []
        for unit in self.observed_body_inventory():
            if unit.kind != "section":
                continue
            if canonical_structural_label("chapter", unit.chapter_label or "") != wanted:
                continue
            labels.append(_norm_num_token(unit.label))
        result = tuple(labels)
        self._body_real_chapter_section_labels_cache[wanted] = result
        return result

    def body_chapter_is_single_mixed_wrapper(
        self,
        chapter_label: str,
        master: "ReplayState",
    ) -> bool:
        """Return True when one source chapter wrapper contains multiple live chapters.

        Some historical amendment XML opens one chapter wrapper and then leaves
        unrelated later sections inside it.  The wrapper is then a source
        topology defect, not reliable chapter-scope evidence for every
        contained section.
        """
        body_chapter_norm = canonical_structural_label("chapter", chapter_label)
        real_chapter_labels = {
            _norm_num_token(unit.label)
            for unit in self.observed_body_inventory()
            if unit.kind == "chapter" and unit.source_tag == "chapter"
        }
        if real_chapter_labels != {body_chapter_norm}:
            return False

        foreign_live_chapters: set[str] = set()
        for unit in self.observed_body_inventory():
            if (
                unit.kind != "section"
                or canonical_structural_label("chapter", unit.chapter_label)
                != body_chapter_norm
            ):
                continue
            section_label = _norm_num_token(unit.label)
            section_path = master.find_section_path(
                section_label,
                None,
                unit.part_label or None,
            )
            if section_path is None:
                stem_match = re.fullmatch(r"(\d+)[a-z]+", section_label, re.I)
                if stem_match is not None:
                    section_path = master.find_section_path(
                        stem_match.group(1),
                        None,
                        unit.part_label or None,
                    )
            if section_path is None:
                continue
            live_chapter = next(
                (label for kind, label in section_path if kind == "chapter"),
                "",
            )
            if live_chapter and canonical_structural_label(
                "chapter", live_chapter
            ) != body_chapter_norm:
                foreign_live_chapters.add(
                    canonical_structural_label("chapter", live_chapter)
                )
        return len(foreign_live_chapters) >= 2

    def lookup_body_unit(
        self,
        target_unit_kind: str,
        target_norm: str,
        *,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> SourceBodyLookupResult:
        """Return a typed source-body inventory lookup verdict."""
        query = SourceBodyUnitQuery(
            unit_kind=str(target_unit_kind or ""),
            label=_norm_num_token(target_norm),
            chapter=(
                canonical_structural_label("chapter", target_chapter)
                if target_chapter
                else None
            ),
            part=_norm_num_token(target_part or "") if target_part else None,
        )
        cached = self._body_lookup_cache.get(query)
        if cached is not None:
            return cached
        units_by_lookup_key = self._body_inventory_index().units_by_lookup_key
        lookup_key = (query.unit_kind, query.label, query.chapter, query.part)
        candidates = (
            units_by_lookup_key[lookup_key] if lookup_key in units_by_lookup_key else ()
        )
        if not candidates:
            lookup_status: Literal["unique", "missing", "ambiguous"] = "missing"
        elif len(candidates) == 1:
            lookup_status = "unique"
        else:
            lookup_status = "ambiguous"
        result = SourceBodyLookupResult(
            lookup_status=lookup_status,
            query=query,
            candidates=candidates,
        )
        self._body_lookup_cache[query] = result
        return result

    def body_has_section(
        self,
        target_norm: str,
        *,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> bool:
        """Return True if the observed body has a section in the requested scope."""
        return (
            self.lookup_body_unit(
                "section",
                target_norm,
                target_chapter=target_chapter,
                target_part=target_part,
            ).lookup_status
            != "missing"
        )

    def body_carries_whole_section(
        self,
        target_norm: str,
        *,
        target_part: str | None = None,
    ) -> bool:
        """Return True when the observed body carries a section in any chapter."""
        wanted = _norm_num_token(target_norm)
        part = _norm_num_token(target_part) if target_part else None
        parts_by_label = self._body_section_wrapper_index().section_parts_by_label
        return part in (
            parts_by_label[wanted] if wanted in parts_by_label else frozenset()
        )

    def body_section_wrapper_scope(
        self,
        target_norm: str,
        *,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> tuple[str | None, str | None] | None:
        """Return the unique XML-wrapper scope consistent with typed selectors."""
        wanted = _norm_num_token(target_norm)
        query = SourceBodyWrapperScopeQuery(
            target_norm=wanted,
            target_chapter=(
                _norm_num_token(target_chapter)
                if target_chapter is not None
                else None
            ),
            target_part=(
                _norm_num_token(target_part) if target_part is not None else None
            ),
        )
        if query in self._body_section_wrapper_scope_cache:
            return self._body_section_wrapper_scope_cache[query]
        scopes_by_label = self._body_section_wrapper_index().section_scopes_by_label
        scopes = (
            scopes_by_label[wanted] if wanted in scopes_by_label else frozenset()
        )
        if query.target_chapter is not None:
            scopes = frozenset(
                (part, chapter)
                for part, chapter in scopes
                if chapter is not None
                and _norm_num_token(chapter) == query.target_chapter
            )
        if query.target_part is not None:
            scopes = frozenset(
                (part, chapter)
                for part, chapter in scopes
                if part is not None and _norm_num_token(part) == query.target_part
            )
        result = next(iter(scopes)) if len(scopes) == 1 else None
        self._body_section_wrapper_scope_cache[query] = result
        return result

    def operation_body_section_wrapper_scope(
        self,
        target_norm: str,
        *,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> tuple[str | None, str | None] | None:
        """Return FI operation-owned structural scope for one section.

        The result is a source-shape fact, not a live-tree lookup or a replay
        permit.  It is used only when the operation expression uniquely places
        the exact section under a chapter/part; ambiguity remains unresolved.
        """
        wanted = _norm_num_token(target_norm)
        scopes_by_label = (
            self._operation_body_section_wrapper_index().section_scopes_by_label
        )
        scopes = (
            scopes_by_label[wanted] if wanted in scopes_by_label else frozenset()
        )
        if target_chapter is not None:
            wanted_chapter = _norm_num_token(target_chapter)
            scopes = frozenset(
                (part, chapter)
                for part, chapter in scopes
                if chapter is not None
                and _norm_num_token(chapter) == wanted_chapter
            )
        if target_part is not None:
            wanted_part = _norm_num_token(target_part)
            scopes = frozenset(
                (part, chapter)
                for part, chapter in scopes
                if part is not None and _norm_num_token(part) == wanted_part
            )
        if len(scopes) != 1:
            return None
        return next(iter(scopes))

    def unique_body_section_chapter(
        self,
        target_norm: str,
        *,
        target_part: str | None = None,
    ) -> str | None:
        """Return the unique chapter wrapper for an observed body section."""
        wanted = _norm_num_token(target_norm)
        index = self._body_section_wrapper_index()
        if target_part is None:
            chapters = index.section_chapters_by_label[wanted] if wanted in index.section_chapters_by_label else frozenset()
        else:
            part = _norm_num_token(target_part)
            chapters = index.section_chapters_by_label_part[wanted, part] if (wanted, part) in index.section_chapters_by_label_part else frozenset()
        if len(chapters) != 1:
            return None
        return next(iter(chapters)) or None

    def body_section_lookup(
        self,
        target_norm: str,
        *,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> SourceBodyLookupResult:
        """Return a typed source-body lookup for a section label."""
        return self.lookup_body_unit(
            "section",
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )

    def has_single_unlabeled_section_payload(self) -> bool:
        """Return True for the legacy single unlabeled section payload fact.

        This preserves the old source-node fallback as a typed model fact:
        if the body contains exactly one section candidate and that candidate
        has no usable number, constraints should treat the body as having a
        payload rather than rejecting the operation as a cross-reference.
        """
        ignored_units: list[CoverageIgnoredUnit] = []
        coverage_units = self.body_coverage_units(ignored_units_out=ignored_units)
        labeled_section_count = sum(1 for unit in coverage_units if unit.kind == "section")
        ignored_section_units = tuple(
            unit
            for unit in ignored_units
            if unit.unit_kind == "section"
            and unit.reason in {"missing_num", "unusable_num", "pseudo_chapter_marker_unusable"}
        )
        return (
            labeled_section_count == 0
            and len(ignored_section_units) == 1
            and ignored_section_units[0].reason == "missing_num"
        )

    def _source_payload_ir_index(self) -> SourcePayloadIrIndex:
        if self._source_payload_ir_index_cache is None:
            payload_digest = (
                self.payload_source_digest.digest
                if self.payload_tree is not None
                and self.payload_source_digest is not None
                else self.source_digest.digest
                if self.payload_tree is None and self.source_digest is not None
                else None
            )
            expression_payload = self.payload_tree is not None
            detached_cache_prefix: tuple[str, bool] | None = None
            if payload_digest is not None:
                digest_key = (payload_digest, expression_payload)
                prior_models = _source_payload_ir_digest_seen.get(digest_key, 0)
                _source_payload_ir_digest_seen[digest_key] = prior_models + 1
                _source_payload_ir_digest_seen.move_to_end(digest_key)
                while len(_source_payload_ir_digest_seen) > _SOURCE_PAYLOAD_IR_DIGEST_SEEN_MAX:
                    _source_payload_ir_digest_seen.popitem(last=False)
                # Do not put a per-entry OrderedDict lookup on a source that
                # has only appeared once.  On the second exact artifact model
                # the detached cache becomes worthwhile; the first model's
                # root-local lazy path remains byte-for-byte incumbent work.
                if prior_models > 0:
                    detached_cache_prefix = digest_key
            self._source_payload_ir_index_cache = _source_payload_ir_index(
                self._payload_muutos_tree,
                expression_payload=expression_payload,
                detached_cache_prefix=detached_cache_prefix,
                body_view=self._payload_body_with_orphans(),
            )
        return self._source_payload_ir_index_cache

    @staticmethod
    def _lookup_effect_target(
        target_unit_kind: TargetUnitKind | str,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None,
    ) -> LegalAddress:
        """Build the explicit FI legal target used by a payload lookup.

        This is only a typed coordinate adapter.  It does not resolve a live
        node and it never becomes the payload source selector.
        """

        path: list[tuple[str, str]] = []
        label = _norm_num_token(target_norm)
        unit_kind = str(target_unit_kind or "")
        if unit_kind not in {"part", "chapter", "section"} or not label:
            raise ValueError(
                "payload binding requires a supported target unit kind and label"
            )

        # A chapter/part target owns its focus segment.  A legacy caller may
        # redundantly pass the same value in an enclosing column, but that
        # column must not be appended a second time (``chapter:2a/chapter:2a``)
        # and a conflicting value is a typed source-model error, not a late
        # normalization opportunity.
        if unit_kind == "chapter":
            canonical_label = canonical_structural_label("chapter", label)
            if target_chapter is not None:
                enclosing = canonical_structural_label("chapter", target_chapter)
                if enclosing != canonical_label:
                    raise ValueError(
                        "chapter payload target has a conflicting enclosing chapter"
                    )
            if target_part:
                path.append(("part", _norm_num_token(target_part)))
            path.append(("chapter", canonical_label))
            return LegalAddress(path=tuple(path))
        if unit_kind == "part":
            canonical_label = canonical_structural_label("part", label)
            if target_part is not None:
                enclosing = canonical_structural_label("part", target_part)
                if enclosing != canonical_label:
                    raise ValueError(
                        "part payload target has a conflicting enclosing part"
                    )
            if target_chapter is not None:
                raise ValueError(
                    "part payload target cannot carry an enclosing chapter"
                )
            return LegalAddress(path=(("part", canonical_label),))
        if target_part:
            path.append(("part", _norm_num_token(target_part)))
        if target_chapter:
            path.append(("chapter", canonical_structural_label("chapter", target_chapter)))
        path.append((unit_kind, label))
        return LegalAddress(path=tuple(path))

    def _fi_effect_target_evidence(self) -> tuple[_FIEffectTargetEvidence, ...]:
        """Return canonical and supplemented FI target evidence.

        The ClauseAST remains the primary source witness.  The canonical
        lowered operations add any parser-owned targets that are not represented
        by a direct AST node, while the registered supplement lane contributes
        only its named, evidence-only recovery targets.  Nothing returned here
        authorizes replay or resolves a live target.
        """

        if self._fi_effect_target_evidence_cache is not None:
            return self._fi_effect_target_evidence_cache
        johto = self.preamble_text().strip()
        if not johto:
            self._fi_effect_target_evidence_cache = ()
            self._fi_effect_targets_cache = ()
            return self._fi_effect_target_evidence_cache

        # The canonical FI parser owns this grammar.  Its ClauseAST and
        # lowered LegalOperation targets are source witnesses only; this
        # adapter never emits or rewrites an executable op.
        from lawvm.finland.johtolause import extract_legal_ops_from_parse_result
        from lawvm.finland.johtolause.api import parse_clause
        from lawvm.core.clause_ast import (
            ClauseNode,
            LabelAmend,
            RefAmend,
            ScopedBlock,
            TextAmend,
        )

        parsed = parse_clause(johto, statute_id=self.source_ref)
        if parsed.parse_error is not None:
            self._fi_effect_target_evidence_cache = ()
            self._fi_effect_targets_cache = ()
            return self._fi_effect_target_evidence_cache

        evidence: list[_FIEffectTargetEvidence] = []

        def add_target(address: LegalAddress, proof_refs: tuple[str, ...]) -> None:
            canonical = canonical_structural_address(address) or address
            if not canonical.path:
                return
            for index, existing in enumerate(evidence):
                if existing.address != canonical:
                    continue
                merged_refs = tuple(
                    dict.fromkeys((*existing.proof_refs, *proof_refs))
                )
                evidence[index] = _FIEffectTargetEvidence(
                    address=canonical,
                    proof_refs=merged_refs,
                )
                return
            evidence.append(
                _FIEffectTargetEvidence(
                    address=canonical,
                    proof_refs=tuple(dict.fromkeys(proof_refs)),
                )
            )

        def visit(node: ClauseNode) -> None:
            if isinstance(node, ScopedBlock):
                for child in node.children:
                    visit(child)
                return
            if isinstance(node, (RefAmend, LabelAmend, TextAmend)):
                add_target(node.target, ("fi_clause_ast_target",))

        for group in parsed.clause_ast.verb_groups:
            for node in group.nodes:
                visit(node)

        # Keep the lowering seam as a typed source witness as well.  Some
        # long mixed lists are flattened by the AST shape even though the
        # canonical lowering still owns an exact LegalOperation target.
        for operation in extract_legal_ops_from_parse_result(parsed):
            if operation.target.path:
                add_target(
                    operation.target,
                    ("fi_clause_ast_lowered_target",),
                )

        # These are the same FI supplement functions consumed by frontend
        # lowering.  Their carriers are evidence-only and retain the witness
        # rule that produced each recovered target.  A supplement is run over
        # the raw clause text, while the canonical parser already owns the
        # carried chapter scope in a mixed list (``19 luvun 3 § ja 4 §:n``).
        # Re-adding the descendant as an unscoped target would manufacture a
        # second source container and make the paired payload binding appear
        # contradictory.  Join an unscoped supplement to exactly one existing
        # scoped canonical witness by typed address suffix; retain the
        # supplement rule as proof on that canonical address.  If the join is
        # absent or ambiguous, keep the supplement visible as evidence rather
        # than guessing a scope.
        canonical_evidence = tuple(evidence)
        for supplemented in supplemented_fi_effect_target_evidence(johto):
            address = supplemented.address
            scoped_canonical = tuple(
                item
                for item in canonical_evidence
                if len(item.address.path) > len(address.path)
                and item.address.path[-len(address.path) :] == address.path
                and any(
                    kind in {"part", "chapter"}
                    for kind, _label in item.address.path[: -len(address.path)]
                )
            )
            if (
                scoped_canonical
                and "fi.jolloin_renumber" in supplemented.proof_refs
            ):
                # The canonical ClauseAST already owns every scoped source
                # target for a ``jolloin`` renumber wave.  Its supplement
                # carrier has no enclosing chapter by design, so retaining
                # that carrier as an additional unscoped target would mint a
                # false payload container (or force a spurious ambiguity).
                # Preserve the renumber witness on each canonical candidate;
                # do not invent a scope or erase the candidate set.
                for canonical in scoped_canonical:
                    index = next(
                        index
                        for index, item in enumerate(evidence)
                        if item.address == canonical.address
                    )
                    current = evidence[index]
                    evidence[index] = _FIEffectTargetEvidence(
                        address=current.address,
                        proof_refs=tuple(
                            dict.fromkeys(
                                (
                                    *current.proof_refs,
                                    *supplemented.proof_refs,
                                    FI_EFFECT_TARGET_RENUMBER_SCOPE_RULE_ID,
                                    FI_EFFECT_TARGET_RENUMBER_SCOPE_PROOF_REF,
                                )
                            )
                        ),
                    )
                continue
            if len(scoped_canonical) == 1:
                canonical = scoped_canonical[0]
                index = next(
                    index
                    for index, item in enumerate(evidence)
                    if item.address == canonical.address
                )
                current = evidence[index]
                merged_refs = tuple(
                    dict.fromkeys(
                        (
                            *current.proof_refs,
                            *supplemented.proof_refs,
                            FI_EFFECT_TARGET_SCOPE_DEDUP_RULE_ID,
                            FI_EFFECT_TARGET_SCOPE_DEDUP_PROOF_REF,
                        )
                    )
                )
                evidence[index] = _FIEffectTargetEvidence(
                    address=current.address,
                    proof_refs=merged_refs,
                )
                continue
            add_target(address, supplemented.proof_refs)

        self._fi_effect_target_evidence_cache = tuple(evidence)
        self._fi_effect_targets_cache = tuple(item.address for item in evidence)
        return self._fi_effect_target_evidence_cache

    def _fi_effect_targets(self) -> tuple[LegalAddress, ...]:
        """Return FI parser-owned target addresses for this source expression."""

        if self._fi_effect_targets_cache is None:
            self._fi_effect_target_evidence()
        return self._fi_effect_targets_cache or ()

    def _fi_effect_target_owns_section(
        self,
        operation_address: LegalAddress,
        fi_target_proof: _FIEffectTargetProof,
    ) -> bool:
        """Return whether FI evidence owns the whole requested section.

        ``_fi_effect_target_proof`` may reconcile a descendant target to its
        enclosing unscoped section leaf for payload binding.  That is useful
        evidence for a source selector, but it must not make a section-level
        body projector run for an item/heading-only operation.  This helper
        consults the original typed evidence and admits only an exact section
        target, including one unscoped section witness under an explicit
        chapter/part scope.
        """

        if not fi_target_proof.proved or not operation_address.path:
            return False
        section_leaf = operation_address.path[-1]
        if section_leaf[0] != "section":
            return False
        for evidence in self._fi_effect_target_evidence():
            address = evidence.address
            if address == operation_address:
                return True
            if (
                fi_target_proof.target_proof_status == "scope_reconciled"
                and address.special is None
                and address.path == (section_leaf,)
            ):
                return True
        return False

    @staticmethod
    def _effect_container_address(target: LegalAddress) -> LegalAddress | None:
        """Return the source-body container that owns an effect target.

        Payload inventory is indexed by a concrete body container (part,
        chapter, or section).  Descendant targets remain evidence on the FI
        effect, but they must not be flattened into a guessed payload child
        address at this seam.
        """

        last_container = max(
            (
                index
                for index, (kind, _label) in enumerate(target.path)
                if kind in {"part", "chapter", "section"}
            ),
            default=-1,
        )
        if last_container < 0:
            return None
        return LegalAddress(path=target.path[: last_container + 1])

    def fi_effect_target_addresses(self) -> tuple[LegalAddress, ...]:
        """Expose parser-owned FI effect targets as typed source evidence."""

        return self._fi_effect_targets()

    def _operation_body_units(self) -> tuple[ObservedBodyUnit, ...]:
        """Return the operation-language body inventory, not the payload body.

        In a paired expression the payload inventory is Swedish (or another
        parallel language), while the FI body remains the structural source for
        scope recovery.  Keeping this index separate prevents a raw ClauseAST
        range scope from surviving after the canonical FI compiler has proved a
        different body container.
        """

        if self._operation_body_inventory is None:
            self._operation_body_inventory = tuple(
                build_observed_body_inventory(
                    self.muutos_tree,
                    include_non_section_source_text=False,
                )
            )
        return self._operation_body_inventory

    @staticmethod
    def _body_target_leaf(address: LegalAddress) -> tuple[str, str] | None:
        """Return the innermost part/chapter/section leaf of an address."""

        for kind, label in reversed(address.path):
            if kind in {"part", "chapter", "section"}:
                return kind, label
        return None

    @staticmethod
    def _observed_body_unit_address(unit: ObservedBodyUnit) -> LegalAddress:
        """Build one canonical address from an operation-body inventory unit."""

        path: list[tuple[str, str]] = []
        if unit.part_label:
            path.append(("part", _norm_num_token(unit.part_label)))
        if unit.chapter_label:
            path.append(
                (
                    "chapter",
                    canonical_structural_label(
                        "chapter", _norm_num_token(unit.chapter_label)
                    ),
                )
            )
        path.append((unit.kind, _norm_num_token(unit.label)))
        return LegalAddress(path=tuple(path))

    def _unique_operation_body_target(
        self,
        legal_target: LegalAddress,
    ) -> LegalAddress | None:
        """Resolve one operation-body scope for a requested body leaf.

        This is a source-structure lookup only.  It does not resolve a live
        target and it does not authorize replay.  A duplicate FI body leaf
        remains unresolved rather than being selected by order.
        """

        leaf = self._body_target_leaf(legal_target)
        if leaf is None:
            return None
        kind, label = leaf
        candidates = tuple(
            unit
            for unit in self._operation_body_units()
            if unit.kind == kind and _norm_num_token(unit.label) == _norm_num_token(label)
        )
        if len(candidates) != 1:
            return None
        return self._observed_body_unit_address(candidates[0])

    @staticmethod
    def _unscoped_target_leaf(
        target: LegalAddress,
        leaf: tuple[str, str],
    ) -> LegalAddress | None:
        """Return one unscoped FI leaf when *target* contains ``leaf``.

        A body wrapper may carry an explicit chapter/part while the FI
        ClauseAST deliberately represents the same section reference as an
        unscoped leaf.  Only a source AST path whose prefix contains no
        enclosing part/chapter is eligible for the named reconciliation; a
        different explicit scope remains a contradiction.
        """

        for index, pair in enumerate(target.path):
            if pair != leaf:
                continue
            prefix = target.path[: index + 1]
            if any(kind in {"part", "chapter"} for kind, _label in prefix):
                return None
            return LegalAddress(path=prefix)
        return None

    def _fi_effect_target_proof(
        self,
        legal_target: LegalAddress,
    ) -> _FIEffectTargetProof:
        """Prove an FI target, with one explicit mixed-wrapper reconciliation.

        The normal path is exact/prefix matching against the FI ClauseAST.
        Historical Finlex payload XML sometimes derives a chapter-scoped
        operation group from its body wrapper even though the FI clause parser
        owns only the section leaf (``27 §``).  When exactly one unscoped FI
        leaf has that label, the body scope may be reconciled here as evidence;
        no payload coordinate or live-text search participates in the proof.
        """

        fi_targets = self._fi_effect_targets()
        target_evidence = self._fi_effect_target_evidence()

        def witness_refs_for_target(target: LegalAddress) -> tuple[str, ...]:
            exact = [
                item
                for item in target_evidence
                if item.address == target
            ]
            candidates = exact or [
                item
                for item in target_evidence
                if item.address.has_path_prefix(target)
                or target.has_path_prefix(item.address)
            ]
            if not candidates:
                return ("fi_clause_ast_target",)
            if not exact:
                deepest = max(len(item.address.path) for item in candidates)
                candidates = [
                    item for item in candidates if len(item.address.path) == deepest
                ]
            return tuple(
                dict.fromkeys(
                    ref
                    for item in candidates
                    for ref in item.proof_refs
                )
            ) or ("fi_clause_ast_target",)

        witness_refs = witness_refs_for_target(legal_target)
        if any(
            target.has_path_prefix(legal_target) or legal_target.has_path_prefix(target)
            for target in fi_targets
        ):
            return _FIEffectTargetProof(
                target_proof_status="exact",
                matched_targets=fi_targets,
                witness_refs=witness_refs,
            )

        if not any(kind in {"part", "chapter"} for kind, _label in legal_target.path):
            return _FIEffectTargetProof(target_proof_status="missing")

        leaf = legal_target.path[-1]
        unscoped: dict[LegalAddress, None] = {}
        for target in fi_targets:
            candidate = self._unscoped_target_leaf(target, leaf)
            if candidate is not None:
                unscoped[candidate] = None
        if len(unscoped) == 1:
            return _FIEffectTargetProof(
                target_proof_status="scope_reconciled",
                matched_targets=tuple(unscoped),
                witness_refs=witness_refs,
            )

        # The canonical FI compiler owns body-container scope.  A range such
        # as ``3 luvun ... 10―21 §`` can leave the raw ClauseAST carrying the
        # opening chapter for every expanded leaf even though the Finnish
        # operation body places later leaves under chapter 4 (and the paired
        # Swedish body mirrors that structure).  When the operation-language
        # body has exactly one unit for this leaf and its address equals the
        # requested source scope, retain the FI target proof at that corrected
        # scope.  This is still source evidence: the live target and replay op
        # are untouched, and duplicate body leaves remain unresolved.
        operation_body_target = self._unique_operation_body_target(legal_target)
        if operation_body_target == legal_target:
            raw_leaf_targets = {
                self._effect_container_address(target)
                for target in fi_targets
                if self._body_target_leaf(target) == self._body_target_leaf(legal_target)
            }
            raw_leaf_targets.discard(None)
            if len(raw_leaf_targets) == 1:
                return _FIEffectTargetProof(
                    target_proof_status="scope_reconciled",
                    matched_targets=(legal_target,),
                    body_scope_reconciled=True,
                    witness_refs=witness_refs,
                )
        return _FIEffectTargetProof(target_proof_status="missing")

    def payload_realization_bindings(
        self,
    ) -> tuple[PayloadRealizationBinding, ...]:
        """Validate one payload binding for each distinct FI body container.

        This is an acquisition/evidence projection used for guard liveness and
        diagnostics.  It does not emit legal operations and does not replace
        the operation-specific lookup path.  A descendant target is represented
        by its owning source container; the full descendant remains available
        through :meth:`fi_effect_target_addresses`.
        """

        containers: list[LegalAddress] = []
        seen_containers: set[LegalAddress] = set()
        heading_targets_by_container: dict[LegalAddress, list[LegalAddress]] = {}
        targets_by_container: dict[LegalAddress, list[LegalAddress]] = {}
        for target in self._fi_effect_targets():
            container = self._effect_container_address(target)
            if container is None:
                continue
            if container not in seen_containers:
                seen_containers.add(container)
                containers.append(container)
            targets_by_container.setdefault(container, []).append(target)
            if target.special is FacetKind.HEADING:
                heading_targets_by_container.setdefault(container, []).append(target)
        bindings: list[PayloadRealizationBinding] = []
        for container in containers:
            kind, label = container.path[-1]
            chapter = next(
                (
                    value
                    for candidate_kind, value in container.path
                    if candidate_kind == "chapter"
                ),
                None,
            )
            part = next(
                (
                    value
                    for candidate_kind, value in container.path
                    if candidate_kind == "part"
                ),
                None,
            )
            # The container's own segment is the target, not an enclosing
            # selector.  Repeating ``chapter:5`` as ``target_chapter`` makes
            # source-reference lookup treat the exact ``chapter:5`` unit as a
            # context-qualified query and report it ambiguous.  Preserve
            # enclosing context only for descendants (section/subsection
            # effects); chapter/part containers carry no self-enclosing
            # coordinate.  This is a source-binding evidence fix only — the
            # FI target and the payload source unit remain independently typed.
            binding_chapter = chapter if kind != "chapter" else None
            binding_part = part if kind != "part" else None
            heading_targets = tuple(heading_targets_by_container[container] if container in heading_targets_by_container else ())
            container_targets = tuple(targets_by_container[container] if container in targets_by_container else ())
            if (
                kind == "section"
                and self.payload_tree is not None
                and self.payload_language is not None
                and len(heading_targets) == 1
                and len(container_targets) == 1
            ):
                heading_target = heading_targets[0]
                heading_lookup = self.lookup_preceding_cross_heading_payload(
                    label,
                    target_chapter=next(
                        (
                            value
                            for candidate_kind, value in heading_target.path
                            if candidate_kind == "chapter"
                        ),
                        None,
                    ),
                    target_part=next(
                        (
                            value
                            for candidate_kind, value in heading_target.path
                            if candidate_kind == "part"
                        ),
                        None,
                    ),
                )
                if (
                    heading_lookup.payload_binding is not None
                    and heading_lookup.payload_binding.binding_status
                    is PayloadRealizationBindingStatus.PROVED
                ):
                    bindings.append(
                        replace(
                            heading_lookup.payload_binding,
                            proof_refs=(
                                *heading_lookup.payload_binding.proof_refs,
                                FI_PAYLOAD_BINDING_CONTAINER_CONTEXT_RULE_ID,
                            ),
                        )
                    )
                    continue
            binding = self.payload_realization_binding(
                kind,
                label,
                target_chapter=binding_chapter,
                target_part=binding_part,
            )
            bindings.append(
                replace(
                    binding,
                    proof_refs=(
                        *binding.proof_refs,
                        FI_PAYLOAD_BINDING_CONTAINER_CONTEXT_RULE_ID,
                    ),
                )
            )
        return tuple(bindings)

    def _payload_expression_ref(self) -> LegalExpressionRef:
        if not self.source_ref.strip():
            raise ValueError(
                "payload binding requires source_ref to identify the expression"
            )
        language = self.payload_language
        if language is None:
            # A native FI source has no separate payload tree, so its binding
            # still needs an expression identity even though the paired-lane
            # payload-language carrier is intentionally absent.  Use the
            # parser-owned FRBR witness from that same source artifact.  This
            # is not a default: an absent/unknown witness remains a hard
            # source-boundary error rather than silently becoming Finnish.
            source_language_witness = self.metadata_surface().source_language_witness
            if source_language_witness is None:
                raise ValueError(
                    "payload binding requires an explicit source expression "
                    "language witness"
                )
            language = LanguageTag(value=source_language_witness.language.value)
        return LegalExpressionRef(
            work=finland_sid_to_work_ref(self.source_ref),
            language=language,
        )

    def _payload_johtolause(self) -> str:
        """Return the parser-facing clause from the paired payload root.

        The source model owns the paired root for one amendment acquisition,
        so memoizing this pure extraction here avoids repeated mutation-safe
        XML scans from binding diagnostics and compilation.
        """

        if self._payload_johtolause_cache is None:
            from lawvm.finland.metadata import get_johtolause_from_tree

            self._payload_johtolause_cache = get_johtolause_from_tree(
                self._payload_muutos_tree
            ).strip()
        return self._payload_johtolause_cache

    def payload_language_scoped_references(
        self,
    ) -> tuple[SwedishSourceReference, ...]:
        """Return payload-source coordinates with an explicit language scope.

        The Swedish recognizer owns only this source-language qualifier.  The
        returned references are evidence for the FI→payload seam; callers must
        still join them to an exact typed FI operation target before changing
        the accepted operation set.
        """

        if (
            self.payload_tree is None
            or self.payload_language is None
            or self.payload_language.value != "sv"
        ):
            return ()
        if self._swedish_source_reference_parse_cache is None:
            payload_johto = self._payload_johtolause()
            self._swedish_source_reference_parse_cache = (
                parse_swedish_source_references(payload_johto)
            )
        return tuple(
            reference
            for reference in self._swedish_source_reference_parse_cache.references
            if reference.language_scope is not None
        )

    def payload_language_scope_for(
        self,
        target: LegalAddress,
    ) -> tuple[SwedishSourceReference, ...]:
        """Find language-qualified payload references covering one FI target.

        A section-only source reference may cover a descendant target, while a
        descendant reference may not broaden to its section host.  Matching is
        by typed address path (including a conservative suffix match for an
        explicit FI enclosing scope), never by rendered text or live lookup.
        """

        matches: list[SwedishSourceReference] = []
        for reference in self.payload_language_scoped_references():
            source_path = reference.address.path
            target_path = target.path
            if target_path[: len(source_path)] == source_path:
                matches.append(reference)
                continue
            if (
                len(source_path) == 1
                and source_path[0][0] == "section"
                and target_path
                and target_path[-1] == source_path[0]
            ):
                matches.append(reference)
        return tuple(matches)

    @staticmethod
    def _reference_base_address(reference: SwedishSourceReference) -> LegalAddress:
        """Trim a payload descendant reference to its body inventory unit."""

        path = reference.address.path
        last_container = max(
            (
                index
                for index, (kind, _label) in enumerate(path)
                if kind in {"part", "chapter", "section"}
            ),
            default=-1,
        )
        if last_container < 0:
            raise ValueError("payload source reference has no body container")
        return LegalAddress(path=path[: last_container + 1])

    def _payload_binding_candidates(
        self,
        references: tuple[SwedishSourceReference, ...],
    ) -> tuple[_PayloadBindingCandidate, ...]:
        candidates: list[_PayloadBindingCandidate] = []
        for reference in references:
            base_address = self._reference_base_address(reference)
            kind, label = base_address.path[-1]
            chapter = next(
                (value for candidate_kind, value in base_address.path if candidate_kind == "chapter"),
                None,
            )
            part = next(
                (value for candidate_kind, value in base_address.path if candidate_kind == "part"),
                None,
            )
            body_lookup = self.lookup_body_unit(
                kind,
                label,
                target_chapter=chapter,
                target_part=part,
            )
            if body_lookup.lookup_status != "unique" or body_lookup.unique_unit is None:
                continue
            source_unit = body_lookup.unique_unit
            payload_ir, cross_heading_ir = self._source_payload_ir_index().observed_payload(
                source_unit.unit_id
            )
            candidates.append(
                _PayloadBindingCandidate(
                    reference=reference,
                    base_address=base_address,
                    source_unit=source_unit,
                    payload_ir=payload_ir,
                    cross_heading_ir=cross_heading_ir,
                )
            )
        return tuple(candidates)

    @staticmethod
    def _payload_reference_scope(
        address: LegalAddress,
    ) -> tuple[tuple[str, str], ...]:
        """Return the explicit body scope enclosing one source unit.

        A source reference such as ``16 §`` is intentionally unscoped, while
        ``4 kap. 16 §`` carries an explicit Swedish chapter.  The distinction
        matters at the FI→payload seam: an unscoped reference may be joined to
        the FI ClauseAST target through a proved source-address alias, but an
        explicit conflicting chapter must remain a contradiction.
        """

        body_indices = tuple(
            index
            for index, (kind, _label) in enumerate(address.path)
            if kind in {"part", "chapter", "section"}
        )
        if not body_indices:
            return ()
        return tuple(address.path[index] for index in body_indices[:-1])

    @staticmethod
    def _payload_reference_matches_target(
        source_address: LegalAddress,
        legal_target: LegalAddress,
    ) -> bool:
        """Match one payload reference to an FI target without retargeting it.

        The body-unit leaf (for example ``section:16``) is the cross-language
        discriminator.  An unscoped source reference can realize an explicitly
        FI-scoped target, but an explicitly scoped source reference may only
        match the same enclosing part/chapter.  This keeps the source selector
        distinct from the legal target and prevents a multi-target formula from
        being reused as every target's payload.
        """

        source_body = tuple(
            pair
            for pair in source_address.path
            if pair[0] in {"part", "chapter", "section"}
        )
        target_body = tuple(
            pair
            for pair in legal_target.path
            if pair[0] in {"part", "chapter", "section"}
        )
        if not source_body or not target_body or source_body[-1] != target_body[-1]:
            return False
        source_scope = AmendmentSourceModel._payload_reference_scope(source_address)
        target_scope = AmendmentSourceModel._payload_reference_scope(legal_target)
        return not source_scope or source_scope == target_scope

    @staticmethod
    def _payload_reference_scope_conflicts(
        source_address: LegalAddress,
        legal_target: LegalAddress,
    ) -> bool:
        """Return whether a same-leaf source reference has a wrong scope."""

        source_body = tuple(
            pair
            for pair in source_address.path
            if pair[0] in {"part", "chapter", "section"}
        )
        target_body = tuple(
            pair
            for pair in legal_target.path
            if pair[0] in {"part", "chapter", "section"}
        )
        if not source_body or not target_body or source_body[-1] != target_body[-1]:
            return False
        source_scope = AmendmentSourceModel._payload_reference_scope(source_address)
        target_scope = AmendmentSourceModel._payload_reference_scope(legal_target)
        return bool(source_scope and source_scope != target_scope)

    def _payload_subtree_digest(self, unit_id: str) -> DigestWitness | None:
        entry = self._source_payload_ir_index().observed_entries_by_unit_id.get(unit_id)
        if entry is None:
            return None
        return content_digest_witness(etree.tostring(entry.el, encoding="utf-8"))

    def _coverage_payload_subtree_digest(self, unit_id: str) -> DigestWitness | None:
        """Return the digest for one body-coverage payload entry.

        Coverage ids and observed-inventory ids are intentionally separate
        namespaces.  Recovery consumes the former, so it must not ask the
        observed index for a digest and then silently downgrade an otherwise
        exact source witness when the ids happen to differ.
        """
        entry = self._source_payload_ir_index().coverage_entries_by_unit_id.get(unit_id)
        if entry is None:
            return None
        return content_digest_witness(etree.tostring(entry.el, encoding="utf-8"))

    def payload_realization_binding_for_coverage_ref(
        self,
        source_ref: BodyCoveragePayloadRef,
    ) -> PayloadRealizationBinding | None:
        """Build an evidence binding for an exact body-coverage payload.

        Uncovered-body recovery is source-body driven: unlike the ordinary
        FI-effect binding path, its target is not required to appear in the FI
        ClauseAST.  The coverage reference itself is the typed source witness;
        no prose or positional fitting is introduced here.  The binding is
        emitted only for a paired payload expression, where the expression
        language and source identity are already explicit on this model.
        """
        if (
            self.payload_tree is None
            or self.payload_language is None
            or source_ref.unit_kind not in {"part", "chapter", "section"}
        ):
            return None

        coverage_units_by_payload_ref_id = self._coverage_units_by_payload_ref_id()
        matching_units = (
            coverage_units_by_payload_ref_id[source_ref.unit_id]
            if source_ref.unit_id in coverage_units_by_payload_ref_id
            else ()
        )
        body_lookup = self.lookup_body_unit(
            source_ref.unit_kind,
            source_ref.label,
            target_chapter=source_ref.chapter,
            target_part=source_ref.part,
        )
        payload_ir, _cross_heading_ir = self._source_payload_ir_index().coverage_payload(
            source_ref.unit_id
        )
        legal_target = self._lookup_effect_target(
            source_ref.unit_kind,
            source_ref.label,
            source_ref.chapter,
            source_ref.part,
        )
        digest = self._coverage_payload_subtree_digest(source_ref.unit_id)

        status = PayloadRealizationBindingStatus.PROVED
        relation = PayloadRealizationRelation.IDENTICAL_ADDRESS
        proof_refs: tuple[str, ...] = (
            "coverage_payload_ref_unique",
            "coverage_payload_inventory_exact",
        )
        residual = ""
        if len(matching_units) != 1:
            status = (
                PayloadRealizationBindingStatus.MISSING
                if not matching_units
                else PayloadRealizationBindingStatus.AMBIGUOUS
            )
            relation = PayloadRealizationRelation.AMBIGUOUS
            proof_refs = ()
            residual = (
                "coverage payload reference is missing"
                if not matching_units
                else "coverage payload reference resolves to more than one unit"
            )
        elif body_lookup.lookup_status != "unique":
            status = (
                PayloadRealizationBindingStatus.MISSING
                if body_lookup.lookup_status == "missing"
                else PayloadRealizationBindingStatus.AMBIGUOUS
            )
            relation = PayloadRealizationRelation.AMBIGUOUS
            proof_refs = ()
            residual = (
                "coverage payload body unit is missing"
                if body_lookup.lookup_status == "missing"
                else "coverage payload body unit is ambiguous"
            )
        elif payload_ir is None:
            status = PayloadRealizationBindingStatus.MISSING
            relation = PayloadRealizationRelation.AMBIGUOUS
            proof_refs = ()
            residual = "coverage payload subtree is missing"
        elif digest is None:
            status = PayloadRealizationBindingStatus.UNRESOLVED
            relation = PayloadRealizationRelation.AMBIGUOUS
            proof_refs = ()
            residual = "coverage payload subtree has no digest witness"

        return PayloadRealizationBinding(
            effect_occurrence_id=f"{self.source_ref}:coverage:{source_ref.unit_id}",
            legal_target=legal_target,
            payload_expression_ref=ExpressionAddressRef(
                expression=self._payload_expression_ref(),
                address=legal_target,
            ),
            payload_source_address=legal_target,
            payload_source_unit_id=source_ref.unit_id,
            relation=relation,
            binding_status=status,
            payload_subtree_digest=digest if status is PayloadRealizationBindingStatus.PROVED else None,
            proof_refs=proof_refs,
            blocking_residual=residual,
        )

    def payload_realization_binding(
        self,
        target_unit_kind: TargetUnitKind | str,
        target_norm: str,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> PayloadRealizationBinding:
        """Prove the payload selector for one FI-derived target.

        Exact same-address payloads are admitted directly.  A paired payload
        body may therefore prove an exact FI target even when its source
        johtolause names only a partial source-coordinate subset.  A
        non-identical source coordinate is admitted only when the FI ClauseAST
        contains the requested target and the registered payload recognizer yields one
        unique source unit.  No candidate is broadened by text similarity or
        list order.
        """

        key = SourceUnitLookup(
            unit_kind=str(target_unit_kind or ""),
            label=_norm_num_token(target_norm),
            chapter=(
                canonical_structural_label("chapter", target_chapter)
                if target_chapter
                else None
            ),
            part=_norm_num_token(target_part or "") if target_part else None,
        )
        cached = self._payload_binding_cache.get(key)
        if cached is not None:
            return cached

        try:
            legal_target = self._lookup_effect_target(
                key.unit_kind,
                key.label,
                key.chapter,
                key.part,
            )
        except ValueError as exc:
            # Carrier validation is a typed source residual, not a benchmark
            # crash.  Keep the canonical focus as the evidence subject while
            # refusing to select any payload from the contradictory
            # enclosing coordinate.
            focus_kind = key.unit_kind
            focus_label = (
                canonical_structural_label("chapter", key.label)
                if focus_kind == "chapter"
                else canonical_structural_label("part", key.label)
                if focus_kind == "part"
                else key.label
            )
            focus_target = LegalAddress(path=((focus_kind, focus_label),))
            binding = PayloadRealizationBinding(
                effect_occurrence_id=f"{self.source_ref}:{focus_target}",
                legal_target=focus_target,
                payload_expression_ref=ExpressionAddressRef(
                    expression=self._payload_expression_ref(),
                    address=focus_target,
                ),
                payload_source_address=focus_target,
                payload_source_unit_id="<conflicting-target>",
                relation=PayloadRealizationRelation.AMBIGUOUS,
                binding_status=PayloadRealizationBindingStatus.CONTRADICTION,
                proof_refs=("source_model_target_carrier_validation",),
                blocking_residual=str(exc),
            )
            self._payload_binding_cache[key] = binding
            return binding
        def make_binding(
            *,
            binding_status_value: PayloadRealizationBindingStatus,
            relation: PayloadRealizationRelation,
            source_address: LegalAddress,
            source_unit_id: str,
            digest: DigestWitness | None,
            proof_refs: tuple[str, ...] = (),
            residual: str = "",
        ) -> PayloadRealizationBinding:
            if binding_status_value is PayloadRealizationBindingStatus.PROVED and digest is None:
                binding_status_value = PayloadRealizationBindingStatus.UNRESOLVED
                relation = PayloadRealizationRelation.AMBIGUOUS
                proof_refs = ()
                residual = (
                    residual
                    or "payload source unit has no digest witness; binding remains unresolved"
                )
            return PayloadRealizationBinding(
                effect_occurrence_id=f"{self.source_ref}:{legal_target}",
                legal_target=legal_target,
                payload_expression_ref=ExpressionAddressRef(
                    expression=self._payload_expression_ref(),
                    address=source_address,
                ),
                payload_source_address=source_address,
                payload_source_unit_id=source_unit_id,
                relation=relation,
                binding_status=binding_status_value,
                payload_subtree_digest=digest,
                proof_refs=proof_refs,
                blocking_residual=residual[:400],
            )

        fi_target_proof = self._fi_effect_target_proof(legal_target)

        def unscoped_payload_scope_binding() -> PayloadRealizationBinding | None:
            """Prove a unique payload leaf when its wrapper omits FI scope.

            A recurring Finlex pair shape carries Swedish amendment sections at
            the body root while the Finnish operation expression places those
            same sections under explicit chapters.  The payload leaf identity
            is still exact: admit the pair only when the scoped lookup misses,
            the unscoped payload inventory has exactly one leaf with no own
            scope, and the FI ClauseAST already proves the full scoped target.
            A second same-label payload unit, a scoped payload unit, or an
            unproved FI target remains unresolved.
            """

            if (
                self.payload_tree is None
                or key.unit_kind != "section"
                or not (key.chapter or key.part)
                or requested_body.lookup_status != "missing"
                or not fi_target_proof.proved
            ):
                return None
            unscoped = self.lookup_body_unit(key.unit_kind, key.label)
            if unscoped.lookup_status != "unique" or unscoped.unique_unit is None:
                return None
            source_unit = unscoped.unique_unit
            if source_unit.chapter_label or source_unit.part_label:
                return None
            payload_ir, _cross_heading_ir = self._source_payload_ir_index().observed_payload(
                source_unit.unit_id
            )
            digest = self._payload_subtree_digest(source_unit.unit_id)
            if payload_ir is None or digest is None:
                return None
            source_address = LegalAddress(
                path=((key.unit_kind, key.label),)
            )
            return make_binding(
                binding_status_value=PayloadRealizationBindingStatus.PROVED,
                relation=PayloadRealizationRelation.IDENTICAL_ADDRESS,
                source_address=source_address,
                source_unit_id=source_unit.unit_id,
                digest=digest,
                proof_refs=(
                    *fi_target_proof.proof_refs,
                    FI_PAYLOAD_BINDING_UNSCOPED_SCOPE_RULE_ID,
                    "sv_payload_inventory_exact_target",
                ),
            )

        payload_johto = self._payload_johtolause()
        payload_expression_ref = self._payload_expression_ref()
        # The coordinate grammar is language-owned.  Swedish has the one
        # bounded recognizer currently available; another payload language
        # may still prove an exact same-address inventory unit, but it cannot
        # silently borrow Swedish source-coordinate semantics.
        parse_result: SwedishSourceReferenceParse | None = None
        if payload_expression_ref.language.value == "sv":
            if self._swedish_source_reference_parse_cache is None:
                self._swedish_source_reference_parse_cache = (
                    parse_swedish_source_references(payload_johto)
                )
            parse_result = self._swedish_source_reference_parse_cache
            references = parse_result.references
            if self._swedish_payload_binding_candidates_cache is None:
                self._swedish_payload_binding_candidates_cache = (
                    self._payload_binding_candidates(references)
                )
            candidates = self._swedish_payload_binding_candidates_cache
        else:
            references = ()
            candidates = self._payload_binding_candidates(references)
        requested_body = self.lookup_body_unit(
            key.unit_kind,
            key.label,
            target_chapter=key.chapter,
            target_part=key.part,
        )

        # A fixture/source without an operative formula may still prove an
        # identical source coordinate from the exact inventory.  This is not a
        # cross-coordinate fallback and cannot produce an alias.
        if not payload_johto:
            reconciled = unscoped_payload_scope_binding()
            if reconciled is not None:
                self._payload_binding_cache[key] = reconciled
                return reconciled
            if requested_body.lookup_status == "unique" and requested_body.unique_unit is not None:
                source_address = legal_target
                binding = make_binding(
                    binding_status_value=PayloadRealizationBindingStatus.PROVED,
                    relation=PayloadRealizationRelation.IDENTICAL_ADDRESS,
                    source_address=source_address,
                    source_unit_id=requested_body.unique_unit.unit_id,
                    digest=self._payload_subtree_digest(requested_body.unique_unit.unit_id),
                    proof_refs=("payload_inventory_exact",),
                )
            elif requested_body.lookup_status == "ambiguous":
                binding = make_binding(
                    binding_status_value=PayloadRealizationBindingStatus.AMBIGUOUS,
                    relation=PayloadRealizationRelation.AMBIGUOUS,
                    source_address=legal_target,
                    source_unit_id="<ambiguous-source-unit>",
                    digest=None,
                    residual="exact payload source coordinate is ambiguous",
                )
            else:
                binding = make_binding(
                    binding_status_value=PayloadRealizationBindingStatus.MISSING,
                    relation=PayloadRealizationRelation.AMBIGUOUS,
                    source_address=legal_target,
                    source_unit_id="<missing-source-unit>",
                    digest=None,
                    residual="exact payload source coordinate is missing",
                )
            self._payload_binding_cache[key] = binding
            return binding

        if not references:
            reconciled = unscoped_payload_scope_binding()
            if reconciled is not None:
                self._payload_binding_cache[key] = reconciled
                return reconciled
            # A payload formula may use a construction outside its registered
            # binding recognizer.  That does not invalidate an independently
            # exact source coordinate: when the paired payload inventory has a
            # unique unit at the FI target, consume that identity binding and
            # retain the parser residual as proof metadata.  Cross-coordinate
            # aliases still require the recognizer and FI target proof below.
            if requested_body.lookup_status == "unique" and requested_body.unique_unit is not None:
                proof_refs = ["payload_inventory_exact"]
                residual = ""
                if parse_result is not None:
                    proof_refs.append("sv_source_reference_parser_residual")
                    residual = f"source_snippet={parse_result.residual_text!r}"
                else:
                    proof_refs.append("payload_language_reference_parser_unavailable")
                    residual = (
                        "no coordinate recognizer is registered for payload language "
                        f"{payload_expression_ref.language.value!r}; "
                        "exact inventory identity remains the only admitted proof"
                    )
                binding = make_binding(
                    binding_status_value=PayloadRealizationBindingStatus.PROVED,
                    relation=PayloadRealizationRelation.IDENTICAL_ADDRESS,
                    source_address=legal_target,
                    source_unit_id=requested_body.unique_unit.unit_id,
                    digest=self._payload_subtree_digest(requested_body.unique_unit.unit_id),
                    proof_refs=tuple(proof_refs),
                    residual=residual,
                )
            else:
                residual = (
                    "payload operative formula yielded no typed source coordinate; "
                    f"source_snippet={parse_result.residual_text!r}"
                    if parse_result is not None
                    else (
                        "payload language has no registered source-coordinate "
                        "recognizer and exact payload inventory lookup did not resolve"
                    )
                )
                binding = make_binding(
                    binding_status_value=PayloadRealizationBindingStatus.UNRESOLVED,
                    relation=PayloadRealizationRelation.AMBIGUOUS,
                    source_address=legal_target,
                    source_unit_id="<unresolved-source-unit>",
                    digest=None,
                    residual=residual,
                )
            self._payload_binding_cache[key] = binding
            return binding

        exact = tuple(
            candidate
            for candidate in candidates
            if candidate.base_address == legal_target
        )
        fi_target_proved = fi_target_proof.proved

        selected: tuple[_PayloadBindingCandidate, ...]
        relation: PayloadRealizationRelation
        if exact:
            selected = exact
            relation = (
                PayloadRealizationRelation.IDENTICAL_ADDRESS
                if all(candidate.reference.address == legal_target for candidate in exact)
                else PayloadRealizationRelation.WHOLE_UNIT_REALIZATION
            )
        elif not fi_target_proved:
            binding = make_binding(
                binding_status_value=PayloadRealizationBindingStatus.CONTRADICTION,
                relation=PayloadRealizationRelation.AMBIGUOUS,
                source_address=legal_target,
                source_unit_id="<contradictory-source-unit>",
                digest=None,
                residual=(
                    f"FI ClauseAST has no target containing {legal_target}; "
                    "a payload source coordinate cannot retarget the effect"
                ),
            )
            self._payload_binding_cache[key] = binding
            return binding
        else:
            # Finnish ClauseAST owns the effect target.  Historical payload
            # johtolausees often enumerate only a subset of the amended body
            # (for example a few introductory references), while the paired
            # payload body carries a unique payload at every FI target.  When
            # the exact target is independently present in that typed body
            # inventory, consume it directly instead of treating the partial
            # source-reference list as an alias/ambiguity.  This is a strict
            # identity proof: no text similarity, ordinal fitting, or source
            # address invention is allowed.  If conversion cannot produce a
            # payload IR, retain the normal source-reference path and its
            # residual rather than minting a binding.
            reconciled = unscoped_payload_scope_binding()
            if reconciled is not None:
                self._payload_binding_cache[key] = reconciled
                return reconciled
            if requested_body.lookup_status == "unique" and requested_body.unique_unit is not None:
                payload_ir, _cross_heading_ir = self._source_payload_ir_index().observed_payload(
                    requested_body.unique_unit.unit_id
                )
                exact_digest = self._payload_subtree_digest(
                    requested_body.unique_unit.unit_id
                )
                if payload_ir is not None and exact_digest is not None:
                    binding = make_binding(
                        binding_status_value=PayloadRealizationBindingStatus.PROVED,
                        relation=PayloadRealizationRelation.IDENTICAL_ADDRESS,
                        source_address=legal_target,
                        source_unit_id=requested_body.unique_unit.unit_id,
                        digest=exact_digest,
                        proof_refs=(
                            *fi_target_proof.proof_refs,
                            "sv_payload_inventory_exact_target",
                            "sv_source_reference_partial_nonblocking",
                        ),
                    )
                    self._payload_binding_cache[key] = binding
                    return binding
            # First restrict the source references to this FI body leaf.  A
            # multi-target Swedish formula is one source expression, but each
            # FI effect occurrence still needs its own exact source selector;
            # using every candidate here made one unresolved section poison
            # every other target in the same amendment.
            matching_references = tuple(
                reference
                for reference in references
                if self._payload_reference_matches_target(
                    self._reference_base_address(reference),
                    legal_target,
                )
            )
            conflicting_references = tuple(
                reference
                for reference in references
                if self._payload_reference_scope_conflicts(
                    self._reference_base_address(reference),
                    legal_target,
                )
            )
            if conflicting_references:
                binding = make_binding(
                binding_status_value=PayloadRealizationBindingStatus.CONTRADICTION,
                    relation=PayloadRealizationRelation.AMBIGUOUS,
                    source_address=legal_target,
                    source_unit_id="<conflicting-source-unit>",
                    digest=None,
                    residual=(
                        "payload source reference carries an explicit scope "
                        "that conflicts with the FI target"
                    ),
                )
                self._payload_binding_cache[key] = binding
                return binding

            matching_candidates = tuple(
                candidate
                for candidate in candidates
                if self._payload_reference_matches_target(
                    candidate.base_address,
                    legal_target,
                )
            )
            # A true source-address alias may have no matching leaf at all
            # (the 1971/525 witness names Swedish section 8 for FI section 3),
            # but it is safe only when every recognized source reference points
            # to one unique payload unit.  Otherwise the selector is ambiguous.
            if matching_references:
                selected = matching_candidates
                if len(selected) < len(matching_references):
                    binding = make_binding(
                        binding_status_value=PayloadRealizationBindingStatus.AMBIGUOUS,
                        relation=PayloadRealizationRelation.AMBIGUOUS,
                        source_address=legal_target,
                        source_unit_id="<ambiguous-source-unit>",
                        digest=None,
                        residual=(
                            "one or more payload source references for the FI "
                            "target did not resolve to a unique payload unit"
                        ),
                    )
                    self._payload_binding_cache[key] = binding
                    return binding
            else:
                selected = candidates

            if not matching_references and len(selected) == 0:
                binding = make_binding(
                    binding_status_value=PayloadRealizationBindingStatus.UNRESOLVED,
                    relation=PayloadRealizationRelation.AMBIGUOUS,
                    source_address=legal_target,
                    source_unit_id="<ambiguous-source-unit>",
                    digest=None,
                    residual=(
                        "payload source references do not identify the FI target"
                    ),
                )
                self._payload_binding_cache[key] = binding
                return binding
            relation = PayloadRealizationRelation.SOURCE_ADDRESS_ALIAS

        distinct_units = {candidate.source_unit.unit_id for candidate in selected}
        if len(distinct_units) != 1:
            binding = make_binding(
                binding_status_value=(
                    PayloadRealizationBindingStatus.MISSING
                    if not selected
                    else PayloadRealizationBindingStatus.AMBIGUOUS
                ),
                relation=PayloadRealizationRelation.AMBIGUOUS,
                source_address=legal_target,
                source_unit_id=(
                    "<missing-source-unit>" if not selected else "<ambiguous-source-unit>"
                ),
                digest=None,
                residual=(
                    "no payload source unit matched the typed coordinate"
                    if not selected
                    else "more than one payload source unit matched the typed coordinate"
                ),
            )
            self._payload_binding_cache[key] = binding
            return binding

        candidate = selected[0]
        source_address = (
            candidate.reference.address
            if len(selected) == 1
            else candidate.base_address
        )
        binding = make_binding(
            binding_status_value=PayloadRealizationBindingStatus.PROVED,
            relation=relation,
            source_address=source_address,
            source_unit_id=candidate.source_unit.unit_id,
            digest=self._payload_subtree_digest(candidate.source_unit.unit_id),
            proof_refs=(
                *fi_target_proof.proof_refs,
                "sv_source_reference_unique",
                "sv_payload_inventory_unique",
            ),
        )
        self._payload_binding_cache[key] = binding
        return binding

    def has_source_node(
        self,
        target_unit_kind: TargetUnitKind | str,
        target_norm: str,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> bool:
        """Return whether the source body contains the normalized target."""
        lookup = self.lookup_body_unit(
            str(target_unit_kind or ""),
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        if lookup.lookup_status != "missing":
            return True
        return str(target_unit_kind or "") == "section" and self.has_single_unlabeled_section_payload()

    def lookup_payload_ir(
        self,
        target_unit_kind: TargetUnitKind | str,
        target_norm: str,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> SourcePayloadLookupResult:
        """Return cached typed payload lookup for a source-body target."""
        key = SourceUnitLookup(
            unit_kind=str(target_unit_kind or ""),
            label=_norm_num_token(target_norm),
            chapter=(
                canonical_structural_label("chapter", target_chapter)
                if target_chapter
                else None
            ),
            part=_norm_num_token(target_part or "") if target_part else None,
        )
        if self.payload_tree is not None:
            # The paired lane never uses the Finnish effect coordinate as a
            # payload lookup key directly.  First prove a source selector,
            # then consume that selector at this boundary.
            if key not in self._payload_ir_cache:
                binding = self.payload_realization_binding(
                    key.unit_kind,
                    key.label,
                    target_chapter=key.chapter,
                    target_part=key.part,
                )
                self._payload_ir_cache[key] = self.lookup_payload_ir_for_binding(binding)
            return self._payload_ir_cache[key]
        if key not in self._payload_ir_cache:
            body_lookup = self.lookup_body_unit(
                key.unit_kind,
                key.label,
                target_chapter=key.chapter,
                target_part=key.part,
            )
            if body_lookup.lookup_status != "unique":
                self._payload_ir_cache[key] = SourcePayloadLookupResult(
                    lookup_status=body_lookup.lookup_status,
                    query=body_lookup.query,
                    body_lookup_status=body_lookup.lookup_status,
                    body_candidates=body_lookup.candidates,
                    payload_basis="none",
                    payload_ir=None,
                    cross_heading_ir=None,
                )
                return self._payload_ir_cache[key]

            observed_unit = body_lookup.unique_unit
            payload_ir, cross_heading_ir = (
                self._source_payload_ir_index().observed_payload(observed_unit.unit_id)
                if observed_unit is not None
                else (None, None)
            )
            if payload_ir is not None:
                lookup_status = "unique"
                payload_basis: Literal["body_inventory", "none"] = "body_inventory"
            else:
                lookup_status = "missing"
                payload_basis = "none"
            self._payload_ir_cache[key] = SourcePayloadLookupResult(
                lookup_status=lookup_status,
                query=body_lookup.query,
                body_lookup_status=body_lookup.lookup_status,
                body_candidates=body_lookup.candidates,
                payload_basis=payload_basis,
                payload_ir=payload_ir,
                cross_heading_ir=cross_heading_ir,
            )
        return self._payload_ir_cache[key]

    def lookup_preceding_cross_heading_payload(
        self,
        target_norm: str,
        *,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> SourcePayloadLookupResult:
        """Resolve an explicit ``otsikko_edella`` source-shape witness.

        Some Finlex amendment bodies carry only the cross-heading named by the
        Finnish leading clause; the section number in that clause is a legal
        target, not a body payload coordinate.  Admit that shape only when the
        FI operation tree and the payload tree each expose exactly one matching
        container candidate.  The returned IR is Swedish (or the explicit
        payload language); FI source structure supplies only the uniqueness
        proof.
        """

        key = SourceUnitLookup(
            unit_kind="section",
            label=_norm_num_token(target_norm),
            chapter=(
                canonical_structural_label("chapter", target_chapter)
                if target_chapter
                else None
            ),
            part=_norm_num_token(target_part or "") if target_part else None,
        )
        cached = self._preceding_cross_heading_payload_cache.get(key)
        if cached is not None:
            return cached

        body_lookup = self.lookup_body_unit(
            "section",
            key.label,
            target_chapter=key.chapter,
            target_part=key.part,
        )
        query = body_lookup.query

        def matches_scope(candidate: _PrecedingCrossHeadingCandidate) -> bool:
            path = candidate.source_address.path
            if key.chapter is not None:
                candidate_chapters = tuple(
                    _norm_num_token(label)
                    for kind, label in path
                    if kind == "chapter"
                )
                # A sectionless provisions wrapper has no chapter node even
                # when FI's leading clause supplies a chapter-scoped target.
                # Permit that shape only for the named wrapper candidate; a
                # concrete, conflicting chapter remains a contradiction.
                if candidate_chapters and key.chapter not in candidate_chapters:
                    return False
                if not candidate_chapters and not any(
                    kind == "hcontainer" and label == "statuteProvisionsWrapper"
                    for kind, label in candidate.container_key
                ):
                    return False
            if key.part is not None and not any(
                kind == "part" and _norm_num_token(label) == key.part
                for kind, label in path
            ):
                return False
            return True

        operation_candidates = tuple(
            candidate
            for candidate in _preceding_cross_heading_candidates(self.muutos_tree)
            if matches_scope(candidate)
        )
        payload_candidates = (
            operation_candidates
            if self.payload_tree is None
            else tuple(
                candidate
                for candidate in _preceding_cross_heading_candidates(self.payload_tree)
                if matches_scope(candidate)
            )
        )
        operation_by_key: dict[
            tuple[tuple[str, str], ...], tuple[_PrecedingCrossHeadingCandidate, ...]
        ] = {}
        payload_by_key: dict[
            tuple[tuple[str, str], ...], tuple[_PrecedingCrossHeadingCandidate, ...]
        ] = {}
        for candidate in operation_candidates:
            operation_by_key[candidate.container_key] = (
                *(operation_by_key[candidate.container_key] if candidate.container_key in operation_by_key else ()),
                candidate,
            )
        for candidate in payload_candidates:
            payload_by_key[candidate.container_key] = (
                *(payload_by_key[candidate.container_key] if candidate.container_key in payload_by_key else ()),
                candidate,
            )
        pairs = tuple(
            (operation_by_key[container_key][0], payload_by_key[container_key][0])
            for container_key in operation_by_key.keys() & payload_by_key.keys()
            if len(operation_by_key[container_key]) == 1
            and len(payload_by_key[container_key]) == 1
        )

        if len(pairs) != 1:
            lookup_status_value: Literal["unique", "missing", "ambiguous"] = (
                "missing"
                if not operation_candidates or not payload_candidates or not pairs
                else "ambiguous"
            )
            result = SourcePayloadLookupResult(
                lookup_status=lookup_status_value,
                query=query,
                body_lookup_status=body_lookup.lookup_status,
                body_candidates=body_lookup.candidates,
                payload_basis="none",
                payload_ir=None,
                cross_heading_ir=None,
            )
            self._preceding_cross_heading_payload_cache[key] = result
            return result

        operation_candidate, payload_candidate = pairs[0]
        cross_heading_ir = fi_xml_to_ir_node(
            copy.deepcopy(payload_candidate.cross_heading),
            _fi_label_postprocessor,
        )
        if cross_heading_ir is None:
            result = SourcePayloadLookupResult(
                lookup_status="missing",
                query=query,
                body_lookup_status=body_lookup.lookup_status,
                body_candidates=body_lookup.candidates,
                payload_basis="none",
                payload_ir=None,
                cross_heading_ir=None,
            )
            self._preceding_cross_heading_payload_cache[key] = result
            return result
        if self.payload_tree is not None:
            cross_heading_ir = _mark_expression_payload_positional_witness(
                cross_heading_ir
            )
        if cross_heading_ir is None:
            result = SourcePayloadLookupResult(
                lookup_status="missing",
                query=query,
                body_lookup_status=body_lookup.lookup_status,
                body_candidates=body_lookup.candidates,
                payload_basis="none",
                payload_ir=None,
                cross_heading_ir=None,
            )
            self._preceding_cross_heading_payload_cache[key] = result
            return result
        payload_ir = _preceding_cross_heading_section_payload(
            target_label=key.label,
            cross_heading=cross_heading_ir,
        )
        payload_source_address = payload_candidate.source_address
        legal_target = self._lookup_effect_target(
            "section",
            key.label,
            key.chapter,
            key.part,
        )
        source_key = "/".join(
            f"{kind}:{label}" for kind, label in payload_candidate.container_key
        )
        source_unit_id = (
            f"crossHeading:{source_key}:before:{payload_candidate.following_section_label}"
        )
        sectionless_scope_ref = (
            "fi_sectionless_payload_wrapper_scope_reconciled"
            if not any(kind == "chapter" for kind, _label in payload_source_address.path)
            and key.chapter is not None
            else None
        )
        binding = PayloadRealizationBinding(
            effect_occurrence_id=f"{self.source_ref}:{legal_target}",
            legal_target=legal_target,
            payload_expression_ref=ExpressionAddressRef(
                expression=self._payload_expression_ref(),
                address=payload_source_address,
            ),
            payload_source_address=payload_source_address,
            payload_source_unit_id=source_unit_id,
            relation=PayloadRealizationRelation.SOURCE_ADDRESS_ALIAS,
            binding_status=PayloadRealizationBindingStatus.PROVED,
            payload_subtree_digest=content_digest_witness(
                etree.tostring(payload_candidate.cross_heading, encoding="utf-8")
            ),
            proof_refs=(
                FI_PRECEDING_CROSS_HEADING_PAYLOAD_RULE_ID,
                "fi_preceding_cross_heading_unique",
                FI_PRECEDING_CROSS_HEADING_SECTION_CARRIER_RULE_ID,
                (
                    "payload_preceding_cross_heading_unique"
                    if self.payload_tree is not None
                    else "source_preceding_cross_heading_unique"
                ),
                "fi_operation_payload_container_pair_unique",
                str(operation_candidate.source_address),
                *( (sectionless_scope_ref,) if sectionless_scope_ref is not None else () ),
            ),
        )
        result = SourcePayloadLookupResult(
            lookup_status="unique",
            query=query,
            body_lookup_status=body_lookup.lookup_status,
            body_candidates=body_lookup.candidates,
            payload_basis="preceding_cross_heading",
            payload_ir=payload_ir,
            cross_heading_ir=cross_heading_ir,
            payload_binding=binding,
        )
        self._preceding_cross_heading_payload_cache[key] = result
        return result

    def has_preceding_cross_heading_payload(
        self,
        target_norm: str,
        *,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> bool:
        """Return whether the named cross-heading recovery is proved."""

        lookup = self.lookup_preceding_cross_heading_payload(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        return (
            lookup.lookup_status == "unique"
            and lookup.cross_heading_ir is not None
            and lookup.payload_binding is not None
            and lookup.payload_binding.binding_status
            is PayloadRealizationBindingStatus.PROVED
        )

    def _proved_expression_payload_binding(
        self,
        target_norm: str,
        *,
        target_chapter: str | None,
        target_part: str | None,
    ) -> PayloadRealizationBinding | None:
        """Return the already-proved paired payload selector, if any.

        All expression-structure adapters consume the same binding waist.  A
        shape-specific adapter may reject its local structure, but it may not
        invent a second source-address lookup or treat a missing selector as a
        positional match.
        """

        binding = self.lookup_payload_ir(
            "section",
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        ).payload_binding
        if (
            binding is None
            or binding.binding_status is not PayloadRealizationBindingStatus.PROVED
            or binding.payload_source_address is None
        ):
            return None
        return binding

    def _resolve_expression_subsection_target(
        self,
        *,
        target_norm: str,
        target_subsection: str,
        operation_address: LegalAddress,
        fi_target_proof: _FIEffectTargetProof,
        operation_scope_reconciled: bool,
    ) -> _ExpressionSubsectionTargetResolution:
        """Resolve one named subsection through the FI target evidence waist."""

        normalized_subsection = _norm_num_token(str(target_subsection or ""))
        expected_target = LegalAddress(
            path=(*operation_address.path, ("subsection", normalized_subsection))
        )
        scope_reconciled = (
            operation_scope_reconciled
            or fi_target_proof.target_proof_status == "scope_reconciled"
        )
        target_matches = tuple(
            target
            for target in self._fi_effect_targets()
            if target == expected_target
            or (
                scope_reconciled
                and target.path[-2:]
                == (
                    ("section", _norm_num_token(target_norm)),
                    ("subsection", normalized_subsection),
                )
            )
        )
        return _ExpressionSubsectionTargetResolution(
            expected_target=expected_target,
            matched_targets=target_matches,
            scope_reconciled=scope_reconciled,
        )

    def reconciled_expression_structure_sections(
        self,
        section_labels: tuple[str, ...],
    ) -> tuple[str, ...]:
        """Return raw pair-shape labels reconciled by the source-model IR.

        ``FinlandExpressionSourcePair`` records direct XML-unit shape before
        source-model normalization.  A translated expression can therefore
        look divergent at the raw seam while the ordinary FI parser already
        proves identical typed section structure (for example, an extra
        unlabelled subsection is folded into the preceding list subsection).
        This method reports only that comparison fact: both source sections
        must be unique, payload binding must be proved, and the normalized IR
        direct-unit counts must match.  It does not select an address or grant
        replay authority.
        """

        if self.payload_tree is None:
            return ()
        from lawvm.finland.amendment_payload_lookup import _find_muutos_ir

        reconciled: list[str] = []
        for raw_label in section_labels:
            label = _norm_num_token(raw_label)
            if not label:
                continue
            operation_element = self._unique_source_section_element(
                label,
                target_chapter=None,
                target_part=None,
            )
            if operation_element is None:
                continue
            operation_ir, _ = _find_muutos_ir(
                self.muutos_tree,
                target_unit_kind="section",
                target_norm=label,
            )
            payload_lookup = self.lookup_payload_ir("section", label)
            payload_ir = payload_lookup.payload_ir
            binding = payload_lookup.payload_binding
            if (
                operation_ir is None
                or operation_ir.kind is not IRNodeKind.SECTION
                or payload_ir is None
                or payload_ir.kind is not IRNodeKind.SECTION
                or binding is None
                or binding.binding_status is not PayloadRealizationBindingStatus.PROVED
            ):
                continue

            def direct_counts(node: IRNode) -> tuple[tuple[str, int], ...]:
                counts: dict[str, int] = {}
                for child in node.children:
                    kind = child.kind.value
                    if kind not in {"subsection", "paragraph", "item", "subitem", "point"}:
                        continue
                    counts[kind] = counts.get(kind, 0) + 1
                return tuple(sorted(counts.items()))

            def table_count(node: IRNode) -> int:
                count = 0
                pending = [node]
                while pending:
                    candidate = pending.pop()
                    count += candidate.kind is IRNodeKind.TABLE
                    pending.extend(candidate.children)
                return count

            if (
                direct_counts(operation_ir) == direct_counts(payload_ir)
                and table_count(operation_ir) == table_count(payload_ir)
            ):
                reconciled.append(label)
                continue

            # A sparse translated expression can carry only the subsection
            # named by the FI effect while the FI operation source retains an
            # unmodified contextual subsection beside it.  The raw pair is
            # therefore structurally divergent, but the typed source model
            # has already proved the payload's source address and effect
            # target.  Record this as a reconciliation observation without
            # pretending that the payload authorizes a whole-section write.
            positional_payload_subsections = tuple(
                child
                for child in payload_ir.children
                if child.kind is IRNodeKind.SUBSECTION
                and child.attrs.get(EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR)
            )
            operation_subsections = tuple(
                child
                for child in operation_ir.children
                if child.kind is IRNodeKind.SUBSECTION
            )
            target_subsections = tuple(
                target
                for target in self._fi_effect_targets()
                if target.path[-2:-1] == (("section", label),)
                and len(target.path) >= 2
                and target.path[-1][0] == "subsection"
            )
            if (
                len(operation_subsections) >= 2
                and len(positional_payload_subsections) == 1
                and len(target_subsections) == 1
                and len(
                    tuple(
                        child
                        for child in operation_subsections
                        if _norm_num_token(str(child.label or ""))
                        == _norm_num_token(str(target_subsections[0].path[-1][1]))
                    )
                )
                == 1
                and binding.payload_source_address is not None
                and binding.payload_source_address.path[-2:-1]
                == (("section", label),)
                and binding.payload_source_address.path[-1][0] == "subsection"
                and _norm_num_token(str(binding.payload_source_address.path[-1][1]))
                == _norm_num_token(str(target_subsections[0].path[-1][1]))
            ):
                reconciled.append(label)
        return tuple(reconciled)

    def _project_expression_payload_positional_wrap_up(
        self,
        *,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None,
        target_subsection: str,
        operation_address: LegalAddress,
        fi_target_proof: _FIEffectTargetProof,
        operation_ir: IRNode,
        operation_scope_reconciled: bool,
        payload_ir: IRNode,
    ) -> ExpressionPayloadStructureProjection:
        """Bridge one source-positioned sentencing wrap-up onto FI structure.

        One Finlex export shape keeps the sentencing clause as a Swedish
        ``WRAP_UP`` sibling after the final numbered paragraph, while the FI
        operation expression keeps the same prose as an unnumbered
        ``SUBPARAGRAPH`` inside that paragraph and carries an omission marker.
        The bridge is admitted only for one explicitly targeted subsection and
        one exact paragraph-shape witness; it never infers a target from
        Swedish order or text.
        """

        def result(
            projection_status: Literal["not_applicable", "proved", "unresolved"],
            *,
            projected: IRNode | None = None,
            payload_address: LegalAddress | None = None,
            proof_refs: tuple[str, ...] = (),
            before_shape: tuple[str, ...] = (),
            after_shape: tuple[str, ...] = (),
            residual: str = "",
        ) -> ExpressionPayloadStructureProjection:
            return ExpressionPayloadStructureProjection(
                projection_status=projection_status,
                projection_rule_id=EXPRESSION_PAYLOAD_POSITIONAL_WRAP_UP_PROJECTION_RULE_ID,
                payload_ir=projected,
                target_subsection=str(target_subsection or ""),
                operation_source_address=operation_address,
                payload_source_address=payload_address,
                proof_refs=proof_refs,
                before_shape=before_shape,
                after_shape=after_shape,
                residual=residual[:400],
            )

        normalized_target_subsection = _norm_num_token(str(target_subsection or ""))
        if (
            not normalized_target_subsection
            or operation_ir.kind is not IRNodeKind.SECTION
            or payload_ir.kind is not IRNodeKind.SECTION
        ):
            return result("not_applicable")

        operation_subsections = tuple(
            child
            for child in operation_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        payload_subsections = tuple(
            child
            for child in payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        if len(operation_subsections) != 1 or len(payload_subsections) != 1:
            return result("not_applicable")
        operation_subsection, payload_subsection = (
            operation_subsections[0],
            payload_subsections[0],
        )
        if not (
            operation_subsection.attrs.get("lawvm_source_positional_label")
            and payload_subsection.attrs.get(
                EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR
            )
        ):
            return result("not_applicable")

        target_resolution = self._resolve_expression_subsection_target(
            target_norm=target_norm,
            target_subsection=normalized_target_subsection,
            operation_address=operation_address,
            fi_target_proof=fi_target_proof,
            operation_scope_reconciled=operation_scope_reconciled,
        )
        if not target_resolution.unique:
            return result(
                "unresolved",
                residual=target_resolution.residual,
            )

        payload_wrap_ups = tuple(
            child
            for child in payload_subsection.children
            if child.kind is IRNodeKind.WRAP_UP
        )
        if len(payload_wrap_ups) != 1 or any(
            child.kind is IRNodeKind.WRAP_UP for child in operation_subsection.children
        ):
            return result("not_applicable")

        payload_core_children = tuple(
            child
            for child in payload_subsection.children
            if child.kind is not IRNodeKind.WRAP_UP
        )
        operation_children = tuple(operation_subsection.children)
        if tuple(child.kind for child in operation_children) != tuple(
            child.kind for child in payload_core_children
        ):
            return result("not_applicable")

        operation_paragraphs = tuple(
            child for child in operation_children if child.kind is IRNodeKind.PARAGRAPH
        )
        payload_paragraphs = tuple(
            child
            for child in payload_core_children
            if child.kind is IRNodeKind.PARAGRAPH
        )
        if len(operation_paragraphs) != len(payload_paragraphs) or not operation_paragraphs:
            return result("not_applicable")
        if tuple(str(child.label or "") for child in operation_paragraphs) != tuple(
            str(child.label or "") for child in payload_paragraphs
        ):
            return result("unresolved", residual="positional wrap-up paragraph labels are not aligned")

        bridge_count = 0
        projected_paragraphs: dict[str, IRNode] = {}
        for operation_paragraph, payload_paragraph in zip(
            operation_paragraphs,
            payload_paragraphs,
            strict=True,
        ):
            operation_nums = tuple(
                child
                for child in operation_paragraph.children
                if child.kind is IRNodeKind.NUM
            )
            payload_contents = tuple(
                child
                for child in payload_paragraph.children
                if child.kind is IRNodeKind.CONTENT
            )
            operation_intros = tuple(
                child
                for child in operation_paragraph.children
                if child.kind is IRNodeKind.INTRO
            )
            operation_subparagraphs = tuple(
                child
                for child in operation_paragraph.children
                if child.kind is IRNodeKind.SUBPARAGRAPH
            )
            operation_omissions = tuple(
                child
                for child in operation_paragraph.children
                if child.kind is IRNodeKind.OMISSION
            )
            bridge_shape = (
                tuple(child.kind for child in operation_paragraph.children)
                == (
                    IRNodeKind.NUM,
                    IRNodeKind.INTRO,
                    IRNodeKind.SUBPARAGRAPH,
                    IRNodeKind.OMISSION,
                )
                and tuple(child.kind for child in payload_paragraph.children)
                == (IRNodeKind.NUM, IRNodeKind.CONTENT)
                and len(operation_nums) == 1
                and len(payload_contents) == 1
                and len(operation_intros) == 1
                and len(operation_subparagraphs) == 1
                and len(operation_omissions) == 1
            )
            if bridge_shape:
                bridge_count += 1
                projected_paragraphs[str(operation_paragraph.label or "")] = IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label=operation_paragraph.label,
                    text=operation_paragraph.text,
                    attrs=_expression_payload_projection_attrs(
                        operation_paragraph.attrs
                    ),
                    children=(
                        operation_nums[0],
                        IRNode(
                            kind=IRNodeKind.INTRO,
                            label=operation_intros[0].label,
                            text=payload_contents[0].text,
                            attrs=_expression_payload_projection_attrs(
                                operation_intros[0].attrs
                            ),
                            children=payload_contents[0].children,
                        ),
                        IRNode(
                            kind=IRNodeKind.SUBPARAGRAPH,
                            label=operation_subparagraphs[0].label,
                            text=payload_wrap_ups[0].text,
                            attrs=_expression_payload_projection_attrs(
                                operation_subparagraphs[0].attrs
                            ),
                            children=payload_wrap_ups[0].children,
                        ),
                        operation_omissions[0],
                    ),
                )
                continue
            if (
                len(operation_nums) != 1
                or len(payload_contents) != 1
                or any(
                    child.kind not in {IRNodeKind.NUM, IRNodeKind.CONTENT}
                    for child in operation_paragraph.children
                )
                or any(
                    child.kind not in {IRNodeKind.NUM, IRNodeKind.CONTENT}
                    for child in payload_paragraph.children
                )
            ):
                return result(
                    "not_applicable",
                    residual="positional wrap-up bridge requires one typed FI witness",
                )
            projected_paragraphs[str(operation_paragraph.label or "")] = IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label=operation_paragraph.label,
                text=operation_paragraph.text,
                attrs=_expression_payload_projection_attrs(operation_paragraph.attrs),
                children=(operation_nums[0], payload_contents[0]),
            )

        if bridge_count != 1:
            return result("not_applicable")
        payload_intro = next(
            (child for child in payload_core_children if child.kind is IRNodeKind.INTRO),
            None,
        )
        operation_intro = next(
            (child for child in operation_children if child.kind is IRNodeKind.INTRO),
            None,
        )
        if payload_intro is None or operation_intro is None:
            return result("not_applicable")
        projected_subsection_children: list[IRNode] = []
        for operation_child in operation_children:
            if operation_child.kind is IRNodeKind.INTRO:
                projected_subsection_children.append(
                    IRNode(
                        kind=IRNodeKind.INTRO,
                        label=operation_child.label,
                        text=payload_intro.text,
                        attrs=_expression_payload_projection_attrs(
                            operation_child.attrs
                        ),
                        children=payload_intro.children,
                    )
                )
            elif operation_child.kind is IRNodeKind.PARAGRAPH:
                projected_subsection_children.append(
                    projected_paragraphs[str(operation_child.label or "")]
                )
            elif operation_child.kind is IRNodeKind.OMISSION:
                projected_subsection_children.append(operation_child)
            else:
                return result(
                    "not_applicable",
                    residual=(
                        "positional wrap-up subsection contains unsupported child "
                        f"{operation_child.kind.value}"
                    ),
                )
        projected_subsection = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label=normalized_target_subsection,
            text=operation_subsection.text,
            attrs=_expression_payload_projection_attrs(operation_subsection.attrs),
            children=tuple(projected_subsection_children),
        )
        payload_subsection_ids = {id(child) for child in payload_subsections}
        projected_section_children: list[IRNode] = []
        inserted = False
        for child in payload_ir.children:
            if child.kind is IRNodeKind.SUBSECTION:
                if id(child) not in payload_subsection_ids:
                    return result("unresolved", residual="payload subsection identity could not be accounted for")
                if inserted:
                    continue
                projected_section_children.append(projected_subsection)
                inserted = True
            elif child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING, IRNodeKind.OMISSION}:
                projected_section_children.append(child)
            else:
                return result(
                    "unresolved",
                    residual=f"payload section contains unsupported direct child {child.kind.value}",
                )
        if not inserted:
            return result("unresolved", residual="payload subsection was not inserted into the projected section")
        binding = self._proved_expression_payload_binding(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        if binding is None:
            return result("unresolved", residual="paired payload source binding is not proved at projection seam")
        proof_refs = tuple(
            dict.fromkeys(
                (
                    *fi_target_proof.proof_refs,
                    *binding.proof_refs,
                    EXPRESSION_PAYLOAD_POSITIONAL_WRAP_UP_PROJECTION_RULE_ID,
                    "fi_operation_positional_subparagraph_wrap_up_unique",
                    "sv_payload_wrap_up_unique",
                    *(
                        ("fi_operation_subsection_scope_reconciled",)
                        if (
                            target_resolution.scope_reconciled
                            and target_resolution.matched_targets[0]
                            != target_resolution.expected_target
                        )
                        else ()
                    ),
                    *(
                        ("fi_operation_source_scope_reconciled",)
                        if operation_scope_reconciled
                        else ()
                    ),
                )
            )
        )
        projected = IRNode(
            kind=payload_ir.kind,
            label=payload_ir.label,
            text=payload_ir.text,
            attrs=_expression_payload_projection_attrs(payload_ir.attrs),
            children=tuple(projected_section_children),
        )
        return result(
            "proved",
            projected=projected,
            payload_address=binding.payload_source_address,
            proof_refs=proof_refs,
            before_shape=tuple(
                f"{child.kind.value}:{child.label or ''}" for child in payload_ir.children
            ),
            after_shape=tuple(
                f"{child.kind.value}:{child.label or ''}" for child in projected.children
            ),
        )

    def _project_expression_payload_terminal_content_reconciliation(
        self,
        *,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None,
        operation_address: LegalAddress,
        fi_target_proof: _FIEffectTargetProof,
        operation_ir: IRNode,
        operation_scope_reconciled: bool,
        payload_ir: IRNode,
    ) -> ExpressionPayloadStructureProjection:
        """Project one typed terminal-content segmentation difference.

        A small historical FI/SV family keeps the final numbered FI paragraph
        as two ``CONTENT`` children while the paired Swedish body keeps one
        final content child and carries the terminal tail in the subsection
        intro.  This seam admits only the exact source shape: one positional
        subsection on each side, equal contiguous numeric paragraph labels,
        one FI terminal paragraph with exactly two content children, and one
        typed SV content child for every paragraph.  The FI tree supplies
        labels and NUM markers; SV supplies all visible body text.
        """

        rule_id = EXPRESSION_PAYLOAD_TERMINAL_CONTENT_RECONCILIATION_RULE_ID

        def result(
            projection_status: Literal["not_applicable", "proved", "unresolved"],
            *,
            projected: IRNode | None = None,
            payload_address: LegalAddress | None = None,
            proof_refs: tuple[str, ...] = (),
            before_shape: tuple[str, ...] = (),
            after_shape: tuple[str, ...] = (),
            residual: str = "",
        ) -> ExpressionPayloadStructureProjection:
            return ExpressionPayloadStructureProjection(
                projection_status=projection_status,
                projection_rule_id=rule_id,
                payload_ir=projected,
                operation_source_address=operation_address,
                payload_source_address=payload_address,
                proof_refs=proof_refs,
                before_shape=before_shape,
                after_shape=after_shape,
                residual=residual[:400],
            )

        operation_subsections = tuple(
            child
            for child in operation_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        payload_subsections = tuple(
            child
            for child in payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        if (
            operation_ir.kind is not IRNodeKind.SECTION
            or payload_ir.kind is not IRNodeKind.SECTION
            or len(operation_subsections) != 1
            or len(payload_subsections) != 1
            or not operation_subsections[0].attrs.get("lawvm_source_positional_label")
            or not payload_subsections[0].attrs.get(
                EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR
            )
        ):
            return result("not_applicable")
        if not self._fi_effect_target_owns_section(
            operation_address,
            fi_target_proof,
        ):
            return result("not_applicable")
        if (
            tuple(child.kind for child in operation_ir.children)
            != tuple(child.kind for child in payload_ir.children)
            or _norm_num_token(str(operation_subsections[0].label or ""))
            != _norm_num_token(str(payload_subsections[0].label or ""))
        ):
            return result("not_applicable")

        operation_subsection, payload_subsection = (
            operation_subsections[0],
            payload_subsections[0],
        )
        operation_children = tuple(operation_subsection.children)
        payload_children = tuple(payload_subsection.children)
        operation_intros = tuple(
            child for child in operation_children if child.kind is IRNodeKind.INTRO
        )
        payload_intros = tuple(
            child for child in payload_children if child.kind is IRNodeKind.INTRO
        )
        operation_paragraphs = tuple(
            child for child in operation_children if child.kind is IRNodeKind.PARAGRAPH
        )
        payload_paragraphs = tuple(
            child for child in payload_children if child.kind is IRNodeKind.PARAGRAPH
        )
        if (
            len(operation_intros) != 1
            or len(payload_intros) != 1
            or len(operation_paragraphs) < 2
            or len(operation_paragraphs) != len(payload_paragraphs)
            or any(
                child.kind not in {IRNodeKind.INTRO, IRNodeKind.PARAGRAPH}
                for child in operation_children
            )
            or any(
                child.kind not in {IRNodeKind.INTRO, IRNodeKind.PARAGRAPH}
                for child in payload_children
            )
        ):
            return result("not_applicable")

        operation_labels = tuple(str(child.label or "") for child in operation_paragraphs)
        payload_labels = tuple(str(child.label or "") for child in payload_paragraphs)
        if (
            operation_labels != payload_labels
            or any(not label.isdigit() for label in operation_labels)
            or tuple(map(int, operation_labels))
            != tuple(range(int(operation_labels[0]), int(operation_labels[0]) + len(operation_labels)))
        ):
            return result("not_applicable")

        def parts(node: IRNode) -> tuple[IRNode, tuple[IRNode, ...]] | None:
            nums = tuple(child for child in node.children if child.kind is IRNodeKind.NUM)
            contents = tuple(
                child for child in node.children if child.kind is IRNodeKind.CONTENT
            )
            if (
                len(nums) != 1
                or not contents
                or any(
                    child.kind not in {IRNodeKind.NUM, IRNodeKind.CONTENT}
                    for child in node.children
                )
                or any(not irnode_to_text(content).strip() for content in contents)
            ):
                return None
            return nums[0], contents

        operation_parts = tuple(parts(node) for node in operation_paragraphs)
        payload_parts = tuple(parts(node) for node in payload_paragraphs)
        if any(part is None for part in operation_parts) or any(
            part is None for part in payload_parts
        ):
            return result("not_applicable")
        operation_parts = tuple(part for part in operation_parts if part is not None)
        payload_parts = tuple(part for part in payload_parts if part is not None)
        if (
            tuple(len(contents) for _num, contents in operation_parts[:-1])
            != (1,) * (len(operation_parts) - 1)
            or len(operation_parts[-1][1]) != 2
            or any(len(contents) != 1 for _num, contents in payload_parts)
        ):
            return result("not_applicable")
        if not irnode_to_text(payload_intros[0]).strip():
            return result("unresolved", residual="SV terminal-content intro is empty")

        projected_paragraphs = tuple(
            IRNode(
                kind=operation_node.kind,
                label=operation_node.label,
                text=operation_node.text,
                attrs=_expression_payload_projection_attrs(operation_node.attrs),
                children=(operation_num, payload_contents[0]),
            )
            for operation_node, (operation_num, _operation_contents), (
                _payload_num,
                payload_contents,
            ) in zip(operation_paragraphs, operation_parts, payload_parts, strict=True)
        )
        projected_subsection = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label=operation_subsection.label,
            text=operation_subsection.text,
            attrs=_expression_payload_projection_attrs(operation_subsection.attrs),
            children=(
                IRNode(
                    kind=IRNodeKind.INTRO,
                    label=operation_intros[0].label,
                    text=payload_intros[0].text,
                    attrs=_expression_payload_projection_attrs(payload_intros[0].attrs),
                    children=payload_intros[0].children,
                ),
                *projected_paragraphs,
            ),
        )
        projected_children: list[IRNode] = []
        inserted = False
        payload_heading = next(
            (child for child in payload_ir.children if child.kind is IRNodeKind.HEADING),
            None,
        )
        for operation_child in operation_ir.children:
            if operation_child.kind is IRNodeKind.SUBSECTION:
                projected_children.append(projected_subsection)
                inserted = True
            elif operation_child.kind is IRNodeKind.NUM:
                projected_children.append(operation_child)
            elif operation_child.kind is IRNodeKind.HEADING:
                if payload_heading is None:
                    return result("unresolved", residual="SV section heading is missing")
                projected_children.append(
                    IRNode(
                        kind=IRNodeKind.HEADING,
                        label=operation_child.label,
                        text=payload_heading.text,
                        attrs=_expression_payload_projection_attrs(operation_child.attrs),
                        children=payload_heading.children,
                    )
                )
            elif operation_child.kind is IRNodeKind.OMISSION:
                projected_children.append(operation_child)
            else:
                return result(
                    "unresolved",
                    residual=f"section contains unsupported child {operation_child.kind.value}",
                )
        if not inserted:
            return result("unresolved", residual="FI subsection was not projected")
        binding = self._proved_expression_payload_binding(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        if binding is None:
            return result("unresolved", residual="paired payload source binding is not proved at projection seam")
        proof_refs = tuple(
            dict.fromkeys(
                (
                    *fi_target_proof.proof_refs,
                    *binding.proof_refs,
                    rule_id,
                    EXPRESSION_PAYLOAD_TERMINAL_CONTENT_RECONCILIATION_PROOF_REF,
                    EXPRESSION_PAYLOAD_TERMINAL_CONTENT_COUNT_PROOF_REF,
                    "fi_operation_source_scope_reconciled"
                    if operation_scope_reconciled
                    else "",
                )
            )
        )
        proof_refs = tuple(ref for ref in proof_refs if ref)
        projected = IRNode(
            kind=IRNodeKind.SECTION,
            label=operation_ir.label,
            text=payload_ir.text,
            attrs=_expression_payload_projection_attrs(operation_ir.attrs),
            children=tuple(projected_children),
        )
        return result(
            "proved",
            projected=projected,
            payload_address=binding.payload_source_address,
            proof_refs=proof_refs,
            before_shape=tuple(
                f"{child.kind.value}:{child.label or ''}" for child in payload_ir.children
            ),
            after_shape=tuple(
                f"{child.kind.value}:{child.label or ''}" for child in projected.children
            ),
        )

    def _project_expression_payload_positional_structural_reconciliation(
        self,
        *,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None,
        target_subsection: str,
        operation_address: LegalAddress,
        fi_target_proof: _FIEffectTargetProof,
        operation_ir: IRNode,
        operation_scope_reconciled: bool,
        payload_ir: IRNode,
    ) -> ExpressionPayloadStructureProjection:
        """Reconcile three exact positional FI/SV serialization families.

        This seam is deliberately structural.  It consumes the already-proved
        FI target and paired payload binding, then admits only source shapes
        whose labels and marker placement account for every payload node:

        * a Swedish lettered tail nested under the preceding FI item;
        * one FI direct-content slot serialized as one Swedish numbered
          paragraph; and
        * one FI numbered paragraph serialized as direct Swedish content while
          an omission marker crosses the subsection boundary.

        The operation tree remains the structural authority.  No branch uses
        Swedish order, text similarity, or an ordinal address to create a
        sibling.  Shapes outside these families return ``not_applicable`` so
        the narrower recognizers (or their typed residuals) retain ownership.
        """

        rule_id = EXPRESSION_PAYLOAD_POSITIONAL_STRUCTURAL_RECONCILIATION_RULE_ID

        def result(
            projection_status: Literal["not_applicable", "proved", "unresolved"],
            *,
            projected: IRNode | None = None,
            payload_address: LegalAddress | None = None,
            proof_refs: tuple[str, ...] = (),
            before_shape: tuple[str, ...] = (),
            after_shape: tuple[str, ...] = (),
            residual: str = "",
        ) -> ExpressionPayloadStructureProjection:
            return ExpressionPayloadStructureProjection(
                projection_status=projection_status,
                projection_rule_id=rule_id,
                payload_ir=projected,
                target_subsection=str(target_subsection or ""),
                operation_source_address=operation_address,
                payload_source_address=payload_address,
                proof_refs=proof_refs,
                before_shape=before_shape,
                after_shape=after_shape,
                residual=residual[:400],
            )

        normalized_target_subsection = _norm_num_token(str(target_subsection or ""))
        operation_subsections = tuple(
            child
            for child in operation_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        payload_subsections = tuple(
            child
            for child in payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        if (
            operation_ir.kind is not IRNodeKind.SECTION
            or payload_ir.kind is not IRNodeKind.SECTION
            or not normalized_target_subsection
            or len(operation_subsections) != 1
            or len(payload_subsections) != 1
            or not operation_subsections[0].attrs.get("lawvm_source_positional_label")
            or not payload_subsections[0].attrs.get(
                EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR
            )
        ):
            return result("not_applicable")

        target_resolution = self._resolve_expression_subsection_target(
            target_norm=target_norm,
            target_subsection=normalized_target_subsection,
            operation_address=operation_address,
            fi_target_proof=fi_target_proof,
            operation_scope_reconciled=operation_scope_reconciled,
        )
        if not target_resolution.unique:
            return result("unresolved", residual=target_resolution.residual)

        operation_subsection, payload_subsection = (
            operation_subsections[0],
            payload_subsections[0],
        )
        operation_children = tuple(operation_subsection.children)
        payload_children = tuple(payload_subsection.children)
        operation_section_omissions = tuple(
            child for child in operation_ir.children if child.kind is IRNodeKind.OMISSION
        )
        payload_section_omissions = tuple(
            child for child in payload_ir.children if child.kind is IRNodeKind.OMISSION
        )
        payload_subsection_omissions = tuple(
            child for child in payload_children if child.kind is IRNodeKind.OMISSION
        )

        def typed_num_content(node: IRNode) -> tuple[IRNode, IRNode] | None:
            nums = tuple(child for child in node.children if child.kind is IRNodeKind.NUM)
            contents = tuple(
                child for child in node.children if child.kind is IRNodeKind.CONTENT
            )
            if (
                len(nums) != 1
                or len(contents) != 1
                or any(
                    child.kind not in {IRNodeKind.NUM, IRNodeKind.CONTENT}
                    for child in node.children
                )
                or not irnode_to_text(contents[0]).strip()
            ):
                return None
            return nums[0], contents[0]

        def payload_section_with_fi_structure(
            projected_subsection: IRNode,
        ) -> IRNode | None:
            if any(
                child.kind
                not in {
                    IRNodeKind.NUM,
                    IRNodeKind.HEADING,
                    IRNodeKind.SUBSECTION,
                    IRNodeKind.OMISSION,
                }
                for child in payload_ir.children
            ):
                return None
            if sum(child.kind is IRNodeKind.NUM for child in payload_ir.children) > 1:
                return None
            if sum(child.kind is IRNodeKind.HEADING for child in payload_ir.children) > 1:
                return None
            payload_num = next(
                (child for child in payload_ir.children if child.kind is IRNodeKind.NUM),
                None,
            )
            payload_heading = next(
                (
                    child
                    for child in payload_ir.children
                    if child.kind is IRNodeKind.HEADING
                ),
                None,
            )
            projected_children: list[IRNode] = []
            for child in operation_ir.children:
                if child.kind is IRNodeKind.SUBSECTION:
                    projected_children.append(projected_subsection)
                elif child.kind is IRNodeKind.NUM:
                    projected_children.append(child)
                elif child.kind is IRNodeKind.HEADING:
                    if payload_heading is None:
                        return None
                    projected_children.append(
                        IRNode(
                            kind=IRNodeKind.HEADING,
                            label=child.label,
                            text=payload_heading.text,
                            attrs=_expression_payload_projection_attrs(
                                child.attrs
                            ),
                            children=payload_heading.children,
                        )
                    )
                elif child.kind is IRNodeKind.OMISSION:
                    projected_children.append(child)
                else:
                    return None
            if payload_num is None and any(
                child.kind is IRNodeKind.NUM for child in operation_ir.children
            ):
                return None
            return IRNode(
                kind=IRNodeKind.SECTION,
                label=operation_ir.label,
                text=payload_ir.text,
                attrs=_expression_payload_projection_attrs(operation_ir.attrs),
                children=tuple(projected_children),
            )

        branch: str | None = None
        projected_subsection_children: tuple[IRNode, ...] | None = None
        lettered_tail_omission_relocated = False
        lettered_tail_intro_preserved = False

        # Family A: the payload keeps a lettered tail (v, vi, …) nested under
        # the preceding item while FI exposes those labels as item siblings.
        # The paragraph/subparagraph recognizer is shared with the unlabelled
        # subsection seam below; only the surrounding omission transport stays
        # local to this projector.
        lettered_tail = _project_lettered_tail_children(
            operation_children,
            payload_children,
            require_parent_intro=False,
            require_parent_num=False,
            allow_payload_parent_omission=True,
        )
        if (
            lettered_tail.status == "proved"
            and not operation_section_omissions
            and not payload_section_omissions
            and not payload_subsection_omissions
        ):
            branch = "lettered_tail"
            projected_subsection_children = lettered_tail.projected_children
            lettered_tail_omission_relocated = (
                lettered_tail.payload_parent_omission_consumed
            )
            lettered_tail_intro_preserved = lettered_tail.intro_preserved

        # Family B: FI's direct-content subsection is serialized as one
        # Swedish numbered paragraph; the terminal omission remains FI-owned.
        if branch is None and (
            len(operation_children) == 1
            and operation_children[0].kind is IRNodeKind.CONTENT
            and len(payload_children) == 2
            and payload_children[0].kind is IRNodeKind.PARAGRAPH
            and payload_children[1].kind is IRNodeKind.OMISSION
            and len(operation_section_omissions) == 1
            and operation_ir.children[-1] is operation_section_omissions[0]
            and not payload_section_omissions
            and len(payload_subsection_omissions) == 1
            and payload_children[-1] is payload_subsection_omissions[0]
        ):
            payload_parts = typed_num_content(payload_children[0])
            if payload_parts is None:
                return result(
                    "unresolved",
                    residual="content-to-paragraph positional payload is not NUM/CONTENT typed",
                )
            branch = "content_paragraph"
            projected_subsection_children = (
                IRNode(
                    kind=IRNodeKind.CONTENT,
                    label=operation_children[0].label,
                    text=payload_parts[1].text,
                    attrs=_expression_payload_projection_attrs(
                        operation_children[0].attrs
                    ),
                    children=payload_parts[1].children,
                ),
            )

        # Family C: FI keeps a numbered paragraph after a leading omission;
        # SV serializes the same body as direct content and places the
        # omission at section level.  FI's omission and paragraph identity win.
        if branch is None and (
            len(operation_children) == 2
            and operation_children[0].kind is IRNodeKind.OMISSION
            and operation_children[1].kind is IRNodeKind.PARAGRAPH
            and len(payload_children) == 1
            and payload_children[0].kind is IRNodeKind.CONTENT
            and not operation_section_omissions
            and len(payload_section_omissions) == 1
            and payload_ir.children.index(payload_section_omissions[0])
            < payload_ir.children.index(payload_subsection)
            and not payload_subsection_omissions
        ):
            operation_parts = typed_num_content(operation_children[1])
            if operation_parts is None or not irnode_to_text(payload_children[0]).strip():
                return result(
                    "unresolved",
                    residual="positional paragraph payload is not typed",
                )
            branch = "positional_paragraph"
            projected_subsection_children = (
                operation_children[0],
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label=operation_children[1].label,
                    text=operation_children[1].text,
                    attrs=_expression_payload_projection_attrs(
                        operation_children[1].attrs
                    ),
                    children=(
                        operation_parts[0],
                        IRNode(
                            kind=IRNodeKind.CONTENT,
                            text=payload_children[0].text,
                            attrs=_expression_payload_projection_attrs(
                                payload_children[0].attrs
                            ),
                            children=payload_children[0].children,
                        ),
                    ),
                ),
            )

        if branch is None or projected_subsection_children is None:
            return result("not_applicable")

        projected_subsection = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label=normalized_target_subsection,
            text=operation_subsection.text,
            attrs=_expression_payload_projection_attrs(operation_subsection.attrs),
            children=projected_subsection_children,
        )
        projected = payload_section_with_fi_structure(projected_subsection)
        if projected is None:
            return result(
                "unresolved",
                residual="positional structural reconciliation could not account for section shape",
            )
        binding = self._proved_expression_payload_binding(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        if binding is None:
            return result(
                "unresolved",
                residual="paired payload source binding is not proved at projection seam",
            )
        branch_ref = {
            "lettered_tail": EXPRESSION_PAYLOAD_LETTERED_TAIL_RECONCILIATION_PROOF_REF,
            "content_paragraph": EXPRESSION_PAYLOAD_CONTENT_PARAGRAPH_RECONCILIATION_PROOF_REF,
            "positional_paragraph": EXPRESSION_PAYLOAD_POSITIONAL_PARAGRAPH_RECONCILIATION_PROOF_REF,
        }[branch]
        proof_refs = tuple(
            dict.fromkeys(
                (
                    *fi_target_proof.proof_refs,
                    *binding.proof_refs,
                    rule_id,
                    branch_ref,
                    "fi_operation_positional_subsection_target_unique",
                    "sv_payload_positional_subsection_witness",
                    *(
                        ("fi_operation_source_scope_reconciled",)
                        if operation_scope_reconciled
                        else ()
                    ),
                    *(
                        (EXPRESSION_PAYLOAD_SECTION_OMISSION_BOUNDARY_RECONCILIATION_PROOF_REF,)
                        if branch in {"content_paragraph", "positional_paragraph"}
                        else ()
                    ),
                    *(
                        (EXPRESSION_PAYLOAD_TERMINAL_OMISSION_BOUNDARY_RECONCILIATION_PROOF_REF,)
                        if lettered_tail_omission_relocated
                        else ()
                    ),
                    *(
                        (EXPRESSION_PAYLOAD_LETTERED_TAIL_INTRO_RECONCILIATION_PROOF_REF,)
                        if lettered_tail_intro_preserved
                        else ()
                    ),
                )
            )
        )
        return result(
            "proved",
            projected=projected,
            payload_address=binding.payload_source_address,
            proof_refs=proof_refs,
            before_shape=tuple(
                f"{child.kind.value}:{child.label or ''}" for child in payload_ir.children
            ),
            after_shape=tuple(
                f"{child.kind.value}:{child.label or ''}" for child in projected.children
            ),
        )

    def _project_expression_payload_unlabelled_subsection(
        self,
        *,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None,
        target_subsection: str,
        operation_address: LegalAddress,
        fi_target_proof: _FIEffectTargetProof,
        operation_ir: IRNode,
        operation_scope_reconciled: bool,
        payload_ir: IRNode,
    ) -> ExpressionPayloadStructureProjection:
        """Project one positional payload subsection onto an FI target.

        A historical Finlex body can carry one unlabelled subsection under a
        section even though the FI johtolause names a concrete subsection.  The
        source shape is admissible only when the FI operation section and the
        paired payload each expose exactly one same-shaped subsection, the
        payload carries the typed positional witness, and the full FI effect
        target includes the named subsection.  FI supplies labels and NUM
        markers; Swedish supplies only intro/item body text.
        """

        def result(
            projection_status: Literal["not_applicable", "proved", "unresolved"],
            *,
            projected: IRNode | None = None,
            payload_address: LegalAddress | None = None,
            proof_refs: tuple[str, ...] = (),
            before_shape: tuple[str, ...] = (),
            after_shape: tuple[str, ...] = (),
            residual: str = "",
        ) -> ExpressionPayloadStructureProjection:
            return ExpressionPayloadStructureProjection(
                projection_status=projection_status,
                projection_rule_id=EXPRESSION_PAYLOAD_UNLABELLED_SUBSECTION_PROJECTION_RULE_ID,
                payload_ir=projected,
                target_subsection=str(target_subsection or ""),
                operation_source_address=operation_address,
                payload_source_address=payload_address,
                proof_refs=proof_refs,
                before_shape=before_shape,
                after_shape=after_shape,
                residual=residual[:400],
            )

        normalized_target_subsection = _norm_num_token(str(target_subsection or ""))
        if not normalized_target_subsection:
            return result("not_applicable")
        operation_subsections = tuple(
            child
            for child in operation_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        payload_subsections = tuple(
            child
            for child in payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        if (
            len(operation_subsections) != 1
            or len(payload_subsections) != 1
            # This marker is the source-order witness for an unlabelled slot,
            # not the subsection's legal label.  It may therefore differ from
            # the FI subsection label (for example source slot 1 -> FI 2 mom.).
            or not operation_subsections[0].attrs.get("lawvm_source_positional_label")
            or not payload_subsections[0].attrs.get(
                EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR
            )
        ):
            return result("not_applicable")

        target_resolution = self._resolve_expression_subsection_target(
            target_norm=target_norm,
            target_subsection=normalized_target_subsection,
            operation_address=operation_address,
            fi_target_proof=fi_target_proof,
            operation_scope_reconciled=operation_scope_reconciled,
        )
        if not target_resolution.unique:
            return result(
                "unresolved",
                residual=target_resolution.residual,
            )

        operation_subsection, payload_subsection = (
            operation_subsections[0],
            payload_subsections[0],
        )
        operation_children = tuple(operation_subsection.children)
        payload_children = tuple(payload_subsection.children)
        positional_intro_content = (
            len(operation_children) == 1
            and operation_children[0].kind is IRNodeKind.INTRO
            and len(payload_children) == 1
            and payload_children[0].kind is IRNodeKind.CONTENT
        )
        operation_section_omissions = tuple(
            child
            for child in operation_ir.children
            if child.kind is IRNodeKind.OMISSION
        )
        payload_section_omissions = tuple(
            child
            for child in payload_ir.children
            if child.kind is IRNodeKind.OMISSION
        )
        operation_subsection_omissions = tuple(
            child
            for child in operation_children
            if child.kind is IRNodeKind.OMISSION
        )
        payload_subsection_omissions = tuple(
            child
            for child in payload_children
            if child.kind is IRNodeKind.OMISSION
        )
        terminal_omission_relocated = (
            len(operation_section_omissions) == 1
            and operation_ir.children[-1] is operation_section_omissions[0]
            and not payload_section_omissions
            and not operation_subsection_omissions
            and len(payload_subsection_omissions) == 1
            and payload_children[-1] is payload_subsection_omissions[0]
        )
        payload_children_for_projection = (
            payload_children[:-1]
            if terminal_omission_relocated
            else payload_children
        )
        operation_paragraphs = tuple(
            child for child in operation_children if child.kind is IRNodeKind.PARAGRAPH
        )
        payload_paragraphs = tuple(
            child
            for child in payload_children_for_projection
            if child.kind is IRNodeKind.PARAGRAPH
        )
        operation_intros = tuple(
            child for child in operation_children if child.kind is IRNodeKind.INTRO
        )
        payload_intros = tuple(
            child
            for child in payload_children_for_projection
            if child.kind is IRNodeKind.INTRO
        )
        direct_content_shape = (
            not operation_intros
            and not payload_intros
            and len(operation_children) == len(payload_children_for_projection) == 1
            and operation_children[0].kind is IRNodeKind.CONTENT
            and payload_children_for_projection[0].kind is IRNodeKind.CONTENT
        )
        lettered_tail = _project_lettered_tail_children(
            operation_children,
            payload_children_for_projection,
            require_parent_intro=True,
            require_parent_num=True,
            allow_payload_parent_omission=False,
        )
        lettered_tail_shape_possible = lettered_tail.status != "not_applicable"
        if (
            not positional_intro_content
            and tuple(child.kind for child in operation_children)
            != tuple(child.kind for child in payload_children_for_projection)
            and not lettered_tail_shape_possible
        ):
            return result(
                "unresolved",
                residual="unlabelled subsection payload does not match FI child shape",
            )
        if lettered_tail.status == "unresolved":
            return result("unresolved", residual=lettered_tail.residual)
        lettered_tail_projection: list[IRNode] | None = (
            list(lettered_tail.projected_children)
            if lettered_tail.status == "proved"
            else None
        )
        lettered_tail_intro_preserved = lettered_tail.intro_preserved

        if lettered_tail_projection is not None:
            projected_subsection_children = lettered_tail_projection
        elif positional_intro_content:
            projected_subsection_children = [
                IRNode(
                    kind=IRNodeKind.INTRO,
                    label=operation_children[0].label,
                    text=payload_children[0].text,
                    attrs=_expression_payload_projection_attrs(
                        payload_children[0].attrs
                    ),
                    children=payload_children[0].children,
                )
            ]
        elif direct_content_shape:
            projected_subsection_children = [
                IRNode(
                    kind=IRNodeKind.CONTENT,
                    label=operation_children[0].label,
                    text=payload_children_for_projection[0].text,
                    attrs=_expression_payload_projection_attrs(
                        payload_children_for_projection[0].attrs
                    ),
                    children=payload_children_for_projection[0].children,
                )
            ]
        elif (
            len(operation_intros) != 1
            or len(payload_intros) != 1
            or len(operation_paragraphs) != len(payload_paragraphs)
            or not operation_paragraphs
        ):
            return result(
                "unresolved",
                residual="unlabelled subsection requires one intro and aligned item paragraphs",
            )
        else:
            operation_labels = tuple(str(child.label or "") for child in operation_paragraphs)
            payload_labels = tuple(str(child.label or "") for child in payload_paragraphs)
            if operation_labels != payload_labels or any(
                not label.isdigit() and re.fullmatch(r"[a-z]", label, re.I) is None
                for label in operation_labels
            ):
                return result(
                    "unresolved",
                    residual="unlabelled subsection item labels are not aligned",
                )
            projected_paragraphs: dict[str, IRNode] = {}
            for operation_paragraph, payload_paragraph in zip(
                operation_paragraphs,
                payload_paragraphs,
                strict=True,
            ):
                operation_nums = tuple(
                    child
                    for child in operation_paragraph.children
                    if child.kind is IRNodeKind.NUM
                )
                payload_contents = tuple(
                    child
                    for child in payload_paragraph.children
                    if child.kind is IRNodeKind.CONTENT
                )
                if (
                    len(operation_nums) != 1
                    or len(payload_contents) != 1
                    or any(
                        child.kind not in {IRNodeKind.NUM, IRNodeKind.CONTENT}
                        for child in operation_paragraph.children
                    )
                    or any(
                        child.kind not in {IRNodeKind.NUM, IRNodeKind.CONTENT}
                        for child in payload_paragraph.children
                    )
                ):
                    return result(
                        "unresolved",
                        residual="unlabelled subsection items are not typed NUM/CONTENT pairs",
                    )
                projected_paragraphs[str(operation_paragraph.label or "")] = IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label=operation_paragraph.label,
                    text=operation_paragraph.text,
                    attrs=_expression_payload_projection_attrs(
                        operation_paragraph.attrs
                    ),
                    children=(operation_nums[0], payload_contents[0]),
                )

            projected_subsection_children = []
            for operation_child, payload_child in zip(
                operation_children,
                payload_children_for_projection,
                strict=True,
            ):
                if operation_child.kind is IRNodeKind.INTRO:
                    projected_subsection_children.append(
                        IRNode(
                            kind=IRNodeKind.INTRO,
                            text=payload_child.text,
                            attrs=_expression_payload_projection_attrs(
                                payload_child.attrs
                            ),
                            children=payload_child.children,
                        )
                    )
                elif operation_child.kind is IRNodeKind.PARAGRAPH:
                    projected_subsection_children.append(
                        projected_paragraphs[str(operation_child.label or "")]
                    )
                elif operation_child.kind is IRNodeKind.OMISSION:
                    projected_subsection_children.append(operation_child)
                else:
                    return result(
                        "unresolved",
                        residual=(
                            "unlabelled subsection contains unsupported child "
                            f"{operation_child.kind.value}"
                        ),
                    )

        projected_subsection = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label=normalized_target_subsection,
            text=operation_subsection.text,
            attrs=_expression_payload_projection_attrs(operation_subsection.attrs),
            children=tuple(projected_subsection_children),
        )
        payload_subsection_ids = {id(child) for child in payload_subsections}
        projected_section_children: list[IRNode] = []
        inserted = False
        payload_section_omission_to_skip: IRNode | None = None
        operation_subsection_index = next(
            index
            for index, child in enumerate(operation_ir.children)
            if child is operation_subsection
        )
        payload_subsection_index = next(
            index
            for index, child in enumerate(payload_ir.children)
            if child is payload_subsection
        )
        operation_omission_index = next(
            index
            for index, child in enumerate(operation_ir.children)
            if child is operation_section_omissions[0]
        ) if operation_section_omissions else -1
        payload_prefix_omission_index = next(
            index
            for index, child in enumerate(payload_ir.children)
            if child is payload_section_omissions[0]
        ) if payload_section_omissions else -1
        payload_terminal_omission_index = next(
            index
            for index, child in enumerate(payload_ir.children)
            if child is payload_section_omissions[1]
        ) if len(payload_section_omissions) > 1 else -1
        if (
            len(operation_section_omissions) == 1
            and len(payload_section_omissions) == 2
            and operation_omission_index < operation_subsection_index
            and payload_prefix_omission_index < payload_subsection_index
            and payload_terminal_omission_index > payload_subsection_index
            and not terminal_omission_relocated
        ):
            payload_section_omission_to_skip = payload_section_omissions[1]
        for child in payload_ir.children:
            if child is payload_section_omission_to_skip:
                continue
            if child.kind is IRNodeKind.SUBSECTION:
                if id(child) not in payload_subsection_ids:
                    return result(
                        "unresolved",
                        residual="payload subsection identity could not be accounted for",
                    )
                if inserted:
                    continue
                projected_section_children.append(projected_subsection)
                inserted = True
            elif child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING, IRNodeKind.OMISSION}:
                projected_section_children.append(child)
            else:
                return result(
                    "unresolved",
                    residual=(
                        "payload section contains unsupported direct child "
                        f"{child.kind.value}"
                    ),
                )
        if not inserted:
            return result(
                "unresolved",
                residual="payload subsection was not inserted into the projected section",
            )
        if terminal_omission_relocated:
            # The two exports carry the same typed terminal omission at
            # different XML depths.  FI's section-level marker is the
            # structural carrier; the Swedish marker is consumed only as a
            # source-shape witness and is not allowed to create a new child.
            projected_section_children.append(operation_section_omissions[0])

        binding = self._proved_expression_payload_binding(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        if binding is None:
            return result(
                "unresolved",
                residual="paired payload source binding is not proved at projection seam",
            )
        proof_refs = tuple(
            dict.fromkeys(
                (
                    *fi_target_proof.proof_refs,
                    *binding.proof_refs,
                    EXPRESSION_PAYLOAD_UNLABELLED_SUBSECTION_PROJECTION_RULE_ID,
                    "fi_operation_unlabelled_subsection_target_unique",
                    "sv_payload_positional_subsection_witness",
                    *(
                        (
                            EXPRESSION_PAYLOAD_POSITIONAL_INTRO_CONTENT_RECONCILIATION_PROOF_REF,
                        )
                        if positional_intro_content
                        else ()
                    ),
                    *(
                        (
                            EXPRESSION_PAYLOAD_TERMINAL_OMISSION_BOUNDARY_RECONCILIATION_PROOF_REF,
                        )
                        if terminal_omission_relocated
                        else ()
                    ),
                    *(
                        (
                            EXPRESSION_PAYLOAD_SECTION_OMISSION_BOUNDARY_RECONCILIATION_PROOF_REF,
                        )
                        if payload_section_omission_to_skip is not None
                        else ()
                    ),
                    *(
                        (EXPRESSION_PAYLOAD_LETTERED_TAIL_INTRO_RECONCILIATION_PROOF_REF,)
                        if lettered_tail_intro_preserved
                        else ()
                    ),
                    *(
                        ("fi_operation_subsection_scope_reconciled",)
                        if (
                            target_resolution.scope_reconciled
                            and target_resolution.matched_targets[0]
                            != target_resolution.expected_target
                        )
                        else ()
                    ),
                    *(
                        ("fi_operation_source_scope_reconciled",)
                        if operation_scope_reconciled
                        else ()
                    ),
                )
            )
        )
        projected = IRNode(
            kind=payload_ir.kind,
            label=payload_ir.label,
            text=payload_ir.text,
            attrs=_expression_payload_projection_attrs(payload_ir.attrs),
            children=tuple(projected_section_children),
        )
        return result(
            "proved",
            projected=projected,
            payload_address=binding.payload_source_address,
            proof_refs=proof_refs,
            before_shape=tuple(
                f"{child.kind.value}:{child.label or ''}" for child in payload_ir.children
            ),
            after_shape=tuple(
                f"{child.kind.value}:{child.label or ''}" for child in projected.children
            ),
        )

    def _project_expression_payload_subsection_boundary(
        self,
        *,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None,
        operation_address: LegalAddress,
        fi_target_proof: _FIEffectTargetProof,
        operation_ir: IRNode,
        operation_scope_reconciled: bool,
        payload_ir: IRNode,
    ) -> ExpressionPayloadStructureProjection:
        """Project a payload whose subsection boundary is source-defective.

        One witnessed Finlex family puts a trailing unnumbered paragraph in the
        last numbered paragraph and then publishes the final subsection as the
        next payload subsection.  The FI operation source keeps those as two
        explicit subsections.  This adapter consumes only typed IR shape:
        unique numeric item labels, one extra content fragment, one positional
        payload subsection, and three FI subsections whose latter two are
        content-only.  It therefore restores FI-owned hierarchy without
        deciding a boundary from Swedish prose or from a LegalAddress ordinal.
        """

        def result(
            projection_status: Literal["not_applicable", "proved", "unresolved"],
            *,
            projected: IRNode | None = None,
            payload_address: LegalAddress | None = None,
            proof_refs: tuple[str, ...] = (),
            before_shape: tuple[str, ...] = (),
            after_shape: tuple[str, ...] = (),
            residual: str = "",
        ) -> ExpressionPayloadStructureProjection:
            return ExpressionPayloadStructureProjection(
                projection_status=projection_status,
                projection_rule_id=EXPRESSION_PAYLOAD_SUBSECTION_BOUNDARY_PROJECTION_RULE_ID,
                payload_ir=projected,
                operation_source_address=operation_address,
                payload_source_address=payload_address,
                proof_refs=proof_refs,
                before_shape=before_shape,
                after_shape=after_shape,
                residual=residual[:400],
            )

        operation_subsections = tuple(
            child
            for child in operation_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        payload_subsections = tuple(
            child
            for child in payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        if len(operation_subsections) != 3 or len(payload_subsections) != 2:
            return result("not_applicable")

        operation_first = operation_subsections[0]
        operation_tail = operation_subsections[1:]
        operation_intros = tuple(
            child
            for child in operation_first.children
            if child.kind is IRNodeKind.INTRO
        )
        operation_paragraphs = tuple(
            child
            for child in operation_first.children
            if child.kind is IRNodeKind.PARAGRAPH
        )
        operation_labels = tuple(str(child.label or "") for child in operation_paragraphs)
        if (
            len(operation_intros) != 1
            or len(operation_paragraphs) < 2
            or len(set(operation_labels)) != len(operation_labels)
            or any(not label.isdigit() for label in operation_labels)
            or any(
                child.kind not in {IRNodeKind.INTRO, IRNodeKind.PARAGRAPH}
                for child in operation_first.children
            )
            or any(
                len(subsection.children) != 1
                or subsection.children[0].kind is not IRNodeKind.CONTENT
                or not irnode_to_text(subsection.children[0]).strip()
                for subsection in operation_tail
            )
        ):
            return result("not_applicable")

        payload_first, payload_last = payload_subsections
        if not payload_last.attrs.get(EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR):
            return result("not_applicable")
        payload_intros = tuple(
            child
            for child in payload_first.children
            if child.kind is IRNodeKind.INTRO
        )
        payload_paragraphs = tuple(
            child
            for child in payload_first.children
            if child.kind is IRNodeKind.PARAGRAPH
        )
        payload_labels = tuple(str(child.label or "") for child in payload_paragraphs)
        if (
            len(payload_intros) != 1
            or payload_labels != operation_labels
            or any(
                child.kind not in {IRNodeKind.INTRO, IRNodeKind.PARAGRAPH}
                for child in payload_first.children
            )
            or len(payload_last.children) != 1
            or payload_last.children[0].kind is not IRNodeKind.CONTENT
            or not irnode_to_text(payload_last.children[0]).strip()
        ):
            return result("unresolved", residual="payload subsection boundary is not structurally accounted for")

        payload_content_by_label: dict[str, tuple[IRNode, tuple[IRNode, ...]]] = {}
        continuation_fragments: list[IRNode] = []
        for paragraph in payload_paragraphs:
            label = str(paragraph.label or "")
            nums = tuple(child for child in paragraph.children if child.kind is IRNodeKind.NUM)
            contents = tuple(child for child in paragraph.children if child.kind is IRNodeKind.CONTENT)
            if (
                len(nums) != 1
                or not contents
                or any(child.kind not in {IRNodeKind.NUM, IRNodeKind.CONTENT} for child in paragraph.children)
                or any(not irnode_to_text(content).strip() for content in contents)
            ):
                return result("unresolved", residual=f"payload item {label!r} is not a typed NUM/CONTENT sequence")
            if label in payload_content_by_label:
                return result("unresolved", residual=f"payload item marker {label!r} is repeated")
            payload_content_by_label[label] = (contents[0], contents[1:])
            continuation_fragments.extend(contents[1:])
        if len(continuation_fragments) != 1:
            return result(
                "unresolved",
                residual=(
                    "payload boundary projection requires exactly one trailing "
                    "content fragment in the final numbered item"
                ),
            )
        last_label = operation_labels[-1]
        if any(
            extras
            for label, (_content, extras) in payload_content_by_label.items()
            if label != last_label and extras
        ):
            return result(
                "unresolved",
                residual="payload continuation fragment is not attached to the final numbered item",
            )

        operation_num_by_label: dict[str, IRNode] = {}
        for paragraph in operation_paragraphs:
            nums = tuple(child for child in paragraph.children if child.kind is IRNodeKind.NUM)
            contents = tuple(child for child in paragraph.children if child.kind is IRNodeKind.CONTENT)
            if (
                len(nums) != 1
                or len(contents) != 1
                or any(child.kind not in {IRNodeKind.NUM, IRNodeKind.CONTENT} for child in paragraph.children)
            ):
                return result("unresolved", residual="FI numbered item is not a typed NUM/CONTENT pair")
            operation_num_by_label[str(paragraph.label or "")] = nums[0]

        def projected_node(node: IRNode, *, children: tuple[IRNode, ...] = ()) -> IRNode:
            return IRNode(
                kind=node.kind,
                label=node.label,
                text=node.text,
                attrs=_expression_payload_projection_attrs(node.attrs),
                children=children,
            )

        projected_first_children: list[IRNode] = [
            projected_node(payload_intros[0], children=payload_intros[0].children)
        ]
        for operation_paragraph in operation_paragraphs:
            label = str(operation_paragraph.label or "")
            content, _extras = payload_content_by_label[label]
            projected_first_children.append(
                projected_node(
                    operation_paragraph,
                    children=(operation_num_by_label[label], content),
                )
            )
        projected_subsections = [
            projected_node(
                operation_first,
                children=tuple(projected_first_children),
            )
        ]
        projected_subsections.extend(
            projected_node(
                operation_subsection,
                children=(
                    continuation_fragments[0]
                    if index == 0
                    else payload_last.children[0],
                ),
            )
            for index, operation_subsection in enumerate(operation_tail)
        )

        payload_subsection_ids = {id(child) for child in payload_subsections}
        projected_section_children: list[IRNode] = []
        inserted = False
        for child in payload_ir.children:
            if child.kind is IRNodeKind.SUBSECTION:
                if id(child) not in payload_subsection_ids:
                    return result("unresolved", residual="payload subsection identity could not be accounted for")
                if inserted:
                    continue
                projected_section_children.extend(projected_subsections)
                inserted = True
            elif child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING, IRNodeKind.OMISSION}:
                projected_section_children.append(child)
            else:
                return result(
                    "unresolved",
                    residual=f"payload section contains unsupported direct child {child.kind.value}",
                )
        if not inserted:
            return result("unresolved", residual="payload subsection run was not inserted into the projected section")

        binding = self._proved_expression_payload_binding(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        if binding is None:
            return result("unresolved", residual="paired payload source binding is not proved at projection seam")

        proof_refs = tuple(
            dict.fromkeys(
                (
                    *fi_target_proof.proof_refs,
                    *binding.proof_refs,
                    EXPRESSION_PAYLOAD_SUBSECTION_BOUNDARY_PROJECTION_RULE_ID,
                    "fi_operation_subsection_boundary_unique",
                    "sv_payload_positional_subsection_witness",
                    *(
                        ("fi_operation_source_scope_reconciled",)
                        if operation_scope_reconciled
                        else ()
                    ),
                )
            )
        )
        projected = IRNode(
            kind=payload_ir.kind,
            label=payload_ir.label,
            text=payload_ir.text,
            attrs=_expression_payload_projection_attrs(payload_ir.attrs),
            children=tuple(projected_section_children),
        )
        return result(
            "proved",
            projected=projected,
            payload_address=binding.payload_source_address,
            proof_refs=proof_refs,
            before_shape=tuple(
                f"{child.kind.value}:{child.label or ''}"
                for child in payload_ir.children
            ),
            after_shape=tuple(
                f"{child.kind.value}:{child.label or ''}"
                for child in projected.children
            ),
        )

    def _project_expression_payload_embedded_numeric_items(
        self,
        *,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None,
        target_subsection: str,
        operation_address: LegalAddress,
        fi_target_proof: _FIEffectTargetProof,
        operation_ir: IRNode,
        operation_scope_reconciled: bool,
        payload_ir: IRNode,
    ) -> ExpressionPayloadStructureProjection:
        """Project payload items embedded in one FI numbered item.

        A source pair can encode FI item ``4`` inside the content of FI item
        ``3`` while the Swedish body keeps ``4`` as a distinct paragraph.  The
        operation labels and the source marker are the authority for this
        recovery; Swedish order alone never authorizes an address.  Only a
        contiguous numeric gap, explicitly witnessed by ``4)`` in the
        preceding FI content, is admitted.
        """

        def result(
            projection_status: Literal["not_applicable", "proved", "unresolved"],
            *,
            projected: IRNode | None = None,
            payload_address: LegalAddress | None = None,
            proof_refs: tuple[str, ...] = (),
            before_shape: tuple[str, ...] = (),
            after_shape: tuple[str, ...] = (),
            residual: str = "",
        ) -> ExpressionPayloadStructureProjection:
            return ExpressionPayloadStructureProjection(
                projection_status=projection_status,
                projection_rule_id=EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID,
                payload_ir=projected,
                target_subsection=str(target_subsection or ""),
                operation_source_address=operation_address,
                payload_source_address=payload_address,
                proof_refs=proof_refs,
                before_shape=before_shape,
                after_shape=after_shape,
                residual=residual[:400],
            )

        operation_subsections = tuple(
            child
            for child in operation_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        payload_subsections = tuple(
            child
            for child in payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        if len(operation_subsections) != 1 or len(payload_subsections) != 1:
            return result("not_applicable")
        operation_subsection = operation_subsections[0]
        payload_subsection = payload_subsections[0]
        if target_subsection and _norm_num_token(str(operation_subsection.label or "")) != _norm_num_token(target_subsection):
            return result("not_applicable")
        operation_children = tuple(operation_subsection.children)
        payload_children = tuple(payload_subsection.children)
        operation_intros = tuple(child for child in operation_children if child.kind is IRNodeKind.INTRO)
        payload_intros = tuple(child for child in payload_children if child.kind is IRNodeKind.INTRO)
        operation_paragraphs = tuple(child for child in operation_children if child.kind is IRNodeKind.PARAGRAPH)
        payload_paragraphs = tuple(child for child in payload_children if child.kind is IRNodeKind.PARAGRAPH)
        if (
            len(operation_intros) != 1
            or len(payload_intros) != 1
            or len(operation_paragraphs) < 2
            or any(child.kind not in {IRNodeKind.INTRO, IRNodeKind.PARAGRAPH} for child in operation_children)
            or any(child.kind not in {IRNodeKind.INTRO, IRNodeKind.PARAGRAPH} for child in payload_children)
        ):
            return result("not_applicable")

        # This recognizer owns only the embedded *numeric* item family.  A
        # normal lettered item run (``a)``, ``b)``, …) is already a typed
        # operation/payload shape; declining here lets the exact structural
        # projection or subsection-boundary recognizer own it.  Returning an
        # unresolved result for that family manufactured a replay blocker even
        # though FI and SV exposed the same labelled item slots.
        operation_labels = tuple(str(paragraph.label or "") for paragraph in operation_paragraphs)
        payload_labels = tuple(str(paragraph.label or "") for paragraph in payload_paragraphs)
        embedded_label_witnesses = tuple(
            str(label)
            for paragraph in operation_paragraphs
            for label in (paragraph.attrs[FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR] if FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR in paragraph.attrs else ())
        )
        if (
            not embedded_label_witnesses
            and operation_labels
            and payload_labels
            and all(not label.isdigit() for label in operation_labels)
            and all(not label.isdigit() for label in payload_labels)
        ):
            return result("not_applicable")

        def paragraph_parts(paragraph: IRNode) -> tuple[str, IRNode, IRNode] | None:
            label = str(paragraph.label or "")
            nums = tuple(child for child in paragraph.children if child.kind is IRNodeKind.NUM)
            contents = tuple(child for child in paragraph.children if child.kind is IRNodeKind.CONTENT)
            if (
                not label.isdigit()
                or len(nums) != 1
                or len(contents) != 1
                or any(child.kind not in {IRNodeKind.NUM, IRNodeKind.CONTENT} for child in paragraph.children)
                or not irnode_to_text(contents[0]).strip()
            ):
                return None
            return label, nums[0], contents[0]

        operation_parts_all = tuple(paragraph_parts(paragraph) for paragraph in operation_paragraphs)
        payload_parts = tuple(paragraph_parts(paragraph) for paragraph in payload_paragraphs)
        if any(part is None for part in operation_parts_all) or any(part is None for part in payload_parts):
            return result("unresolved", residual="paired numeric projection requires typed NUM/CONTENT paragraphs")
        operation_parts_all = tuple(part for part in operation_parts_all if part is not None)
        payload_parts = tuple(part for part in payload_parts if part is not None)
        embedded_labels = embedded_label_witnesses
        if any(not label.isdigit() for label in embedded_labels):
            return result("unresolved", residual="FI embedded-item witness has a non-numeric label")
        if len(set(embedded_labels)) != len(embedded_labels):
            return result("unresolved", residual="FI embedded-item witness repeats an item label")
        embedded_label_set = set(embedded_labels)
        operation_parts = tuple(
            part for part in operation_parts_all if part[0] not in embedded_label_set
        )
        operation_labels = tuple(part[0] for part in operation_parts)
        payload_labels = tuple(part[0] for part in payload_parts)
        if len(set(operation_labels)) != len(operation_labels) or len(set(payload_labels)) != len(payload_labels):
            return result("unresolved", residual="paired numeric projection requires unique item labels")
        operation_label_set = set(operation_labels)
        payload_label_set = set(payload_labels)
        extra_labels = tuple(label for label in payload_labels if label not in operation_label_set)
        if not extra_labels or not operation_label_set < payload_label_set:
            return result("not_applicable")
        if embedded_label_set and embedded_label_set != set(extra_labels):
            return result(
                "unresolved",
                residual="FI embedded-item witness does not account for the payload-only item set",
            )

        payload_by_label = {part[0]: part for part in payload_parts}
        embedded_by_predecessor: dict[str, tuple[str, ...]] = {}
        for extra_label in extra_labels:
            if extra_label not in embedded_label_set:
                return result(
                    "unresolved",
                    residual=f"payload-only item {extra_label!r} lacks a FI split witness",
                )
            extra_value = int(extra_label)
            predecessor_candidates = [
                label for label in operation_labels if int(label) < extra_value
            ]
            successor_candidates = [
                label for label in operation_labels if int(label) > extra_value
            ]
            if not predecessor_candidates or not successor_candidates:
                return result(
                    "unresolved",
                    residual=f"payload-only item {extra_label!r} is outside a FI source-label gap",
                )
            predecessor = max(predecessor_candidates, key=int)
            successor = min(successor_candidates, key=int)
            if int(predecessor) + 1 > extra_value or extra_value >= int(successor):
                return result(
                    "unresolved",
                    residual=f"payload-only item {extra_label!r} is not between adjacent FI labels",
                )
            predecessor_paragraph = next(
                (
                    paragraph
                    for paragraph in operation_paragraphs
                    if str(paragraph.label or "") == predecessor
                    and extra_label
                    in {
                        str(label)
                        for label in (paragraph.attrs[FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR] if FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR in paragraph.attrs else ())
                    }
                ),
                None,
            )
            if predecessor_paragraph is None:
                return result(
                    "unresolved",
                    residual=(
                        f"FI item {predecessor!r} does not source-witness "
                        f"embedded item {extra_label!r}"
                    ),
                )
            embedded_by_predecessor[predecessor] = (
                *(embedded_by_predecessor[predecessor] if predecessor in embedded_by_predecessor else ()),
                extra_label,
            )
        if any(
            int(label) != int(predecessor) + offset + 1
            for predecessor, labels in embedded_by_predecessor.items()
            for offset, label in enumerate(labels)
        ):
            return result("unresolved", residual="embedded FI item labels are not a contiguous source gap")

        projected_paragraphs: list[IRNode] = []
        for operation_paragraph, (label, operation_num, _operation_content) in zip(
            tuple(
                paragraph
                for paragraph in operation_paragraphs
                if str(paragraph.label or "") not in embedded_label_set
            ),
            operation_parts,
            strict=True,
        ):
            payload_content = payload_by_label[label][2]
            content_text = irnode_to_text(payload_content).strip()
            for embedded_label in (embedded_by_predecessor[label] if label in embedded_by_predecessor else ()):
                embedded_num = payload_by_label[embedded_label][1]
                embedded_content = irnode_to_text(payload_by_label[embedded_label][2]).strip()
                content_text = f"{content_text} {irnode_to_text(embedded_num).strip()} {embedded_content}".strip()
            projected_paragraphs.append(
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label=operation_paragraph.label,
                    text=operation_paragraph.text,
                    attrs=_expression_payload_projection_attrs(
                        operation_paragraph.attrs,
                        strip_fi_split_witness=True,
                    ),
                    children=(
                        operation_num,
                        IRNode(kind=IRNodeKind.CONTENT, text=content_text),
                    ),
                )
            )
        projected_subsection = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label=operation_subsection.label,
            text=operation_subsection.text,
            attrs=_expression_payload_projection_attrs(operation_subsection.attrs),
            children=(
                IRNode(
                    kind=IRNodeKind.INTRO,
                    text=payload_intros[0].text,
                    attrs=_expression_payload_projection_attrs(payload_intros[0].attrs),
                    children=payload_intros[0].children,
                ),
                *projected_paragraphs,
            ),
        )
        payload_subsection_ids = {id(child) for child in payload_subsections}
        projected_section_children: list[IRNode] = []
        inserted = False
        for child in payload_ir.children:
            if child.kind is IRNodeKind.SUBSECTION:
                if id(child) not in payload_subsection_ids:
                    return result("unresolved", residual="payload subsection identity could not be accounted for")
                if inserted:
                    continue
                projected_section_children.append(projected_subsection)
                inserted = True
            elif child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING, IRNodeKind.OMISSION}:
                projected_section_children.append(child)
            else:
                return result("unresolved", residual=f"payload section contains unsupported direct child {child.kind.value}")
        if not inserted:
            return result("unresolved", residual="payload subsection was not inserted into the projected section")
        binding = self._proved_expression_payload_binding(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        if binding is None:
            return result("unresolved", residual="paired payload source binding is not proved at projection seam")
        proof_refs = tuple(
            dict.fromkeys(
                (
                    *fi_target_proof.proof_refs,
                    *binding.proof_refs,
                    "fi.expression_payload.embedded_numeric_item.v1",
                    "fi_operation_embedded_item_marker_witness",
                    "fi_operation_structure_unique",
                    *(
                        ("fi_operation_source_scope_reconciled",)
                        if operation_scope_reconciled
                        else ()
                    ),
                )
            )
        )
        projected = IRNode(
            kind=payload_ir.kind,
            label=payload_ir.label,
            text=payload_ir.text,
            attrs=_expression_payload_projection_attrs(payload_ir.attrs),
            children=tuple(projected_section_children),
        )
        return result(
            "proved",
            projected=projected,
            payload_address=binding.payload_source_address,
            proof_refs=proof_refs,
            before_shape=tuple(f"{child.kind.value}:{child.label or ''}" for child in payload_ir.children),
            after_shape=tuple(f"{child.kind.value}:{child.label or ''}" for child in projected.children),
        )

    def _project_expression_payload_nested_numeric_subsections(
        self,
        *,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None,
        operation_address: LegalAddress,
        fi_target_proof: _FIEffectTargetProof,
        operation_ir: IRNode,
        operation_scope_reconciled: bool,
        payload_ir: IRNode,
    ) -> ExpressionPayloadStructureProjection:
        """Project a nested numeric payload run onto FI subsection structure.

        The expression-profile source normalizer owns only the typed source
        witness that later moments were nested in one Swedish paragraph.  This
        adapter consumes that witness and pairs the resulting source slots
        with the independently parsed FI operation section.  The recursive
        shape check is deliberately exact: no ordinal fitting, text matching,
        or address fabrication can turn a malformed payload into legal state.
        """

        def result(
            projection_status: Literal["not_applicable", "proved", "unresolved"],
            *,
            projected: IRNode | None = None,
            payload_address: LegalAddress | None = None,
            proof_refs: tuple[str, ...] = (),
            before_shape: tuple[str, ...] = (),
            after_shape: tuple[str, ...] = (),
            residual: str = "",
        ) -> ExpressionPayloadStructureProjection:
            return ExpressionPayloadStructureProjection(
                projection_status=projection_status,
                projection_rule_id=EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_PROJECTION_RULE_ID,
                payload_ir=projected,
                operation_source_address=operation_address,
                payload_source_address=payload_address,
                proof_refs=proof_refs,
                before_shape=before_shape,
                after_shape=after_shape,
                residual=residual[:400],
            )

        def carries_nested_split_witness(node: IRNode) -> bool:
            if (
                node.attrs.get("lawvm_source_normalization_rule")
                == EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_SPLIT_RULE_ATTR
            ):
                return True
            return any(carries_nested_split_witness(child) for child in node.children)

        operation_subsections = tuple(
            child
            for child in operation_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        payload_subsections = tuple(
            child
            for child in payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        if not carries_nested_split_witness(payload_ir):
            return result("not_applicable")

        if not operation_subsections or not payload_subsections:
            return result(
                "unresolved",
                residual="nested numeric payload witness has no subsection run to project",
            )
        if len(operation_subsections) != len(payload_subsections):
            return result(
                "unresolved",
                residual=(
                    "nested numeric payload subsection count differs from FI operation "
                    f"({len(payload_subsections)} vs {len(operation_subsections)})"
                ),
            )
        operation_labels = tuple(str(child.label or "") for child in operation_subsections)
        payload_labels = tuple(str(child.label or "") for child in payload_subsections)
        scope_reconciled = (
            operation_scope_reconciled
            or fi_target_proof.target_proof_status == "scope_reconciled"
        )
        target_labels = tuple(
            str(target.path[-1][1])
            for target in self._fi_effect_targets()
            if target.path[-1][0] == "subsection"
            and (
                (
                    len(target.path) == len(operation_address.path) + 1
                    and target.path[: len(operation_address.path)]
                    == operation_address.path
                )
                or (
                    scope_reconciled
                    and len(target.path) >= 2
                    and target.path[-2] == operation_address.path[-1]
                )
            )
        )
        positional_target_relabel = (
            len(target_labels) == len(payload_labels)
            and len(set(target_labels)) == len(target_labels)
            and payload_labels == target_labels
            and len(operation_labels) == len(payload_labels)
            and all(
                operation_label == payload_label
                or operation_subsection.attrs.get("lawvm_source_positional_label")
                for operation_subsection, operation_label, payload_label in zip(
                    operation_subsections,
                    operation_labels,
                    payload_labels,
                    strict=True,
                )
            )
        )
        if (
            (operation_labels != payload_labels and not positional_target_relabel)
            or len(set(operation_labels)) != len(operation_labels)
        ):
            return result(
                "unresolved",
                residual=(
                    "nested numeric payload subsection labels do not exactly match the "
                    f"FI operation labels ({payload_labels!r} vs {operation_labels!r})"
                ),
            )

        supported_structural_kinds = {
            IRNodeKind.SECTION,
            IRNodeKind.SUBSECTION,
            IRNodeKind.PARAGRAPH,
            IRNodeKind.INTRO,
            IRNodeKind.CONTENT,
            IRNodeKind.NUM,
            IRNodeKind.HEADING,
            IRNodeKind.OMISSION,
        }
        mismatch: list[str] = []

        def projected_node(operation_node: IRNode, payload_node: IRNode) -> IRNode | None:
            if operation_node.kind is not payload_node.kind:
                mismatch.append(
                    f"kind mismatch {operation_node.kind.value!r} vs {payload_node.kind.value!r}"
                )
                return None
            if operation_node.kind not in supported_structural_kinds:
                mismatch.append(
                    f"unsupported nested projection child {operation_node.kind.value!r}"
                )
                return None
            if operation_node.kind in {IRNodeKind.SUBSECTION, IRNodeKind.PARAGRAPH}:
                operation_label = _norm_num_token(str(operation_node.label or ""))
                payload_label = _norm_num_token(str(payload_node.label or ""))
                if operation_label != payload_label:
                    if not (
                        positional_target_relabel
                        and operation_node.kind is IRNodeKind.SUBSECTION
                        and operation_node.attrs.get("lawvm_source_positional_label")
                        and payload_label in target_labels
                    ):
                        mismatch.append(
                            f"label mismatch {payload_label!r} vs {operation_label!r}"
                        )
                        return None
            if operation_node.kind in {
                IRNodeKind.SECTION,
                IRNodeKind.SUBSECTION,
                IRNodeKind.PARAGRAPH,
            }:
                if len(operation_node.children) != len(payload_node.children):
                    mismatch.append(
                        f"{operation_node.kind.value} child count differs "
                        f"({len(payload_node.children)} vs {len(operation_node.children)})"
                    )
                    return None
                projected_children: list[IRNode] = []
                for operation_child, payload_child in zip(
                    operation_node.children,
                    payload_node.children,
                    strict=True,
                ):
                    projected_child = projected_node(operation_child, payload_child)
                    if projected_child is None:
                        return None
                    projected_children.append(projected_child)
                return IRNode(
                    kind=operation_node.kind,
                    label=(
                        payload_node.label
                        if positional_target_relabel
                        and operation_node.kind is IRNodeKind.SUBSECTION
                        else operation_node.label
                    ),
                    text=payload_node.text,
                    attrs=_expression_payload_projection_attrs(operation_node.attrs),
                    children=tuple(projected_children),
                )
            if operation_node.kind is IRNodeKind.NUM:
                # Number markers are structural FI evidence; their language is
                # neutral and must not be replaced from a Swedish payload.
                return IRNode(
                    kind=operation_node.kind,
                    label=operation_node.label,
                    text=operation_node.text,
                    attrs=dict(operation_node.attrs),
                    children=tuple(operation_node.children),
                )
            # Intro/content/heading/omission text and inline children belong to
            # the paired body, while the operation node still supplies kind and
            # label.  Their source-normalization marker is not copied.
            payload_attrs = {
                key: value
                for key, value in payload_node.attrs.items()
                if key != "lawvm_source_normalization_rule"
            }
            return IRNode(
                kind=operation_node.kind,
                label=operation_node.label,
                text=payload_node.text,
                attrs=_expression_payload_projection_attrs(payload_attrs),
                children=tuple(payload_node.children),
            )

        projected = projected_node(operation_ir, payload_ir)
        if projected is None:
            return result(
                "unresolved",
                residual=(
                    "nested numeric payload shape is not FI-operation-commensurate: "
                    + (mismatch[0] if mismatch else "unknown shape mismatch")
                ),
            )

        binding = self._proved_expression_payload_binding(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        if binding is None:
            return result(
                "unresolved",
                residual="paired payload source binding is not proved at projection seam",
            )
        proof_refs = tuple(
            dict.fromkeys(
                (
                    *fi_target_proof.proof_refs,
                    *binding.proof_refs,
                    EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_PROJECTION_RULE_ID,
                    "fi_operation_nested_numeric_subsection_structure_unique",
                    "sv_payload_nested_numeric_subsection_source_witness",
                    *(
                        (
                            EXPRESSION_PAYLOAD_NESTED_NUMERIC_TARGET_RELABEL_PROOF_REF,
                            EXPRESSION_PAYLOAD_EFFECT_TARGET_DESCENDANT_SEQUENCE_PROOF_REF,
                        )
                        if positional_target_relabel
                        else ()
                    ),
                    *(
                        ("fi_operation_source_scope_reconciled",)
                        if operation_scope_reconciled
                        else ()
                    ),
                )
            )
        )
        return result(
            "proved",
            projected=projected,
            payload_address=binding.payload_source_address,
            proof_refs=proof_refs,
            before_shape=tuple(
                f"{child.kind.value}:{child.label or ''}" for child in payload_ir.children
            ),
            after_shape=tuple(
                f"{child.kind.value}:{child.label or ''}" for child in projected.children
            ),
        )

    def _project_expression_payload_exact_structure(
        self,
        *,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None,
        target_subsection: str,
        operation_address: LegalAddress,
        fi_target_proof: _FIEffectTargetProof,
        operation_ir: IRNode,
        operation_scope_reconciled: bool,
        payload_ir: IRNode,
    ) -> ExpressionPayloadStructureProjection:
        """Project payload prose when both expressions have one exact shape.

        FI owns every structural node and marker; the paired payload supplies
        only facet/leaf prose.  Any kind, label, or child-count mismatch is
        left to the narrower source-shape families below.
        """

        projection_rule_id = EXPRESSION_PAYLOAD_EXACT_STRUCTURE_PROJECTION_RULE_ID

        def result(
            projection_status: Literal["not_applicable", "proved", "unresolved"],
            *,
            projected: IRNode | None = None,
            payload_address: LegalAddress | None = None,
            proof_refs: tuple[str, ...] = (),
            before_shape: tuple[str, ...] = (),
            after_shape: tuple[str, ...] = (),
            residual: str = "",
        ) -> ExpressionPayloadStructureProjection:
            return ExpressionPayloadStructureProjection(
                projection_status=projection_status,
                projection_rule_id=projection_rule_id,
                payload_ir=projected,
                operation_source_address=operation_address,
                payload_source_address=payload_address,
                proof_refs=proof_refs,
                before_shape=before_shape,
                after_shape=after_shape,
                residual=residual[:400],
            )

        if operation_ir.kind is not IRNodeKind.SECTION or payload_ir.kind is not IRNodeKind.SECTION:
            return result("not_applicable")

        structural_kinds = frozenset(
            {
                IRNodeKind.SECTION,
                IRNodeKind.SUBSECTION,
                IRNodeKind.PARAGRAPH,
                IRNodeKind.SUBPARAGRAPH,
                IRNodeKind.ITEM,
            }
        )
        marker_kinds = frozenset({IRNodeKind.NUM, IRNodeKind.OMISSION})
        supported_kinds = structural_kinds | marker_kinds | frozenset(
            {
                IRNodeKind.INTRO,
                IRNodeKind.CONTENT,
                IRNodeKind.HEADING,
                IRNodeKind.WRAP_UP,
                IRNodeKind.P,
                IRNodeKind.I,
                IRNodeKind.SENTENCE,
            }
        )
        mismatch: list[str] = []

        def positional_nodes(
            root: IRNode,
            marker: str,
        ) -> tuple[IRNode, ...]:
            found: list[IRNode] = []
            pending = [root]
            while pending:
                node = pending.pop()
                if marker in node.attrs:
                    found.append(node)
                pending.extend(reversed(node.children))
            return tuple(found)

        operation_positional_nodes = positional_nodes(
            operation_ir,
            "lawvm_source_positional_label",
        )
        payload_positional_nodes = positional_nodes(
            payload_ir,
            EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR,
        )
        operation_embedded_split_nodes = positional_nodes(
            operation_ir,
            FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR,
        )

        def contains_nested_shape(root: IRNode) -> bool:
            pending = [root]
            while pending:
                node = pending.pop()
                if node.kind in {IRNodeKind.SUBPARAGRAPH, IRNodeKind.ITEM}:
                    return True
                pending.extend(reversed(node.children))
            return False

        # The FI normalizer may carry a positional subsection witness even
        # when the operation and payload have an otherwise exact, flat item
        # shape.  A witnessed embedded-item split is not a reason to route
        # that exact shape through the fold-back recovery below: the FI tree
        # already owns the sibling label and the payload supplies its body.
        simple_embedded_exact_candidate = (
            bool(operation_embedded_split_nodes)
            and len(operation_positional_nodes) == 1
            and len(payload_positional_nodes) == 1
            and _norm_num_token(str(operation_positional_nodes[0].label or ""))
            == _norm_num_token(str(payload_positional_nodes[0].label or ""))
            and (
                not target_subsection
                or _norm_num_token(str(operation_positional_nodes[0].label or ""))
                == _norm_num_token(target_subsection)
            )
            and not any(
                contains_nested_shape(root)
                for root in (operation_ir, payload_ir)
            )
        )
        if simple_embedded_exact_candidate:
            operation_positional_nodes = ()
            payload_positional_nodes = ()

        positional_relabel_label: str | None = None
        positional_relabel_from_explicit_target = False
        whole_section_positional_projection = False

        if operation_positional_nodes or payload_positional_nodes:
            if (
                len(operation_positional_nodes) != 1
                or len(payload_positional_nodes) != 1
            ):
                return result("not_applicable")
            operation_positional_label = _norm_num_token(
                str(operation_positional_nodes[0].label or "")
            )
            payload_positional_label = _norm_num_token(
                str(payload_positional_nodes[0].label or "")
            )
            if operation_positional_label != payload_positional_label:
                return result("not_applicable")
            nested_shape = any(
                contains_nested_shape(positional_root)
                for positional_root in (
                    *operation_positional_nodes,
                    *payload_positional_nodes,
                )
            )
            if not nested_shape:
                return result("not_applicable")
            scope_reconciled = (
                operation_scope_reconciled
                or fi_target_proof.target_proof_status == "scope_reconciled"
            )

            def target_matches_for_subsection(label: str) -> tuple[LegalAddress, ...]:
                expected_target = LegalAddress(
                    path=(*operation_address.path, ("subsection", label))
                )
                return tuple(
                    target
                    for target in self._fi_effect_targets()
                    if target == expected_target
                    or (
                        scope_reconciled
                        and target.path[-2:]
                        == (
                            ("section", _norm_num_token(target_norm)),
                            ("subsection", label),
                        )
                    )
                )

            if target_subsection:
                normalized_target_subsection = _norm_num_token(target_subsection)
                if operation_positional_label != normalized_target_subsection:
                    positional_relabel_from_explicit_target = True
                target_matches = target_matches_for_subsection(
                    normalized_target_subsection
                )
            else:
                target_matches = tuple(
                    target
                    for target in self._fi_effect_targets()
                    if len(target.path) > len(operation_address.path)
                    and target.path[: len(operation_address.path)]
                    == operation_address.path
                )
                if scope_reconciled:
                    target_matches = tuple(
                        target
                        for target in self._fi_effect_targets()
                        if len(target.path) >= 2
                        and target.path[-2]
                        == ("section", _norm_num_token(target_norm))
                        and target.path[-1][0] == "subsection"
                    )
                if (
                    not target_matches
                    and not target_subsection
                    and operation_address.path
                    and operation_address.path[-1][0] == "section"
                    and self._fi_effect_target_owns_section(
                        operation_address,
                        fi_target_proof,
                    )
                ):
                    # A section-level FI replacement owns the entire typed
                    # operation body.  When both expressions carry exactly
                    # one positional subsection witness and no descendant
                    # target exists, the FI operation tree is the structural
                    # authority for that body.  This does not invent a
                    # subsection target: the operation remains section-wide;
                    # the parser-assigned label is retained as source
                    # evidence and is projected only with this named rule.
                    target_matches = (operation_address,)
                    whole_section_positional_projection = True
            if len(target_matches) != 1:
                return result("not_applicable")
            if whole_section_positional_projection:
                projection_rule_id = (
                    EXPRESSION_PAYLOAD_WHOLE_SECTION_POSITIONAL_PROJECTION_RULE_ID
                )
            else:
                target_kind, target_label = target_matches[0].path[-1]
                if target_kind != "subsection":
                    return result("not_applicable")
                positional_relabel_label = _norm_num_token(target_label)

        def carries_specialized_shape_witness(node: IRNode) -> bool:
            """Leave source-normalized shapes to their named projection rule."""

            if (
                "lawvm_source_positional_label" in node.attrs
                or EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR in node.attrs
            ):
                return any(
                    carries_specialized_shape_witness(child)
                    for child in node.children
                )
            if (
                node.attrs.get("lawvm_source_normalization_rule")
                == EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_SPLIT_RULE_ATTR
            ):
                return True
            return any(carries_specialized_shape_witness(child) for child in node.children)

        if carries_specialized_shape_witness(operation_ir) or carries_specialized_shape_witness(payload_ir):
            return result("not_applicable")

        def projected_node(operation_node: IRNode, payload_node: IRNode) -> IRNode | None:
            if operation_node.kind is not payload_node.kind:
                mismatch.append(
                    f"kind mismatch {operation_node.kind.value!r} vs "
                    f"{payload_node.kind.value!r}"
                )
                return None
            if operation_node.kind not in supported_kinds:
                mismatch.append(
                    f"unsupported exact projection child {operation_node.kind.value!r}"
                )
                return None
            if operation_node.kind in structural_kinds:
                operation_label = _norm_num_token(str(operation_node.label or ""))
                payload_label = _norm_num_token(str(payload_node.label or ""))
                if operation_label != payload_label:
                    mismatch.append(
                        f"label mismatch {operation_label!r} vs {payload_label!r}"
                    )
                    return None
            if operation_node.kind is IRNodeKind.NUM:
                return operation_node
            if operation_node.kind is IRNodeKind.OMISSION:
                return operation_node
            if len(operation_node.children) != len(payload_node.children):
                mismatch.append(
                    f"{operation_node.kind.value} child count differs "
                    f"({len(operation_node.children)} vs {len(payload_node.children)})"
                )
                return None
            projected_children: list[IRNode] = []
            for operation_child, payload_child in zip(
                operation_node.children,
                payload_node.children,
                strict=True,
            ):
                projected_child = projected_node(operation_child, payload_child)
                if projected_child is None:
                    return None
                projected_children.append(projected_child)
            payload_attrs = {
                key: value
                for key, value in payload_node.attrs.items()
                if key != "lawvm_source_normalization_rule"
            }
            attrs = _expression_payload_projection_attrs(
                operation_node.attrs
                if operation_node.kind in structural_kinds
                else payload_attrs,
                strip_fi_split_witness=(
                    operation_node.kind in structural_kinds
                    and FI_EMBEDDED_PARAGRAPH_SPLIT_LABELS_ATTR
                    in operation_node.attrs
                ),
            )
            return IRNode(
                kind=operation_node.kind,
                label=(
                    positional_relabel_label
                    if (
                        positional_relabel_label is not None
                        and operation_node.kind is IRNodeKind.SUBSECTION
                        and (
                            "lawvm_source_positional_label" in operation_node.attrs
                            or EXPRESSION_PAYLOAD_SOURCE_POSITIONAL_WITNESS_ATTR
                            in operation_node.attrs
                        )
                    )
                    else operation_node.label
                ),
                text=payload_node.text,
                attrs=attrs,
                children=tuple(projected_children),
            )

        projected = projected_node(operation_ir, payload_ir)
        if projected is None:
            return result(
                "not_applicable",
                residual=(
                    "exact FI/payload shape is not applicable: "
                    + (mismatch[0] if mismatch else "shape mismatch")
                ),
            )
        binding = self._proved_expression_payload_binding(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        if binding is None:
            return result(
                "unresolved",
                residual="paired payload source binding is not proved at projection seam",
            )
        proof_refs = tuple(
            dict.fromkeys(
                (
                    *fi_target_proof.proof_refs,
                    *binding.proof_refs,
                    EXPRESSION_PAYLOAD_EXACT_STRUCTURE_PROJECTION_RULE_ID,
                    "fi_operation_exact_structure_unique",
                    "payload_expression_exact_structure_unique",
                    *(
                        ("fi_operation_positional_nested_structure_target_unique",)
                        if positional_relabel_from_explicit_target
                        else ()
                    ),
                    *(
                        (
                            "fi_operation_whole_section_positional_structure_unique",
                            "sv_payload_whole_section_positional_witness",
                        )
                        if whole_section_positional_projection
                        else ()
                    ),
                    *(
                        ("fi_operation_embedded_item_marker_witness",)
                        if operation_embedded_split_nodes
                        else ()
                    ),
                    *(
                        ("fi_operation_source_scope_reconciled",)
                        if operation_scope_reconciled
                        else ()
                    ),
                )
            )
        )
        return result(
            "proved",
            projected=projected,
            payload_address=binding.payload_source_address,
            proof_refs=proof_refs,
            before_shape=tuple(
                f"{child.kind.value}:{child.label or ''}"
                for child in payload_ir.children
            ),
            after_shape=tuple(
                f"{child.kind.value}:{child.label or ''}"
                for child in projected.children
            ),
        )

    def project_expression_payload_operation_structure(
        self,
        target_unit_kind: TargetUnitKind | str,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None,
        target_subsection: str,
        payload_ir: IRNode | None,
    ) -> ExpressionPayloadStructureProjection:
        """Project paired body text onto the FI operation structure.

        This is the narrow source/elaboration seam for paired bodies whose
        serialization differs from the FI operation tree: flat subsection
        slots, a source-witnessed embedded numeric item, or a source-witnessed
        subsection boundary.  The FI source section and FI ClauseAST proof own
        hierarchy and target scope; the paired payload contributes only its
        typed Swedish intro/item bodies.  A shape that does not satisfy every
        proof remains an unresolved projection rather than being fit by ordinal
        or address guessing.
        """

        def result(
            projection_status: Literal["not_applicable", "proved", "unresolved"],
            *,
            projection_rule_id: str = EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID,
            projected: IRNode | None = None,
            operation_address: LegalAddress | None = None,
            payload_address: LegalAddress | None = None,
            proof_refs: tuple[str, ...] = (),
            before_shape: tuple[str, ...] = (),
            after_shape: tuple[str, ...] = (),
            residual: str = "",
        ) -> ExpressionPayloadStructureProjection:
            return ExpressionPayloadStructureProjection(
                projection_status=projection_status,
                projection_rule_id=projection_rule_id,
                payload_ir=projected,
                target_subsection=str(target_subsection or ""),
                operation_source_address=operation_address,
                payload_source_address=payload_address,
                proof_refs=proof_refs,
                before_shape=before_shape,
                after_shape=after_shape,
                residual=residual[:400],
            )

        if (
            self.payload_tree is None
            or self.payload_language is None
            or self.payload_language.value == "fi"
            or str(target_unit_kind or "") != "section"
            or payload_ir is None
            or payload_ir.kind is not IRNodeKind.SECTION
        ):
            return result("not_applicable")

        try:
            operation_address = self._lookup_effect_target(
                "section",
                target_norm,
                target_chapter,
                target_part,
            )
        except ValueError as exc:
            return result("unresolved", residual=f"target carrier rejected: {exc}")
        fi_target_proof = self._fi_effect_target_proof(operation_address)
        if not fi_target_proof.proved:
            return result(
                "unresolved",
                operation_address=operation_address,
                residual="FI ClauseAST does not prove the requested section target",
            )

        from lawvm.finland.amendment_payload_lookup import _find_muutos_ir

        operation_ir, _ = _find_muutos_ir(
            self.muutos_tree,
            target_unit_kind="section",
            target_norm=_norm_num_token(target_norm),
            target_chapter=target_chapter,
            target_part=target_part,
            # The FI operation tree remains the structural authority, but a
            # source-positional subsection label is still evidence needed by
            # the paired-expression projection recognizer.  Rebuilding this
            # lookup without the witness makes an unlabelled FI subsection
            # indistinguishable from a native ``1`` target and blocks a
            # proved explicit target such as ``1 §:n 2 mom.``.
            preserve_positional_label_witness=True,
        )
        operation_scope_reconciled = False
        if operation_ir is None and target_chapter is not None:
            # The FI source body may carry the section as an unscoped leaf even
            # though the parsed effect is chapter-scoped.  The preceding FI
            # target proof authorizes this one source-scope reconciliation; no
            # same-labelled sibling is selected by order.
            operation_ir, _ = _find_muutos_ir(
                self.muutos_tree,
                target_unit_kind="section",
                target_norm=_norm_num_token(target_norm),
                target_chapter=None,
                target_part=target_part,
                preserve_positional_label_witness=True,
            )
            operation_scope_reconciled = operation_ir is not None
        if operation_ir is None or operation_ir.kind is not IRNodeKind.SECTION:
            if not target_subsection and not self._fi_effect_target_owns_section(
                operation_address,
                fi_target_proof,
            ):
                # The group may be keyed by a section container while the FI
                # operation owns only a descendant item or facet.  Whole-body
                # expression projection is not applicable to that group; the
                # descendant lowering seam remains the structural owner.
                return result(
                    "not_applicable",
                    operation_address=operation_address,
                )
            return result(
                "unresolved",
                operation_address=operation_address,
                residual="FI operation-language section structure is not unique",
            )

        exact_projection = self._project_expression_payload_exact_structure(
            target_norm=target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
            target_subsection=str(target_subsection or ""),
            operation_address=operation_address,
            fi_target_proof=fi_target_proof,
            operation_ir=operation_ir,
            operation_scope_reconciled=operation_scope_reconciled,
            payload_ir=payload_ir,
        )
        if exact_projection.projection_status != "not_applicable":
            return exact_projection

        positional_wrap_up_projection = (
            self._project_expression_payload_positional_wrap_up(
                target_norm=target_norm,
                target_chapter=target_chapter,
                target_part=target_part,
                target_subsection=str(target_subsection or ""),
                operation_address=operation_address,
                fi_target_proof=fi_target_proof,
                operation_ir=operation_ir,
                operation_scope_reconciled=operation_scope_reconciled,
                payload_ir=payload_ir,
            )
        )
        if positional_wrap_up_projection.projection_status != "not_applicable":
            return positional_wrap_up_projection

        positional_structural_reconciliation = (
            self._project_expression_payload_positional_structural_reconciliation(
                target_norm=target_norm,
                target_chapter=target_chapter,
                target_part=target_part,
                target_subsection=str(target_subsection or ""),
                operation_address=operation_address,
                fi_target_proof=fi_target_proof,
                operation_ir=operation_ir,
                operation_scope_reconciled=operation_scope_reconciled,
                payload_ir=payload_ir,
            )
        )
        if positional_structural_reconciliation.projection_status != "not_applicable":
            return positional_structural_reconciliation

        terminal_content_reconciliation = (
            self._project_expression_payload_terminal_content_reconciliation(
                target_norm=target_norm,
                target_chapter=target_chapter,
                target_part=target_part,
                operation_address=operation_address,
                fi_target_proof=fi_target_proof,
                operation_ir=operation_ir,
                operation_scope_reconciled=operation_scope_reconciled,
                payload_ir=payload_ir,
            )
        )
        if terminal_content_reconciliation.projection_status != "not_applicable":
            return terminal_content_reconciliation

        unlabelled_subsection_projection = (
            self._project_expression_payload_unlabelled_subsection(
                target_norm=target_norm,
                target_chapter=target_chapter,
                target_part=target_part,
                target_subsection=str(target_subsection or ""),
                operation_address=operation_address,
                fi_target_proof=fi_target_proof,
                operation_ir=operation_ir,
                operation_scope_reconciled=operation_scope_reconciled,
                payload_ir=payload_ir,
            )
        )
        if unlabelled_subsection_projection.projection_status != "not_applicable":
            return unlabelled_subsection_projection

        nested_numeric_projection = self._project_expression_payload_nested_numeric_subsections(
            target_norm=target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
            operation_address=operation_address,
            fi_target_proof=fi_target_proof,
            operation_ir=operation_ir,
            operation_scope_reconciled=operation_scope_reconciled,
            payload_ir=payload_ir,
        )
        if nested_numeric_projection.projection_status != "not_applicable":
            return nested_numeric_projection

        embedded_numeric_projection = self._project_expression_payload_embedded_numeric_items(
            target_norm=target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
            target_subsection=str(target_subsection or ""),
            operation_address=operation_address,
            fi_target_proof=fi_target_proof,
            operation_ir=operation_ir,
            operation_scope_reconciled=operation_scope_reconciled,
            payload_ir=payload_ir,
        )
        if embedded_numeric_projection.projection_status != "not_applicable":
            return embedded_numeric_projection

        boundary_projection = self._project_expression_payload_subsection_boundary(
            target_norm=target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
            operation_address=operation_address,
            fi_target_proof=fi_target_proof,
            operation_ir=operation_ir,
            operation_scope_reconciled=operation_scope_reconciled,
            payload_ir=payload_ir,
        )
        if boundary_projection.projection_status != "not_applicable":
            return boundary_projection

        payload_slots = tuple(
            child
            for child in payload_ir.children
            if child.kind is IRNodeKind.SUBSECTION
        )
        candidate_slots = tuple(
            child
            for child in payload_slots
            if len(child.children) == 1
            and child.children[0].kind in {IRNodeKind.INTRO, IRNodeKind.PARAGRAPH}
        )
        if len(candidate_slots) < 3 or not any(
            child.children[0].kind is IRNodeKind.INTRO for child in candidate_slots
        ) or not any(
            child.children[0].kind is IRNodeKind.PARAGRAPH for child in candidate_slots
        ):
            return result("not_applicable")

        projection_target_subsection = str(target_subsection or "").strip()
        derived_target_subsection = False
        if not projection_target_subsection:
            unique_subsections = tuple(
                child
                for child in operation_ir.children
                if child.kind is IRNodeKind.SUBSECTION
            )
            if len(unique_subsections) != 1 or not str(unique_subsections[0].label or "").strip():
                return result(
                    "unresolved",
                    operation_address=operation_address,
                    residual=(
                        "whole-section projection requires one FI operation "
                        "subsection with an explicit source label"
                    ),
                )
            projection_target_subsection = str(unique_subsections[0].label or "").strip()
            derived_target_subsection = True
        operation_subsections = tuple(
            child
            for child in operation_ir.children
            if child.kind is IRNodeKind.SUBSECTION
            and _norm_num_token(str(child.label or ""))
            == _norm_num_token(projection_target_subsection)
        )
        if len(operation_subsections) != 1:
            return result(
                "unresolved",
                operation_address=operation_address,
                before_shape=tuple(
                    f"{child.kind.value}:{child.label or ''}"
                    for child in payload_ir.children
                ),
                residual=(
                    "FI operation structure does not expose one subsection at "
                    f"target {projection_target_subsection!r}"
                ),
            )
        operation_subsection = operation_subsections[0]
        operation_intros = tuple(
            child
            for child in operation_subsection.children
            if child.kind is IRNodeKind.INTRO
        )
        operation_paragraphs = tuple(
            child
            for child in operation_subsection.children
            if child.kind is IRNodeKind.PARAGRAPH
        )
        operation_labels = tuple(str(child.label or "") for child in operation_paragraphs)
        if (
            len(operation_intros) != 1
            or len(operation_paragraphs) < 2
            or len(set(operation_labels)) != len(operation_labels)
            or any(
                not label.isdigit() and re.fullmatch(r"[a-z]", label) is None
                for label in operation_labels
            )
        ):
            return result(
                "unresolved",
                operation_address=operation_address,
                residual=(
                    "FI operation structure is not one intro plus a unique "
                    "numeric-or-letter item run"
                ),
            )

        payload_intro_slots = tuple(
            child
            for child in payload_slots
            if len(child.children) == 1 and child.children[0].kind is IRNodeKind.INTRO
        )
        payload_item_by_label: dict[str, IRNode] = {}
        for slot in payload_slots:
            if len(slot.children) != 1 or slot.children[0].kind is not IRNodeKind.PARAGRAPH:
                continue
            paragraph = slot.children[0]
            label = str(paragraph.label or "")
            if label in payload_item_by_label:
                return result(
                    "unresolved",
                    operation_address=operation_address,
                    before_shape=tuple(
                        f"{child.kind.value}:{child.label or ''}"
                        for child in payload_ir.children
                    ),
                    residual=f"payload item marker {label!r} is repeated",
                )
            payload_item_by_label[label] = paragraph
        if len(payload_intro_slots) != 1 or any(
            label not in payload_item_by_label for label in operation_labels
        ) or set(payload_item_by_label) != set(operation_labels):
            return result(
                "unresolved",
                operation_address=operation_address,
                before_shape=tuple(
                    f"{child.kind.value}:{child.label or ''}"
                    for child in payload_ir.children
                ),
                residual=(
                    "payload flat structure does not provide exactly one intro and "
                    "the FI operation's complete letter-item set"
                ),
            )
        if len(payload_slots) != len(payload_intro_slots) + len(payload_item_by_label):
            return result(
                "unresolved",
                operation_address=operation_address,
                residual="payload flat structure contains an unowned subsection slot",
            )

        payload_intro = payload_intro_slots[0].children[0]
        intro_text = irnode_to_text(payload_intro).strip()
        intro_marker = f"{projection_target_subsection}."
        if not (
            intro_text.startswith(intro_marker)
            and intro_text[len(intro_marker) : len(intro_marker) + 1].isspace()
        ):
            return result(
                "unresolved",
                operation_address=operation_address,
                residual="payload intro marker does not match the FI target subsection",
            )

        def payload_content(paragraph: IRNode) -> IRNode | None:
            contents = tuple(
                child for child in paragraph.children if child.kind is IRNodeKind.CONTENT
            )
            return contents[0] if len(contents) == 1 else None

        projected_paragraphs: dict[str, IRNode] = {}
        for operation_paragraph in operation_paragraphs:
            label = str(operation_paragraph.label or "")
            source_paragraph = payload_item_by_label[label]
            content = payload_content(source_paragraph)
            operation_num = tuple(
                child
                for child in operation_paragraph.children
                if child.kind is IRNodeKind.NUM
            )
            unsupported = tuple(
                child
                for child in operation_paragraph.children
                if child.kind not in {IRNodeKind.NUM, IRNodeKind.CONTENT}
            )
            if content is None or len(operation_num) != 1 or unsupported:
                return result(
                    "unresolved",
                    operation_address=operation_address,
                    residual=(
                        f"operation paragraph {label!r} or payload body is not a "
                        "simple typed NUM/CONTENT pair"
                    ),
                )
            projected_paragraphs[label] = IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label=operation_paragraph.label,
                text=operation_paragraph.text,
                attrs=_expression_payload_projection_attrs(operation_paragraph.attrs),
                children=(
                    operation_num[0],
                    content,
                ),
            )

        projected_intro = IRNode(
            kind=IRNodeKind.INTRO,
            text=payload_intro.text,
            attrs=_expression_payload_projection_attrs(payload_intro.attrs),
            children=payload_intro.children,
        )
        projected_subsection_children: list[IRNode] = []
        for child in operation_subsection.children:
            if child.kind is IRNodeKind.INTRO:
                projected_subsection_children.append(projected_intro)
            elif child.kind is IRNodeKind.PARAGRAPH:
                projected_subsection_children.append(projected_paragraphs[str(child.label or "")])
            else:
                return result(
                    "unresolved",
                    operation_address=operation_address,
                    residual=(
                        "FI operation subsection contains an unsupported child "
                        f"{child.kind.value}"
                    ),
                )
        projected_subsection = IRNode(
            kind=IRNodeKind.SUBSECTION,
            label=operation_subsection.label,
            text=operation_subsection.text,
            attrs=_expression_payload_projection_attrs(operation_subsection.attrs),
            children=tuple(projected_subsection_children),
        )

        source_subsection_ids = {id(child) for child in payload_slots}
        projected_section_children: list[IRNode] = []
        inserted_subsection = False
        for child in payload_ir.children:
            if child.kind is IRNodeKind.SUBSECTION:
                if id(child) not in source_subsection_ids:
                    return result(
                        "unresolved",
                        operation_address=operation_address,
                        residual="payload subsection identity could not be accounted for",
                    )
                if inserted_subsection:
                    continue
                projected_section_children.append(projected_subsection)
                inserted_subsection = True
            elif child.kind in {IRNodeKind.NUM, IRNodeKind.HEADING, IRNodeKind.OMISSION}:
                projected_section_children.append(child)
            else:
                return result(
                    "unresolved",
                    operation_address=operation_address,
                    residual=(
                        "payload section contains unsupported direct child "
                        f"{child.kind.value}"
                    ),
                )
        if not inserted_subsection:
            return result(
                "unresolved",
                operation_address=operation_address,
                residual="payload subsection run was not inserted into the projected section",
            )

        binding = self._proved_expression_payload_binding(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        if binding is None:
            return result(
                "unresolved",
                operation_address=operation_address,
                residual="paired payload source binding is not proved at projection seam",
            )
        payload_address = binding.payload_source_address
        proof_refs = tuple(
            dict.fromkeys(
                (
                    *fi_target_proof.proof_refs,
                    *binding.proof_refs,
                    "paired_payload_flat_marker_run",
                    "fi_operation_structure_unique",
                    *(
                        ("fi_operation_source_scope_reconciled",)
                        if operation_scope_reconciled
                        else ()
                    ),
                    *(
                        ("fi_operation_unique_subsection_target",)
                        if derived_target_subsection
                        else ()
                    ),
                )
            )
        )
        projected = IRNode(
            kind=payload_ir.kind,
            label=payload_ir.label,
            text=payload_ir.text,
            attrs=_expression_payload_projection_attrs(payload_ir.attrs),
            children=tuple(projected_section_children),
        )
        return result(
            "proved",
            projected=projected,
            operation_address=operation_address,
            payload_address=payload_address,
            proof_refs=proof_refs,
            before_shape=tuple(
                f"{child.kind.value}:{child.label or ''}"
                for child in payload_ir.children
            ),
            after_shape=tuple(
                f"{child.kind.value}:{child.label or ''}"
                for child in projected.children
            ),
        )

    def select_inline_attachment_payloads(
        self,
        *,
        source_revision: SourceWitnessRecord | None,
        clause: FinlandParserDenominatorReceivingAgreement,
        operations: tuple[LegalOperation, ...],
    ) -> tuple[InlineAttachmentPayloadBinding, ...]:
        from lawvm.finland.amendment_payload_lookup import (
            InlineAttachmentPayloadBinding,
            observe_inline_attachment_payloads,
        )

        return tuple(
            selection for selection in observe_inline_attachment_payloads(
                raw=self.source_bytes, source_revision=source_revision, clause=clause, operations=operations,
            )
            if isinstance(selection, InlineAttachmentPayloadBinding)
        )

    def receive_inline_attachment_payloads(
        self,
        *,
        source_revision: SourceWitnessRecord | None,
        clause: FinlandParserDenominatorReceivingAgreement,
        operations: tuple[LegalOperation, ...],
    ) -> tuple[InlineAttachmentPayloadResult, ...]:
        from lawvm.finland.amendment_payload_lookup import receive_inline_attachment_payloads

        candidates = self.select_inline_attachment_payloads(
            source_revision=source_revision, clause=clause, operations=operations,
        )
        return receive_inline_attachment_payloads(
            raw=self.source_bytes, source_revision=source_revision, clause=clause,
            operations=operations, candidates=candidates,
        )

    def lookup_payload_ir_for_binding(
        self,
        binding: PayloadRealizationBinding,
    ) -> SourcePayloadLookupResult:
        """Consume one already-proved expression-local payload selector."""

        source_address = binding.payload_source_address
        source_path = source_address.path
        last_container = max(
            (
                index
                for index, (candidate_kind, _label) in enumerate(source_path)
                if candidate_kind in {"part", "chapter", "section"}
            ),
            default=-1,
        )
        if last_container < 0:
            raise ValueError("payload binding source address has no body unit")
        source_base = LegalAddress(path=source_path[: last_container + 1])
        kind, label = source_base.path[-1]
        # The terminal container is the subject, not an enclosing scope.  A
        # chapter binding therefore queries ``chapter:N`` with no enclosing
        # chapter ``N`` (and likewise a part binding has no enclosing part).
        # Keeping the subject label in both slots makes paired-expression
        # lookups miss their own inventory unit, even though the binding is
        # otherwise proved; section descendants still retain both enclosing
        # scopes here.
        chapter = (
            None
            if kind == "chapter"
            else next(
                (
                    value
                    for candidate_kind, value in source_base.path
                    if candidate_kind == "chapter"
                ),
                None,
            )
        )
        part = (
            None
            if kind == "part"
            else next(
                (
                    value
                    for candidate_kind, value in source_base.path
                    if candidate_kind == "part"
                ),
                None,
            )
        )
        body_lookup = self.lookup_body_unit(
            kind,
            label,
            target_chapter=chapter,
            target_part=part,
        )

        def integrity_failure(reason: str) -> SourcePayloadLookupResult:
            """Keep a stale/misbound selector visible without consuming payload."""

            rejected_binding = replace(
                binding,
                relation=PayloadRealizationRelation.AMBIGUOUS,
                binding_status=PayloadRealizationBindingStatus.UNRESOLVED,
                proof_refs=(*binding.proof_refs, "payload_binding_integrity_rejected"),
                blocking_residual=reason[:400],
            )
            return SourcePayloadLookupResult(
                lookup_status="missing",
                query=body_lookup.query,
                body_lookup_status=body_lookup.lookup_status,
                body_candidates=body_lookup.candidates,
                payload_basis="none",
                payload_ir=None,
                cross_heading_ir=None,
                payload_binding=rejected_binding,
            )

        if binding.binding_status is not PayloadRealizationBindingStatus.PROVED:
            return SourcePayloadLookupResult(
                lookup_status=(
                    "ambiguous"
                    if binding.binding_status is PayloadRealizationBindingStatus.AMBIGUOUS
                    else "missing"
                ),
                query=body_lookup.query,
                body_lookup_status=body_lookup.lookup_status,
                body_candidates=body_lookup.candidates,
                payload_basis="none",
                payload_ir=None,
                cross_heading_ir=None,
                payload_binding=binding,
            )
        if body_lookup.lookup_status != "unique" or body_lookup.unique_unit is None:
            return SourcePayloadLookupResult(
                lookup_status=body_lookup.lookup_status,
                query=body_lookup.query,
                body_lookup_status=body_lookup.lookup_status,
                body_candidates=body_lookup.candidates,
                payload_basis="none",
                payload_ir=None,
                cross_heading_ir=None,
                payload_binding=binding,
            )
        expected_expression = self._payload_expression_ref()
        if (
            binding.payload_expression_ref.expression != expected_expression
            or binding.payload_expression_ref.address != source_address
        ):
            return integrity_failure(
                "proved payload binding does not bind this source expression/address"
            )
        if body_lookup.unique_unit.unit_id != binding.payload_source_unit_id:
            return integrity_failure(
                "proved payload binding source unit id does not match the observed inventory"
            )
        observed_digest = self._payload_subtree_digest(
            body_lookup.unique_unit.unit_id
        )
        if observed_digest is None or observed_digest != binding.payload_subtree_digest:
            return integrity_failure(
                "proved payload binding digest does not match the observed payload subtree"
            )
        payload_ir, cross_heading_ir = self._source_payload_ir_index().observed_payload(
            body_lookup.unique_unit.unit_id
        )
        return SourcePayloadLookupResult(
            lookup_status="unique" if payload_ir is not None else "missing",
            query=body_lookup.query,
            body_lookup_status=body_lookup.lookup_status,
            body_candidates=body_lookup.candidates,
            payload_basis="body_inventory" if payload_ir is not None else "none",
            payload_ir=payload_ir,
            cross_heading_ir=cross_heading_ir,
            payload_binding=binding,
        )

    def lookup_expression_row_anchor_aliases(
        self,
        target_unit_kind: TargetUnitKind | str,
        target_norm: str,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> tuple[ExpressionRowAnchorAlias, ...]:
        """Return uniquely witnessed FI→payload row-anchor aliases.

        The FI leading expression and the payload expression can publish the
        same structural table with different row names (for example ``Oulu``
        versus ``Uleåborg``).  This seam pairs only the exact target section's
        row IR.  An alias is admitted when either the normalized anchor is
        shared or the text remaining after removing each row's own anchor is a
        unique exact signature.  No ordinal or address-based fitting occurs;
        unresolved or ambiguous rows simply produce no alias and remain
        visible to the named-row resolver as an unresolved operation.
        """
        if self.payload_tree is None or str(target_unit_kind or "") != "section":
            return ()
        key = SourceUnitLookup(
            unit_kind="section",
            label=_norm_num_token(target_norm),
            chapter=(
                canonical_structural_label("chapter", target_chapter)
                if target_chapter
                else None
            ),
            part=_norm_num_token(target_part or "") if target_part else None,
        )
        cached = self._expression_row_anchor_alias_cache.get(key)
        if cached is not None:
            return cached

        payload_lookup = self.lookup_payload_ir(
            "section",
            key.label,
            target_chapter=key.chapter,
            target_part=key.part,
        )
        operation_section = self._unique_source_section_element(
            key.label,
            target_chapter=key.chapter,
            target_part=key.part,
        )
        if operation_section is None or payload_lookup.payload_ir is None:
            self._expression_row_anchor_alias_cache[key] = ()
            return ()

        operation_ir = fi_xml_to_ir_node(operation_section)
        operation_rows = self._row_anchor_paragraphs(operation_ir)
        payload_rows = self._row_anchor_paragraphs(payload_lookup.payload_ir)
        if not operation_rows or not payload_rows:
            self._expression_row_anchor_alias_cache[key] = ()
            return ()

        payload_by_anchor: dict[str, list[IRNode]] = {}
        payload_by_signature: dict[tuple[str, ...], list[tuple[str, IRNode]]] = {}
        for paragraph in payload_rows:
            anchor = _norm_row_anchor_text(
                str(paragraph.attrs.get("row_anchor", ""))
            )
            if not anchor or anchor.startswith("-"):
                continue
            payload_by_anchor.setdefault(anchor, []).append(paragraph)
            signature = self._row_anchor_tail_signature(paragraph, anchor)
            if signature:
                payload_by_signature.setdefault(signature, []).append(
                    (anchor, paragraph)
                )

        aliases: list[ExpressionRowAnchorAlias] = []
        for paragraph in operation_rows:
            operation_anchor = _norm_row_anchor_text(
                str(paragraph.attrs.get("row_anchor", ""))
            )
            if not operation_anchor or operation_anchor.startswith("-"):
                continue
            direct = (payload_by_anchor[operation_anchor] if operation_anchor in payload_by_anchor else [])
            if len(direct) == 1:
                payload_anchor = _norm_row_anchor_text(
                    str(direct[0].attrs.get("row_anchor", ""))
                )
                if payload_anchor != operation_anchor:
                    aliases.append(
                        ExpressionRowAnchorAlias(
                            operation_anchor=operation_anchor,
                            payload_anchor=payload_anchor,
                            match_kind="exact_anchor",
                        )
                    )
                continue

            signature = self._row_anchor_tail_signature(paragraph, operation_anchor)
            if len(signature) < 2:
                continue
            candidates = (payload_by_signature[signature] if signature in payload_by_signature else [])
            if len(candidates) != 1:
                continue
            payload_anchor, _payload_paragraph = candidates[0]
            if payload_anchor == operation_anchor:
                continue
            aliases.append(
                ExpressionRowAnchorAlias(
                    operation_anchor=operation_anchor,
                    payload_anchor=payload_anchor,
                    match_kind="shared_tail_signature",
                    shared_tail_signature=signature,
                )
            )

        # The source seam must never hand a later phase two aliases for one
        # operation anchor or one payload anchor.  Keep only a fully unique
        # correspondence; ambiguity remains a typed unresolved residual.
        by_operation: dict[str, list[ExpressionRowAnchorAlias]] = {}
        by_payload: dict[str, list[ExpressionRowAnchorAlias]] = {}
        for alias in aliases:
            by_operation.setdefault(alias.operation_anchor, []).append(alias)
            by_payload.setdefault(alias.payload_anchor, []).append(alias)
        unique_aliases = tuple(
            alias
            for alias in aliases
            if len(by_operation[alias.operation_anchor]) == 1
            and len(by_payload[alias.payload_anchor]) == 1
        )
        self._expression_row_anchor_alias_cache[key] = unique_aliases
        return unique_aliases

    def _unique_source_section_element(
        self,
        target_norm: str,
        *,
        target_chapter: str | None,
        target_part: str | None,
    ) -> etree._Element | None:
        """Resolve one operation-language section without broadening scope."""
        key = SourceUnitLookup(
            unit_kind="section",
            label=_normalize_source_section_num(target_norm),
            chapter=(
                canonical_structural_label("chapter", target_chapter)
                if target_chapter is not None
                else None
            ),
            part=_norm_num_token(target_part) if target_part is not None else None,
        )
        index = self._operation_section_index()
        candidates = (index[key] if key in index else ())
        return candidates[0] if len(candidates) == 1 else None

    def _operation_section_index(
        self,
    ) -> dict[SourceUnitLookup, tuple[etree._Element, ...]]:
        """Index operation-language sections by exact structural source scope."""
        if self._operation_section_index_cache is not None:
            return self._operation_section_index_cache
        body = (
            self.muutos_tree
            if self._local_name(self.muutos_tree) == "body"
            else self.muutos_tree.find(".//{*}body")
        )
        if body is None:
            self._operation_section_index_cache = {}
            return self._operation_section_index_cache
        by_key: dict[SourceUnitLookup, list[etree._Element]] = {}
        for element in body.iter():
            if self._local_name(element) != "section":
                continue
            num = next(
                (child for child in element if self._local_name(child) == "num"),
                None,
            )
            raw_label = (
                ""
                if num is None
                else " ".join(
                    "".join(str(text) for text in num.itertext()).split()
                )
            )
            label = _normalize_source_section_num(raw_label)
            chapter, part = self._source_scope_for_element(element)
            key = SourceUnitLookup(
                unit_kind="section",
                label=label,
                chapter=chapter,
                part=part,
            )
            by_key.setdefault(key, []).append(element)
        self._operation_section_index_cache = {
            key: tuple(elements) for key, elements in by_key.items()
        }
        return self._operation_section_index_cache

    @staticmethod
    def _local_name(element: etree._Element) -> str:
        tag = element.tag
        return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""

    @classmethod
    def _source_scope_for_element(
        cls,
        element: etree._Element,
    ) -> tuple[str | None, str | None]:
        chapter: str | None = None
        part: str | None = None
        for ancestor in element.iterancestors():
            local = cls._local_name(ancestor)
            if local == "chapter" and chapter is None:
                num = next(
                    (child for child in ancestor if cls._local_name(child) == "num"),
                    None,
                )
                raw = (
                    ""
                    if num is None
                    else " ".join(
                        "".join(str(text) for text in num.itertext()).split()
                    )
                )
                if raw:
                    chapter = canonical_structural_label("chapter", _norm_num_token(raw))
            elif local == "part" and part is None:
                num = next(
                    (child for child in ancestor if cls._local_name(child) == "num"),
                    None,
                )
                raw = (
                    ""
                    if num is None
                    else " ".join(
                        "".join(str(text) for text in num.itertext()).split()
                    )
                )
                if raw:
                    part = _normalize_source_part_num(raw)
        return chapter, part

    @staticmethod
    def _row_anchor_paragraphs(section: IRNode | None) -> tuple[IRNode, ...]:
        if section is None or section.kind is not IRNodeKind.SECTION:
            return ()
        subsections = tuple(
            child for child in section.children if child.kind is IRNodeKind.SUBSECTION
        )
        if len(subsections) != 1:
            return ()
        return tuple(
            child
            for child in subsections[0].children
            if child.kind is IRNodeKind.PARAGRAPH
            and str(child.attrs.get("row_anchor", "")).strip()
        )

    @staticmethod
    def _row_anchor_tail_signature(
        paragraph: IRNode,
        anchor: str,
    ) -> tuple[str, ...]:
        anchor_tokens = set(_norm_row_anchor_text(anchor).split())
        return tuple(
            token
            for token in _norm_row_anchor_text(irnode_to_text(paragraph)).split()
            if token not in anchor_tokens
        )

    def lookup_sectionless_body_payload_ir(
        self,
        target_norm: str,
    ) -> SourcePayloadLookupResult:
        """Return a conservative payload for a sectionless body wrapper.

        This is separate from ordinary section inventory resolution: the source
        has no observed section node, so it must not masquerade as ordinary body
        membership or widen a target search. Callers may admit it only for an
        explicitly single whole-section operation.
        """
        key = SourceUnitLookup(unit_kind="section", label=_norm_num_token(target_norm))
        cached = self._sectionless_body_payload_ir_cache.get(key)
        if cached is not None:
            return cached
        from lawvm.finland.amendment_payload_lookup import (
            _sectionless_body_root_payload_ir,
        )

        payload_ir, cross_heading_ir = _sectionless_body_root_payload_ir(
            self._payload_muutos_tree,
            target_unit_kind="section",
            target_norm=key.label,
        )
        result = SourcePayloadLookupResult(
            lookup_status="unique" if payload_ir is not None else "missing",
            query=SourceBodyUnitQuery(unit_kind="section", label=key.label),
            body_lookup_status="missing",
            body_candidates=(),
            payload_basis=(
                "sectionless_body_root" if payload_ir is not None else "none"
            ),
            payload_ir=payload_ir,
            cross_heading_ir=cross_heading_ir,
        )
        if payload_ir is not None:
            self._sectionless_body_payload_ir_cache[key] = result
        return result

    def lookup_flat_dotted_body_payload_ir(
        self,
        target_norm: str,
        target_addresses: tuple[LegalAddress, ...],
    ) -> SourcePayloadLookupResult:
        """Return exact descendant payloads from a flat source-body wrapper.

        This is a source-shape adapter for partial sections whose XML body is a
        flat ``p`` stream.  The target addresses have already been proved by the
        FI structural resolver; this method only pairs those typed coordinates
        with the corresponding payload-language rows and never broadens them to
        a whole section.
        """

        key = SourceUnitLookup(unit_kind="section", label=_norm_num_token(target_norm))
        from lawvm.finland.amendment_payload_lookup import (
            _flat_dotted_body_payload_ir,
        )

        payload_ir = _flat_dotted_body_payload_ir(
            self._payload_muutos_tree,
            target_section=key.label,
            target_addresses=target_addresses,
        )
        return SourcePayloadLookupResult(
            lookup_status="unique" if payload_ir is not None else "missing",
            query=SourceBodyUnitQuery(unit_kind="section", label=key.label),
            body_lookup_status="missing",
            body_candidates=(),
            payload_basis=(
                "flat_dotted_body" if payload_ir is not None else "none"
            ),
            payload_ir=payload_ir,
            cross_heading_ir=None,
        )

    def lookup_payload_ir_for_coverage_ref(
        self,
        source_ref: BodyCoveragePayloadRef,
    ) -> SourcePayloadLookupResult:
        """Return payload IR for one concrete body-coverage source unit."""
        query = SourceBodyUnitQuery(
            unit_kind=source_ref.unit_kind,
            label=_norm_num_token(source_ref.label),
            chapter=(
                canonical_structural_label("chapter", source_ref.chapter)
                if source_ref.chapter
                else None
            ),
            part=_norm_num_token(source_ref.part or "") if source_ref.part else None,
        )
        coverage_units_by_payload_ref_id = self._coverage_units_by_payload_ref_id()
        matching_units = (
            coverage_units_by_payload_ref_id[source_ref.unit_id]
            if source_ref.unit_id in coverage_units_by_payload_ref_id
            else ()
        )
        body_lookup = self.lookup_body_unit(
            source_ref.unit_kind,
            source_ref.label,
            target_chapter=source_ref.chapter,
            target_part=source_ref.part,
        )
        if len(matching_units) != 1:
            return SourcePayloadLookupResult(
                lookup_status="missing",
                query=query,
                body_lookup_status=body_lookup.lookup_status,
                body_candidates=body_lookup.candidates,
                payload_basis="none",
                payload_ir=None,
                cross_heading_ir=None,
            )

        payload_ir, cross_heading_ir = self._source_payload_ir_index().coverage_payload(
            source_ref.unit_id
        )
        payload_binding = self.payload_realization_binding_for_coverage_ref(source_ref)
        return SourcePayloadLookupResult(
            lookup_status="unique" if payload_ir is not None else "missing",
            query=query,
            body_lookup_status=body_lookup.lookup_status,
            body_candidates=body_lookup.candidates,
            payload_basis="coverage_payload_ref" if payload_ir is not None else "none",
            payload_ir=payload_ir,
            cross_heading_ir=cross_heading_ir,
            payload_binding=payload_binding,
        )

    def find_payload_ir(
        self,
        target_unit_kind: TargetUnitKind | str,
        target_norm: str,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> tuple[IRNode | None, IRNode | None]:
        """Return payload and cross-heading IR for legacy adapter callers."""
        result = self.lookup_payload_ir(
            target_unit_kind,
            target_norm,
            target_chapter,
            target_part,
        )
        return result.payload_ir, result.cross_heading_ir

    def lookup_section_payload_text(
        self,
        section_label: str,
        *,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> SourcePayloadTextLookupResult:
        """Return typed source-body payload text for a section target."""
        key = SourceUnitLookup(
            unit_kind="section",
            label=_norm_num_token(section_label),
            chapter=(
                canonical_structural_label("chapter", target_chapter)
                if target_chapter
                else None
            ),
            part=_norm_num_token(target_part or "") if target_part else None,
        )
        cached = self._section_payload_text_cache.get(key)
        if cached is not None:
            return cached
        payload_lookup = self.lookup_payload_ir(
            key.unit_kind,
            key.label,
            target_chapter=key.chapter,
            target_part=key.part,
        )
        payload_text = (
            " ".join(irnode_to_text(payload_lookup.payload_ir).split())
            if payload_lookup.payload_ir is not None
            else ""
        )
        result = SourcePayloadTextLookupResult(
            lookup_status=payload_lookup.lookup_status if payload_text else "missing",
            query=payload_lookup.query,
            payload_lookup_status=payload_lookup.lookup_status,
            payload_basis=payload_lookup.payload_basis,
            text=payload_text,
        )
        self._section_payload_text_cache[key] = result
        return result

    def unique_section_source_text_contains(
        self,
        section_label: str,
        fragment: str,
        *,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> bool | None:
        """Return whether a unique observed section's source text contains a fragment.

        ``None`` means the body lookup was not unique, so callers must keep their
        existing fallback path. ``False`` is safe only as a necessary-literal
        prefilter before a typed parser that still owns the semantic decision.
        """
        if not fragment:
            return None
        lookup = self.lookup_body_unit(
            "section",
            section_label,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        unit = lookup.unique_unit
        if unit is None:
            return None
        return fragment.casefold() in unit.source_text.casefold()

    def pre_create_amendment_chapters(
        self,
        state: "ReplayState",
        amendment_id: str,
        *,
        required_labels: set[tuple[str, str]] | None = None,
    ) -> "PrecreatedChaptersResult | None":
        """Pre-create real source-body chapters through the source-model adapter."""
        source_chapters = self.source_chapters()
        if not source_chapters:
            return None

        from lawvm.finland.amendment_chapter_precreate import _pre_create_source_chapters

        return _pre_create_source_chapters(
            state,
            amendment_id,
            source_chapters,
            required_labels=required_labels,
        )

    def source_chapters(self) -> tuple["SourceChapter", ...]:
        """Return cached FI-owned structural chapter declarations.

        In a paired expression the payload tree owns Swedish (or another
        selected-language) prose, but the Finnish operation expression owns
        the structural source used for precreation and target placement.  The
        old payload walk silently lost explicit ``osa``/``luku`` containment
        whenever the parallel expression flattened its body.  Keep payload
        lookup on ``_payload_muutos_tree``; this carrier is specifically the
        operation/source structural waist.
        """
        if self._source_chapters_cache is None:
            from lawvm.finland.amendment_chapter_precreate import source_chapters_from_tree

            self._source_chapters_cache = source_chapters_from_tree(
                self.muutos_tree
            )
        return self._source_chapters_cache

    def source_pseudo_chapters(self) -> tuple["SourcePseudoChapter", ...]:
        """Return cached FI-owned structural pseudo-chapter declarations."""
        if self._source_pseudo_chapters_cache is None:
            from lawvm.finland.amendment_chapter_precreate import source_pseudo_chapters_from_tree

            self._source_pseudo_chapters_cache = source_pseudo_chapters_from_tree(
                self.muutos_tree
            )
        return self._source_pseudo_chapters_cache

    def precreate_apply_chapters(
        self,
        *,
        state: "ReplayState",
        resolved: list["ResolvedOp"],
        amendment_id: str,
        vts_ops_enrich_done: bool,
        johto: str,
    ) -> "PrecreateApplyChaptersResult":
        """Pre-create apply-time chapters through the source-model adapter."""
        from lawvm.finland.amendment_chapter_precreate import (
            PrecreateApplyChaptersRequest,
            precreate_apply_chapters,
        )

        return precreate_apply_chapters(
            PrecreateApplyChaptersRequest(
                state=state,
                resolved=resolved,
                amendment_id=amendment_id,
                vts_ops_enrich_done=vts_ops_enrich_done,
                johto=johto,
                source_chapters=self.source_chapters(),
                source_pseudo_chapters=self.source_pseudo_chapters(),
            )
        )

    def preamble_text(self) -> str:
        """Return normalized source preamble text for this amendment."""
        if self._preamble_text_cache is None:
            johto_el = self.muutos_tree.find(".//{*}preamble")
            self._preamble_text_cache = (
                ""
                if johto_el is None
                else etree.tostring(johto_el, method="text", encoding="unicode")
            )
        return self._preamble_text_cache

    def source_text(self) -> str:
        """Return cached plain source text for this amendment."""
        if self._text_cache is None:
            self._text_cache = etree.tostring(
                self.muutos_tree,
                method="text",
                encoding="unicode",
            )
        return self._text_cache

    def source_text_lower(self) -> str:
        """Return cached lowercased plain source text for classifier prefilters."""
        if self._text_lower_cache is None:
            self._text_lower_cache = self.source_text().lower()
        return self._text_lower_cache

    def source_text_contains(self, fragment: str) -> bool:
        """Return whether the plain source text contains ``fragment`` case-insensitively."""
        if not fragment:
            return False
        return fragment.lower() in self.source_text_lower()

    def source_xml_bytes(self) -> bytes:
        """Return corrected source XML bytes for byte-oriented ingest adapters."""
        if self.source_bytes is not None:
            return self.source_bytes
        if self._source_xml_bytes_cache is None:
            self._source_xml_bytes_cache = etree.tostring(self.muutos_tree, encoding="utf-8")
        return self._source_xml_bytes_cache

    def title(self) -> str:
        """Return the source title through the source-model adapter."""
        return self.metadata_surface().source_title

    def issue_date(self) -> dt.date | None:
        """Return the source issue date through the source-model adapter."""
        return self.metadata_surface().source_issue_date

    def effective_date(self) -> dt.date | None:
        """Return the source amendment effective date through the source-model adapter."""
        return self.metadata_surface().effective_date

    def effective_date_with_step(self) -> tuple[dt.date | None, str]:
        """Return source amendment effective date and derivation step."""
        surface = self.metadata_surface()
        return surface.effective_date, surface.effective_date_step

    def effective_date_authority(self) -> FixedEntryIntoForceAuthority | None:
        """Return the parser-owned source authority for a qualified fixed date."""

        qualification = self.metadata_surface().effective_date_qualification
        return qualification.authority if qualification is not None else None

    def effective_date_qualification(self) -> FixedEntryIntoForceQualification | None:
        """Return the total typed qualification account for source commencement."""

        return self.metadata_surface().effective_date_qualification

    def cross_act_commencement_change(
        self,
    ) -> CrossActCommencementChange | None:
        """Return an exact foreign-effect commencement change, when qualified."""

        qualification = self.metadata_surface().effective_date_qualification
        if qualification is None:
            return None
        return qualification.cross_act_commencement_change

    def expiry_date(self) -> dt.date | None:
        """Return the source amendment expiry date through the source-model adapter."""
        return self.metadata_surface().expiry_date

    def separate_commencement_law_witness(self) -> "SeparateCommencementLawWitness | None":
        """Return the separate-law commencement witness through the source-model adapter."""
        from lawvm.finland.metadata import separate_commencement_law_witness

        return separate_commencement_law_witness(self.source_ref)

    def metadata_surface(self) -> SourceMetadataSurface:
        """Return cached source metadata facts used by compile and temporal phases."""
        # Rule id: perf.fi.source_model.metadata_surface_digest_cache.v1.  A
        # seeded model must reverify its seed against its own XML and therefore
        # never consumes this detached cache.  Unseeded surfaces depend only on
        # the exact operation bytes and source reference; the cached carrier is
        # immutable and contains no XML root.
        metadata_cache_key: _SourceMetadataSurfaceCacheKey | None = None
        if self.metadata_seed is None and self.source_digest is not None:
            metadata_cache_key = _SourceMetadataSurfaceCacheKey(
                source_ref=self.source_ref,
                source_sha256=self.source_digest.digest,
            )
            cached_surface = _source_metadata_surface_cache.get(metadata_cache_key)
            if cached_surface is not None:
                _source_metadata_surface_cache.move_to_end(metadata_cache_key)
                self._metadata_surface_cache = cached_surface
                return cached_surface
        if self._metadata_surface_cache is None:
            from lawvm.finland.frontend_compile import _tree_title
            from lawvm.finland.metadata import (
                _amendment_effective_date_with_step,
                _amendment_expiry_date,
                _statute_issue_date,
            )

            seed = self.metadata_seed
            if seed is None:
                source_issue_date = _statute_issue_date(self.muutos_tree)
                effective_date_qualification = (
                    qualify_entry_into_force_authority_with_cross_source_trigger(
                        self.muutos_tree,
                        source_ref=self.source_ref,
                        source_bytes=self.source_bytes,
                    )
                )
                if (
                    effective_date_qualification.qualification_status
                    is FixedEntryIntoForceQualificationStatus.QUALIFIED
                ):
                    effective_date_authority = (
                        effective_date_qualification.authority
                    )
                    cross_source_trigger = (
                        effective_date_qualification
                        .cross_source_commencement_trigger
                    )
                    if effective_date_authority is not None:
                        effective_date = effective_date_authority.effective_date
                        effective_step = FI_TYPED_ENTRY_INTO_FORCE_STEP
                    elif cross_source_trigger is not None:
                        effective_date = cross_source_trigger.effective_date
                        effective_step = FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP
                    else:
                        raise ValueError(
                            "qualified effective-date result lost authority"
                        )
                elif (
                    effective_date_qualification.qualification_status
                    is FixedEntryIntoForceQualificationStatus.UNRESOLVED
                ):
                    effective_date = None
                    effective_step = FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP
                else:
                    effective_date, effective_step = _amendment_effective_date_with_step(
                        self.muutos_tree,
                        precomputed_issue_date=source_issue_date,
                    )
                source_title = _tree_title(self.muutos_tree)
            else:
                actual_issue_date = _statute_issue_date(self.muutos_tree)
                actual_title = _tree_title(self.muutos_tree)
                rederived = (
                    qualify_entry_into_force_authority_with_cross_source_trigger(
                        self.muutos_tree,
                        source_ref=self.source_ref,
                        source_bytes=self.source_bytes,
                    )
                )
                effective_date_qualification = seed.effective_date_qualification
                if effective_date_qualification is not None:
                    if rederived != effective_date_qualification:
                        raise EffectiveDateAuthoritySourceBindingError(
                            "typed effective-date qualification disagrees with acquired source"
                        )
                elif (
                    rederived.qualification_status
                    is not FixedEntryIntoForceQualificationStatus.ABSENT
                ):
                    raise EffectiveDateAuthoritySourceBindingError(
                        "source-present entry-into-force qualification is missing from seed"
                    )
                if rederived.qualification_status is FixedEntryIntoForceQualificationStatus.QUALIFIED:
                    authority = rederived.authority
                    trigger = rederived.cross_source_commencement_trigger
                    if authority is not None:
                        actual_effective_date = authority.effective_date
                        actual_effective_step = FI_TYPED_ENTRY_INTO_FORCE_STEP
                    elif trigger is not None:
                        actual_effective_date = trigger.effective_date
                        actual_effective_step = (
                            FI_TYPED_CROSS_SOURCE_COMMENCEMENT_STEP
                        )
                    else:
                        raise ValueError(
                            "qualified effective-date result lost authority"
                        )
                elif rederived.qualification_status is FixedEntryIntoForceQualificationStatus.UNRESOLVED:
                    actual_effective_date = None
                    actual_effective_step = FI_TYPED_ENTRY_INTO_FORCE_UNRESOLVED_STEP
                else:
                    actual_effective_date, actual_effective_step = (
                        _amendment_effective_date_with_step(
                            self.muutos_tree,
                            precomputed_issue_date=actual_issue_date,
                        )
                    )
                if (
                    seed.source_issue_date != actual_issue_date
                    or seed.source_title != actual_title
                    or seed.effective_date != actual_effective_date
                    or seed.effective_date_step != actual_effective_step
                ):
                    raise EffectiveDateAuthoritySourceBindingError(
                        "seeded source metadata disagrees with acquired XML facts"
                    )
                effective_date = actual_effective_date
                effective_step = actual_effective_step
                source_issue_date = actual_issue_date
                source_title = actual_title
            self._metadata_surface_cache = SourceMetadataSurface(
                source_issue_date=source_issue_date,
                source_title=source_title,
                effective_date=effective_date,
                effective_date_step=effective_step,
                expiry_date=_amendment_expiry_date(
                    self.muutos_tree,
                    raw_text=self.source_text(),
                ),
                source_language_witness=source_expression_language_witness(
                    self.muutos_tree,
                ),
                effective_date_qualification=effective_date_qualification,
            )
            if metadata_cache_key is not None:
                _source_metadata_surface_cache[metadata_cache_key] = (
                    self._metadata_surface_cache
                )
                _source_metadata_surface_cache.move_to_end(metadata_cache_key)
                while (
                    len(_source_metadata_surface_cache)
                    > _SOURCE_METADATA_SURFACE_CACHE_MAX
                ):
                    _source_metadata_surface_cache.popitem(last=False)
        return self._metadata_surface_cache

    def amendment_tree_metadata(
        self,
        amendment_id: str,
    ) -> "_AmendmentTreeMetadata":
        """Return cached frontend metadata derived from this amendment source."""
        if amendment_id not in self._amendment_metadata_cache:
            from lawvm.finland.frontend_compile import _AmendmentTreeMetadata
            from lawvm.finland.metadata import (
                _temporary_provision_expiry_overrides,
                _temporary_section_expiry_overrides,
            )

            surface = self.metadata_surface()
            raw_text = self.source_text()
            self._amendment_metadata_cache[amendment_id] = _AmendmentTreeMetadata(
                source_issue_date=surface.source_issue_date,
                source_title=surface.source_title,
                effective_date=surface.effective_date,
                expiry_date=surface.expiry_date,
                provision_expiry_overrides=_temporary_provision_expiry_overrides(
                    self.muutos_tree,
                    amendment_id,
                    raw_text=raw_text,
                ),
                section_expiry_overrides=_temporary_section_expiry_overrides(
                    self.muutos_tree,
                    amendment_id,
                    raw_text=raw_text,
                ),
                source_language_witness=surface.source_language_witness,
            )
        return self._amendment_metadata_cache[amendment_id]

    def commencement_expiry_override(
        self,
        source_statute_id: str,
        *,
        section_expiry_overrides: "tuple[TemporarySectionExpiryOverride, ...] | None" = None,
    ) -> "CommencementExpiryOverride | None":
        """Return commencement-clause expiry override metadata."""
        from lawvm.finland.metadata import _commencement_expiry_override

        return _commencement_expiry_override(
            self.muutos_tree,
            source_statute_id,
            section_expiry_overrides=section_expiry_overrides,
        )

    def scoped_commencement_effective_overrides(
        self,
        source_statute_id: str,
    ) -> "ScopedCommencementOverrides":
        """Return every scoped-commencement sentence, honoured or refused."""
        from lawvm.finland.metadata import (
            ScopedCommencementOverrides,
            ScopedCommencementRefusal,
            _commencement_addresses_overlap,
            _has_marked_scoped_commencement_verb,
            _scoped_commencement_effective_overrides,
        )

        cached = self._scoped_commencement_cache
        if cached is not None and cached[0] == source_statute_id:
            return cached[1]
        reading = _scoped_commencement_effective_overrides(self.muutos_tree, source_statute_id)
        unit = reading.source_unit
        if self.payload_tree is not None and unit is not None and unit.payload_section is not None:
            reading = ScopedCommencementOverrides(refusals=(ScopedCommencementRefusal(
                "scoped_commencement_payload_boundary_unproved", unit.text[:400],
            ),))
        newly_routed_exact = tuple(
            row for row in reading.exact_addresses
            if not _has_marked_scoped_commencement_verb(row.source_clause.casefold())
        )
        if newly_routed_exact and not reading.refusals:
            ordinary_date = self.effective_date()
            effect_targets = tuple(
                replace(row, path=tuple(part for part in row.path if part[0] != "part"))
                for row in self.fi_effect_target_addresses() if row.path[-1][0] != "part"
            )
            whole_sections = tuple(
                row for row in effect_targets
                if row.special is None and row.path[-1][0] == "section"
            )
            descendants = tuple(row for row in effect_targets if row not in whole_sections)
            unsplit = tuple(
                ScopedCommencementRefusal(
                    "scoped_commencement_payload_boundary_unproved",
                    exact.source_clause,
                )
                for exact in newly_routed_exact
                if exact.effective_date != ordinary_date and any(
                    (address.special is not None or address.path[-1][0] != "section")
                    and any(_commencement_addresses_overlap(parent, address) for parent in whole_sections)
                    and not any(
                        (address.special is None or child.special is address.special)
                        and child.path[-1][0] != "chapter"
                        and _commencement_addresses_overlap(child, address)
                        for child in descendants
                    )
                    for address in exact.addresses
                )
            )
            if unsplit:
                reading = replace(reading, refusals=unsplit)
        self._scoped_commencement_cache = (source_statute_id, reading)
        return reading

    def chapter_commencement_effective_overrides(
        self,
        source_statute_id: str,
    ) -> tuple[tuple[str, frozenset[str], dt.date], ...]:
        """Return chapter-scoped commencement effective override metadata."""
        from lawvm.finland.metadata import _chapter_commencement_effective_overrides

        return _chapter_commencement_effective_overrides(self.muutos_tree, source_statute_id)

    def section_subsection_application_commencement_effective_override(
        self,
        source_statute_id: str,
    ) -> tuple[str, tuple[LegalAddress, ...], dt.date] | None:
        """Return subsection-scoped application-start effective override metadata."""
        from lawvm.finland.metadata import _section_subsection_application_commencement_effective_override

        return _section_subsection_application_commencement_effective_override(
            self.muutos_tree,
            source_statute_id,
        )

    def operative_body_repeal_candidate(self) -> str:
        """Return body-prose repeal text when no structured operative body exists."""
        from lawvm.finland.metadata import get_operative_body_repeal_candidate

        if self._operative_body_repeal_candidate_cache is None:
            self._operative_body_repeal_candidate_cache = get_operative_body_repeal_candidate(
                self.source_xml_bytes()
            )
        return self._operative_body_repeal_candidate_cache

    def extract_vts_cross_statute_repeals(
        self,
        *,
        parent_id: str,
        parent_title: str,
        strict_profile: "StrictProfile | None",
        skipped_targets_out: list["VtsSkippedTarget"] | None = None,
    ) -> list["AmendmentOp"] | None:
        """Extract cross-statute VTS repeals through the source-model byte adapter.

        Conservation (Filter conservation audit): this adapter is the in-set production consumer of
        the :class:`VtsRepealPartition`. It builds the partition, READS its
        ``skipped_targets`` rejected lane and drains it into ``skipped_targets_out``
        (the replay ledger sink), and returns the accepted ops — mirroring the
        ``parent_id``/op-keyword gate the free-function wrappers apply.
        """
        from lawvm.finland.vts import extract_voimaantulo_repeals_partition

        if not parent_id:
            return None
        partition = extract_voimaantulo_repeals_partition(
            self.source_xml_bytes(),
            parent_id,
            parent_title=parent_title,
        )
        if skipped_targets_out is not None:
            skipped_targets_out.extend(partition.skipped_targets)
        return list(partition.accepted())

    def extract_vts_repeals(
        self,
        *,
        extract_vts_repeals: Callable[..., list["AmendmentOp"] | None],
        johto: str,
        parent_id: str,
        parent_title: str,
        strict_profile: "StrictProfile | None",
        skipped_targets_out: list["VtsSkippedTarget"] | None = None,
    ) -> list["AmendmentOp"] | None:
        """Extract VTS repeals through the source-model byte adapter.

        The ``extract_vts_repeals`` callable (default
        ``extract_vts_repeals_fallback``) owns the johto op-keyword gate; it
        drains the :class:`VtsRepealPartition` rejected lane into
        ``skipped_targets_out`` internally, so the dropped targets still reach the
        production replay ledger.
        """
        return extract_vts_repeals(
            johto,
            self.source_xml_bytes(),
            parent_id,
            parent_title,
            strict_profile,
            skipped_targets_out=skipped_targets_out,
        )

    def normalize_and_compile_ops(
        self,
        *,
        compile_ops: Callable[..., "PhaseResult[list[AmendmentOp]]"],
        johto: str,
        master: "ReplayState",
        base_ir: IRNode | None,
        amendment_id: str,
        source_title: str,
        used_preamble_body_fallback: bool,
        parent_id: str,
        strict_profile: "StrictProfile | None",
        parse_result: object | None,
        regex_recognition_coverage_out: list["RegexRecognitionCoverage"] | None,
        amendment_metadata: "_AmendmentTreeMetadata | None",
        legal_operation_product_out: "list[_LegalOperationProduct] | None" = None,
    ) -> "PhaseResult[list[AmendmentOp]]":
        """Run frontend normalization with XML access owned by the source model."""
        from lawvm.finland.constraints import muutos_node_lookup_cache_scope

        with muutos_node_lookup_cache_scope():
            if legal_operation_product_out is None:
                return compile_ops(
                    johto=johto,
                    muutos_tree=self.muutos_tree,
                    master=master,
                    base_ir=base_ir,
                    amendment_id=amendment_id,
                    source_title=source_title,
                    used_preamble_body_fallback=used_preamble_body_fallback,
                    parent_id=parent_id,
                    strict_profile=strict_profile,
                    parse_result=parse_result,
                    regex_recognition_coverage_out=regex_recognition_coverage_out,
                    amendment_metadata=amendment_metadata,
                    source_model=self,
                )
            return compile_ops(
                johto=johto,
                # The canonical FI compiler receives the operation/metadata
                # witness, never the compatibility FI-document/SV-body
                # projection. Paired payload access is owned by this source
                # model and is consumed through its typed lookup methods.
                muutos_tree=self.muutos_tree,
                master=master,
                base_ir=base_ir,
                amendment_id=amendment_id,
                source_title=source_title,
                used_preamble_body_fallback=used_preamble_body_fallback,
                parent_id=parent_id,
                strict_profile=strict_profile,
                parse_result=parse_result,
                regex_recognition_coverage_out=regex_recognition_coverage_out,
                amendment_metadata=amendment_metadata,
                legal_operation_product_out=legal_operation_product_out,
                source_model=self,
            )

    def enrich_ops_from_amendment_tree(
        self,
        *,
        enrich_ops: Callable[..., list["AmendmentOp"]],
        ops: list["AmendmentOp"],
        amendment_id: str,
        master: "ReplayState | None" = None,
        johto: str = "",
        base_ir: IRNode | None = None,
        parent_id: str = "",
        metadata: "_AmendmentTreeMetadata | None" = None,
    ) -> list["AmendmentOp"]:
        """Stamp source metadata onto ops with XML access owned by the model."""
        return enrich_ops(
            ops,
            amendment_id,
            # Keep operation metadata and legal-effect enrichment on the
            # Finnish source tree. A hybrid document is a projection/debug
            # adapter, not a semantic compiler input.
            self.muutos_tree,
            master,
            johto,
            base_ir=base_ir,
            parent_id=parent_id,
            metadata=metadata or self.amendment_tree_metadata(amendment_id),
        )

    def enrich_amendment_ops(
        self,
        *,
        ops: list["AmendmentOp"],
        amendment_id: str,
        master: "ReplayState | None" = None,
        johto: str = "",
        base_ir: IRNode | None = None,
        parent_id: str = "",
        metadata: "_AmendmentTreeMetadata | None" = None,
    ) -> list["AmendmentOp"]:
        """Stamp source metadata onto ops using the default Finland enricher."""
        from lawvm.finland.frontend_compile import _enrich_ops_from_amendment_tree

        return self.enrich_ops_from_amendment_tree(
            enrich_ops=_enrich_ops_from_amendment_tree,
            ops=ops,
            amendment_id=amendment_id,
            master=master,
            johto=johto,
            base_ir=base_ir,
            parent_id=parent_id,
            metadata=metadata,
        )

    def has_uncovered_recovery_content_ops(self, ops: list["AmendmentOp"]) -> bool:
        """Whether section/chapter body recovery is content-authorized."""
        from lawvm.finland.ops import OpType

        if any(
            op.op_type in (OpType.REPLACE, OpType.INSERT)
            and op.target_selector.major_kind() == "section"
            and op.target_selector.special_raw is None
            for op in ops
        ):
            return True
        if any(
            op.op_type in (OpType.REPLACE, OpType.INSERT)
            and op.target_selector.major_kind() == "chapter"
            for op in ops
        ):
            return True
        return bool(
            # lawvm-regex: prefilter content-authorization boolean gate for body recovery; op-bearing branches above use typed op.op_type/target_unit_kind, this only answers "is recovery content-authorized?"
            re.search(
                r"\bmuutetaan\b|\blisätään\b",
                self.preamble_text(),
                re.IGNORECASE,
            )
        )

    def build_uncovered_recovery_context(
        self,
        *,
        ops: list["AmendmentOp"],
        new_chapter_labels: set[str] | None,
    ) -> "UncoveredRecoveryContext":
        """Build uncovered-recovery context through the source-model adapter."""
        from lawvm.finland.uncovered_recovery_context import build_uncovered_recovery_context

        return build_uncovered_recovery_context(
            preamble_text=self.preamble_text(),
            ops=ops,
            new_chapter_labels=new_chapter_labels,
        )

    def source_body_scope_for_section_target(
        self,
        target_norm: str,
    ) -> tuple[str | None, str | None] | None:
        """Return the unique observed source-body scope for a section."""
        return self.body_section_scope(target_norm)

    def source_body_chapter_for_scoped_section_target(
        self,
        *,
        target_norm: str,
        target_chapter: str,
        target_part: str | None,
    ) -> str | None:
        """Return source-body chapter for a uniquely scoped section target."""
        lookup = self.body_section_lookup(
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        unit = lookup.unique_unit
        if unit is None:
            return None
        return unit.chapter_label or None

    def retarget_duplicate_body_section_scope_from_close_live_siblings(
        self,
        *,
        section_norm: str,
        body_chapter: str,
        body_part: str | None,
        master: "ReplayState",
    ) -> tuple[str | None, str] | None:
        """Retarget duplicate body scope through the source-model adapter."""
        from lawvm.finland.scope import retarget_duplicate_body_section_scope_from_close_live_siblings

        return retarget_duplicate_body_section_scope_from_close_live_siblings(
            inventory=self.observed_body_inventory(),
            section_norm=section_norm,
            body_chapter=body_chapter,
            body_part=body_part,
            master=master,
        )

    def retarget_heading_insert_body_chapter_from_close_live_sibling(
        self,
        *,
        section_norm: str,
        body_chapter: str,
        master: "ReplayState",
    ) -> str:
        """Retarget heading-only body chapter through the source-model adapter."""
        from lawvm.finland.scope import retarget_heading_insert_body_chapter_from_close_live_sibling

        return retarget_heading_insert_body_chapter_from_close_live_sibling(
            inventory=self.observed_body_inventory(),
            section_norm=section_norm,
            body_chapter=body_chapter,
            master=master,
        )

    def resolve_group_surface_scope(
        self,
        *,
        target_unit_kind: TargetUnitKind,
        target_norm: str,
        target_chapter: str | None,
        target_part: str | None,
        group_ops: Iterable["AmendmentOp"],
    ) -> tuple[str | None, str | None]:
        """Return source-facing group surface scope through the source model."""
        from lawvm.finland.lowering_scope_recovery import resolve_group_surface_scope

        return resolve_group_surface_scope(
            source_model=self,
            target_unit_kind=target_unit_kind,
            target_norm=target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
            group_ops=group_ops,
        )

    def has_proved_unscoped_payload_scope_reconciliation(
        self,
        target_norm: str,
        *,
        target_chapter: str | None = None,
        target_part: str | None = None,
    ) -> bool:
        """Return whether a typed FI scope can select a root payload leaf.

        The source-facing scope resolver normally follows the observed payload
        wrapper.  A paired expression may instead publish one uniquely
        labelled section at the body root while the Finnish ClauseAST places
        that section under an explicit chapter/part.  Only the payload-binding
        validator may bridge that distinction; this helper exposes that proof
        to scope recovery without re-scanning XML or treating a root-level
        lookup as authority.
        """
        if self.payload_tree is None or not (target_chapter or target_part):
            return False
        binding = self.payload_realization_binding(
            "section",
            target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        return (
            binding.binding_status is PayloadRealizationBindingStatus.PROVED
            and FI_PAYLOAD_BINDING_UNSCOPED_SCOPE_RULE_ID in binding.proof_refs
            and all(
                kind not in {"chapter", "part"}
                for kind, _label in binding.payload_source_address.path
            )
        )
