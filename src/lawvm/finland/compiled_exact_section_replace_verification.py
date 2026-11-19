"""Independent verification of one Finland compiled-section product.

The checker is bound to one already checked member-effect population and one
finished compiled exact-section Replace account.  It reconstructs the finite
account from immutable typed fields with its own JSON and SHA-256 bindings.
It rechecks any immutable-base scope through the scope owner. It does not call
the adapter, inspect source text or live state, or authorize
planning, replay, history, serving, or any other later phase.
"""

from collections import Counter
from dataclasses import dataclass, replace
from enum import StrEnum
from hashlib import sha256 as _checker_sha256
import json as _checker_json
from typing import Never, final

from lawvm.core.canonical_intent import (
    CoverageMode,
    ExecutionContract,
    IntentKind,
    NodeTarget,
    Replace,
)
from lawvm.core.expression_account import (
    ExpressionAddressRef,
    LanguageTag,
    LegalExpressionRef,
    LegalWorkRef,
)
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.occupancy import OccupancyPolicy
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.source_witness import DigestWitness
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberInvalidInputCode,
    FinlandMemberInvalidInputCommitment,
    FinlandMemberInvalidInputKind,
    FinlandMemberPayloadBindingObservation,
    FinlandMemberPayloadLookupAttempt,
    FinlandMemberPayloadLookupTerminal,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    ConservedUpstreamResidual,
    ConservedUpstreamResidualKind,
    FinlandCompiledApplicabilityStatus,
    FinlandCompiledContextualBindingNeed,
    FinlandCompiledExactSectionReplaceAccount,
    FinlandCompiledExactSectionReplaceConstruction,
    FinlandCompiledExactSectionReplaceOccurrence,
    FinlandCompiledExactSectionReplaceSource,
    FinlandCompiledExactSectionReplaceSourceClaims,
    FinlandCompiledLineageStatus,
    FinlandCompiledMemberSourceRelation,
    FinlandCompiledOccurrenceCoverage,
    FinlandCompiledSourceTemporalStatus,
    NonPositiveMember,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionMemberReference,
    SourceExpressionScopeKind,
    source_expression_member_root,
)
from lawvm.finland.language import finland_sid_to_work_ref
from lawvm.finland.payload_realization_binding import (
    PayloadRealizationBinding,
    PayloadRealizationBindingStatus,
    PayloadRealizationRelation,
)
from lawvm.finland.scope import checked_whole_section_replace_address
from lawvm.finland.scoped_section_resolver import is_checked_whole_section_path
from lawvm.finland.source_coordinate_provenance import (
    FinlandSourceByteSpan,
    FinlandSourceCoordinateMember,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceFormulaOccurrenceAccount,
    FinlandSourceRevisionPhysicalOccurrence,
)
from lawvm.substrate.canonical_json import JsonValue


FINLAND_COMPILED_EXACT_SECTION_REPLACE_CHECKER_ID = (
    "lawvm.finland.compiled_exact_section_replace_independent_checker.v1"
)
FINLAND_COMPILED_EXACT_SECTION_REPLACE_CHECKER_BOUNDARY = "checked_member_effect_population_and_compiled_account.v1"

_OCCURRENCE_DOMAIN = "fi.compiled_exact_section_replace_occurrence.v1"
_ACTION_DOMAIN = "fi.amendment_member_replace_action.v1"
_SUCCESS_POPULATION_DOMAIN = "fi.compiled_exact_section_replace_success_population.v1"
_ACCOUNT_DOMAIN = "fi.compiled_exact_section_replace_account.v1"
_UPSTREAM_RESIDUAL_DOMAIN = "fi.compiled_exact_section_replace_residual.v1"
_PAYLOAD_VALUE_DOMAIN = "fi.amendment_member_payload_value.v1"
_COMPILED_PROFILE_ID = "lawvm.fi.compiled_exact_whole_section_replace.v1"
_PRODUCER_ID = "lawvm.finland.member_effect_to_compiled_exact_section_replace_adapter.v1"
_JURISDICTION = "FI"
_MAX_DECLARED_MEMBERS = 64
_MAX_SOURCE_BYTE_SEGMENTS = 64
_MAX_SOURCE_EVIDENCE_REFS = 64
_MAX_BINDING_PROOF_REFS = 64


class FinlandCompiledPositiveRelation(StrEnum):
    """Closed checker-owned grammar for one positive compiled member."""

    FORMULA_ACCOUNT = "formula_account"
    POPULATION_SOURCE_ROOTS = "population_source_roots"
    MEMBER_IDENTITY = "member_identity"
    LOOKUP_CARDINALITY = "lookup_cardinality"
    MEMBER_ACCEPTED = "member_accepted"
    MEMBER_REFERENCE_SHAPE = "member_reference_shape"
    MEMBER_SCOPE = "member_scope"
    FORMULA_SOURCE = "formula_source"
    MEMBER_COORDINATE = "member_coordinate"
    MEMBER_ATTEMPT = "member_attempt"
    PAYLOAD_BINDING = "payload_binding"
    PAYLOAD_VALUE = "payload_value"
    REPLACE_ACTION = "replace_action"
    SOURCE_CLAIMS = "source_claims"


FINLAND_COMPILED_POSITIVE_RELATION_NAMES = tuple(relation.value for relation in FinlandCompiledPositiveRelation)


class FinlandCompiledExactSectionReplaceDisagreementCode(StrEnum):
    """Closed failure families for the finite compiled-account proposition."""

    PRODUCT_SPECIES = "product_species"
    SUBJECT = "subject"
    TERMINAL_CARDINALITY = "terminal_cardinality"
    TERMINAL_EXCLUSIVITY = "terminal_exclusivity"
    TERMINAL_SELECTION = "terminal_selection"
    SOURCE_JOIN = "source_join"
    PAYLOAD_JOIN = "payload_join"
    ACTION_JOIN = "action_join"
    SOURCE_CLAIMS = "source_claims"
    INTRINSIC_COLLISION = "intrinsic_collision"
    RESIDUAL_ACCOUNTING = "residual_accounting"
    COVERAGE = "coverage"
    ROOT_MISMATCH = "root_mismatch"
    MALFORMED_PRIMITIVE = "malformed_primitive"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCompiledExactSectionReplaceVerificationDisagreement:
    """One typed reason the supplied product did not reconstruct."""

    code: FinlandCompiledExactSectionReplaceDisagreementCode
    path: str
    detail: str
    checker_id: str = FINLAND_COMPILED_EXACT_SECTION_REPLACE_CHECKER_ID


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCompiledExactSectionReplaceVerificationAgreement:
    """Nonauthorizing agreement for one exact checked population subject."""

    checker_id: str
    boundary: str
    checked_population_root: str
    occurrence_ids: tuple[str, ...]
    replace_action_roots: tuple[str, ...]
    successful_population_root: str
    account_root: str
    input_member_total: int
    positive_terminal_total: int
    non_positive_terminal_total: int
    upstream_residual_terminal_total: int


type FinlandCompiledExactSectionReplaceVerificationResult = (
    FinlandCompiledExactSectionReplaceVerificationAgreement | FinlandCompiledExactSectionReplaceVerificationDisagreement
)


@final
class _VerificationFailure(ValueError):
    def __init__(
        self,
        *,
        code: FinlandCompiledExactSectionReplaceDisagreementCode,
        path: str,
        detail: str,
    ) -> None:
        self.code = code
        self.path = path
        self.detail = detail
        super().__init__(f"{code.value}:{path}:{detail}")


@dataclass(frozen=True, slots=True, order=True)
class _ResidualKey:
    """Checker-local coordinate for account-local residual multiplicity.

    The occurrence index and residual ID derived from this coordinate are not
    source occurrence IDs, cross-run correspondence, deduplication keys, legal
    or operation identities, or durable public identifiers.
    """

    residual_kind: str
    source_order: int
    unit_root: str
    unit_occurrence_index: int


@dataclass(frozen=True, slots=True)
class _ExpectedResidual:
    key: _ResidualKey
    excess_lookup_attempt: FinlandMemberPayloadLookupAttempt | None
    invalid_input_commitment: FinlandMemberInvalidInputCommitment | None


@dataclass(frozen=True, slots=True, order=True)
class _SuccessPair:
    occurrence_id: str
    replace_action_root: str


@dataclass(frozen=True, slots=True)
class _PositiveRelationResult:
    relation: FinlandCompiledPositiveRelation
    holds: bool


@dataclass(frozen=True, slots=True)
class _InvalidInputCommitmentValue:
    """Exact primitive preimage of one retained invalid-input commitment."""

    input_kind: str
    failure_code: str
    supplied_root: str | None
    recomputed_root: str | None


def _fail(
    code: FinlandCompiledExactSectionReplaceDisagreementCode,
    path: str,
    detail: str,
) -> Never:
    raise _VerificationFailure(code=code, path=path, detail=detail)


def _require_text(value: object, *, path: str, maximum: int = 400) -> str:
    if type(value) is not str or not value or value != value.strip() or len(value) > maximum:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
            path,
            "value must be bounded exact non-blank text",
        )
    return value


def _require_root(value: object, *, path: str) -> str:
    if (
        type(value) is not str
        or len(value) != 71
        or not value.startswith("sha256:")
        or any(character not in "0123456789abcdef" for character in value[7:])
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
            path,
            "value must be a lowercase sha256 digest",
        )
    return value


def _require_exact_primitive(value: object, *, path: str) -> None:
    pending: list[tuple[object, str]] = [(value, path)]
    while pending:
        candidate, candidate_path = pending.pop()
        candidate_type = type(candidate)
        if isinstance(candidate, str):
            if candidate_type is not str:
                _fail(
                    FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
                    candidate_path,
                    "string primitives must use the exact builtin species",
                )
            for index, character in enumerate(candidate):
                code_point = ord(character)
                if 0xD800 <= code_point <= 0xDFFF:
                    _fail(
                        FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
                        f"{candidate_path}[{index}]",
                        "Unicode surrogate code point is forbidden",
                    )
            continue
        if candidate is None or candidate_type is bool or candidate_type is int:
            continue
        if isinstance(candidate, list):
            if candidate_type is not list:
                _fail(
                    FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
                    candidate_path,
                    "array primitives must use the exact builtin species",
                )
            pending.extend(
                (nested, f"{candidate_path}[{index}]") for index, nested in reversed(tuple(enumerate(candidate)))
            )
            continue
        if isinstance(candidate, dict):
            if candidate_type is not dict:
                _fail(
                    FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
                    candidate_path,
                    "mapping primitives must use the exact builtin species",
                )
            for key, nested in candidate.items():
                if type(key) is not str:
                    _fail(
                        FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
                        f"{candidate_path}.<key>",
                        "mapping keys must be exact strings",
                    )
                for index, character in enumerate(key):
                    code_point = ord(character)
                    if 0xD800 <= code_point <= 0xDFFF:
                        _fail(
                            FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
                            f"{candidate_path}.<key>[{index}]",
                            "Unicode surrogate code point is forbidden",
                        )
                pending.append((nested, f"{candidate_path}.{key}"))
            continue
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
            candidate_path,
            "value is not an exact canonical JSON primitive species",
        )


def _escape_non_ascii_bmp(value: str) -> str:
    return "".join(f"\\u{ord(character):04x}" if 0x80 <= ord(character) <= 0xFFFF else character for character in value)


def _canonical_bytes(value: JsonValue) -> bytes:
    _require_exact_primitive(value, path="canonical_json")
    try:
        encoded = _checker_json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (RecursionError, TypeError, ValueError) as error:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
            "canonical_json",
            f"canonical encoding failed: {type(error).__name__}",
        )
    return _escape_non_ascii_bmp(encoded).encode("utf-8")


def _leaf_hash(domain: str, body: JsonValue) -> str:
    digest = _checker_sha256()
    digest.update(b"lawvm:" + domain.encode("utf-8") + b"\x00")
    digest.update(_canonical_bytes(body))
    return "sha256:" + digest.hexdigest()


def _address_projection(address: LegalAddress, *, path: str) -> dict[str, JsonValue]:
    if type(address) is not LegalAddress:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            path,
            "address must be exactly LegalAddress",
        )
    if type(address.path) is not tuple or type(address.ordinals) is not tuple:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
            path,
            "address path and ordinals must be tuples",
        )
    path_rows: list[JsonValue] = []
    for index, segment in enumerate(address.path):
        if (
            type(segment) is not tuple
            or len(segment) != 2
            or type(segment[0]) is not str
            or type(segment[1]) is not str
        ):
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
                f"{path}.path[{index}]",
                "address segment must contain two exact strings",
            )
        path_rows.append([segment[0], segment[1]])
    ordinal_rows: list[JsonValue] = []
    for index, ordinal in enumerate(address.ordinals):
        if (
            type(ordinal) is not tuple
            or len(ordinal) != 2
            or type(ordinal[0]) is not str
            or type(ordinal[1]) is not int
        ):
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
                f"{path}.ordinals[{index}]",
                "address ordinal must contain exact kind and integer",
            )
        ordinal_rows.append([ordinal[0], ordinal[1]])
    if address.root is not None and type(address.root) is not str:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
            f"{path}.root",
            "address root must be exact text or null",
        )
    return {
        "root": address.root,
        "path": path_rows,
        "ordinals": ordinal_rows,
        "special": address.special.value if address.special is not None else None,
    }


def _require_exact_section_address(
    address: LegalAddress,
    *,
    label: str,
    path: str,
) -> None:
    if (
        type(address) is not LegalAddress
        or address.root is not None
        or address.special is not None
        or address.ordinals != ()
        or not is_checked_whole_section_path(address.path)
        or address.path[-1][1] != label
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            path,
            "address must identify the exact declared section",
        )


def _member_projection(
    member: SourceExpressionMemberReference,
    *,
    path: str,
) -> dict[str, JsonValue]:
    if type(member) is not SourceExpressionMemberReference:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            path,
            "source member must be exactly typed",
        )
    if (
        member.chapter_scope.kind is not SourceExpressionScopeKind.UNSPECIFIED
        or member.part_scope.kind is not SourceExpressionScopeKind.UNSPECIFIED
        or member.subreferences != ()
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            path,
            "positive source member is outside the exact whole-section profile",
        )
    return {
        "label": _require_text(member.label, path=f"{path}.label", maximum=80),
        "scope": {
            "chapter": {
                "kind": member.chapter_scope.kind.value,
                "value": member.chapter_scope.value,
            },
            "part": {
                "kind": member.part_scope.kind.value,
                "value": member.part_scope.value,
            },
        },
        "subreferences": [],
    }


def _coordinate_projection(
    coordinate: FinlandSourceCoordinateMember,
    *,
    path: str,
) -> dict[str, JsonValue]:
    if type(coordinate) is not FinlandSourceCoordinateMember:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            path,
            "source coordinate must be exactly typed",
        )
    if type(coordinate.source_byte_span) is not FinlandSourceByteSpan:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.source_byte_span",
            "source byte span must be exactly typed",
        )
    segments = coordinate.source_byte_span.segments
    if type(segments) is not tuple or not 1 <= len(segments) <= _MAX_SOURCE_BYTE_SEGMENTS:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.source_byte_span",
            "source byte segments have invalid cardinality",
        )
    projected_segments: list[JsonValue] = []
    for index, segment in enumerate(sorted(segments)):
        if (
            type(segment) is not tuple
            or len(segment) != 2
            or type(segment[0]) is not int
            or type(segment[1]) is not int
        ):
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
                f"{path}.source_byte_span[{index}]",
                "source byte segment must contain two exact integers",
            )
        projected_segments.append([segment[0], segment[1]])
    return {
        "source_byte_segments": projected_segments,
        "quote_hash": _require_root(coordinate.quote_hash, path=f"{path}.quote_hash"),
    }


def _binding_projection(
    binding: PayloadRealizationBinding,
    *,
    path: str,
) -> dict[str, JsonValue]:
    if type(binding) is not PayloadRealizationBinding:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            path,
            "payload binding must be exactly typed",
        )
    expression_address = binding.payload_expression_ref
    if type(expression_address) is not ExpressionAddressRef:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.payload_expression_ref",
            "payload expression address must be exactly typed",
        )
    expression = expression_address.expression
    if type(expression) is not LegalExpressionRef:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.payload_expression_ref.expression",
            "payload expression must be exactly typed",
        )
    if type(expression.work) is not LegalWorkRef or type(expression.language) is not LanguageTag:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.payload_expression_ref.expression",
            "payload expression work and language must be exactly typed",
        )
    digest = binding.payload_subtree_digest
    if type(digest) is not DigestWitness:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.payload_subtree_digest",
            "proved binding must carry an exact digest witness",
        )
    if (
        type(binding.proof_refs) is not tuple
        or not 1 <= len(binding.proof_refs) <= _MAX_BINDING_PROOF_REFS
        or any(type(reference) is not str or not reference for reference in binding.proof_refs)
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.proof_refs",
            "proved binding proof references have invalid shape",
        )
    work = expression.work
    return {
        "effect_occurrence_id": _require_text(
            binding.effect_occurrence_id,
            path=f"{path}.effect_occurrence_id",
        ),
        "legal_target": _address_projection(binding.legal_target, path=f"{path}.legal_target"),
        "payload_expression": {
            "work": {
                "jurisdiction": _require_text(work.jurisdiction, path=f"{path}.work.jurisdiction", maximum=20),
                "work_kind": _require_text(work.work_kind, path=f"{path}.work.work_kind", maximum=40),
                "local_id": _require_text(work.local_id, path=f"{path}.work.local_id", maximum=100),
                "canonical_id": _require_text(
                    work.canonical_id,
                    path=f"{path}.work.canonical_id",
                    maximum=160,
                ),
            },
            "language": _require_text(
                expression.language.value,
                path=f"{path}.language",
                maximum=40,
            ),
            "address": _address_projection(
                expression_address.address,
                path=f"{path}.payload_expression_ref.address",
            ),
        },
        "payload_source_address": _address_projection(
            binding.payload_source_address,
            path=f"{path}.payload_source_address",
        ),
        "payload_source_unit_id": _require_text(
            binding.payload_source_unit_id,
            path=f"{path}.payload_source_unit_id",
        ),
        "relation": binding.relation.value,
        "binding_status": binding.binding_status.value,
        "payload_subtree_digest": {
            "algorithm": _require_text(
                digest.digest_algorithm,
                path=f"{path}.payload_subtree_digest.algorithm",
                maximum=20,
            ),
            "digest": _require_text(
                digest.digest,
                path=f"{path}.payload_subtree_digest.digest",
                maximum=128,
            ),
        },
        "validator_rule_id": _require_text(
            binding.validator_rule_id,
            path=f"{path}.validator_rule_id",
        ),
    }


def _payload_value_root(payload: IRNode, *, path: str) -> str:
    if type(payload) is not IRNode:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            path,
            "payload must be exactly IRNode",
        )
    try:
        tree = payload.to_jsonable_dict()
    except (AttributeError, RecursionError, TypeError, ValueError) as error:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            path,
            f"IRNode projection failed: {type(error).__name__}",
        )
    _require_exact_primitive(tree, path=f"{path}.tree")
    return _leaf_hash(
        _PAYLOAD_VALUE_DOMAIN,
        {
            "attrs": "included_complete",
            "child_order": "document_order",
            "canonical_json_profile": "lawvm.canonical_json.v1",
            "tree": tree,
        },
    )


def _contract_projection(
    contract: ExecutionContract,
    *,
    path: str,
) -> dict[str, JsonValue]:
    if type(contract) is not ExecutionContract or type(contract.occupancy) is not OccupancyPolicy:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
            path,
            "execution contract must be exactly typed",
        )
    policy = contract.occupancy
    if (
        contract.coverage is not CoverageMode.EXACT
        or contract.insert_order is not None
        or contract.placeholder is not None
        or policy != OccupancyPolicy.same_slot_replace()
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
            path,
            "Replace contract is outside the exact same-slot profile",
        )
    return {
        "occupancy": {
            "primary_expected_from": sorted(value.value for value in policy.primary_expected_from),
            "allowed_from": sorted(value.value for value in policy.allowed_from),
            "result": policy.result.value,
        },
        "coverage": contract.coverage.value,
        "insert_order": None,
        "placeholder": None,
    }


def _replace_action_root(
    replace_value: Replace,
    *,
    payload_value_root: str,
    label: str,
    path: str,
) -> str:
    if type(replace_value) is not Replace or replace_value.kind is not IntentKind.REPLACE:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
            path,
            "action must be exactly Replace",
        )
    if type(replace_value.target) is not NodeTarget:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
            f"{path}.target",
            "Replace target must be exactly NodeTarget",
        )
    _require_exact_section_address(
        replace_value.target.address,
        label=label,
        path=f"{path}.target.address",
    )
    replace_payload = replace_value.payload
    if type(replace_payload) is not IRNode:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
            f"{path}.payload",
            "Replace payload must be exactly IRNode",
        )
    replace_payload_root = _payload_value_root(
        replace_payload,
        path=f"{path}.payload",
    )
    if replace_payload_root != payload_value_root:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
            f"{path}.payload",
            "Replace payload does not equal the compiled payload value",
        )
    return _leaf_hash(
        _ACTION_DOMAIN,
        {
            "kind": replace_value.kind.value,
            "target": _address_projection(
                replace_value.target.address,
                path=f"{path}.target.address",
            ),
            "payload_value_root": payload_value_root,
            "contract": _contract_projection(replace_value.contract, path=f"{path}.contract"),
        },
    )


def _grammar_formula_account_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del member, attempt, terminal
    formula_account = population.formula_account
    return (
        type(formula_account) is FinlandSourceFormulaOccurrenceAccount
        and not population.invalid_input_commitments
        and formula_account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
        and type(formula_account.occurrence) is FinlandSourceRevisionPhysicalOccurrence
        and formula_account.source_witness_record_leaf_hash is not None
    )


def _grammar_population_source_roots_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del member, attempt, terminal
    return (
        population.source_expression_observation_root is not None and population.coordinate_observation_root is not None
    )


def _grammar_member_identity_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del population, attempt, terminal
    return (
        member.disposition
        not in {
            FinlandAmendmentMemberDisposition.UNACCOUNTED,
            FinlandAmendmentMemberDisposition.CONTRADICTION,
        }
        and member.member_reference is not None
        and member.coordinate_member is not None
    )


def _grammar_lookup_cardinality_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del member, attempt, terminal
    lookup_account = population.payload_lookup_account
    return lookup_account.supplied_count <= lookup_account.expected_count


def _grammar_member_accepted_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del population, attempt, terminal
    return member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED


def _grammar_member_reference_shape_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del population, attempt, terminal
    member_reference = member.member_reference
    return type(member_reference) is SourceExpressionMemberReference and not member_reference.subreferences


def _grammar_member_scope_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del population, attempt, terminal
    member_reference = member.member_reference
    return (
        type(member_reference) is SourceExpressionMemberReference
        and member_reference.chapter_scope.kind is SourceExpressionScopeKind.UNSPECIFIED
        and member_reference.part_scope.kind is SourceExpressionScopeKind.UNSPECIFIED
    )


def _grammar_formula_source_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del member, attempt
    formula_account = population.formula_account
    if type(formula_account) is not FinlandSourceFormulaOccurrenceAccount:
        return False
    formula_occurrence = formula_account.occurrence
    if (
        type(formula_occurrence) is not FinlandSourceRevisionPhysicalOccurrence
        or len(formula_occurrence.source_evidence_refs) > _MAX_SOURCE_EVIDENCE_REFS
    ):
        return False
    if terminal is None:
        return True
    occurrence = terminal.occurrence
    if (
        type(occurrence) is not FinlandCompiledExactSectionReplaceOccurrence
        or type(occurrence.source) is not FinlandCompiledExactSectionReplaceSource
    ):
        return False
    source = occurrence.source
    return source.request == population.request and source.formula_account == formula_account


def _grammar_member_coordinate_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del attempt
    member_reference = member.member_reference
    coordinate = member.coordinate_member
    expected_labels = population.request.source_expression_request.expected_labels
    if (
        type(member_reference) is not SourceExpressionMemberReference
        or type(coordinate) is not FinlandSourceCoordinateMember
        or member_reference.source_order != coordinate.source_order
        or member_reference.label != coordinate.label
        or member_reference.label != member.label
        or member_reference.source_order >= len(expected_labels)
        or expected_labels[member_reference.source_order] != member.label
        or not 1 <= len(coordinate.source_byte_span.segments) <= _MAX_SOURCE_BYTE_SEGMENTS
    ):
        return False
    if terminal is None:
        return True
    occurrence = terminal.occurrence
    if (
        type(occurrence) is not FinlandCompiledExactSectionReplaceOccurrence
        or type(occurrence.source) is not FinlandCompiledExactSectionReplaceSource
    ):
        return False
    source = occurrence.source
    return source.member == member_reference and source.coordinate == coordinate


def _grammar_member_attempt_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    member_reference = member.member_reference
    if (
        type(member_reference) is not SourceExpressionMemberReference
        or attempt.terminal is not FinlandMemberPayloadLookupTerminal.OBSERVED
        or member_reference.source_order != attempt.source_order
        or attempt.member_label != member.label
        or attempt.member_reference != member_reference
    ):
        return False
    if terminal is None:
        return True
    relation = terminal.source_relation
    return (
        type(relation) is FinlandCompiledMemberSourceRelation
        and relation.source_order == member_reference.source_order
        and relation.member_effect == member
        and relation.lookup_attempt == attempt
        and type(relation.invalid_input_commitments) is tuple
        and Counter(relation.invalid_input_commitments) == Counter(population.invalid_input_commitments)
    )


def _grammar_payload_binding_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    member_reference = member.member_reference
    observation = member.payload_binding_observation
    if (
        type(member_reference) is not SourceExpressionMemberReference
        or type(observation) is not FinlandMemberPayloadBindingObservation
        or attempt.payload_binding_observation != observation
    ):
        return False
    formula_account = population.formula_account
    if type(formula_account) is not FinlandSourceFormulaOccurrenceAccount:
        return False
    formula_occurrence = formula_account.occurrence
    if type(formula_occurrence) is not FinlandSourceRevisionPhysicalOccurrence:
        return False
    binding = observation.binding
    expected_target = LegalAddress(path=(("section", member.label),))
    query = observation.lookup.query
    if (
        type(binding) is not PayloadRealizationBinding
        or not 1 <= len(binding.proof_refs) <= _MAX_BINDING_PROOF_REFS
        or binding.binding_status is not PayloadRealizationBindingStatus.PROVED
        or binding.relation is not PayloadRealizationRelation.IDENTICAL_ADDRESS
        or observation.operation_address != expected_target
        or binding.legal_target != expected_target
        or binding.payload_source_address != expected_target
        or binding.payload_expression_ref.address != expected_target
        or query.unit_kind != "section"
        or query.label != member.label
        or query.chapter != member_reference.chapter_scope.value
        or query.part != member_reference.part_scope.value
        or observation.lookup.candidate_unit_ids != (binding.payload_source_unit_id,)
        or observation.lookup.lookup_status != "unique"
        or observation.lookup.body_lookup_status != "unique"
        or observation.lookup.payload_basis != "body_inventory"
        or observation.lookup.binding != binding
        or observation.formula_source_artifact_id != population.request.profile.source_artifact_id
        or observation.formula_source_revision_id != formula_occurrence.source_revision_id
        or observation.formula_manifestation_id != formula_occurrence.manifestation_id
        or observation.formula_occurrence_id != formula_occurrence.physical_occurrence_id
        or binding.payload_expression_ref.expression.work
        != finland_sid_to_work_ref(population.request.profile.source_artifact_id)
        or type(binding.payload_subtree_digest) is not DigestWitness
        or binding.payload_subtree_digest != observation.payload_expression_digest
        or observation.native_source_digest.digest_algorithm != "sha256"
        or f"sha256:{observation.native_source_digest.digest}" != formula_occurrence.source_revision_id
        or observation.payload_expression_digest.digest_algorithm != "sha256"
    ):
        return False
    if terminal is None:
        return True
    occurrence = terminal.occurrence
    return (
        type(occurrence) is FinlandCompiledExactSectionReplaceOccurrence
        and type(occurrence.source) is FinlandCompiledExactSectionReplaceSource
        and occurrence.source.payload_binding_observation == observation
    )


def _grammar_payload_value_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del population
    payload = member.payload
    payload_value_root = member.payload_value_root
    if (
        type(payload) is not IRNode
        or type(payload_value_root) is not str
        or payload.kind is not IRNodeKind.SECTION
        or payload.label != member.label
        or payload_value_root != _payload_value_root(payload, path="positive_grammar.member.payload")
        or attempt.payload_value_root != payload_value_root
        or type(attempt.detached_payload) is not IRNode
        or attempt.detached_payload != payload
        or _payload_value_root(
            attempt.detached_payload,
            path="positive_grammar.attempt.detached_payload",
        )
        != payload_value_root
    ):
        return False
    if terminal is None:
        return True
    occurrence = terminal.occurrence
    if (
        type(occurrence) is not FinlandCompiledExactSectionReplaceOccurrence
        or type(occurrence.construction) is not FinlandCompiledExactSectionReplaceConstruction
    ):
        return False
    construction = occurrence.construction
    return (
        construction.payload_value_root == payload_value_root
        and construction.payload == payload
        and _payload_value_root(
            construction.payload,
            path="positive_grammar.construction.payload",
        )
        == payload_value_root
    )


def _grammar_replace_action_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del attempt
    payload = member.payload
    payload_value_root = member.payload_value_root
    replace_value = member.replace_intent
    replace_action_root = member.replace_action_root
    expected_target = LegalAddress(path=(("section", member.label),))
    exact_contract = ExecutionContract(
        occupancy=OccupancyPolicy.same_slot_replace(),
        coverage=CoverageMode.EXACT,
        insert_order=None,
        placeholder=None,
    )
    if (
        type(payload) is not IRNode
        or type(payload_value_root) is not str
        or type(replace_value) is not Replace
        or type(replace_action_root) is not str
        or replace_value.kind is not IntentKind.REPLACE
        or type(replace_value.target) is not NodeTarget
        or replace_value.target.address != expected_target
        or type(replace_value.payload) is not IRNode
        or replace_value.payload != payload
        or _payload_value_root(
            replace_value.payload,
            path="positive_grammar.member.replace_value.payload",
        )
        != payload_value_root
        or replace_value.contract != exact_contract
        or _replace_action_root(
            replace_value,
            payload_value_root=payload_value_root,
            label=member.label,
            path="positive_grammar.member.replace_value",
        )
        != replace_action_root
    ):
        return False
    if terminal is None:
        return True
    occurrence = terminal.occurrence
    if (
        type(occurrence) is not FinlandCompiledExactSectionReplaceOccurrence
        or type(occurrence.construction) is not FinlandCompiledExactSectionReplaceConstruction
        or type(occurrence.source) is not FinlandCompiledExactSectionReplaceSource
    ):
        return False
    construction = occurrence.construction
    return (
        construction.affected_work_id == population.request.affected_work_id
        and construction.replace_value == replace(replace_value, target=construction.target)
        and occurrence.source.payload_binding_observation.operation_address == expected_target
        and occurrence.source.payload_binding_observation.binding.legal_target == expected_target
    )


def _grammar_source_claims_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del population, member, attempt
    if terminal is None:
        return True
    occurrence = terminal.occurrence
    if type(occurrence) is not FinlandCompiledExactSectionReplaceOccurrence:
        return False
    claims = occurrence.source_claims
    return (
        type(claims) is FinlandCompiledExactSectionReplaceSourceClaims
        and claims.temporal is FinlandCompiledSourceTemporalStatus.NOT_COMPUTED
        and claims.applicability is FinlandCompiledApplicabilityStatus.NOT_COMPUTED
        and claims.lineage is FinlandCompiledLineageStatus.NOT_ASSERTED
        and claims.contextual_binding_need is FinlandCompiledContextualBindingNeed.NOT_REQUIRED
    )


def _positive_relation_holds(
    relation: FinlandCompiledPositiveRelation,
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    predicates = {
        FinlandCompiledPositiveRelation.FORMULA_ACCOUNT: _grammar_formula_account_relation_holds,
        FinlandCompiledPositiveRelation.POPULATION_SOURCE_ROOTS: _grammar_population_source_roots_relation_holds,
        FinlandCompiledPositiveRelation.MEMBER_IDENTITY: _grammar_member_identity_relation_holds,
        FinlandCompiledPositiveRelation.LOOKUP_CARDINALITY: _grammar_lookup_cardinality_relation_holds,
        FinlandCompiledPositiveRelation.MEMBER_ACCEPTED: _grammar_member_accepted_relation_holds,
        FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE: _grammar_member_reference_shape_relation_holds,
        FinlandCompiledPositiveRelation.MEMBER_SCOPE: _grammar_member_scope_relation_holds,
        FinlandCompiledPositiveRelation.FORMULA_SOURCE: _grammar_formula_source_relation_holds,
        FinlandCompiledPositiveRelation.MEMBER_COORDINATE: _grammar_member_coordinate_relation_holds,
        FinlandCompiledPositiveRelation.MEMBER_ATTEMPT: _grammar_member_attempt_relation_holds,
        FinlandCompiledPositiveRelation.PAYLOAD_BINDING: _grammar_payload_binding_relation_holds,
        FinlandCompiledPositiveRelation.PAYLOAD_VALUE: _grammar_payload_value_relation_holds,
        FinlandCompiledPositiveRelation.REPLACE_ACTION: _grammar_replace_action_relation_holds,
        FinlandCompiledPositiveRelation.SOURCE_CLAIMS: _grammar_source_claims_relation_holds,
    }
    return predicates[relation](
        population=population,
        member=member,
        attempt=attempt,
        terminal=terminal,
    )


def _positive_relation_results(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None = None,
) -> tuple[_PositiveRelationResult, ...]:
    """Evaluate the complete checker-owned positive grammar in precedence order."""

    results: list[_PositiveRelationResult] = []
    applicable = True
    for relation in FinlandCompiledPositiveRelation:
        holds = not applicable or _positive_relation_holds(
            relation,
            population=population,
            member=member,
            attempt=attempt,
            terminal=terminal,
        )
        results.append(_PositiveRelationResult(relation=relation, holds=holds))
        applicable = applicable and holds
    return tuple(results)


def _positive_relation_failure_disposition(
    relation: FinlandCompiledPositiveRelation,
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
) -> FinlandAmendmentMemberDisposition:
    if relation is FinlandCompiledPositiveRelation.FORMULA_ACCOUNT:
        formula_account = population.formula_account
        if formula_account is None or population.invalid_input_commitments:
            return FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        return FinlandAmendmentMemberDisposition.UNAVAILABLE
    if relation is FinlandCompiledPositiveRelation.POPULATION_SOURCE_ROOTS:
        return FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
    if relation is FinlandCompiledPositiveRelation.MEMBER_IDENTITY:
        if member.disposition in {
            FinlandAmendmentMemberDisposition.UNACCOUNTED,
            FinlandAmendmentMemberDisposition.CONTRADICTION,
        }:
            return member.disposition
        if member.member_reference is None:
            return FinlandAmendmentMemberDisposition.UNACCOUNTED
        return FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
    if relation is FinlandCompiledPositiveRelation.LOOKUP_CARDINALITY:
        return FinlandAmendmentMemberDisposition.CONTRADICTION
    if relation is FinlandCompiledPositiveRelation.MEMBER_ACCEPTED:
        return member.disposition
    if relation is FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE:
        return FinlandAmendmentMemberDisposition.UNSUPPORTED
    if relation is FinlandCompiledPositiveRelation.MEMBER_SCOPE:
        return FinlandAmendmentMemberDisposition.AMBIGUOUS
    if relation is FinlandCompiledPositiveRelation.MEMBER_ATTEMPT:
        if attempt.terminal in {
            FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
            FinlandMemberPayloadLookupTerminal.PAYLOAD_LOOKUP_FAILURE,
            FinlandMemberPayloadLookupTerminal.MISSING,
        }:
            return FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
        if attempt.terminal is FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE:
            failure = attempt.failure
            if failure is not None and failure.exception_type in {
                "PayloadValueUnavailable",
                "PayloadValueClosureResidual",
            }:
                return FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_UNAVAILABLE
    return FinlandAmendmentMemberDisposition.CONTRADICTION


def _expected_non_positive_disposition(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    scope_base: IRNode | None = None,
) -> FinlandAmendmentMemberDisposition | None:
    for result in _positive_relation_results(
        population=population,
        member=member,
        attempt=attempt,
    ):
        if not result.holds:
            return _positive_relation_failure_disposition(
                result.relation,
                population=population,
                member=member,
                attempt=attempt,
            )
    observation = member.payload_binding_observation
    if observation is None:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            "member.payload_binding_observation",
            "accepted member lacks its bare source selector",
        )
    if checked_whole_section_replace_address(observation.operation_address, scope_base) is None:
        return FinlandAmendmentMemberDisposition.UNAVAILABLE
    return None


def _relation(
    terminal: CompiledExactSectionReplace | NonPositiveMember,
    *,
    path: str,
) -> FinlandCompiledMemberSourceRelation:
    if type(terminal) is CompiledExactSectionReplace:
        relation = terminal.source_relation
    elif type(terminal) is NonPositiveMember:
        relation = terminal.source_relation
    else:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_EXCLUSIVITY,
            path,
            "member terminal is outside the closed algebra",
        )
    if type(relation) is not FinlandCompiledMemberSourceRelation:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_EXCLUSIVITY,
            f"{path}.source_relation",
            "member source relation must be exactly typed",
        )
    return relation


def _check_relation(
    relation: FinlandCompiledMemberSourceRelation,
    *,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    invalid_commitments: tuple[FinlandMemberInvalidInputCommitment, ...],
    source_order: int,
    path: str,
) -> None:
    if relation.source_order != source_order:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.source_order",
            "terminal relation has the wrong declared coordinate",
        )
    if relation.member_effect != member:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.member_effect",
            "terminal relation does not equal the checked member",
        )
    if relation.lookup_attempt != attempt:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.lookup_attempt",
            "terminal relation does not equal the checked lookup attempt",
        )
    if type(relation.invalid_input_commitments) is not tuple or any(
        type(commitment) is not FinlandMemberInvalidInputCommitment for commitment in relation.invalid_input_commitments
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.invalid_input_commitments",
            "terminal integrity relation is not exactly typed",
        )
    supplied_values = Counter(
        _invalid_input_commitment_value(
            commitment,
            path=f"{path}.invalid_input_commitments[{index}]",
        )
        for index, commitment in enumerate(relation.invalid_input_commitments)
    )
    expected_values = Counter(
        _invalid_input_commitment_value(
            commitment,
            path=f"checked_population.invalid_input_commitments[{index}]",
        )
        for index, commitment in enumerate(invalid_commitments)
    )
    if supplied_values != expected_values:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.invalid_input_commitments",
            "terminal relation lost or added upstream integrity evidence",
        )


def _invalid_input_commitment_value(
    commitment: FinlandMemberInvalidInputCommitment,
    *,
    path: str,
) -> _InvalidInputCommitmentValue:
    """Recompute one commitment from primitives before it enters a relation."""

    if type(commitment) is not FinlandMemberInvalidInputCommitment:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            path,
            "terminal integrity commitment is not exactly typed",
        )
    if type(commitment.input_kind) is not FinlandMemberInvalidInputKind:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.input_kind",
            "terminal integrity input kind is not exactly typed",
        )
    if type(commitment.failure_code) is not FinlandMemberInvalidInputCode:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.failure_code",
            "terminal integrity failure code is not exactly typed",
        )
    supplied_root = (
        None
        if commitment.supplied_root is None
        else _require_root(commitment.supplied_root, path=f"{path}.supplied_root")
    )
    recomputed_root = (
        None
        if commitment.recomputed_root is None
        else _require_root(commitment.recomputed_root, path=f"{path}.recomputed_root")
    )
    value = _InvalidInputCommitmentValue(
        input_kind=commitment.input_kind.value,
        failure_code=commitment.failure_code.value,
        supplied_root=supplied_root,
        recomputed_root=recomputed_root,
    )
    computed_commitment_root = _leaf_hash(
        "fi.amendment_member_invalid_input.v2",
        {
            "input_kind": value.input_kind,
            "failure_code": value.failure_code,
            "supplied_root": value.supplied_root,
            "recomputed_root": value.recomputed_root,
        },
    )
    if _require_root(commitment.commitment_root, path=f"{path}.commitment_root") != computed_commitment_root:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.commitment_root",
            "terminal integrity commitment root does not match its primitive preimage",
        )
    return value


def _check_source(
    source: FinlandCompiledExactSectionReplaceSource,
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    path: str,
) -> str:
    if type(source) is not FinlandCompiledExactSectionReplaceSource:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            path,
            "compiled source must be exactly typed",
        )
    if type(source.request) is not FinlandSourceFormulaOccurrenceRequest:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.request",
            "compiled request must be exactly typed",
        )
    if source.request != population.request:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SUBJECT,
            f"{path}.request",
            "compiled request is not bound to the checked population",
        )
    formula_account = population.formula_account
    if (
        type(source.formula_account) is not FinlandSourceFormulaOccurrenceAccount
        or source.formula_account != formula_account
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.formula_account",
            "compiled formula account is not the checked formula account",
        )
    if formula_account is None:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.formula_account",
            "positive terminal cannot use an absent formula account",
        )
    formula_occurrence = formula_account.occurrence
    witness_root = formula_account.source_witness_record_leaf_hash
    if (
        formula_account.disposition is not FinlandPhysicalOccurrenceDisposition.VERIFIED
        or type(formula_occurrence) is not FinlandSourceRevisionPhysicalOccurrence
        or witness_root is None
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.formula_account",
            "positive terminal requires one verified formula occurrence",
        )
    if len(formula_occurrence.source_evidence_refs) > _MAX_SOURCE_EVIDENCE_REFS:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.formula_account.occurrence.source_evidence_refs",
            "formula evidence references exceed the bounded profile",
        )
    if source.member != member.member_reference:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.member",
            "compiled source member is not the checked member",
        )
    if source.coordinate != member.coordinate_member:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.coordinate",
            "compiled source coordinate is not the checked coordinate",
        )
    if source.payload_binding_observation != member.payload_binding_observation:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.payload_binding_observation",
            "compiled payload observation is not the checked observation",
        )
    source_member = source.member
    coordinate = source.coordinate
    observation = source.payload_binding_observation
    if (
        type(source_member) is not SourceExpressionMemberReference
        or type(coordinate) is not FinlandSourceCoordinateMember
        or type(observation) is not FinlandMemberPayloadBindingObservation
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            path,
            "compiled positive source is incomplete",
        )
    if source_member.source_order != coordinate.source_order or source_member.label != coordinate.label:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            path,
            "compiled member and source coordinate do not join",
        )
    binding = observation.binding
    if type(binding) is not PayloadRealizationBinding:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.payload_binding_observation.binding",
            "compiled binding must be exactly typed",
        )
    expected_target = LegalAddress(path=(("section", source_member.label),))
    query = observation.lookup.query
    if (
        binding.binding_status is not PayloadRealizationBindingStatus.PROVED
        or binding.relation is not PayloadRealizationRelation.IDENTICAL_ADDRESS
        or observation.operation_address != expected_target
        or binding.legal_target != expected_target
        or binding.payload_source_address != expected_target
        or binding.payload_expression_ref.address != expected_target
        or query.unit_kind != "section"
        or query.label != source_member.label
        or query.chapter != source_member.chapter_scope.value
        or query.part != source_member.part_scope.value
        or observation.lookup.candidate_unit_ids != (binding.payload_source_unit_id,)
        or observation.lookup.lookup_status != "unique"
        or observation.lookup.body_lookup_status != "unique"
        or observation.lookup.payload_basis != "body_inventory"
        or observation.lookup.binding != binding
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.payload_binding_observation",
            "compiled member and payload correspondence do not join",
        )
    if (
        observation.formula_source_artifact_id != population.request.profile.source_artifact_id
        or observation.formula_source_revision_id != formula_occurrence.source_revision_id
        or observation.formula_manifestation_id != formula_occurrence.manifestation_id
        or observation.formula_occurrence_id != formula_occurrence.physical_occurrence_id
        or binding.payload_expression_ref.expression.work
        != finland_sid_to_work_ref(population.request.profile.source_artifact_id)
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.payload_binding_observation",
            "compiled payload correspondence does not join the selected formula",
        )
    binding_digest = binding.payload_subtree_digest
    if (
        type(binding_digest) is not DigestWitness
        or binding_digest != observation.payload_expression_digest
        or observation.native_source_digest.digest_algorithm != "sha256"
        or f"sha256:{observation.native_source_digest.digest}" != formula_occurrence.source_revision_id
        or observation.payload_expression_digest.digest_algorithm != "sha256"
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
            f"{path}.payload_binding_observation",
            "compiled source revision and payload digests do not join",
        )
    profile = source.request.profile
    return _leaf_hash(
        _OCCURRENCE_DOMAIN,
        {
            "schema": "lawvm.fi.compiled_exact_section_replace_occurrence.v1",
            "profile": {
                "compiled_profile_id": _COMPILED_PROFILE_ID,
                "jurisdiction": _JURISDICTION,
                "source_extraction_profile_id": profile.extraction_profile_id,
                "source_construction_family": profile.construction_family,
                "source_occurrence_discriminator": profile.occurrence_discriminator,
            },
            "affecting_work_id": source.request.affecting_work_id,
            "affected_work_id": source.request.affected_work_id,
            "formula_physical_occurrence_id": _require_root(
                formula_occurrence.physical_occurrence_id,
                path=f"{path}.formula_account.occurrence.physical_occurrence_id",
            ),
            "source_witness_record_leaf_hash": _require_root(
                witness_root,
                path=f"{path}.formula_account.source_witness_record_leaf_hash",
            ),
            "source_member": _member_projection(source_member, path=f"{path}.member"),
            "source_coordinate": _coordinate_projection(coordinate, path=f"{path}.coordinate"),
            "payload_correspondence": _binding_projection(
                binding,
                path=f"{path}.payload_binding_observation.binding",
            ),
        },
    )


def _check_claims(
    claims: FinlandCompiledExactSectionReplaceSourceClaims,
    *,
    path: str,
) -> None:
    if type(claims) is not FinlandCompiledExactSectionReplaceSourceClaims:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_CLAIMS,
            path,
            "source claims must be exactly typed",
        )
    if (
        claims.temporal is not FinlandCompiledSourceTemporalStatus.NOT_COMPUTED
        or claims.applicability is not FinlandCompiledApplicabilityStatus.NOT_COMPUTED
        or claims.lineage is not FinlandCompiledLineageStatus.NOT_ASSERTED
        or claims.contextual_binding_need is not FinlandCompiledContextualBindingNeed.NOT_REQUIRED
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_CLAIMS,
            path,
            "source nonclaims changed",
        )


def _check_construction(
    construction: FinlandCompiledExactSectionReplaceConstruction,
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    scope_base: IRNode | None,
    path: str,
) -> str:
    if type(construction) is not FinlandCompiledExactSectionReplaceConstruction:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
            path,
            "compiled construction must be exactly typed",
        )
    if construction.affected_work_id != population.request.affected_work_id:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SUBJECT,
            f"{path}.affected_work_id",
            "compiled action names the wrong affected work",
        )
    label = member.label
    if type(construction.target) is not NodeTarget:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
            f"{path}.target",
            "compiled target must be exactly NodeTarget",
        )
    _require_exact_section_address(
        construction.target.address,
        label=label,
        path=f"{path}.target.address",
    )
    if type(construction.payload) is not IRNode:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.payload",
            "compiled payload must be exactly IRNode",
        )
    if construction.payload.kind is not IRNodeKind.SECTION or construction.payload.label != label:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.payload",
            "compiled payload must be the declared section",
        )
    computed_payload_root = _payload_value_root(construction.payload, path=f"{path}.payload")
    supplied_payload_root = _require_root(
        construction.payload_value_root,
        path=f"{path}.payload_value_root",
    )
    if computed_payload_root != supplied_payload_root or supplied_payload_root != member.payload_value_root:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.payload_value_root",
            "compiled payload value does not join the checked member",
        )
    if type(member.payload) is not IRNode:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.payload",
            "checked positive member has no exact payload",
        )
    expected_member_payload_root = _payload_value_root(
        member.payload,
        path=f"{path}.checked_member_payload",
    )
    if computed_payload_root != expected_member_payload_root:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
            f"{path}.payload",
            "compiled payload is not the checked member payload value",
        )
    if construction.replace_value.target != construction.target:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
            f"{path}.replace_value.target",
            "compiled Replace target does not join the construction target",
        )
    computed_action_root = _replace_action_root(
        construction.replace_value,
        payload_value_root=computed_payload_root,
        label=label,
        path=f"{path}.replace_value",
    )
    supplied_action_root = _require_root(
        construction.replace_action_root,
        path=f"{path}.replace_action_root",
    )
    if computed_action_root != supplied_action_root:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
            f"{path}.replace_action_root",
            "compiled Replace action does not join the checked member",
        )
    source_intent = member.replace_intent
    if type(source_intent) is not Replace or type(source_intent.target) is not NodeTarget:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
            f"{path}.replace_value",
            "checked positive member has no Replace action",
        )
    expected_address = checked_whole_section_replace_address(
        source_intent.target.address, scope_base,
    )
    if (
        expected_address is None
        or construction.target.address != expected_address
        or construction.replace_value != replace(source_intent, target=construction.target)
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
            f"{path}.replace_value",
            "compiled Replace differs from the checked source action and immutable-base scope",
        )
    return computed_action_root


def _check_positive(
    terminal: CompiledExactSectionReplace,
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    invalid_commitments: tuple[FinlandMemberInvalidInputCommitment, ...],
    source_order: int,
    scope_base: IRNode | None,
    path: str,
) -> _SuccessPair:
    for result in _positive_relation_results(
        population=population,
        member=member,
        attempt=attempt,
        terminal=terminal,
    ):
        if result.holds:
            continue
        if result.relation in {
            FinlandCompiledPositiveRelation.FORMULA_SOURCE,
            FinlandCompiledPositiveRelation.MEMBER_COORDINATE,
            FinlandCompiledPositiveRelation.MEMBER_ATTEMPT,
        }:
            code = FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN
        elif result.relation in {
            FinlandCompiledPositiveRelation.PAYLOAD_BINDING,
            FinlandCompiledPositiveRelation.PAYLOAD_VALUE,
        }:
            code = FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN
        elif result.relation is FinlandCompiledPositiveRelation.REPLACE_ACTION:
            code = FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN
        elif result.relation is FinlandCompiledPositiveRelation.SOURCE_CLAIMS:
            code = FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_CLAIMS
        else:
            code = FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION
        _fail(
            code,
            f"{path}.positive_relation[{result.relation.value}]",
            f"positive grammar relation {result.relation.value} does not hold",
        )
    _check_relation(
        terminal.source_relation,
        member=member,
        attempt=attempt,
        invalid_commitments=invalid_commitments,
        source_order=source_order,
        path=f"{path}.source_relation",
    )
    occurrence = terminal.occurrence
    if type(occurrence) is not FinlandCompiledExactSectionReplaceOccurrence:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_EXCLUSIVITY,
            f"{path}.occurrence",
            "positive terminal must carry exactly one typed occurrence",
        )
    computed_occurrence_id = _check_source(
        occurrence.source,
        population=population,
        member=member,
        path=f"{path}.occurrence.source",
    )
    computed_action_root = _check_construction(
        occurrence.construction,
        population=population,
        member=member,
        scope_base=scope_base,
        path=f"{path}.occurrence.construction",
    )
    _check_claims(occurrence.source_claims, path=f"{path}.occurrence.source_claims")
    supplied_occurrence_id = _require_root(
        occurrence.occurrence_id,
        path=f"{path}.occurrence.occurrence_id",
    )
    if supplied_occurrence_id != computed_occurrence_id:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ROOT_MISMATCH,
            f"{path}.occurrence.occurrence_id",
            "intrinsic occurrence root is stale",
        )
    if occurrence.construction.affected_work_id != occurrence.source.request.affected_work_id:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SUBJECT,
            f"{path}.occurrence",
            "compiled source and action affected works do not join",
        )
    return _SuccessPair(
        occurrence_id=computed_occurrence_id,
        replace_action_root=computed_action_root,
    )


def _expected_residuals(
    population: FinlandAmendmentMemberEffectPopulation,
) -> list[_ExpectedResidual]:
    results: list[_ExpectedResidual] = []
    counts: dict[_ResidualKey, int] = {}
    lookup = population.payload_lookup_account
    excess_attempts = sorted(
        lookup.attempts[lookup.expected_count :],
        key=lambda attempt: (attempt.source_order, attempt.attempt_root),
    )
    for attempt in excess_attempts:
        base_key = _ResidualKey(
            residual_kind=ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT.value,
            source_order=attempt.source_order,
            unit_root=attempt.attempt_root,
            unit_occurrence_index=0,
        )
        occurrence_index = counts[base_key] if base_key in counts else 0
        counts[base_key] = occurrence_index + 1
        results.append(
            _ExpectedResidual(
                key=_ResidualKey(
                    residual_kind=base_key.residual_kind,
                    source_order=base_key.source_order,
                    unit_root=base_key.unit_root,
                    unit_occurrence_index=occurrence_index,
                ),
                excess_lookup_attempt=attempt,
                invalid_input_commitment=None,
            )
        )
    invalid_commitments = sorted(
        population.invalid_input_commitments,
        key=lambda commitment: (
            commitment.input_kind.value,
            commitment.failure_code.value,
            commitment.commitment_root,
        ),
    )
    for commitment in invalid_commitments:
        base_key = _ResidualKey(
            residual_kind=ConservedUpstreamResidualKind.INVALID_INPUT.value,
            source_order=-1,
            unit_root=commitment.commitment_root,
            unit_occurrence_index=0,
        )
        occurrence_index = counts[base_key] if base_key in counts else 0
        counts[base_key] = occurrence_index + 1
        results.append(
            _ExpectedResidual(
                key=_ResidualKey(
                    residual_kind=base_key.residual_kind,
                    source_order=base_key.source_order,
                    unit_root=base_key.unit_root,
                    unit_occurrence_index=occurrence_index,
                ),
                excess_lookup_attempt=None,
                invalid_input_commitment=commitment,
            )
        )
    return sorted(results, key=lambda result: result.key)


def _residual_key(
    residual: ConservedUpstreamResidual,
    *,
    population_root: str,
    path: str,
) -> _ResidualKey:
    if type(residual) is not ConservedUpstreamResidual:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.RESIDUAL_ACCOUNTING,
            path,
            "upstream residual must be exactly typed",
        )
    if residual.source_population_root != population_root:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SUBJECT,
            f"{path}.source_population_root",
            "upstream residual is bound to another population",
        )
    if type(residual.unit_occurrence_index) is not int or residual.unit_occurrence_index < 0:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.RESIDUAL_ACCOUNTING,
            f"{path}.unit_occurrence_index",
            "residual occurrence index must be a non-negative exact integer",
        )
    if residual.residual_kind is ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT:
        attempt = residual.excess_lookup_attempt
        if (
            type(attempt) is not FinlandMemberPayloadLookupAttempt
            or attempt.terminal is not FinlandMemberPayloadLookupTerminal.EXCESS
            or residual.invalid_input_commitment is not None
        ):
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.RESIDUAL_ACCOUNTING,
                path,
                "excess residual does not carry exactly one excess attempt",
            )
        source_order = attempt.source_order
        unit_root = attempt.attempt_root
    elif residual.residual_kind is ConservedUpstreamResidualKind.INVALID_INPUT:
        commitment = residual.invalid_input_commitment
        if type(commitment) is not FinlandMemberInvalidInputCommitment or residual.excess_lookup_attempt is not None:
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.RESIDUAL_ACCOUNTING,
                path,
                "invalid-input residual does not carry exactly one commitment",
            )
        source_order = -1
        unit_root = commitment.commitment_root
    else:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.RESIDUAL_ACCOUNTING,
            f"{path}.residual_kind",
            "upstream residual kind is outside the closed algebra",
        )
    key = _ResidualKey(
        residual_kind=residual.residual_kind.value,
        source_order=source_order,
        unit_root=_require_root(unit_root, path=f"{path}.unit_root"),
        unit_occurrence_index=residual.unit_occurrence_index,
    )
    computed_id = _leaf_hash(
        _UPSTREAM_RESIDUAL_DOMAIN,
        {
            "source_population_root": population_root,
            "residual_kind": key.residual_kind,
            "unit_root": key.unit_root,
            "unit_occurrence_index": key.unit_occurrence_index,
        },
    )
    if _require_root(residual.residual_id, path=f"{path}.residual_id") != computed_id:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ROOT_MISMATCH,
            f"{path}.residual_id",
            "upstream residual root is stale",
        )
    return key


def _check_residuals(
    supplied: tuple[ConservedUpstreamResidual, ...],
    *,
    population: FinlandAmendmentMemberEffectPopulation,
) -> list[ConservedUpstreamResidual]:
    if type(supplied) is not tuple:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PRODUCT_SPECIES,
            "product.upstream_residuals",
            "upstream residual collection must be a tuple",
        )
    supplied_rows: list[tuple[_ResidualKey, ConservedUpstreamResidual]] = []
    for index, residual in enumerate(supplied):
        key = _residual_key(
            residual,
            population_root=population.population_root,
            path=f"product.upstream_residuals[{index}]",
        )
        supplied_rows.append((key, residual))
    supplied_rows.sort(key=lambda row: row[0])
    expected = _expected_residuals(population)
    if len(supplied_rows) != len(expected):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.RESIDUAL_ACCOUNTING,
            "product.upstream_residuals",
            "upstream residual cardinality does not equal the checked denominator",
        )
    ordered: list[ConservedUpstreamResidual] = []
    for index, expected_row in enumerate(expected):
        supplied_key, supplied_residual = supplied_rows[index]
        if supplied_key != expected_row.key:
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.RESIDUAL_ACCOUNTING,
                f"product.upstream_residuals[{index}]",
                "upstream residual coordinate does not equal the checked unit",
            )
        if supplied_residual.excess_lookup_attempt != expected_row.excess_lookup_attempt:
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.RESIDUAL_ACCOUNTING,
                f"product.upstream_residuals[{index}].excess_lookup_attempt",
                "upstream residual does not retain the checked excess attempt",
            )
        if supplied_residual.invalid_input_commitment != expected_row.invalid_input_commitment:
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.RESIDUAL_ACCOUNTING,
                f"product.upstream_residuals[{index}].invalid_input_commitment",
                "upstream residual does not retain the checked invalid input",
            )
        ordered.append(supplied_residual)
    return ordered


def _terminal_projection(
    terminal: CompiledExactSectionReplace | NonPositiveMember,
    *,
    path: str,
) -> dict[str, JsonValue]:
    relation = _relation(terminal, path=path)
    member = relation.member_effect
    attempt = relation.lookup_attempt
    common: dict[str, JsonValue] = {
        "source_order": relation.source_order,
        "label": member.label,
        "member_effect_root": member.effect_root,
        "member_identity": member.member_identity,
        "source_expression_member_root": member.source_expression_member_root,
        "coordinate_member_root": member.coordinate_member_root,
        "lookup_attempt_root": attempt.attempt_root,
        "lookup_terminal": attempt.terminal.value,
        "integrity_commitment_roots": sorted(
            commitment.commitment_root for commitment in relation.invalid_input_commitments
        ),
        "detail": member.detail,
    }
    if type(terminal) is CompiledExactSectionReplace:
        common["terminal"] = "compiled_exact_section_replace"
        common["disposition"] = FinlandAmendmentMemberDisposition.ACCEPTED.value
        common["occurrence_id"] = terminal.occurrence.occurrence_id
        common["replace_action_root"] = terminal.occurrence.construction.replace_action_root
        return common
    if type(terminal) is NonPositiveMember:
        common["terminal"] = "non_positive_member"
        common["disposition"] = terminal.disposition.value
        common["occurrence_id"] = None
        common["replace_action_root"] = None
        return common
    _fail(
        FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_EXCLUSIVITY,
        path,
        "member terminal is outside the closed algebra",
    )


def _lookup_projection(attempt: FinlandMemberPayloadLookupAttempt) -> dict[str, JsonValue]:
    return {
        "source_order": attempt.source_order,
        "member_label": attempt.member_label,
        "terminal": attempt.terminal.value,
        "attempt_root": attempt.attempt_root,
        "member_root": (
            source_expression_member_root(attempt.member_reference) if attempt.member_reference is not None else None
        ),
        "payload_binding_observation_root": (
            attempt.payload_binding_observation.observation_root
            if attempt.payload_binding_observation is not None
            else None
        ),
        "payload_value_root": attempt.payload_value_root,
        "failure_root": attempt.failure.failure_root if attempt.failure is not None else None,
    }


def _invalid_input_projection(
    commitment: FinlandMemberInvalidInputCommitment,
) -> dict[str, JsonValue]:
    return {
        "input_kind": commitment.input_kind.value,
        "failure_code": commitment.failure_code.value,
        "supplied_root": commitment.supplied_root,
        "recomputed_root": commitment.recomputed_root,
        "commitment_root": commitment.commitment_root,
    }


def _coverage_projection(
    coverage: FinlandCompiledOccurrenceCoverage,
) -> dict[str, JsonValue]:
    return {
        "input_member_total": coverage.input_member_total,
        "member_terminal_total": coverage.member_terminal_total,
        "positive_terminal_total": coverage.positive_terminal_total,
        "non_positive_terminal_total": coverage.non_positive_terminal_total,
        "upstream_residual_input_total": coverage.upstream_residual_input_total,
        "upstream_residual_terminal_total": coverage.upstream_residual_terminal_total,
        "output_terminal_total": coverage.output_terminal_total,
    }


def _check_coverage(
    coverage: FinlandCompiledOccurrenceCoverage,
    *,
    input_member_total: int,
    positive_terminal_total: int,
    upstream_residual_total: int,
) -> None:
    if type(coverage) is not FinlandCompiledOccurrenceCoverage:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.COVERAGE,
            "product.coverage",
            "coverage must be exactly typed",
        )
    non_positive_total = input_member_total - positive_terminal_total
    expected_counts = (
        input_member_total,
        input_member_total,
        positive_terminal_total,
        non_positive_total,
        upstream_residual_total,
        upstream_residual_total,
        input_member_total + upstream_residual_total,
    )
    supplied_counts = (
        coverage.input_member_total,
        coverage.member_terminal_total,
        coverage.positive_terminal_total,
        coverage.non_positive_terminal_total,
        coverage.upstream_residual_input_total,
        coverage.upstream_residual_terminal_total,
        coverage.output_terminal_total,
    )
    if any(type(count) is not int or count < 0 for count in supplied_counts):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.COVERAGE,
            "product.coverage",
            "coverage fields must be non-negative exact integers",
        )
    if supplied_counts != expected_counts:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.COVERAGE,
            "product.coverage",
            "coverage does not equal the reconstructed complete account",
        )


def _verify(
    *,
    checked_population: FinlandAmendmentMemberEffectPopulation,
    product: FinlandCompiledExactSectionReplaceAccount,
) -> FinlandCompiledExactSectionReplaceVerificationAgreement:
    if type(checked_population) is not FinlandAmendmentMemberEffectPopulation:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PRODUCT_SPECIES,
            "checked_population",
            "checked population must be exactly typed",
        )
    check_finland_amendment_member_effect_population(checked_population)
    if type(product) is not FinlandCompiledExactSectionReplaceAccount:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PRODUCT_SPECIES,
            "product",
            "compiled product must be exactly typed",
        )
    if type(product.source_population) is not FinlandAmendmentMemberEffectPopulation:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PRODUCT_SPECIES,
            "product.source_population",
            "product source population must be exactly typed",
        )
    if product.scope_base is not None and type(product.scope_base) is not IRNode:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SUBJECT,
            "product.scope_base",
            "immutable-base scope requires exactly IRNode",
        )
    if (
        product.source_population.population_root != checked_population.population_root
        or product.source_population != checked_population
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.SUBJECT,
            "product.source_population",
            "compiled product is not bound to the exact checked population",
        )
    input_member_total = len(checked_population.members)
    if not 1 <= input_member_total <= _MAX_DECLARED_MEMBERS:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_CARDINALITY,
            "checked_population.members",
            "checked member denominator is outside the compiled profile bound",
        )
    terminals = product.member_terminals
    if type(terminals) is not tuple:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.PRODUCT_SPECIES,
            "product.member_terminals",
            "member terminals must be a tuple",
        )
    if len(terminals) != input_member_total:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_CARDINALITY,
            "product.member_terminals",
            "member terminal cardinality does not equal the checked denominator",
        )
    terminals_by_order: dict[int, CompiledExactSectionReplace | NonPositiveMember] = {}
    for index, terminal in enumerate(terminals):
        path = f"product.member_terminals[{index}]"
        if type(terminal) not in {CompiledExactSectionReplace, NonPositiveMember}:
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_EXCLUSIVITY,
                path,
                "member terminal is outside the closed algebra",
            )
        relation = _relation(terminal, path=path)
        source_order = relation.source_order
        if type(source_order) is not int or source_order < 0 or source_order >= input_member_total:
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_CARDINALITY,
                f"{path}.source_relation.source_order",
                "member terminal coordinate is outside the denominator",
            )
        if source_order in terminals_by_order:
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_EXCLUSIVITY,
                f"{path}.source_relation.source_order",
                "two member terminals claim one declared coordinate",
            )
        terminals_by_order[source_order] = terminal
    claimed_occurrence_ids: set[str] = set()
    for source_order in range(input_member_total):
        if source_order not in terminals_by_order:
            continue
        candidate = terminals_by_order[source_order]
        if type(candidate) is not CompiledExactSectionReplace:
            continue
        occurrence = candidate.occurrence
        if type(occurrence) is not FinlandCompiledExactSectionReplaceOccurrence:
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_EXCLUSIVITY,
                f"product.member_terminals.source_order[{source_order}].occurrence",
                "positive terminal must carry exactly one typed occurrence",
            )
        claimed_id = _require_root(
            occurrence.occurrence_id,
            path=(f"product.member_terminals.source_order[{source_order}].occurrence.occurrence_id"),
        )
        if claimed_id in claimed_occurrence_ids:
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.INTRINSIC_COLLISION,
                "product.member_terminals",
                "two positive rows claim one intrinsic source occurrence",
            )
        claimed_occurrence_ids.add(claimed_id)
    success_pairs: list[_SuccessPair] = []
    ordered_terminals: list[CompiledExactSectionReplace | NonPositiveMember] = []
    invalid_commitments = checked_population.invalid_input_commitments
    for source_order in range(input_member_total):
        if source_order not in terminals_by_order:
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_CARDINALITY,
                f"product.member_terminals.source_order[{source_order}]",
                "declared member has no terminal",
            )
        terminal = terminals_by_order[source_order]
        ordered_terminals.append(terminal)
        member = checked_population.members[source_order]
        attempt = checked_population.payload_lookup_account.attempts[source_order]
        path = f"product.member_terminals.source_order[{source_order}]"
        relation = _relation(terminal, path=path)
        expected_disposition = _expected_non_positive_disposition(
            population=checked_population,
            member=member,
            attempt=attempt,
            scope_base=product.scope_base,
        )
        if expected_disposition is None:
            if type(terminal) is not CompiledExactSectionReplace:
                _fail(
                    FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION,
                    path,
                    "eligible checked member lacks its positive terminal",
                )
            success_pairs.append(
                _check_positive(
                    terminal,
                    population=checked_population,
                    member=member,
                    attempt=attempt,
                    invalid_commitments=invalid_commitments,
                    source_order=source_order,
                    scope_base=product.scope_base,
                    path=path,
                )
            )
        else:
            _check_relation(
                relation,
                member=member,
                attempt=attempt,
                invalid_commitments=invalid_commitments,
                source_order=source_order,
                path=f"{path}.source_relation",
            )
            if type(terminal) is not NonPositiveMember:
                _fail(
                    FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION,
                    path,
                    "non-positive checked member carries an occurrence",
                )
            if (
                type(terminal.disposition) is not FinlandAmendmentMemberDisposition
                or terminal.disposition is not expected_disposition
            ):
                _fail(
                    FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION,
                    f"{path}.disposition",
                    "member terminal disposition does not equal packet precedence",
                )
    success_pairs.sort()
    for index in range(1, len(success_pairs)):
        if success_pairs[index - 1].occurrence_id == success_pairs[index].occurrence_id:
            _fail(
                FinlandCompiledExactSectionReplaceDisagreementCode.INTRINSIC_COLLISION,
                "product.member_terminals",
                "two positive rows claim one intrinsic source occurrence",
            )
    ordered_residuals = _check_residuals(
        product.upstream_residuals,
        population=checked_population,
    )
    _check_coverage(
        product.coverage,
        input_member_total=input_member_total,
        positive_terminal_total=len(success_pairs),
        upstream_residual_total=len(ordered_residuals),
    )
    successful_population_root = _leaf_hash(
        _SUCCESS_POPULATION_DOMAIN,
        {
            "schema": "lawvm.fi.compiled_exact_section_replace_success_population.v1",
            "profile": _COMPILED_PROFILE_ID,
            "count": len(success_pairs),
            "occurrence_action_pairs": [
                {
                    "occurrence_id": pair.occurrence_id,
                    "replace_action_root": pair.replace_action_root,
                }
                for pair in success_pairs
            ],
        },
    )
    if (
        _require_root(
            product.successful_population_root,
            path="product.successful_population_root",
        )
        != successful_population_root
    ):
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ROOT_MISMATCH,
            "product.successful_population_root",
            "successful-population root is stale",
        )
    population = checked_population
    invalid_rows = sorted(
        population.invalid_input_commitments,
        key=lambda commitment: (
            commitment.input_kind.value,
            commitment.failure_code.value,
            commitment.commitment_root,
        ),
    )
    account_root = _leaf_hash(
        _ACCOUNT_DOMAIN,
        {
            "schema": "lawvm.fi.compiled_exact_section_replace_account.v1",
            "profile": _COMPILED_PROFILE_ID,
            "producer": _PRODUCER_ID,
            "source_population_root": population.population_root,
            "formula_account_root": population.formula_account_root,
            "source_expression_observation_root": population.source_expression_observation_root,
            "coordinate_observation_root": population.coordinate_observation_root,
            "payload_lookup_account_root": population.payload_lookup_account.account_root,
            "successful_population_root": successful_population_root,
            "member_terminals": [
                _terminal_projection(
                    terminal,
                    path=f"product.member_terminals.source_order[{source_order}]",
                )
                for source_order, terminal in enumerate(ordered_terminals)
            ],
            "lookup_attempts": [_lookup_projection(attempt) for attempt in population.payload_lookup_account.attempts],
            "invalid_input_commitments": [_invalid_input_projection(commitment) for commitment in invalid_rows],
            "upstream_residuals": [
                {
                    "residual_id": residual.residual_id,
                    "residual_kind": residual.residual_kind.value,
                    "source_order": (
                        residual.excess_lookup_attempt.source_order
                        if residual.excess_lookup_attempt is not None
                        else None
                    ),
                    "unit_occurrence_index": residual.unit_occurrence_index,
                    "unit_root": (
                        residual.excess_lookup_attempt.attempt_root
                        if residual.excess_lookup_attempt is not None
                        else residual.invalid_input_commitment.commitment_root
                        if residual.invalid_input_commitment is not None
                        else None
                    ),
                }
                for residual in ordered_residuals
            ],
            "coverage": _coverage_projection(product.coverage),
        },
    )
    if _require_root(product.account_root, path="product.account_root") != account_root:
        _fail(
            FinlandCompiledExactSectionReplaceDisagreementCode.ROOT_MISMATCH,
            "product.account_root",
            "complete-account root is stale",
        )
    return FinlandCompiledExactSectionReplaceVerificationAgreement(
        checker_id=FINLAND_COMPILED_EXACT_SECTION_REPLACE_CHECKER_ID,
        boundary=FINLAND_COMPILED_EXACT_SECTION_REPLACE_CHECKER_BOUNDARY,
        checked_population_root=population.population_root,
        occurrence_ids=tuple(pair.occurrence_id for pair in success_pairs),
        replace_action_roots=tuple(pair.replace_action_root for pair in success_pairs),
        successful_population_root=successful_population_root,
        account_root=account_root,
        input_member_total=input_member_total,
        positive_terminal_total=len(success_pairs),
        non_positive_terminal_total=input_member_total - len(success_pairs),
        upstream_residual_terminal_total=len(ordered_residuals),
    )


def check_finland_compiled_replace_scope(
    product: FinlandCompiledExactSectionReplaceAccount,
    base_ir: IRNode | None,
) -> None:
    """Join offered scope evidence to the replay owner's independently held base."""

    if product.scope_base is not None and product.scope_base is not base_ir:
        raise ValueError("compiled chapter scope does not join the replay base")
    for terminal in product.member_terminals:
        if type(terminal) is not CompiledExactSectionReplace:
            continue
        occurrence = terminal.occurrence
        source_address = occurrence.source.payload_binding_observation.operation_address
        expected_address = checked_whole_section_replace_address(source_address, base_ir)
        if (
            expected_address is None
            or occurrence.construction.target.address != expected_address
            or (expected_address != source_address and product.scope_base is None)
        ):
            raise ValueError("compiled target lacks the matching unique immutable-base scope")


def verify_finland_compiled_exact_section_replace(
    *,
    checked_population: FinlandAmendmentMemberEffectPopulation,
    product: FinlandCompiledExactSectionReplaceAccount,
) -> FinlandCompiledExactSectionReplaceVerificationResult:
    """Reconstruct one exact-subject account, returning one typed result.

    Only proposition disagreements are converted to data.  Failures from the
    already-established upstream checker and unexpected implementation errors
    remain loud.
    """

    try:
        return _verify(checked_population=checked_population, product=product)
    except _VerificationFailure as failure:
        return FinlandCompiledExactSectionReplaceVerificationDisagreement(
            code=failure.code,
            path=failure.path,
            detail=failure.detail,
        )


__all__ = [
    "FINLAND_COMPILED_EXACT_SECTION_REPLACE_CHECKER_BOUNDARY",
    "FINLAND_COMPILED_EXACT_SECTION_REPLACE_CHECKER_ID",
    "FinlandCompiledExactSectionReplaceDisagreementCode",
    "FinlandCompiledExactSectionReplaceVerificationAgreement",
    "FinlandCompiledExactSectionReplaceVerificationDisagreement",
    "FinlandCompiledExactSectionReplaceVerificationResult",
    "verify_finland_compiled_exact_section_replace",
]
