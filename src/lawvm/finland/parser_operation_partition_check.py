"""Independent checks for parser-owned Finnish operation partition inputs.

Retained operations come from the existing first lowering owner. These checks
neither parse nor lower ClauseAST again and grant no replay authority.
"""

import hashlib
from copy import copy
from dataclasses import dataclass, field, replace
from enum import Enum
from functools import cache
from typing import TYPE_CHECKING, ClassVar, cast, final

from lawvm.core.clause_ast import ClauseAstLoweringDiagnostic
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationOccurrenceDerivation,
    OperationSource,
    TargetVersionDependency,
)
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.semantic_types import FacetKind, StructuralAction, StructureKind
from lawvm.core.source_read_result import SourceReadResult
from lawvm.core.statute_validity import expires_on_from_valid_until
from lawvm.core.target_selector import TargetSelector
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_address_projection,
    closed_legal_operation_projection,
)
from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    IRStateSnapshotError,
)
from lawvm.finland.execution_subject_adapter import fi_composite_operation_projection
from lawvm.finland.frontend_compile import (
    _AmendmentTreeMetadata,
    _LegalOperationProduct,
    _amendment_op_value_root,
    _canonical_target_version_statute_id,
    _preserve_explicit_heading_replace,
    _source_anchor_from_parse_witness,
    explicit_payload_fixed_term_expiry_date_from_source,
)
from lawvm.finland.helpers import _norm_num_token, canonical_fi_clause_label
from lawvm.finland.amendment_payload_lookup import (
    INLINE_ATTACHMENT_PAYLOAD_RULE_ID,
    InlineAttachmentPayloadBinding,
    observe_inline_attachment_payloads,
)
from lawvm.finland.op_provenance import (
    ConfidenceTier,
    RecognitionCoverage,
    RecognizerId,
    Recovered,
    RecoverySurface,
)
from lawvm.finland.source_language import (
    FI_ITEM_SCOPED_TARGET_VERSION_DEPENDENCY_RULE_ID,
    FI_TARGET_VERSION_BINDING_RULE_ID,
    TargetVersionConstruction,
    TargetVersionLanguage,
)
from lawvm.finland.johtolause import ClauseParseResult
from lawvm.finland.johtolause.api import ClauseParserEvidenceTape, prepare_clause_parser_evidence
from lawvm.finland.johtolause.lexer import tokenize
from lawvm.finland.johtolause.scan import (
    extract_target_version_bindings,
    target_version_binding_names_section_heading,
)
from lawvm.finland.johtolause.surface_model import SurfaceTargetVersionBinding
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
    SourceExpressionOverflowCategory,
    SourceExpressionResidualKind,
    SourceExpressionResidualUnit,
    SourceExpressionUnit,
)
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
    SourceExpressionDenominatorDisagreement,
    check_source_expression_denominator,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionForm,
    SourceExpressionScopeKind,
)
from lawvm.finland.ops import (
    AmendmentOp,
    OpType,
    ScopeConfidence,
    ScopeResolutionConfidence,
    ScopeResolutionSource,
    TargetSelectorCodecV1,
    _lo_target_record,
)
from lawvm.finland.parser_denominator_eligibility import (
    EligibleExactWholeSectionReplace,
    ExactWholeSectionReplaceEligibilityUnavailable,
    FinlandExactWholeSectionReplaceEligibilityAccount,
    FinlandExactWholeSectionReplaceOutsideReason,
    FinlandExactWholeSectionReplaceUnavailableReason,
    OutsideExactWholeSectionReplaceFamily,
)
from lawvm.finland.parser_denominator_eligibility_check import (
    FinlandParserDenominatorEligibilityAgreement,
    FinlandParserDenominatorEligibilityResult,
    check_finland_parser_denominator_eligibility,
)
from lawvm.finland.parser_denominator_receiving import (
    FinlandParserDenominatorParseFacts,
    FinlandParserDenominatorEmittedAccountCheck,
    FinlandParserDenominatorReceived,
    FinlandParserDenominatorReceivingRelation,
    FinlandParserDenominatorSelectionFact,
)
from lawvm.finland.parser_denominator_receiving_check import (
    FinlandParserDenominatorReceivingAgreement,
    FinlandParserDenominatorReceivingResult,
    check_finland_parser_denominator_receiving,
    composed_clause_block_texts,
)
from lawvm.finland.metadata import FinlandEnactingBlockRole, FinlandOperativeClauseSelection
from lawvm.finland.parser_operation_partition import (
    ParserOperationExpressionCandidates,
    ParserOperationPartitionProposal,
)
from lawvm.finland.sibling_heading_handoff import (
    CheckedWithheldSiblingHeading,
    SiblingHeadingInstruction,
    SiblingHeadingOffer,
    check_sibling_heading_revision,
    checked_withheld_sibling_heading,
    retains_first_lowered_occurrence,
    same_act_sibling_headings,
    source_sibling_pair,
)
from lawvm.finland.process_frontend_normalization import (
    FrontendNormalizationCapture,
    FrontendNormalizationResult,
    ParserPartitionDescendantContext,
)
from lawvm.finland.scope import (
    BASE_UNIQUE_DESCENDANT_SCOPE_TAG,
    _master_has_section_in_chapter,
    _unique_base_live_descendant_scope,
    _unique_base_section_scope,
    base_live_descendant_scope_steps,
    checked_base_live_part_section_address,
)
from lawvm.finland.source_verb import SourceVerb
from lawvm.finland.statute import ReplayState

if TYPE_CHECKING:
    from lawvm.finland.checked_transition_history_ingress import FinlandParentSourcePlanSlot

_ORDINARY_OUTSIDE_PARTITION_REASONS = frozenset({
    FinlandExactWholeSectionReplaceOutsideReason.SCOPED_SECTION,
    FinlandExactWholeSectionReplaceOutsideReason.NUMERIC_INTERVAL,
})

# A mixed population has at least one eligible exact whole-section Replace.
# The remaining expressions are different construction families and stay on
# the incumbent ordinary stream; this does not authorize mutation or widen the
# all-Outside handoff above.
_MIXED_OUTSIDE_PARTITION_REASONS = frozenset({
    FinlandExactWholeSectionReplaceOutsideReason.ACTION_OUTSIDE_REPLACE,
    FinlandExactWholeSectionReplaceOutsideReason.FORM_OUTSIDE_SUFFIX_SECTION,
    FinlandExactWholeSectionReplaceOutsideReason.SECTION_SUBREFERENCE,
    FinlandExactWholeSectionReplaceOutsideReason.RENUMBER,
    FinlandExactWholeSectionReplaceOutsideReason.NON_PROFILE_CONTINUATION,
    FinlandExactWholeSectionReplaceOutsideReason.NON_SECTION_TARGET,
})

_OUTSIDE_FORWARD_SELECTION_UNAVAILABLE_REASONS = frozenset({
    FinlandExactWholeSectionReplaceUnavailableReason.SELECTION_WITHHELD,
    FinlandExactWholeSectionReplaceUnavailableReason.SELECTION_UNAVAILABLE,
})


def _outside_terminal_admits_ordinary_partition(
    terminal: object,
) -> FinlandExactWholeSectionReplaceOutsideReason | None:
    if type(terminal) is not OutsideExactWholeSectionReplaceFamily:
        return None
    if terminal.reason not in _ORDINARY_OUTSIDE_PARTITION_REASONS:
        return None
    return terminal.reason


def _mixed_outside_terminal_admits_ordinary_partition(
    terminal: object,
) -> FinlandExactWholeSectionReplaceOutsideReason | None:
    if type(terminal) is not OutsideExactWholeSectionReplaceFamily:
        return None
    if terminal.reason not in _MIXED_OUTSIDE_PARTITION_REASONS:
        return None
    return terminal.reason


def _selection_unavailable_admits_outside_forward(terminal: object) -> bool:
    """Neighbouring in-profile units without selected custody stay ordinary.

    Selection withheld/unavailable means the exact whole-section Replace family
    did not take custody. That is not selected-family exclusion and does not by
    itself invent mutation authority; Outside handoff still only forwards the
    incumbent ordinary stream.
    """
    return (
        type(terminal) is ExactWholeSectionReplaceEligibilityUnavailable
        and terminal.reason in _OUTSIDE_FORWARD_SELECTION_UNAVAILABLE_REASONS
    )


def _denominator_has_only_accounted_expression_overflow(
    denominator: SourceExpressionDenominatorAccount,
) -> frozenset[str] | None:
    """Return overflow digest roots when only EXPRESSIONS conservation overflow is present."""
    if not denominator.overflows:
        return None
    roots: list[str] = []
    for overflow in denominator.overflows:
        if overflow.category is not SourceExpressionOverflowCategory.EXPRESSIONS:
            return None
        roots.append(overflow.root)
    return frozenset(roots)


def _accounted_expression_overflow_terminal_admits_outside_forward(
    terminal: object,
    *,
    overflow_roots: frozenset[str],
) -> bool:
    return (
        type(terminal) is ExactWholeSectionReplaceEligibilityUnavailable
        and terminal.reason
        is FinlandExactWholeSectionReplaceUnavailableReason.EXPRESSION_OVERFLOW
        and terminal.source_unit_root in overflow_roots
    )


def _continuation_consumed_residual_admits_outside_forward(
    *,
    terminal: object,
    residual: SourceExpressionResidualUnit,
) -> bool:
    """Accounted sentinel-continuation residual beside Outside stays non-blocking.

    ``PARSER_RESIDUAL`` alone is too wide (e.g. otsikko surface residuals must
    still refuse). Only ``CONTINUATION_CONSUMED`` — sentinel span consumed
    without a surface node — may accompany Outside expressions on the
    non-authorizing ordinary forward path.
    """
    return (
        type(terminal) is ExactWholeSectionReplaceEligibilityUnavailable
        and terminal.reason
        is FinlandExactWholeSectionReplaceUnavailableReason.PARSER_RESIDUAL
        and residual.kind is SourceExpressionResidualKind.CONTINUATION_CONSUMED
    )


class OriginalLegalOperationCheckCode(Enum):
    PARSE_RESULT_TYPE = "parse_result_type"
    PRODUCT_TYPE = "product_type"
    PARSER_INPUT_TYPE = "parser_input_type"
    PARSER_INPUT_HASH_MISMATCH = "parser_input_hash_mismatch"
    DENOMINATOR_TYPE = "denominator_type"
    DENOMINATOR_HASH_MISMATCH = "denominator_hash_mismatch"
    DENOMINATOR_CHECK_FAILED = "denominator_check_failed"
    OPERATION_POPULATION_INVALID = "operation_population_invalid"
    OPERATION_VALUE_ROOTS_MISSING = "operation_value_roots_missing"
    OPERATION_VALUE_ROOT_MISMATCH = "operation_value_root_mismatch"
    OPERATION_VALUE_UNCOMMITTABLE = "operation_value_uncommittable"
    LOWERING_DIAGNOSTICS_INVALID = "lowering_diagnostics_invalid"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OriginalLegalOperationCheckFinding:
    code: OriginalLegalOperationCheckCode
    subject: str
    detail: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OriginalLegalOperationCheckAgreement:
    parse_result: ClauseParseResult
    product: _LegalOperationProduct
    denominator: SourceExpressionDenominatorAccount
    parser_input_hash: str
    denominator_account_root: str
    operation_value_roots: tuple[str, ...]
    operations: tuple[LegalOperation, ...]
    lowering_diagnostics: tuple[ClauseAstLoweringDiagnostic, ...]
    denominator_check: SourceExpressionDenominatorAgreement


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OriginalLegalOperationCheckDisagreement:
    findings: tuple[OriginalLegalOperationCheckFinding, ...]


type OriginalLegalOperationCheckResult = OriginalLegalOperationCheckAgreement | OriginalLegalOperationCheckDisagreement


def _operation_value_root(operation: LegalOperation) -> str:
    """Rebuild the captured value commitment without invoking its producer."""
    if type(operation) is not LegalOperation:
        raise TypeError("operation root requires exact LegalOperation")
    if operation.scope_confidence is None:
        projection = closed_legal_operation_projection(operation)
    else:
        projection = fi_composite_operation_projection(operation).projection
    derivation = operation.producer_occurrence_derivation
    if derivation is not None:
        if type(derivation) is not OperationOccurrenceDerivation:
            raise TypeError("original operation derivation must have its exact typed species")
        OperationOccurrenceDerivation(
            rule_id=derivation.rule_id,
            parent_effect_id=derivation.parent_effect_id,
            parent_action=derivation.parent_action,
            parent_target=derivation.parent_target,
        )
    return canonical_json_hash(
        {
            "domain": "lawvm.fi.original_legal_operation_value.v1",
            "operation": projection,
            "original_payload": (
                cast(JsonValue, operation.payload.to_jsonable_dict()) if operation.payload is not None else None
            ),
            "original_occurrence_derivation": (
                {
                    "rule_id": derivation.rule_id,
                    "parent_effect_id": derivation.parent_effect_id,
                    "parent_action": derivation.parent_action.value,
                    "parent_target": closed_address_projection(derivation.parent_target),
                }
                if derivation is not None else None
            ),
        }
    )


def check_original_legal_operation_product(
    *,
    parse_result: ClauseParseResult,
    product: _LegalOperationProduct,
) -> OriginalLegalOperationCheckResult:
    """Bind retained first-lowering operations to their exact parser input."""
    findings: list[OriginalLegalOperationCheckFinding] = []

    def reject(code: OriginalLegalOperationCheckCode, subject: str, detail: str) -> None:
        findings.append(OriginalLegalOperationCheckFinding(code=code, subject=subject, detail=detail))

    if type(parse_result) is not ClauseParseResult:
        reject(
            OriginalLegalOperationCheckCode.PARSE_RESULT_TYPE,
            "parse_result",
            "expected exact ClauseParseResult",
        )
        return OriginalLegalOperationCheckDisagreement(findings=tuple(findings))
    if type(product) is not _LegalOperationProduct:
        reject(
            OriginalLegalOperationCheckCode.PRODUCT_TYPE,
            "product",
            "expected exact retained _LegalOperationProduct",
        )
        return OriginalLegalOperationCheckDisagreement(findings=tuple(findings))
    if type(parse_result.parser_input_text) is not str:
        reject(
            OriginalLegalOperationCheckCode.PARSER_INPUT_TYPE,
            "parse_result.parser_input_text",
            "expected exact str",
        )
        return OriginalLegalOperationCheckDisagreement(findings=tuple(findings))
    parser_input_hash = hashlib.sha256(parse_result.parser_input_text.encode("utf-8")).hexdigest()
    if product.parser_input_hash != parser_input_hash:
        reject(
            OriginalLegalOperationCheckCode.PARSER_INPUT_HASH_MISMATCH,
            "product.parser_input_hash",
            "does not bind exact parser input text",
        )
    denominator = parse_result.source_expression_denominator
    denominator_check: SourceExpressionDenominatorAgreement | SourceExpressionDenominatorDisagreement | None = None
    if type(denominator) is not SourceExpressionDenominatorAccount:
        reject(
            OriginalLegalOperationCheckCode.DENOMINATOR_TYPE,
            "parse_result.source_expression_denominator",
            "maintained account is required",
        )
    else:
        if (
            denominator.source_hash != parser_input_hash
            or product.denominator_source_hash != denominator.source_hash
            or product.denominator_account_root != denominator.account_root
        ):
            reject(
                OriginalLegalOperationCheckCode.DENOMINATOR_HASH_MISMATCH,
                "product.denominator",
                "source hash/root do not bind exact parser input/account",
            )
        denominator_check = check_source_expression_denominator(
            denominator, parser_input_text=parse_result.parser_input_text
        )
        if type(denominator_check) is not SourceExpressionDenominatorAgreement:
            reject(
                OriginalLegalOperationCheckCode.DENOMINATOR_CHECK_FAILED,
                "parse_result.source_expression_denominator",
                "independent checker disagreed",
            )
    operations_valid = type(product.operations) is tuple and all(
        type(operation) is LegalOperation for operation in product.operations
    )
    if not operations_valid:
        reject(
            OriginalLegalOperationCheckCode.OPERATION_POPULATION_INVALID,
            "product.operations",
            "expected exact LegalOperation tuple",
        )
    diagnostics_valid = type(product.lowering_diagnostics) is tuple and all(
        type(diagnostic) is ClauseAstLoweringDiagnostic for diagnostic in product.lowering_diagnostics
    )
    if not diagnostics_valid:
        reject(
            OriginalLegalOperationCheckCode.LOWERING_DIAGNOSTICS_INVALID,
            "product.lowering_diagnostics",
            "expected exact typed diagnostics tuple",
        )
    roots_valid = (
        type(product.operation_value_roots) is tuple
        and operations_valid
        and len(product.operation_value_roots) == len(product.operations)
    )
    if not roots_valid:
        reject(
            OriginalLegalOperationCheckCode.OPERATION_VALUE_ROOTS_MISSING,
            "product.operation_value_roots",
            "one root is required per retained LO, multiplicity included",
        )
    else:
        try:
            rebuilt_roots = tuple(_operation_value_root(op) for op in product.operations)
        except (TypeError, ValueError) as error:
            reject(
                OriginalLegalOperationCheckCode.OPERATION_VALUE_UNCOMMITTABLE,
                "product.operations",
                f"canonical recomputation failed: {type(error).__name__}",
            )
        else:
            if rebuilt_roots != product.operation_value_roots:
                reject(
                    OriginalLegalOperationCheckCode.OPERATION_VALUE_ROOT_MISMATCH,
                    "product.operation_value_roots",
                    "retained LO/body changed after first lowering",
                )
    if findings:
        return OriginalLegalOperationCheckDisagreement(findings=tuple(findings))
    if (
        type(denominator) is not SourceExpressionDenominatorAccount
        or type(denominator_check) is not SourceExpressionDenominatorAgreement
        or type(product.operation_value_roots) is not tuple
    ):
        return OriginalLegalOperationCheckDisagreement(
            findings=(
                OriginalLegalOperationCheckFinding(
                    code=OriginalLegalOperationCheckCode.PRODUCT_TYPE,
                    subject="product",
                    detail="retained product lacks a checked denominator or value roots",
                ),
            )
        )
    return OriginalLegalOperationCheckAgreement(
        parse_result=parse_result,
        product=product,
        denominator=denominator,
        parser_input_hash=parser_input_hash,
        denominator_account_root=denominator.account_root,
        operation_value_roots=product.operation_value_roots,
        operations=product.operations,
        lowering_diagnostics=product.lowering_diagnostics,
        denominator_check=denominator_check,
    )


PARSER_OPERATION_PARTITION_RULE_ID = "fi.parser_operation_partition.v1"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParserOperationPartitionInputs:
    parse_result: ClauseParseResult
    normalization: FrontendNormalizationResult
    received_denominator: FinlandParserDenominatorReceived
    emitted_account_check: FinlandParserDenominatorEmittedAccountCheck
    receiving_relation: FinlandParserDenominatorReceivingRelation
    receiving_result: FinlandParserDenominatorReceivingResult
    eligibility_account: FinlandExactWholeSectionReplaceEligibilityAccount | None
    eligibility_result: FinlandParserDenominatorEligibilityResult | None
    raw_source_bytes: bytes
    source_revision: SourceWitnessRecord | None
    acquired_clause_text: str
    acquisition_raw_clause_text: str
    acquisition_preamble_text: str
    acquisition_selected_lane: str
    selection: FinlandParserDenominatorSelectionFact
    affecting_work_id: str
    affected_work_id: str
    metadata: _AmendmentTreeMetadata
    descendant_context: ParserPartitionDescendantContext | None = None
    normalization_capture: FrontendNormalizationCapture | None = None
    # Attempt custody only. The parser partition commits the source revision, not this envelope.
    consumed_staged_read: SourceReadResult | None = field(default=None, compare=False, repr=False)


class ParserOperationPartitionCheckCode(Enum):
    INPUT_BINDING = "input_binding"
    ORIGINAL_PRODUCT = "original_product"
    RECEIVING = "receiving"
    ELIGIBILITY = "eligibility"
    PROPOSAL_BINDING = "proposal_binding"
    CANDIDATE_JOIN = "candidate_join"
    POPULATION = "population"
    UNSUPPORTED_TERMINAL = "unsupported_terminal"
    UNSUPPORTED_EXPRESSION = "unsupported_expression"
    SOURCE_TARGET = "source_target"
    NORMALIZED_OPERATION = "normalized_operation"
    VALUE_UNCOMMITTABLE = "value_uncommittable"
    NORMALIZED_CAPTURE = "normalized_capture"
    INLINE_ATTACHMENT_PAYLOAD = "inline_attachment_payload"
    WITHHELD_ANNEX_CORRESPONDENCE = "withheld_annex_correspondence"
    WITHHELD_ANNEX_EFFECT = "withheld_annex_effect"
    SIBLING_HEADING_BINDING = "sibling_heading_binding"
    SIBLING_HEADING_ANCHOR = "sibling_heading_anchor"
    SIBLING_HEADING_PAYLOAD = "sibling_heading_payload"
    WITHHELD_SIBLING_HEADING = "withheld_sibling_heading"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParserOperationPartitionCheckFinding:
    code: ParserOperationPartitionCheckCode
    subject: str
    detail: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParserOperationPartitionCheckEvidence:
    inputs: ParserOperationPartitionInputs
    proposal: ParserOperationPartitionProposal
    original_check: OriginalLegalOperationCheckResult
    receiving_check: FinlandParserDenominatorReceivingResult
    eligibility_check: FinlandParserDenominatorEligibilityResult | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParserOperationPartitionAgreement:
    evidence: ParserOperationPartitionCheckEvidence
    selected_operations: tuple[AmendmentOp, ...]
    ordinary_operations: tuple[AmendmentOp, ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParserOperationPartitionDisagreement:
    evidence: ParserOperationPartitionCheckEvidence
    findings: tuple[ParserOperationPartitionCheckFinding, ...]
    checked_withheld_annex_effects: tuple[InlineAttachmentPayloadBinding, ...] = ()
    checked_withheld_sibling_headings: tuple[CheckedWithheldSiblingHeading, ...] = ()
    sibling_heading_findings: tuple[ParserOperationPartitionCheckFinding, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParserOperationOutsideFamilyAgreement:
    """Complete outside-family evidence forwards the incumbent ordinary stream.

    This performs no per-unit operation exclusion and grants no mutation
    authority. Existing ordinary validators own the forwarded operations.
    """

    evidence: ParserOperationPartitionCheckEvidence
    original_operations: tuple[LegalOperation, ...]
    normalized_operations: tuple[AmendmentOp, ...]
    normalized_operation_value_roots: tuple[str, ...]
    checked_withheld_sibling_headings: tuple[CheckedWithheldSiblingHeading, ...] = ()
    sibling_heading_findings: tuple[ParserOperationPartitionCheckFinding, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.evidence) is not ParserOperationPartitionCheckEvidence:
            raise TypeError("outside-family result requires exact checked evidence")
        original = self.evidence.original_check
        if type(original) is not OriginalLegalOperationCheckAgreement:
            raise TypeError("outside-family result requires actual first-lowering custody")
        stage = self.evidence.inputs.normalization
        if (
            not _same_references(self.original_operations, original.operations)
            or not _same_references(self.normalized_operations, stage.ops)
            or self.normalized_operation_value_roots != stage.normalized_operation_value_roots
        ):
            raise ValueError("outside-family result lost actual captured populations")
        if (
            type(self.normalized_operation_value_roots) is not tuple
            or len(self.normalized_operation_value_roots) != len(self.normalized_operations)
            or any(
                type(root) is not str or len(root) != 71 or not root.startswith("sha256:")
                or any(character not in "0123456789abcdef" for character in root[7:])
                for root in self.normalized_operation_value_roots
            )
        ):
            raise ValueError("outside-family result requires one exact normalized root per occurrence")


type ParserOperationPartitionResult = (
    ParserOperationPartitionAgreement | ParserOperationOutsideFamilyAgreement | ParserOperationPartitionDisagreement
)


def _claims_base_descendant_scope(operation: AmendmentOp) -> bool:
    lo = operation.lo
    return (
        BASE_UNIQUE_DESCENDANT_SCOPE_TAG in operation.scope_provenance_tags
        or (
            operation.scope_confidence is not None
            and operation.scope_confidence.tag == BASE_UNIQUE_DESCENDANT_SCOPE_TAG
        )
        or (
            type(lo) is LegalOperation
            and (
                BASE_UNIQUE_DESCENDANT_SCOPE_TAG in lo.provenance_tags
                or (
                    type(lo.scope_confidence) is ScopeConfidence
                    and lo.scope_confidence.tag == BASE_UNIQUE_DESCENDANT_SCOPE_TAG
                )
            )
        )
    )


def recheck_parser_operation_partition(
    evidence: ParserOperationPartitionCheckEvidence,
    *,
    base_state: ImmutableIRStateSnapshot,
    input_state: ImmutableIRStateSnapshot,
    input_revision: int,
    source_slot: FinlandParentSourcePlanSlot | None = None,
    producer_capture: FrontendNormalizationCapture | None = None,
) -> ParserOperationPartitionResult | None:
    """Reconstruct using caller-held state and, when needed, producer custody."""
    inputs = evidence.inputs
    context = inputs.descendant_context
    if context is not None:
        if type(context) is not ParserPartitionDescendantContext or context.live_revision != input_revision:
            return None
        try:
            base = ImmutableIRStateSnapshot(exclusively_owned_root=context.base_ir)
            live = (
                base if context.live_ir is context.base_ir
                else ImmutableIRStateSnapshot(exclusively_owned_root=context.live_ir)
            )
            if not base.same_canonical_tree(base_state) or not live.same_canonical_tree(input_state):
                return None
        except (TypeError, IRStateSnapshotError):
            return None
    if type(producer_capture) is FrontendNormalizationCapture and (
        source_slot is None
        or producer_capture.source_slot is not source_slot
        or source_slot.source_work_id != inputs.affecting_work_id
        or source_slot.source_parent_id != inputs.affected_work_id
    ):
        producer_capture = None
    return check_parser_operation_partition(
        inputs=inputs, proposal=evidence.proposal, producer_capture=producer_capture,
    )


def _same_references[T](left: tuple[T, ...], right: tuple[T, ...]) -> bool:
    return (
        type(left) is tuple
        and type(right) is tuple
        and len(left) == len(right)
        and all(a is b for a, b in zip(left, right, strict=True))
    )


def _partition_witness_matches(
    operation: LegalOperation,
    expression: SourceExpressionUnit,
) -> bool:
    witness = operation.parse_witness
    return (
        type(witness) is ParseWitness
        and witness.rule_id == expression.draft.witness_rule_id
        and witness.source_span == expression.draft.span
    )


def _has_annex_target(operation: LegalOperation) -> bool:
    return any(kind == StructureKind.APPENDIX.value for kind, _ in operation.target.path)


def _instruction_excerpt(instruction: LegalOperation | None, parser_evidence: ClauseParserEvidenceTape) -> str:
    witness = instruction.parse_witness if instruction is not None else None
    if witness is None or witness.source_span is None:
        return ""
    start, end = witness.source_span
    return " ".join(token.text for token in parser_evidence.parser_tokens[start:end])[:400]


def _complete_all_outside_population(
    *,
    denominator: SourceExpressionDenominatorAccount,
    receiving: FinlandParserDenominatorReceivingAgreement,
    eligibility: FinlandParserDenominatorEligibilityAgreement,
    inputs: ParserOperationPartitionInputs,
) -> bool:
    """Classify the whole source only from freshly checked complete accounts."""
    account = eligibility.account
    return (
        denominator.unit_count > 0
        and denominator.expression_count + denominator.residual_count == denominator.unit_count
        and not denominator.overflows
        and account.denominator_account_root == denominator.account_root
        and account.receiving_relation_root == receiving.relation_root
        and account.selection_disposition is receiving.selection_disposition
        and account.affecting_work_id == inputs.affecting_work_id
        and account.affected_work_id == inputs.affected_work_id
        and eligibility.account_root == account.account_root
        and eligibility.denominator_unit_count == denominator.unit_count
        and account.denominator_unit_count == denominator.unit_count
        and account.outside_count == denominator.unit_count
        and account.eligible_count == account.unavailable_count == account.contradicted_count == account.invalid_count == 0
        and account.subject_count == 0
        and not account.source_action_overflows
        and type(account.terminals) is tuple
        and all(type(terminal) is OutsideExactWholeSectionReplaceFamily for terminal in account.terminals)
        and sum(terminal.unit_count for terminal in account.terminals) == denominator.unit_count
    )


def eligibility_population_forwards_to_outside_ordinary(
    *,
    denominator: SourceExpressionDenominatorAccount,
    eligibility_account: FinlandExactWholeSectionReplaceEligibilityAccount,
) -> bool:
    """Say whether no selected-family custody exists for this population.

    This is the population-level predicate shared by the partition owner and
    the source-compilation influence projection. Complete Outside populations
    use `_complete_all_outside_population`; this path covers Outside units
    beside neighbouring selection-withheld / selection-unavailable in-profile
    expressions. Nothing is eligible or contradicted, so selected-family
    exclusion never took custody and the ordinary stream remains the incumbent
    owner. Residual terminals must themselves be Outside, or an accounted
    ``CONTINUATION_CONSUMED`` parser residual (sentinel without surface).
    Other parser-residual / overflow unavailability still refuses, and a
    contradicted, invalid or overflowing population never forwards here.
    """
    account = eligibility_account
    if (
        denominator.unit_count == 0
        or denominator.overflows
        or account.eligible_count > 0
        or account.subject_count > 0
        or account.contradicted_count > 0
        or account.invalid_count > 0
    ):
        return False
    terminals_by_root = {
        terminal.source_unit_root: terminal for terminal in account.terminals
    }
    for expression in denominator.expressions:
        terminal = terminals_by_root.get(expression.root)
        if type(terminal) is OutsideExactWholeSectionReplaceFamily:
            continue
        if _selection_unavailable_admits_outside_forward(terminal):
            continue
        return False
    for residual in denominator.residuals:
        terminal = terminals_by_root.get(residual.root)
        if type(terminal) is OutsideExactWholeSectionReplaceFamily:
            continue
        if _continuation_consumed_residual_admits_outside_forward(
            terminal=terminal,
            residual=residual,
        ):
            continue
        return False
    expression_roots = {expression.root for expression in denominator.expressions}
    residual_roots = {unit.root for unit in denominator.residuals}
    return not any(
        terminal.source_unit_root not in expression_roots
        and terminal.source_unit_root not in residual_roots
        for terminal in account.terminals
    )


def _outside_only_forward_without_selected_family(
    *,
    denominator: SourceExpressionDenominatorAccount,
    eligibility: FinlandParserDenominatorEligibilityAgreement,
    normalized: tuple[AmendmentOp, ...],
) -> bool:
    """Forward the incumbent ordinary stream when no selected-family custody exists."""

    _ = normalized  # Population-level forward; per-expression witness joins stay elsewhere.
    return eligibility_population_forwards_to_outside_ordinary(
        denominator=denominator,
        eligibility_account=eligibility.account,
    )


def eligibility_population_forwards_with_expression_overflow(
    *,
    denominator: SourceExpressionDenominatorAccount,
    eligibility_account: FinlandExactWholeSectionReplaceEligibilityAccount,
) -> bool:
    """Forward when Outside retained units sit beside conservation expression overflow.

    Bounded denominators may omit expression units into a streaming EXPRESSIONS
    overflow digest. That commitment is accounted as EXPRESSION_OVERFLOW on the
    eligibility account and must not block the non-authorizing Outside forward
    path when every retained expression/residual is already admissible and no
    selected-family custody exists.
    """
    overflow_roots = _denominator_has_only_accounted_expression_overflow(denominator)
    if overflow_roots is None:
        return False
    account = eligibility_account
    if (
        denominator.unit_count == 0
        or account.outside_count == 0
        or account.eligible_count > 0
        or account.subject_count > 0
        or account.contradicted_count > 0
        or account.invalid_count > 0
        or account.source_action_overflows
    ):
        return False
    terminals_by_root = {
        terminal.source_unit_root: terminal for terminal in account.terminals
    }
    for expression in denominator.expressions:
        terminal = terminals_by_root.get(expression.root)
        if type(terminal) is OutsideExactWholeSectionReplaceFamily:
            continue
        if _selection_unavailable_admits_outside_forward(terminal):
            continue
        return False
    for residual in denominator.residuals:
        terminal = terminals_by_root.get(residual.root)
        if type(terminal) is OutsideExactWholeSectionReplaceFamily:
            continue
        if _continuation_consumed_residual_admits_outside_forward(
            terminal=terminal,
            residual=residual,
        ):
            continue
        return False
    expression_roots = {expression.root for expression in denominator.expressions}
    residual_roots = {unit.root for unit in denominator.residuals}
    for terminal in account.terminals:
        root = terminal.source_unit_root
        if root in overflow_roots:
            if not _accounted_expression_overflow_terminal_admits_outside_forward(
                terminal=terminal,
                overflow_roots=overflow_roots,
            ):
                return False
            continue
        if root not in expression_roots and root not in residual_roots:
            return False
    return True


def _outside_forward_with_accounted_expression_overflow(
    *,
    denominator: SourceExpressionDenominatorAccount,
    eligibility: FinlandParserDenominatorEligibilityAgreement,
    normalized: tuple[AmendmentOp, ...],
) -> bool:
    """Forward an Outside population with accounted expression overflow."""

    _ = normalized
    return eligibility_population_forwards_with_expression_overflow(
        denominator=denominator,
        eligibility_account=eligibility.account,
    )


def _partition_source(
    inputs: ParserOperationPartitionInputs,
    operation: LegalOperation,
    parser_evidence: ClauseParserEvidenceTape,
) -> OperationSource:
    """Reconstruct the existing source stamp from retained source evidence."""
    metadata = inputs.metadata
    amendment_id = inputs.affecting_work_id
    scoped_expiry = any(row.target_mid == amendment_id for row in metadata.provision_expiry_overrides) or any(
        row.target_mid == amendment_id for row in metadata.section_expiry_overrides
    )
    expires = (
        expires_on_from_valid_until(metadata.expiry_date).isoformat()
        if metadata.expiry_date is not None and not scoped_expiry
        else ""
    )
    target_kind, section = operation.target.path[-1]
    chapter = next((label for kind, label in operation.target.path if kind == "chapter"), None)
    for row in metadata.provision_expiry_overrides:
        if (
            row.target_mid == amendment_id
            and row.chapter is None
            and _norm_num_token(section) == row.section
            and row.subsection is None
            and row.special is None
        ):
            expires = expires_on_from_valid_until(row.expiry).isoformat()
    for row in metadata.section_expiry_overrides:
        if (
            row.target_mid == amendment_id
            and _norm_num_token(section) in {_norm_num_token(label) for label in row.labels}
            and (row.chapter is None or _norm_num_token(chapter or "") == _norm_num_token(row.chapter))
        ):
            expires = expires_on_from_valid_until(row.expiry).isoformat()
    if not expires and target_kind == "section":
        payload_expiry = explicit_payload_fixed_term_expiry_date_from_source(
            inputs.raw_source_bytes,
            section,
        )
        if payload_expiry is not None:
            expires = expires_on_from_valid_until(payload_expiry).isoformat()
    anchor = _source_anchor_from_parse_witness(
        source_artifact_id=amendment_id,
        source_bytes=inputs.raw_source_bytes,
        parse_witness=operation.parse_witness,
        parser_evidence=parser_evidence,
    )
    return OperationSource(
        statute_id=amendment_id,
        title=metadata.source_title,
        enacted=metadata.source_issue_date.isoformat() if metadata.source_issue_date is not None else "",
        effective=metadata.effective_date.isoformat() if metadata.effective_date is not None else "",
        expires=expires,
        raw_text=inputs.acquired_clause_text.strip(),
        source_anchor=anchor if anchor is not None else metadata.source_anchor,
    )


def _partition_conversion(
    inputs: ParserOperationPartitionInputs,
    before: LegalOperation,
    parser_evidence: ClauseParserEvidenceTape,
    original_index: int,
) -> AmendmentOp | None:
    if not before.target.path:
        return None
    converted = AmendmentOp.from_lo(replace(
        before, source=_partition_source(inputs, before, parser_evidence),
    ), original_index)
    if len(converted) != 1:
        return None
    (expected,) = converted
    lo = expected.lo
    if lo is None or lo.target != before.target:
        return None
    return replace(
        expected,
        source_statute=inputs.affecting_work_id,
        source_issue_date=inputs.metadata.source_issue_date,
        source_title=inputs.metadata.source_title,
        is_temporary=(lo.source is not None and bool(lo.source.expires)),
    )


_BASE_UNIQUE_SECTION_SCOPE_TAG = "chapter_scope_from_base_unique_section"
_CARRY_FORWARD_SCOPE_TAG = "chapter_scope_carry_forward"
_LETTER_SUFFIX_STEM_HOST_SCOPE_TAG = "chapter_scope_from_letter_suffix_stem_host"
_CITED_VERSION_SCOPE_TAG = "chapter_scope_from_cited_version_binding"
_CITED_VERSION_PART_ROOT_SCOPE_TAG = "chapter_scope_from_cited_version_part_root"
_CITED_VERSION_LIVE_UNIQUE_SCOPE_TAG = (
    "chapter_scope_from_live_unique_substantive_section"
)
_PART_CHAPTER_KINDS = frozenset({"part", "chapter"})
_NAMED_SCOPE_WITNESS_RULES = {
    _CARRY_FORWARD_SCOPE_TAG: frozenset(
        {"fi_letter_suffix_stem_host_chapter_scope"}
    ),
    _LETTER_SUFFIX_STEM_HOST_SCOPE_TAG: frozenset(
        {"fi.letter_suffix_descendant_scope_from_stem.v1"}
    ),
}


def _is_exact_scope_recovery_provenance(
    provenance: object,
    *,
    tag: str,
) -> bool:
    if type(provenance) is not Recovered:
        return False
    return (
        provenance.surface is RecoverySurface.SCOPE
        and provenance.recognizer_ids == frozenset({RecognizerId(tag)})
        and provenance.tier is ConfidenceTier.ANCHORED
        and provenance.coverage == RecognitionCoverage()
        and provenance.from_fallback_provenance is False
    )


def _address_with_scope_steps(
    original: LegalAddress, section_index: int, inserted_steps: tuple[tuple[str, str], ...],
) -> LegalAddress:
    return replace(
        original,
        path=(*original.path[:section_index], *inserted_steps, *original.path[section_index:]),
        ordinals=tuple(
            (index + len(inserted_steps) if index >= section_index else index, ordinal)
            for index, ordinal in original.ordinals
        ),
    )


def _has_part_chapter_scope(target: LegalAddress | None, selector: TargetSelector) -> bool:
    return (
        target is not None and any(kind in _PART_CHAPTER_KINDS for kind, _ in target.path)
    ) or any(
        step.kind in _PART_CHAPTER_KINDS for step in (*selector.scope.path, *selector.relative_path)
    )


def _is_unscoped_child_insert(operation: LegalOperation) -> bool:
    path = operation.target.path
    return (
        operation.action is StructuralAction.INSERT
        and len(path) > 1 and path[0][0] == "section"
        and not any(kind in _PART_CHAPTER_KINDS for kind, _ in path)
    )


def _admit_named_chapter_scope_enrichment(
    *,
    expected: AmendmentOp,
    expected_lo: LegalOperation,
    after: AmendmentOp,
    tag: str,
    source: ScopeResolutionSource,
    proven_scope: tuple[tuple[str, str], ...] | None = None,
    require_lo_scope_confidence: bool = True,
    require_op_scope: bool = True,
    require_lo_provenance_tag: bool = True,
    require_scope_provenance_tag: bool = True,
    scope_confidence: ScopeResolutionConfidence = (
        ScopeResolutionConfidence.INFERRED
    ),
) -> tuple[AmendmentOp, LegalOperation] | None:
    """Admit one exact named chapter-scope enrichment.

    The first lowering can know a section only by label.  The scope resolver
    may later add the unique immutable-base or carry-forward chapter for that
    section.  This admission checks the complete delta: one chapter segment
    inserted before the section, or scope steps supplied by the caller's
    base/live proof. The exact tag and typed witness remain required. Any other
    target, tag, confidence, or payload change remains a disagreement.
    """

    if type(after.lo) is not LegalOperation:
        return None
    after_lo = after.lo
    before_target = expected_lo.target
    before_path = before_target.path
    after_path = after_lo.target.path
    section_positions = tuple(
        index for index, (kind, _label) in enumerate(before_path) if kind == "section"
    )
    if len(section_positions) != 1:
        return None
    section_index = section_positions[0]
    if after_path[:section_index] != before_path[:section_index]:
        return None
    if proven_scope is not None:
        inserted_steps = proven_scope
    elif tag == BASE_UNIQUE_DESCENDANT_SCOPE_TAG:
        return None
    elif (
        len(after_path) == len(before_path) + 1
        and after_path[section_index][0] == "chapter"
        and bool(after_path[section_index][1])
        and after_path[section_index + 1 :] == before_path[section_index:]
    ):
        inserted_steps = after_path[section_index : section_index + 1]
    else:
        return None
    chapter = inserted_steps[-1][1]
    expected_lo_tags = (
        (
            *expected_lo.provenance_tags,
            tag,
        )
        if require_lo_provenance_tag
        else expected_lo.provenance_tags
    )
    if after_lo.provenance_tags != expected_lo_tags:
        return None
    expected_scope_tags = (
        (
            *expected.scope_provenance_tags,
            tag,
        )
        if require_scope_provenance_tag
        else expected.scope_provenance_tags
    )
    if after.scope_provenance_tags != expected_scope_tags:
        return None
    expected_scope = ScopeConfidence(
        tag=tag,
        source=source,
        confidence=scope_confidence,
        resolved_chapter=chapter,
    )
    if require_lo_scope_confidence:
        if after_lo.scope_confidence != expected_scope:
            return None
    elif (
        after_lo.scope_confidence is not None
        and after_lo.scope_confidence != expected_scope
    ):
        return None
    if require_op_scope:
        if after.scope_confidence != expected_scope:
            return None
    elif after.scope_confidence != expected.scope_confidence:
        return None
    admitted_provenance = after._provenance
    if admitted_provenance != expected._provenance and not (
        _is_exact_scope_recovery_provenance(admitted_provenance, tag=tag)
    ):
        return None
    if tag in _NAMED_SCOPE_WITNESS_RULES:
        allowed_witness_rules = _NAMED_SCOPE_WITNESS_RULES[tag]
    else:
        allowed_witness_rules = frozenset()
    lo_witness_rule_id = after_lo.witness_rule_id
    if (
        lo_witness_rule_id != expected_lo.witness_rule_id
        and lo_witness_rule_id not in allowed_witness_rules
    ):
        return None
    op_witness_rule_id = after.witness_rule_id
    if (
        op_witness_rule_id != expected.witness_rule_id
        and op_witness_rule_id not in allowed_witness_rules
    ):
        return None
    # Ordinals index the original path steps, so only steps at or after the
    # insertion move. The facet and compartment still belong to this address.
    enriched_target = _address_with_scope_steps(before_target, section_index, inserted_steps)
    enriched_lo = replace(
        expected_lo,
        target=enriched_target,
        provenance_tags=expected_lo_tags,
        scope_confidence=after_lo.scope_confidence,
        witness_rule_id=lo_witness_rule_id,
    )
    enriched = replace(
        expected,
        # AmendmentOp rebuilds the selector from the LO with its existing codec.
        lo=enriched_lo,
        scope_provenance_tags=expected_scope_tags,
        scope_confidence=(
            expected_scope
            if require_op_scope
            else expected.scope_confidence
        ),
        _provenance=admitted_provenance,
        witness_rule_id=op_witness_rule_id,
    )
    if after != enriched:
        return None
    return enriched, enriched_lo


_TARGET_VERSION_DEPENDENCY_RULE_IDS = frozenset(
    {
        FI_TARGET_VERSION_BINDING_RULE_ID,
        FI_ITEM_SCOPED_TARGET_VERSION_DEPENDENCY_RULE_ID,
    }
)


def _canonical_target_version_dependency_path(
    path: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    scoped: list[tuple[str, str]] = []
    for kind, label in path:
        scoped.append((kind, label))
        if kind == "section":
            break
    return tuple(scoped)


def _admit_target_version_selector_enrichment(
    *,
    expected: AmendmentOp,
    expected_lo: LegalOperation,
    after: AmendmentOp,
) -> tuple[AmendmentOp, LegalOperation] | None:
    """Admit one typed cited-version dependency attached after parsing."""

    cited_statute_id = after.target_version_statute_id
    if (
        type(cited_statute_id) is not str
        or not cited_statute_id.strip()
        or cited_statute_id != cited_statute_id.strip()
    ):
        return None
    cited_year, _, cited_number = cited_statute_id.partition("/")
    if not (
        len(cited_year) == 4
        and cited_year.isdigit()
        and cited_number.isdigit()
    ):
        return None
    after_lo = after.lo
    if type(after_lo) is not LegalOperation:
        return None
    dependency = after_lo.target_version_dependency
    if dependency is None:
        if after_lo != expected_lo:
            return None
    else:
        if type(dependency) is not TargetVersionDependency:
            return None
        if dependency.source_statute_id != cited_statute_id:
            return None
        if dependency.rule_id not in _TARGET_VERSION_DEPENDENCY_RULE_IDS:
            return None
        if dependency.target.path != (
            _canonical_target_version_dependency_path(after_lo.target.path)
        ):
            return None
        if (
            replace(
                after_lo,
                target_version_dependency=expected_lo.target_version_dependency,
            )
            != expected_lo
        ):
            return None
    # Copy the offer verbatim before removing the cited-version fields.
    # AmendmentOp construction would regenerate the offered selector from the LO.
    without_version = copy(after)
    without_version.lo = expected.lo
    without_version.target_version_statute_id = expected.target_version_statute_id
    if without_version != expected:
        return None
    return after, after_lo


def _admit_base_unique_section_chapter_scope(
    *,
    expected: AmendmentOp,
    expected_lo: LegalOperation,
    after: AmendmentOp,
    proven_scope: tuple[tuple[str, str], ...] | None = None,
) -> tuple[AmendmentOp, LegalOperation] | None:
    return _admit_named_chapter_scope_enrichment(
        expected=expected,
        expected_lo=expected_lo,
        after=after,
        tag=_BASE_UNIQUE_SECTION_SCOPE_TAG,
        source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
        proven_scope=proven_scope,
    )


def _claims_heading_replace(before: LegalOperation | None, after: AmendmentOp) -> bool:
    lo = after.lo
    selector = after.target_selector
    return (
        after.preserve_explicit_heading_facet
        or (
            after.op_type is OpType.REPLACE
            and selector.special is FacetKind.HEADING
            and any(step.kind == "section" for step in selector.relative_path)
        )
        or any(
            item is not None and item.target.path and item.target.path[-1][0] == "section"
            and (
                item.action is StructuralAction.HEADING_REPLACE
                or (item.action is StructuralAction.REPLACE and item.target.special is FacetKind.HEADING)
            )
            for item in (before, lo)
        )
    )


def _binds_checked_source_revision(
    inputs: ParserOperationPartitionInputs, receiving: FinlandParserDenominatorReceivingAgreement,
) -> bool:
    revision = inputs.source_revision
    return (
        type(revision) is SourceWitnessRecord
        and not revision.residuals
        and revision.source_record.logical_key == inputs.affecting_work_id
        and revision.manifestation.raw_witness_hash == f"sha256:{receiving.relation.source_xml_hash}"
    )


def _checked_insert_host_citation(
    before: LegalOperation,
    tape: ClauseParserEvidenceTape,
    *,
    amendment_id: str,
    section_host: LegalAddress,
) -> TargetVersionDependency | None:
    """Reconstruct the predecessor citation inside the first-lowered Add occurrence."""
    witness = before.parse_witness
    if witness is None or witness.source_span is None:
        return None
    start, end = witness.source_span
    if not 0 < start < end <= len(tape.parser_tokens):
        return None
    governor = next((
        token for token in reversed(tape.parser_tokens[:start])
        if token.cat in {"VERB", "END", "END_SENTINEL_SPAN"}
    ), None)
    if governor is None or governor.verb_code is not SourceVerb.LISATA:
        return None

    # The parser collapses the provenance into a synthetic token with no offsets.
    # The physical endpoints of the exact Add still bracket the source citation.
    first = tape.parser_tokens[start].char_start
    last = tape.parser_tokens[end - 1].char_end
    if not 0 <= first < last <= len(tape.parser_text):
        return None
    raw_window = [
        (index, token) for index, token in enumerate(tape.raw_tokens)
        if first <= token.char_start < token.char_end <= last
    ]
    if not raw_window or raw_window[-1][0] - raw_window[0][0] + 1 != len(raw_window):
        return None
    tokens = [token for _, token in raw_window]
    bindings = extract_target_version_bindings(tokens)
    if len(bindings) != 1:
        return None
    (binding,) = bindings
    path = before.target.path
    if (
        binding.target_labels != (_norm_num_token(path[0][1]),)
        or not binding.cited_statute_chain
        or len(binding.cited_statute_chain) != sum(token.cat == "CITE" for token in tokens)
        or binding.language is not TargetVersionLanguage.UNSPECIFIED
        or binding.construction is not TargetVersionConstruction.GENERIC
    ):
        return None
    witness = binding.witness
    if witness is None or witness.source_span is None:
        return None
    cite_start, cite_end = witness.source_span
    # An anaphor qualifies the immediately preceding illative host. An explicit
    # target inside the provenance can be less precise in the general scanner's
    # result, so it cannot prove this relation even if its section label matches.
    if (
        cite_start < 2 or tokens[cite_start - 1].cat != "PROV"
        or any(token.cat not in {"WORD", "CITE", "PUNCT", "COMMA", "CONJ"} for token in tokens[cite_start:cite_end])
    ):
        return None
    host = next((token for token in reversed(tokens[:cite_start - 1]) if token.cat != "COMMA"), None)
    child = next((token for token in tokens[cite_end:] if token.cat != "COMMA"), None)
    if host is None or host.case != "ILL" or child is None or child.cat != "UUSI":
        return None
    if host.cat == "PYKALA":
        if binding.target_subsection_labels:
            return None
    elif (
        host.cat != "MOMENTTI"
        or tuple(kind for kind, _ in path) != ("section", "subsection", "item")
        or binding.target_subsection_labels != (_norm_num_token(path[1][1]),)
    ):
        return None
    cited_id = _canonical_target_version_statute_id(binding.cited_statute_chain[-1], amendment_id=amendment_id)
    if cited_id is None:
        return None
    # The extractor used an occurrence-local window; the dependency uses
    # half-open indices into the whole raw tape.
    raw_start = raw_window[0][0]
    return TargetVersionDependency(
        source_statute_id=cited_id,
        target=section_host,
        rule_id=witness.rule_id,
        source_span=(raw_start + cite_start, raw_start + cite_end),
    )


def _heading_normalization_disagreement(
    *,
    before: LegalOperation,
    original: tuple[LegalOperation, ...],
    after: AmendmentOp,
    inputs: ParserOperationPartitionInputs,
    receiving: FinlandParserDenominatorReceivingAgreement,
    parser_evidence: ClauseParserEvidenceTape,
    scope_state: ReplayState | None,
    original_index: int,
) -> str | None:
    """Check the heading action, named predecessor and contextual placement separately."""
    target = before.target
    witness = before.parse_witness
    if (
        before.action is not StructuralAction.HEADING_REPLACE
        or target.special is not FacetKind.HEADING
        or not target.path
        or target.path[-1][0] != "section"
        or witness is None or witness.source_span is None
    ):
        return "the original occurrence does not own a section heading replacement"
    lo = after.lo
    if (
        type(lo) is not LegalOperation
        or lo.sequence != before.sequence
        or lo.payload is not before.payload
        or lo.parse_witness is not witness
        or lo.producer_occurrence_derivation is not before.producer_occurrence_derivation
    ):
        return "the heading offer does not retain the original occurrence and payload"
    selection = receiving.relation.selection
    parse_facts = receiving.relation.parse_facts
    if (
        type(parse_facts) is not FinlandParserDenominatorParseFacts
        or not _binds_checked_source_revision(inputs, receiving)
    ):
        return "the heading evidence does not bind the checked clause and acquired revision"
    citation_text = parse_facts.normalized_parser_text
    if type(selection) is FinlandOperativeClauseSelection and selection.composed_blocks:
        texts = composed_clause_block_texts(
            parse_corpus_xml(inputs.raw_source_bytes), selection.composed_blocks, parse_facts,
        )
        if texts is None:
            return "the checked clause blocks do not align with the parser coordinates"
        block_text = {block.role: text for block, text in zip(selection.composed_blocks, texts, strict=True)}
        substitutions_end = len(block_text[FinlandEnactingBlockRole.SUBSTITUTIONS])
        start, end = witness.source_span
        tokens = parse_facts.parser_tokens[start:end]
        if (
            not 0 <= start < end <= len(parse_facts.parser_tokens)
            or not all(0 <= token.char_start < token.char_end <= substitutions_end for token in tokens)
        ):
            return "the original heading occurrence is outside the checked substitutions block"
        citation_text = block_text[FinlandEnactingBlockRole.ORIGINAL_CITATION]
    citation_tokens = tokenize(citation_text)
    section_label = _norm_num_token(target.path[-1][1])
    citations = tuple(
        binding for binding in extract_target_version_bindings(citation_tokens)
        if section_label in binding.target_labels
    )
    cited_id = None
    if citations:
        if (
            len(citations) != 1
            or target.root is not None or target.ordinals
            or not target_version_binding_names_section_heading(citation_tokens, citations[0])
            or sum(
                operation.action is StructuralAction.HEADING_REPLACE
                and bool(operation.target.path)
                and operation.target.path[-1][0] == "section"
                and _norm_num_token(operation.target.path[-1][1]) == section_label
                for operation in original
            ) != 1
        ):
            return "the predecessor clause does not uniquely name this original heading occurrence"
        cited_id = _canonical_target_version_statute_id(
            citations[0].cited_statute_id, amendment_id=inputs.affecting_work_id,
        )
    if after.target_version_statute_id != cited_id or lo.target_version_dependency is not None:
        return "the offered predecessor citation differs from the checked heading citation"

    expected = _partition_conversion(inputs, before, parser_evidence, original_index)
    if expected is None:
        return "the original heading does not have a single address-preserving conversion"
    _preserve_explicit_heading_replace(expected)
    expected_lo = expected.lo
    if expected_lo is None:
        raise AssertionError("invariant violated: expected_lo is not None")
    expected.target_version_statute_id = cited_id
    if lo.target != target:
        context = inputs.descendant_context
        base_scope = (
            _unique_base_section_scope(context.base_ir, section_label)
            if context is not None and scope_state is not None else None
        )
        part = target.path[0][1] if target.path[0][0] == "part" else None
        if (
            scope_state is None or base_scope is None or base_scope.chapter is None
            or target.root is not None or target.ordinals
            or tuple(kind for kind, _ in target.path) not in (("section",), ("part", "section"))
            or (part is not None and part != base_scope.part)
            or not _master_has_section_in_chapter(
                scope_state, section_label, base_scope.chapter, part_label=base_scope.part,
            )
            or lo.target != _address_with_scope_steps(
                target, len(target.path) - 1, (("chapter", base_scope.chapter),),
            )
        ):
            return "the offered heading address does not preserve the original and its checked base scope"
        admitted = _admit_base_unique_section_chapter_scope(
            expected=expected, expected_lo=expected_lo, after=after,
        )
        if admitted is None:
            return "the offered selector, action, preservation flag or scope metadata differs from the checked heading"
        expected, expected_lo = admitted
    if after != expected or _operation_value_root(lo) != _operation_value_root(expected_lo):
        return "the offered selector, action, preservation flag or body differs from the checked heading"
    return None


def _admit_known_chapter_scope_enrichment(
    *,
    expected: AmendmentOp,
    expected_lo: LegalOperation,
    after: AmendmentOp,
    descendant_scope: tuple[tuple[str, str], ...] | None = None,
    part_section_scope: tuple[tuple[str, str], ...] | None = None,
    allow_cited_version_scope: bool = False,
) -> tuple[AmendmentOp, LegalOperation] | None:
    if _claims_base_descendant_scope(after):
        return _admit_named_chapter_scope_enrichment(
            expected=expected,
            expected_lo=expected_lo,
            after=after,
            tag=BASE_UNIQUE_DESCENDANT_SCOPE_TAG,
            source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
            proven_scope=descendant_scope,
            require_lo_scope_confidence=False,
        )
    if part_section_scope is not None:
        return _admit_base_unique_section_chapter_scope(
            expected=expected,
            expected_lo=expected_lo,
            after=after,
            proven_scope=part_section_scope,
        )
    known = (
        (
            _BASE_UNIQUE_SECTION_SCOPE_TAG,
            ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
            True,
            True,
            True,
            ScopeResolutionConfidence.INFERRED,
        ),
        (
            _CARRY_FORWARD_SCOPE_TAG,
            ScopeResolutionSource.CARRY_FORWARD,
            True,
            True,
            True,
            ScopeResolutionConfidence.INFERRED,
        ),
        (
            _LETTER_SUFFIX_STEM_HOST_SCOPE_TAG,
            ScopeResolutionSource.LIVE_STEM_HOST,
            True,
            True,
            True,
            ScopeResolutionConfidence.INFERRED,
        ),
    )
    if allow_cited_version_scope:
        # A cited-version selector fixes the exact section identity. The live
        # topology may then supply the enclosing chapter when the cited body
        # itself is a section-only amendment. Without the selector this
        # fallback remains untyped and is not admitted.
        known = (
            *known,
            (
                _CITED_VERSION_SCOPE_TAG,
                ScopeResolutionSource.EXPLICIT_CHUNK,
                True,
                True,
                True,
                ScopeResolutionConfidence.EXPLICIT,
            ),
            (
                _CITED_VERSION_PART_ROOT_SCOPE_TAG,
                ScopeResolutionSource.EXPLICIT_CHUNK,
                True,
                True,
                True,
                ScopeResolutionConfidence.EXPLICIT,
            ),
            (
                _CITED_VERSION_LIVE_UNIQUE_SCOPE_TAG,
                ScopeResolutionSource.LIVE_UNIQUE_SECTION,
                False,
                True,
                False,
                ScopeResolutionConfidence.INFERRED,
            ),
        )
    for (
        tag,
        source,
        require_op_scope,
        require_lo_provenance_tag,
        require_scope_provenance_tag,
        scope_confidence,
    ) in known:
        admitted = _admit_named_chapter_scope_enrichment(
            expected=expected,
            expected_lo=expected_lo,
            after=after,
            tag=tag,
            source=source,
            require_lo_scope_confidence=False,
            require_op_scope=require_op_scope,
            require_lo_provenance_tag=require_lo_provenance_tag,
            require_scope_provenance_tag=require_scope_provenance_tag,
            scope_confidence=scope_confidence,
        )
        if admitted is not None:
            return admitted
    return None


def check_parser_operation_partition(
    *,
    inputs: ParserOperationPartitionInputs,
    proposal: ParserOperationPartitionProposal,
    producer_capture: FrontendNormalizationCapture | None = None,
) -> ParserOperationPartitionResult:
    """Admit only source-accounted correspondence, not mutation authority."""
    if type(inputs) is not ParserOperationPartitionInputs:
        raise TypeError("partition inputs must be exactly typed")
    if type(inputs.normalization) is not FrontendNormalizationResult:
        raise TypeError("partition requires the actual frontend normalization result")
    if type(inputs.parse_result) is not ClauseParseResult:
        raise TypeError("partition requires the actual canonical parse result")
    if type(proposal) is not ParserOperationPartitionProposal:
        raise TypeError("partition proposal must be exactly typed")
    findings: list[ParserOperationPartitionCheckFinding] = []
    checked_withheld: tuple[InlineAttachmentPayloadBinding, ...] = ()
    checked_siblings: list[CheckedWithheldSiblingHeading] = []
    sibling_findings: list[ParserOperationPartitionCheckFinding] = []

    def reject(code: ParserOperationPartitionCheckCode, subject: str, detail: str) -> None:
        findings.append(ParserOperationPartitionCheckFinding(code=code, subject=subject, detail=detail))

    def sibling_finding(code: ParserOperationPartitionCheckCode, subject: str, detail: str) -> None:
        finding = ParserOperationPartitionCheckFinding(code=code, subject=subject, detail=detail)
        sibling_findings.append(finding)
        if code is not ParserOperationPartitionCheckCode.WITHHELD_SIBLING_HEADING:
            findings.append(finding)

    parsed = inputs.parse_result
    stage = inputs.normalization
    product = stage.original_legal_operation_product
    normalized = stage.ops
    denominator = parsed.source_expression_denominator
    parser_evidence = parsed.parser_evidence
    original_check = check_original_legal_operation_product(parse_result=parsed, product=product)
    receiving_check = check_finland_parser_denominator_receiving(
        inputs.receiving_relation,
        raw_source_bytes=inputs.raw_source_bytes,
        acquired_clause_text=inputs.acquired_clause_text,
        acquisition_raw_clause_text=inputs.acquisition_raw_clause_text,
        acquisition_preamble_text=inputs.acquisition_preamble_text,
        acquisition_selected_lane=inputs.acquisition_selected_lane,
        selection=inputs.selection,
        received_denominator=inputs.received_denominator,
        parser_input_text=parsed.parser_input_text,
        normalized_parser_text=parser_evidence.parser_text
        if type(parser_evidence) is ClauseParserEvidenceTape
        else None,
        parser_tokens=parser_evidence.parser_tokens if type(parser_evidence) is ClauseParserEvidenceTape else None,
        normalization_rule_ids=parser_evidence.normalization_rule_ids
        if type(parser_evidence) is ClauseParserEvidenceTape
        else None,
        emitted_account_check=inputs.emitted_account_check,
        affecting_work_id=inputs.affecting_work_id,
        affected_work_id=inputs.affected_work_id,
    )
    eligibility_check: FinlandParserDenominatorEligibilityResult | None = None
    if (
        type(denominator) is SourceExpressionDenominatorAccount
        and type(receiving_check) is FinlandParserDenominatorReceivingAgreement
        and type(inputs.eligibility_account) is FinlandExactWholeSectionReplaceEligibilityAccount
    ):
        eligibility_check = check_finland_parser_denominator_eligibility(
            inputs.eligibility_account,
            denominator=denominator,
            receiving_relation_root=receiving_check.relation_root,
            selection_disposition=receiving_check.selection_disposition,
            affecting_work_id=inputs.affecting_work_id,
            affected_work_id=inputs.affected_work_id,
        )
    evidence = ParserOperationPartitionCheckEvidence(
        inputs=inputs,
        proposal=proposal,
        original_check=original_check,
        receiving_check=receiving_check,
        eligibility_check=eligibility_check,
    )

    def disagreement() -> ParserOperationPartitionDisagreement:
        for effect in checked_withheld:
            instruction = effect.instruction
            start = effect.payload.byte_offset
            excerpt = _instruction_excerpt(instruction, parser_evidence) if type(parser_evidence) is ClauseParserEvidenceTape else ""
            reject(
                ParserOperationPartitionCheckCode.WITHHELD_ANNEX_EFFECT,
                f"{instruction.action.value} {instruction.target}",
                f"Checked inline payload bytes [{start}, {start + effect.payload.byte_len}) in the selected revision. {excerpt}",
            )
        return ParserOperationPartitionDisagreement(
            evidence=evidence, findings=tuple(findings), checked_withheld_annex_effects=checked_withheld,
            checked_withheld_sibling_headings=tuple(checked_siblings),
            sibling_heading_findings=tuple(sibling_findings),
        )

    if (
        stage.parse_result is not parsed
        or inputs.received_denominator is not denominator
        or inputs.receiving_relation.received_denominator is not denominator
        or type(parser_evidence) is not ClauseParserEvidenceTape
    ):
        reject(
            ParserOperationPartitionCheckCode.INPUT_BINDING, "parser_inputs", "canonical parser input references differ"
        )
    if type(original_check) is not OriginalLegalOperationCheckAgreement:
        reject(
            ParserOperationPartitionCheckCode.ORIGINAL_PRODUCT,
            "original_product",
            "fresh first-lowering custody check disagreed",
        )
    if (
        type(receiving_check) is not FinlandParserDenominatorReceivingAgreement
        or type(inputs.receiving_result) is not FinlandParserDenominatorReceivingAgreement
        or inputs.receiving_result != receiving_check
        or inputs.receiving_result.relation is not inputs.receiving_relation
    ):
        reject(
            ParserOperationPartitionCheckCode.RECEIVING,
            "receiving",
            "fresh receiving check must agree with exact retained relation",
        )
    if (
        type(eligibility_check) is not FinlandParserDenominatorEligibilityAgreement
        or type(inputs.eligibility_result) is not FinlandParserDenominatorEligibilityAgreement
        or inputs.eligibility_result != eligibility_check
        or inputs.eligibility_result.account is not inputs.eligibility_account
    ):
        reject(
            ParserOperationPartitionCheckCode.ELIGIBILITY,
            "eligibility",
            "fresh eligibility check must agree with complete retained account",
        )
    if (
        proposal.parse_result is not parsed
        or proposal.original_product is not product
        or proposal.normalized_operations is not normalized
    ):
        reject(
            ParserOperationPartitionCheckCode.PROPOSAL_BINDING,
            "proposal",
            "proposal substituted canonical input references",
        )
    if type(normalized) is not tuple or any(type(op) is not AmendmentOp for op in normalized):
        reject(
            ParserOperationPartitionCheckCode.POPULATION, "normalized_operations", "exact AmendmentOp tuple required"
        )
    captured_roots = stage.normalized_operation_value_roots
    if (
        type(captured_roots) is not tuple
        or type(normalized) is not tuple
        or len(captured_roots) != len(normalized)
        or any(
            type(root) is not str or len(root) != 71 or not root.startswith("sha256:")
            or any(character not in "0123456789abcdef" for character in root[7:])
            for root in captured_roots
        )
    ):
        reject(ParserOperationPartitionCheckCode.NORMALIZED_CAPTURE, "normalized_operation_value_roots", "one captured value root is required per normalized occurrence")
    else:
        try:
            rebuilt_capture = tuple(_amendment_op_value_root(operation) for operation in normalized)
        except (TypeError, ValueError) as error:
            reject(ParserOperationPartitionCheckCode.VALUE_UNCOMMITTABLE, "normalized_operation_value_roots", f"closed normalized projection failed: {type(error).__name__}")
        else:
            if rebuilt_capture != captured_roots:
                reject(ParserOperationPartitionCheckCode.NORMALIZED_CAPTURE, "normalized_operation_value_roots", "values differ from the original normalization capture")
    prerequisites_failed = bool(findings)
    for payload in stage.inline_attachment_payload_refusals:
        instruction = payload.instruction
        subject = f"{instruction.action.value} {instruction.target}" if instruction is not None else "inline annex payloads"
        excerpt = _instruction_excerpt(instruction, parser_evidence) if type(parser_evidence) is ClauseParserEvidenceTape else ""
        reject(
            ParserOperationPartitionCheckCode.INLINE_ATTACHMENT_PAYLOAD,
            subject,
            f"{INLINE_ATTACHMENT_PAYLOAD_RULE_ID}: {payload.code.value}: {payload.detail}. {excerpt}".rstrip(),
        )
    if prerequisites_failed:
        return disagreement()
    if (
        type(original_check) is not OriginalLegalOperationCheckAgreement
        or type(denominator) is not SourceExpressionDenominatorAccount
        or type(parser_evidence) is not ClauseParserEvidenceTape
        or type(receiving_check) is not FinlandParserDenominatorReceivingAgreement
        or type(eligibility_check) is not FinlandParserDenominatorEligibilityAgreement
    ):
        raise TypeError("partition guards did not establish exact input species")
    original = original_check.operations
    placements = same_act_sibling_headings(parsed, original)
    offers = stage.sibling_heading_offers
    revision = inputs.source_revision
    if placements or offers:
        if (
            type(offers) is not tuple or len(offers) != len(placements)
            or any(type(offer) is not SiblingHeadingOffer or type(offer.placement) is not SiblingHeadingInstruction
                   for offer in offers)
            or revision is None
            or not check_sibling_heading_revision(inputs.raw_source_bytes, revision, inputs.affecting_work_id)
        ):
            sibling_finding(ParserOperationPartitionCheckCode.SIBLING_HEADING_BINDING, "sibling heading",
                            "expected one pre-conversion offer per same-act placement in the acquired revision")
            offers = ()
            placements = ()
        for placement, offer in zip(placements, offers, strict=True):
            instruction = placement.instruction
            anchor = placement.anchor_insertion.target
            subject = f"before {anchor}"
            excerpt = _instruction_excerpt(instruction, parser_evidence)
            if (
                offer.source_revision is not revision
                or offer.placement.instruction is not instruction
                or offer.placement.order is not placement.order
            ):
                sibling_finding(ParserOperationPartitionCheckCode.SIBLING_HEADING_BINDING, subject,
                                f"offer differs from the acquired placement occurrence or order. {excerpt}")
            elif offer.placement.anchor_insertion is not placement.anchor_insertion:
                sibling_finding(ParserOperationPartitionCheckCode.SIBLING_HEADING_ANCHOR, subject,
                                f"offer does not name the same-act insertion of {anchor}. {excerpt}")
            else:
                pair = source_sibling_pair(inputs.raw_source_bytes, anchor)
                if pair is None:
                    sibling_finding(ParserOperationPartitionCheckCode.SIBLING_HEADING_BINDING, subject,
                                    f"no unique chapter and section with an immediately preceding cross-heading. {excerpt}")
                elif offer.payload != pair.payload:
                    sibling_finding(ParserOperationPartitionCheckCode.SIBLING_HEADING_PAYLOAD, subject,
                                    f"expected preceding crossHeading at byte {pair.payload.byte_offset}. {excerpt}")
                else:
                    checked_siblings.append(checked_withheld_sibling_heading(offer, pair, inputs.raw_source_bytes))
                    sibling_finding(ParserOperationPartitionCheckCode.WITHHELD_SIBLING_HEADING, subject,
                                    f"checked source cross-heading and same-act section insertion; replay withheld. {excerpt}")
    # Annex refusal blocks partitioning, independently of sibling-heading evidence.
    if stage.inline_attachment_payload_refusals:
        return disagreement()
    annex_originals = tuple(op for op in original if _has_annex_target(op))
    withheld = stage.withheld_annex_effects
    # Check before any whole-source Outside forwarding, including sources
    # without a selected whole-section member.
    if type(withheld) is not tuple or any(type(effect) is not InlineAttachmentPayloadBinding for effect in withheld):
        reject(
            ParserOperationPartitionCheckCode.WITHHELD_ANNEX_CORRESPONDENCE,
            "withheld_annex_effects",
            "exact inline payload binding tuple required",
        )
    elif not _same_references(tuple(effect.instruction for effect in withheld), annex_originals):
        reject(
            ParserOperationPartitionCheckCode.WITHHELD_ANNEX_CORRESPONDENCE,
            "withheld_annex_effects",
            "expected one withheld binding per original annex instruction in source order",
        )
    elif withheld:
        expected_payloads = observe_inline_attachment_payloads(
            raw=inputs.raw_source_bytes,
            source_revision=inputs.source_revision,
            clause=receiving_check,
            operations=original,
        )
        # The payload owner resolves the typed action, full scope and exact
        # XML extent from the same clause and acquired revision.
        if withheld != expected_payloads or any(effect.source_revision is not inputs.source_revision for effect in withheld):
            reject(
                ParserOperationPartitionCheckCode.WITHHELD_ANNEX_CORRESPONDENCE,
                "withheld_annex_effects",
                "withheld bindings differ from the checked inline payloads of the acquired revision",
            )
    for index, operation in enumerate(normalized):
        selector = operation.target_selector
        if (
            (operation.lo is not None and _has_annex_target(operation.lo))
            or any(
                segment.kind == StructureKind.APPENDIX.value
                for segment in (*selector.scope.path, *selector.relative_path)
            )
        ):
            reject(
                ParserOperationPartitionCheckCode.WITHHELD_ANNEX_CORRESPONDENCE,
                f"normalized_operations[{index}]",
                "an annex target cannot enter the executable operation tuple",
            )
    if findings:
        return disagreement()
    checked_withheld = withheld
    context = inputs.descendant_context
    scope_state = (
        ReplayState(ir=context.live_ir, revision=context.live_revision)
        if type(context) is ParserPartitionDescendantContext
        and context.affected_work_id == inputs.affected_work_id
        and type(context.base_ir) is IRNode
        and type(context.live_ir) is IRNode
        and type(context.live_revision) is int
        and context.live_revision >= 0
        else None
    )

    scope_context_used = False

    def descendant_steps(before: LegalOperation) -> tuple[tuple[str, str], ...] | None:
        nonlocal scope_context_used
        if scope_state is None or context is None:
            return None
        scope_context_used = True
        return base_live_descendant_scope_steps(scope_state, context.base_ir, before.target)

    def agreement_evidence() -> ParserOperationPartitionCheckEvidence:
        if not scope_context_used and context is not None:
            return replace(evidence, inputs=replace(inputs, descendant_context=None))
        return evidence

    def reject_descendant_scope(index: int) -> None:
        reject(
            ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
            f"normalized_operations[{index}]",
            f"{BASE_UNIQUE_DESCENDANT_SCOPE_TAG}: offer differs from the original target's unique immutable-base and live scope",
        )

    witness = (
        producer_capture
        if type(producer_capture) is FrontendNormalizationCapture
        and producer_capture is inputs.normalization_capture
        and producer_capture.original_product is original_check.product
        and producer_capture.source_revision is not None
        and producer_capture.source_revision is inputs.source_revision
        and producer_capture.affecting_work_id == inputs.affecting_work_id
        and producer_capture.context is context
        and scope_state is not None
        and type(producer_capture.operation_occurrences) is tuple
        and type(producer_capture.operation_value_roots) is tuple
        and len(producer_capture.operation_occurrences) == len(producer_capture.operation_value_roots)
        else None
    )

    def has_captured_operation(index: int, operation: AmendmentOp) -> bool:
        return (
            witness is not None
            and len(witness.operation_occurrences) == len(normalized)
            and witness.operation_occurrences[index] is (operation.lo if operation.lo is not None else operation)
            and witness.operation_value_roots[index] == captured_roots[index]
        )

    cited_sections = frozenset(
        _norm_num_token(label)
        for binding in parsed.target_version_bindings
        if type(binding) is SurfaceTargetVersionBinding
        for label in binding.target_labels
    )

    def needs_citation_capture(before: LegalOperation, after: AmendmentOp) -> bool:
        lo = after.lo
        return (
            after.target_version_statute_id is not None
            or (lo is not None and lo.target_version_dependency is not None)
            or any(
                kind == "section" and _norm_num_token(label) in cited_sections
                for kind, label in before.target.path
            )
        )

    def reject_citation_capture(index: int) -> None:
        reject(
            ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
            f"normalized_operations[{index}]",
            "cited-version correspondence requires the caller's exact normalization occurrence and value",
        )

    def check_heading(index: int, original_index: int, before: LegalOperation, after: AmendmentOp) -> None:
        nonlocal scope_context_used
        detail = _heading_normalization_disagreement(
            before=before, original=original, after=after, inputs=inputs,
            receiving=receiving_check, parser_evidence=parser_evidence,
            scope_state=scope_state, original_index=original_index,
        )
        if detail is None:
            if has_captured_operation(index, after):
                scope_context_used = True
                return
            detail = "the heading offer lacks the caller's exact normalization occurrence and value"
        reject(
            ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
            f"normalized_operations[{index}]",
            f"{detail}. {_instruction_excerpt(before, parser_evidence)}".rstrip(),
        )

    def claims_insert_host(index: int, before: LegalOperation | None, after: AmendmentOp) -> bool:
        captured = (
            witness.operation_occurrences[index]
            if witness is not None and index < len(witness.operation_occurrences) else None
        )
        part_scoped = tuple(
            lo for lo in (after.lo, captured)
            if type(lo) is LegalOperation and any(kind == "part" for kind, _ in lo.target.path)
        )
        if before is None:
            return any(
                lo.action is StructuralAction.INSERT and _BASE_UNIQUE_SECTION_SCOPE_TAG in lo.provenance_tags
                for lo in part_scoped
            )
        return (
            bool(part_scoped)
            or any(step.kind == "part" for step in (*after.target_selector.scope.path, *after.target_selector.relative_path))
        )

    @cache
    def checked_insert_citation_tape() -> ClauseParserEvidenceTape | None:
        tape = prepare_clause_parser_evidence(inputs.acquired_clause_text)
        if tape.parser_text != parser_evidence.parser_text or tape.parser_tokens != parser_evidence.parser_tokens:
            return None
        return tape

    def insert_host_disagreement(
        original_index: int, before: LegalOperation, after: AmendmentOp,
        proven_scope: tuple[tuple[str, str], ...] | None,
    ) -> str | None:
        lo = after.lo
        if (
            type(lo) is not LegalOperation or lo.sequence != before.sequence
            or type(before.parse_witness) is not ParseWitness
            or lo.parse_witness is not before.parse_witness
            or lo.producer_occurrence_derivation is not before.producer_occurrence_derivation
            or lo.payload is not before.payload
        ):
            return "the Insert offer does not retain the original occurrence and payload"
        expected = _partition_conversion(inputs, before, parser_evidence, original_index)
        if (
            expected is None or expected.lo is None
            or after.op_type is not expected.op_type or lo.action is not expected.lo.action
        ):
            return "the offered action differs from the first-lowered Insert"
        expected_lo = expected.lo
        if not _binds_checked_source_revision(inputs, receiving_check):
            return "the Insert evidence does not bind the checked clause and acquired revision"
        if proven_scope is None:
            return "the original Insert has no unique section host in the immutable base and live input"
        dependency_changed = lo.target_version_dependency != expected_lo.target_version_dependency
        if dependency_changed and tuple(kind for kind, _ in before.target.path) != ("section", "subsection"):
            return "the Insert offer differs from the checked section host, target, selector or operation"
        if dependency_changed or (
            after.target_version_statute_id is not None
            and after.target_version_statute_id != expected.target_version_statute_id
        ):
            tape = checked_insert_citation_tape()
            citation = _checked_insert_host_citation(
                before, tape, amendment_id=inputs.affecting_work_id,
                section_host=LegalAddress(path=(*proven_scope, before.target.path[0])),
            ) if tape is not None else None
            if citation is None:
                return "the offered predecessor citation has no unique binding on the checked Insert occurrence"
            if after.target_version_statute_id != citation.source_statute_id:
                return "the offered predecessor citation differs from the checked Insert occurrence citation"
            if dependency_changed:
                if lo.target_version_dependency != citation:
                    return "the offered predecessor dependency differs from the checked Insert occurrence citation and section host"
                expected_lo = replace(expected_lo, target_version_dependency=citation)
            expected = replace(expected, lo=expected_lo, target_version_statute_id=citation.source_statute_id)
        admitted = _admit_named_chapter_scope_enrichment(
            expected=expected,
            expected_lo=expected_lo,
            after=after,
            tag=_BASE_UNIQUE_SECTION_SCOPE_TAG,
            source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
            proven_scope=proven_scope,
        )
        if admitted is None or _operation_value_root(lo) != _operation_value_root(admitted[1]):
            return "the Insert offer differs from the checked section host, target, selector or operation"
        if (
            after._stamped_recognizers != expected._stamped_recognizers
            or after._from_fallback is not expected._from_fallback
        ):
            return "the Insert offer changes the original operation's recovery provenance"
        return None

    def insert_host_steps(before: LegalOperation) -> tuple[tuple[str, str], ...] | None:
        if (
            not _is_unscoped_child_insert(before) or before.target.root is not None or before.target.ordinals
            or scope_state is None or context is None
        ):
            return None
        host = _unique_base_live_descendant_scope(scope_state, context.base_ir, before.target.path[0][1], ())
        return (
            (("part", host.part), ("chapter", host.chapter))
            if host is not None and host.part is not None else None
        )

    def check_insert_host(
        index: int, match: tuple[int, LegalOperation] | None, after: AmendmentOp,
        steps: tuple[tuple[str, str], ...] | None,
    ) -> bool:
        """Handle full section-host scope before either ordinary forwarding route."""
        nonlocal scope_context_used
        before = match[1] if match is not None else None
        if before is not None and not _is_unscoped_child_insert(before):
            return False
        if steps is None and not claims_insert_host(index, before, after):
            return False
        detail = (
            insert_host_disagreement(*match, after, steps)
            if match is not None else "the Insert offer has no exact first-lowered occurrence"
        )
        if detail is None:
            if has_captured_operation(index, after):
                scope_context_used = True
                return True
            detail = "the Insert offer lacks the caller's exact normalization occurrence and value"
        reject(
            ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
            f"normalized_operations[{index}]",
            f"{detail}. {_instruction_excerpt(before, parser_evidence)}".rstrip(),
        )
        return True

    if denominator.unit_count == 0:
        reject(ParserOperationPartitionCheckCode.UNSUPPORTED_TERMINAL, "denominator", "a present source with no units requires an owned benign disposition")
        return disagreement()
    complete_outside = _complete_all_outside_population(
        denominator=denominator, receiving=receiving_check, eligibility=eligibility_check, inputs=inputs,
    )
    if checked_siblings:
        if not complete_outside or checked_withheld:
            reject(ParserOperationPartitionCheckCode.UNSUPPORTED_TERMINAL, "sibling heading",
                   "sibling withholding requires complete Outside membership with no other withheld effects")
            return disagreement()
        withheld_ids = {id(row.offer.placement.instruction) for row in checked_siblings}
        executable = tuple((index, op) for index, op in enumerate(original) if id(op) not in withheld_ids)
        if len(withheld_ids) != len(checked_siblings) or len(executable) != len(normalized) or any(
            type(after.lo) is not LegalOperation or not retains_first_lowered_occurrence(before, after.lo)
            for (_, before), after in zip(executable, normalized, strict=True)
        ):
            reject(ParserOperationPartitionCheckCode.POPULATION, "operations",
                   "expected one distinct normalized occurrence per original, except each checked sibling heading")
            return disagreement()
        # The anchor was checked against the source bytes. Independently check
        # its executable offer, including every Insert expanded from its witness.
        anchors = tuple(row.offer.placement.anchor_insertion for row in checked_siblings)
        for index, ((original_index, before), after) in enumerate(zip(executable, normalized, strict=True)):
            if before.action is not StructuralAction.INSERT or not any(
                before.parse_witness == anchor.parse_witness for anchor in anchors
            ):
                continue
            expected = _partition_conversion(inputs, before, parser_evidence, original_index)
            lo = after.lo
            if (
                expected is None or type(lo) is not LegalOperation or lo.payload is not before.payload
                or captured_roots[index] != _amendment_op_value_root(expected)
                or not has_captured_operation(index, after)
            ):
                reject(ParserOperationPartitionCheckCode.NORMALIZED_OPERATION, f"normalized_operations[{index}]",
                       f"the sibling anchor's Insert group differs from its checked source occurrence or capture. "
                       f"{_instruction_excerpt(before, parser_evidence)}")
        if findings:
            return disagreement()
        scope_context_used = True  # The Insert checks consumed producer custody bound to this context.
    # Each Outside predicate forwards the whole ordinary stream. A withheld
    # annex must stay on the blocking path through occurrence checks below.
    if not checked_withheld and (
        complete_outside
        or _outside_only_forward_without_selected_family(
            denominator=denominator, eligibility=eligibility_check, normalized=normalized,
        )
        or _outside_forward_with_accounted_expression_overflow(
            denominator=denominator, eligibility=eligibility_check, normalized=normalized,
        )
    ):
        original_by_sequence: dict[int, list[tuple[int, LegalOperation]]] = {}
        remaining_headings: set[int] = set()
        insert_hosts: dict[int, tuple[tuple[str, str], ...]] = {}
        for original_index, before in enumerate(original):
            original_by_sequence.setdefault(before.sequence, []).append((original_index, before))
            if (
                before.action is StructuralAction.HEADING_REPLACE
                and before.target.path and before.target.path[-1][0] == "section"
                and not any(before is row.offer.placement.instruction for row in checked_siblings)
            ):
                remaining_headings.add(original_index)
            steps = insert_host_steps(before)
            if steps is not None:
                insert_hosts[original_index] = steps
        remaining_inserts = set(insert_hosts)
        has_scoped_original = any(
            kind in _PART_CHAPTER_KINDS for op in original for kind, _ in op.target.path
        )
        normalization_witness_used = bool(checked_siblings)
        for index, after in enumerate(normalized):
            lo = after.lo
            offered_target = lo.target if lo is not None else None
            offered_scoped = _has_part_chapter_scope(offered_target, after.target_selector)
            matches = tuple(
                (original_index, before)
                for original_index, before in (
                    original_by_sequence[lo.sequence]
                    if lo.sequence in original_by_sequence
                    else ()
                )
                if retains_first_lowered_occurrence(before, lo)
            ) if (
                type(lo) is LegalOperation
                and type(lo.parse_witness) is ParseWitness
            ) else ()
            match = matches[0] if len(matches) == 1 else None
            before = match[1] if match is not None else None
            if _claims_heading_replace(before, after):
                if match is None or match[0] not in remaining_headings:
                    reject(
                        ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
                        f"normalized_operations[{index}]",
                        "the heading offer has no distinct first-lowered section heading occurrence",
                    )
                else:
                    remaining_headings.remove(match[0])
                    check_heading(index, *match, after)
                continue
            steps = insert_hosts.get(match[0]) if match is not None else None
            if match is not None and steps is not None:
                if match[0] not in remaining_inserts:
                    reject(
                        ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
                        f"normalized_operations[{index}]",
                        f"the Insert offer repeats original occurrence {match[0]}. "
                        f"{_instruction_excerpt(match[1], parser_evidence)}".rstrip(),
                    )
                    continue
                remaining_inserts.remove(match[0])
            if check_insert_host(index, match, after, steps):
                normalization_witness_used = True
                continue
            original_scoped = (
                any(kind in _PART_CHAPTER_KINDS for kind, _ in before.target.path)
                if before is not None else has_scoped_original
            )
            scoped = original_scoped or offered_scoped
            if not _claims_base_descendant_scope(after):
                if before is not None:
                    if not scoped or (
                        offered_target == before.target
                        and after.target_selector == TargetSelectorCodecV1.from_legacy(_lo_target_record(before))
                    ):
                        continue
                # Existing ordinary normalization rules can add or remove
                # scope and can produce output without a one-to-one LO join.
                # Their own exact output occurrence must account for the delta.
                if has_captured_operation(index, after):
                    normalization_witness_used = True
                    scope_context_used = True
                    continue
            steps = descendant_steps(before) if before is not None else None
            if before is not None and steps is not None and lo is not None:
                section_index = 1 if before.target.path[0][0] == "part" else 0
                target = _address_with_scope_steps(before.target, section_index, steps)
                selector = TargetSelectorCodecV1.from_legacy(_lo_target_record(replace(before, target=target)))
                confidence = ScopeConfidence(
                    tag=BASE_UNIQUE_DESCENDANT_SCOPE_TAG,
                    source=ScopeResolutionSource.IMMUTABLE_BASE_IDENTITY,
                    confidence=ScopeResolutionConfidence.INFERRED,
                    resolved_chapter=steps[-1][1],
                )
                if (
                    lo.target == target
                    and after.target_selector == selector
                    and after.scope_confidence == confidence
                    and (lo.scope_confidence is None or lo.scope_confidence == confidence)
                ):
                    continue
                expected = f"original target {before.target} resolves to {target} in the base and live trees"
            elif before is not None:
                expected = f"original target {before.target} has no checked explanation for the offered scope"
            else:
                expected = "the offer has no exact original occurrence or checked normalization witness"
            offered_path = "/".join(
                f"{step.kind}:{step.label}"
                for step in (*after.target_selector.scope.path, *after.target_selector.relative_path)
            )
            reject(
                ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
                f"normalized_operations[{index}]",
                f"{expected}. Offered target {offered_target}, selector {offered_path}",
            )
        for original_index in sorted(remaining_headings):
            reject(
                ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
                f"original_operations[{original_index}]",
                "the section heading replacement has no corresponding normalized occurrence",
            )
        for original_index in sorted(remaining_inserts):
            before = original[original_index]
            reject(
                ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
                f"original_operations[{original_index}]",
                f"the Insert at {before.target} has no corresponding normalized occurrence for its checked section host. "
                f"{_instruction_excerpt(before, parser_evidence)}".rstrip(),
            )
        if not findings and normalization_witness_used and witness is not None and (
            not _same_references(
                witness.operation_occurrences,
                tuple(op.lo if op.lo is not None else op for op in normalized),
            )
            or witness.operation_value_roots != captured_roots
        ):
            reject(
                ParserOperationPartitionCheckCode.NORMALIZED_CAPTURE,
                "normalized_operations",
                "ordered occurrences or value roots differ from the producer's normalization capture",
            )
        if findings:
            return disagreement()
        return ParserOperationOutsideFamilyAgreement(
            evidence=agreement_evidence(),
            original_operations=original,
            normalized_operations=normalized,
            normalized_operation_value_roots=captured_roots,
            checked_withheld_sibling_headings=tuple(checked_siblings),
            sibling_heading_findings=tuple(sibling_findings),
        )
    if original_check.lowering_diagnostics:
        reject(ParserOperationPartitionCheckCode.ORIGINAL_PRODUCT, "original_product.lowering_diagnostics", "diagnostics require owned correspondence before selected-unit exclusion")
        return disagreement()
    if (
        len(original) != len(normalized) + len(withheld)
        or any(sum(member is op for member in original) != 1 for op in original)
        or any(sum(member is op for member in normalized) != 1 for op in normalized)
    ):
        reject(
            ParserOperationPartitionCheckCode.POPULATION,
            "operations",
            "one distinct normalized operation or withheld annex effect required per original",
        )
    rebuilt: list[ParserOperationExpressionCandidates] = []
    selected: list[AmendmentOp] = []
    ordinary: list[AmendmentOp] = []
    selected_expression_roots = {
        terminal.source_unit_root
        for terminal in eligibility_check.account.terminals
        if type(terminal) is EligibleExactWholeSectionReplace
    }
    mixed_selected_population = bool(selected_expression_roots)
    for expression in denominator.expressions:
        originals = tuple(op for op in original if _partition_witness_matches(op, expression))
        normals = tuple(
            op for op in normalized if type(op.lo) is LegalOperation and _partition_witness_matches(op.lo, expression)
        )
        rebuilt.append(
            ParserOperationExpressionCandidates(
                expression=expression,
                original_operations=originals,
                normalized_operations=normals,
            )
        )
        terminals = tuple(
            terminal for terminal in eligibility_check.account.terminals if terminal.source_unit_root == expression.root
        )
        if len(terminals) != 1:
            reject(
                ParserOperationPartitionCheckCode.ELIGIBILITY,
                expression.root,
                "expression must join exactly one eligibility terminal",
            )
            continue
        terminal = terminals[0]
        is_selected = type(terminal) is EligibleExactWholeSectionReplace
        outside_reason = _outside_terminal_admits_ordinary_partition(terminal)
        if outside_reason is None and mixed_selected_population:
            outside_reason = _mixed_outside_terminal_admits_ordinary_partition(
                terminal
            )
        if not is_selected and outside_reason is None:
            reject(
                ParserOperationPartitionCheckCode.UNSUPPORTED_TERMINAL,
                expression.root,
                "no admitted original-to-normalized correspondence",
            )
            continue
        if is_selected:
            draft = expression.draft
            if (
                expression.action is not SourceVerb.MUUTTAA
                or draft.form is not SourceExpressionForm.SUFFIX
                or not draft.numbers
                or draft.numeric_intervals
                or draft.subreferences
                or draft.renumber_targets
                or draft.renumber_backref_subreferences
                or draft.renumber_base_span_end is not None
                or expression.sentinel_continuation_span is not None
            ):
                reject(
                    ParserOperationPartitionCheckCode.UNSUPPORTED_EXPRESSION,
                    expression.root,
                    "only source-written whole-section Replace members supported",
                )
                continue
            prefix: list[tuple[str, str]] = []
            for kind, scope in (("part", draft.part_scope), ("chapter", draft.chapter_scope)):
                if scope.kind is not SourceExpressionScopeKind.UNSPECIFIED:
                    if scope.value is None:
                        raise TypeError("checked specified scope lacks value")
                    prefix.append((kind, canonical_fi_clause_label(kind, scope.value)))
            targets = tuple(
                LegalAddress(
                    path=(*prefix, ("section", canonical_fi_clause_label("section", number.number + number.suffix)))
                )
                for number in draft.numbers
            )
            if (
                len(originals) != len(targets)
                or len(normals) != len(targets)
                or tuple(op.target for op in originals) != targets
                or any(op.action is not StructuralAction.REPLACE for op in originals)
            ):
                reject(
                    ParserOperationPartitionCheckCode.SOURCE_TARGET,
                    expression.root,
                    "typed source action, scope, member order or fanout differs",
                )
                continue
            selected.extend(normals)
        elif outside_reason is not None:
            ordinary.extend(normals)
    ordinary.extend(proposal.unbound_normalized_operations)
    expression_covered_original = tuple(
        op for row in rebuilt for op in row.original_operations
    )
    expression_covered_normalized = tuple(
        op for row in rebuilt for op in row.normalized_operations
    )
    covered_original = expression_covered_original + proposal.unbound_original_operations
    covered_normalized = expression_covered_normalized + proposal.unbound_normalized_operations
    if (
        len(covered_original) != len(original)
        or len(covered_normalized) != len(normalized)
        or any(sum(member is op for member in covered_original) != 1 for op in original)
        or any(sum(member is op for member in covered_normalized) != 1 for op in normalized)
    ):
        reject(
            ParserOperationPartitionCheckCode.POPULATION,
            "expression_membership",
            "every occurrence must belong to exactly one source expression",
        )
    expression_roots = {expression.root for expression in denominator.expressions}
    residual_roots = {unit.root for unit in denominator.residuals}
    if (
        any(
            terminal.source_unit_root not in expression_roots
            and terminal.source_unit_root not in residual_roots
            for terminal in eligibility_check.account.terminals
        )
        or denominator.overflows
    ):
        reject(
            ParserOperationPartitionCheckCode.UNSUPPORTED_TERMINAL,
            "denominator",
            "residual/overflow populations block ordinary admission",
        )
    rows = proposal.expression_candidates
    if (
        type(rows) is not tuple
        or len(rows) != len(rebuilt)
        or any(
            type(row) is not ParserOperationExpressionCandidates
            or row.expression is not expected.expression
            or not _same_references(row.original_operations, expected.original_operations)
            or not _same_references(row.normalized_operations, expected.normalized_operations)
            for row, expected in zip(rows, rebuilt, strict=True)
        )
        or not _same_references(
            proposal.unbound_original_operations,
            tuple(
                op
                for op in original
                if not any(op is item for item in expression_covered_original)
            ),
        )
        or not _same_references(
            proposal.unbound_normalized_operations,
            tuple(
                op
                for op in normalized
                if not any(op is item for item in expression_covered_normalized)
            ),
        )
    ):
        reject(
            ParserOperationPartitionCheckCode.CANDIDATE_JOIN,
            "proposal.expression_candidates",
            "candidate joins differ from reconstructed exact references",
        )
    if findings:
        return disagreement()
    body_originals = ((index, op) for index, op in enumerate(original) if not _has_annex_target(op))
    for index, ((original_index, before), after) in enumerate(zip(body_originals, normalized, strict=True)):
        if _claims_heading_replace(before, after):
            check_heading(index, original_index, before, after)
            continue
        if check_insert_host(index, (original_index, before), after, insert_host_steps(before)):
            continue
        if needs_citation_capture(before, after):
            if not has_captured_operation(index, after):
                reject_citation_capture(index)
                continue
            scope_context_used = True
        expected = _partition_conversion(inputs, before, parser_evidence, original_index)
        if expected is None or expected.lo is None:
            reject(
                ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
                f"normalized_operations[{index}]",
                "the original operation does not have a single address-preserving conversion",
            )
            continue
        # This partition has correspondence for Replace and Insert. Other
        # converted families still require their own selected-source checks.
        if expected.op_type not in (OpType.REPLACE, OpType.INSERT):
            reject(
                ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
                f"normalized_operations[{index}]",
                f"no selected-source normalization correspondence for {before.action.value}. "
                f"{_instruction_excerpt(before, parser_evidence)}".rstrip(),
            )
            continue
        expected_lo = expected.lo
        base_provenance = expected._provenance
        base_stamped_recognizers = expected._stamped_recognizers
        base_from_fallback = expected._from_fallback
        if (
            type(after.lo) is not LegalOperation
            or after.lo.sequence != before.sequence
            or after.lo.payload is not before.payload
            or after.lo.parse_witness is not before.parse_witness
            or after.lo.producer_occurrence_derivation is not before.producer_occurrence_derivation
        ):
            reject(
                ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
                f"normalized_operations[{index}]",
                "changes beyond local codec id and source stamp",
            )
            continue
        claims_descendant_scope = _claims_base_descendant_scope(after)
        if after != expected or claims_descendant_scope:
            scope_steps = descendant_steps(before) if claims_descendant_scope else None
            part_section_address = None
            if (
                before.action is StructuralAction.REPLACE
                and len(after.lo.target.path) == 3 and after.lo.target.path[0][0] == "part"
                and scope_state is not None and context is not None
            ):
                part_section_address = checked_base_live_part_section_address(
                    scope_state, context.base_ir, before.target,
                )
                scope_context_used |= part_section_address is not None
            scope_only_after = copy(after)
            scope_only_after.target_version_statute_id = expected.target_version_statute_id
            scope_only_after.lo = replace(
                after.lo, target_version_dependency=expected_lo.target_version_dependency,
            )
            admitted = _admit_known_chapter_scope_enrichment(
                expected=expected,
                expected_lo=expected_lo,
                after=scope_only_after,
                descendant_scope=scope_steps,
                part_section_scope=part_section_address.path[:-1] if part_section_address else None,
                allow_cited_version_scope=bool(
                    after.target_version_statute_id
                ),
            )
            if claims_descendant_scope and admitted is None:
                reject_descendant_scope(index)
                continue
            if admitted is not None:
                expected, expected_lo = admitted
            if after != expected:
                admitted = _admit_target_version_selector_enrichment(
                    expected=expected,
                    expected_lo=expected_lo,
                    after=after,
                )
                if admitted is None:
                    reject(
                        ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
                        f"normalized_operations[{index}]",
                        "changes beyond local codec id and source stamp",
                    )
                    continue
                expected, expected_lo = admitted
        if (
            after._provenance
            not in (base_provenance, expected._provenance)
            or type(after._stamped_recognizers) is not frozenset
            or after._stamped_recognizers != base_stamped_recognizers
            or after._from_fallback is not base_from_fallback
        ):
            reject(
                ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
                f"normalized_operations[{index}]",
                "changes beyond local codec id and source stamp",
            )
            continue
        try:
            actual_root = _operation_value_root(after.lo)
            expected_root = _operation_value_root(expected_lo)
        except (TypeError, ValueError) as error:
            reject(
                ParserOperationPartitionCheckCode.VALUE_UNCOMMITTABLE,
                f"normalized_operations[{index}]",
                f"closed projection failed: {type(error).__name__}",
            )
        else:
            if actual_root != expected_root:
                reject(
                    ParserOperationPartitionCheckCode.NORMALIZED_OPERATION,
                    f"normalized_operations[{index}]",
                    "closed LO/body/source commitment differs",
                )
    if findings or checked_withheld:
        return disagreement()
    return ParserOperationPartitionAgreement(
        evidence=agreement_evidence(),
        selected_operations=tuple(op for op in normalized if any(op is member for member in selected)),
        ordinary_operations=tuple(op for op in normalized if any(op is member for member in ordinary)),
    )
