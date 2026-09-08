"""Process-edge source/work relation for the parser denominator.

Relations (producer records facts; the sibling checker decides them):

1. Acquisition <-> selection: acquisition supplies the existing structural
   SELECTED/WITHHELD fact unconditionally; an exceptional selector outcome is
   retained as an explicit unavailable fact.
2. Parse result <-> acquired clause: the relation separates raw XML identity,
   acquisition-selected text, parser-input text, normalized parser text, and
   normalized-token offsets.  The denominator source hash covers the exact
   parser-input text; denominator spans index the normalized parser-token tuple.
3. Join <-> work pair: affecting work is the process amendment identifier and
   affected work is the process target identifier; neither comes from parser
   or candidate fields.
4. Join <-> account check: the exact result of the accepted emitted-account
   checker is retained next to the received account.
5. Join <-> selection disposition: selected paths remain exact source-plane
   paths; withheld and unavailable facts remain typed non-positive outcomes.
6. Non-authorizing and non-deciding: the relation cannot authorize mutation or
   replay and carries no eligibility decision, producer-owned subject,
   operation, or activation bit.  Caller requests and observation sinks are
   not inputs.
7. Independent checker: ``parser_denominator_receiving_check`` reconstructs
   these relations from detached facts without invoking this constructor, the
   parser, emitter, selector, or process pipeline.

Field freedom:

* independent semantic values: the work identifiers and acquisition lane/text;
* jointly constrained fields: one selection species and one denominator
  species, each with its species-local shape;
* derived fields: text/token roots and the relation root (all ``init=False``);
* independent evidence that may disagree: the received account, parse-result
  snapshot, acquisition selection/source facts, and emitted-account check.

The carrier is internal and additive.  It is not a replay product, persisted
schema, eligibility result, operation, or portable authority.
"""

from dataclasses import dataclass, field
from enum import Enum
import hashlib
from typing import ClassVar, final

from lawvm.finland.johtolause.api import (
    ClauseParseResult,
    ClauseParserEvidenceTape,
)
from lawvm.finland.johtolause.lexicon import Token
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAbsence,
    SourceExpressionDenominatorAccount,
)
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
    SourceExpressionDenominatorDisagreement,
)
from lawvm.finland.metadata import (
    FinlandOperativeClauseSelection,
    FinlandOperativeClauseSelectionStatus,
)
from lawvm.substrate.roots import leaf_hash


FINLAND_PARSER_DENOMINATOR_RECEIVING_SCHEMA = (
    "lawvm.fi.parser_denominator_process_receiving.v1"
)
FINLAND_PARSER_DENOMINATOR_RECEIVING_RULE_ID = (
    "fi.parser_denominator.process_source_work_receiving.v1"
)
FINLAND_PARSER_DENOMINATOR_RECEIVING_SELECTOR_ID = (
    "lawvm.finland.metadata.get_johtolause_source_selection"
)
_PARSE_FACTS_DOMAIN = "fi.parser_denominator_receiving.parse_facts.v1"
_TOKEN_SPAN_DOMAIN = "fi.parser_denominator_receiving.token_spans.v1"
_RELATION_DOMAIN = "fi.parser_denominator_receiving.relation.v1"
_MAX_DETAIL_CHARS = 400
_HEX_DIGITS = frozenset("0123456789abcdef")


def _require_text(
    value: str,
    *,
    field_name: str,
    allow_empty: bool = False,
    maximum: int | None = None,
) -> str:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str")
    if not allow_empty and not value:
        raise ValueError(f"{field_name} must be non-empty text")
    if maximum is not None and len(value) > maximum:
        raise ValueError(f"{field_name} must be at most {maximum} characters")
    return value


def _require_source_hash(value: str, *, field_name: str) -> str:
    if (
        type(value) is not str
        or len(value) != 64
        or any(character not in _HEX_DIGITS for character in value)
    ):
        raise ValueError(f"{field_name} must be a lowercase sha256 digest")
    return value


def _require_root(value: str, *, field_name: str) -> str:
    if (
        type(value) is not str
        or len(value) != 71
        or not value.startswith("sha256:")
        or any(character not in _HEX_DIGITS for character in value[7:])
    ):
        raise ValueError(f"{field_name} must be a sha256 root")
    return value


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@final
class FinlandParserDenominatorSelectionDisposition(Enum):
    """Closed acquisition-selection outcomes retained at the process edge."""

    SELECTED = "selected"
    WITHHELD = "withheld"
    UNAVAILABLE = "unavailable"


@final
class FinlandParserDenominatorUnavailableSelectionCode(Enum):
    """Why the structural selector did not return its ordinary typed fact."""

    SELECTOR_FAILURE = "selector_failure"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParserDenominatorSelectionUnavailable:
    """Typed non-positive selector outcome that does not change processing."""

    code: FinlandParserDenominatorUnavailableSelectionCode
    selector_id: str
    exception_type: str
    detail: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not FinlandParserDenominatorUnavailableSelectionCode:
            raise TypeError("selection-unavailable code must be exactly typed")
        _require_text(
            self.selector_id,
            field_name="selection unavailable selector_id",
            maximum=200,
        )
        _require_text(
            self.exception_type,
            field_name="selection unavailable exception_type",
            maximum=200,
        )
        _require_text(
            self.detail,
            field_name="selection unavailable detail",
            maximum=_MAX_DETAIL_CHARS,
        )

    @classmethod
    def from_exception(
        cls,
        error: BaseException,
    ) -> "FinlandParserDenominatorSelectionUnavailable":
        """Bound hostile selector diagnostics without losing the typed result."""

        try:
            exception_type = type(error).__name__
        # The acquisition boundary must preserve selector unavailability even
        # when an exceptional type supplies hostile introspection.
        # lawvm-failloud: the typed selector failure remains observable.
        except BaseException:
            exception_type = BaseException.__name__
        if type(exception_type) is not str or not exception_type:
            exception_type = BaseException.__name__
        try:
            detail = error.__str__()
        # Exception formatting is diagnostic-only and cannot suppress the
        # non-positive selector result.
        # lawvm-failloud: the exception species remains available.
        except BaseException:
            detail = ""
        return cls.from_diagnostic(
            exception_type=exception_type,
            detail=detail,
        )

    @classmethod
    def from_diagnostic(
        cls,
        *,
        exception_type: str,
        detail: str,
    ) -> "FinlandParserDenominatorSelectionUnavailable":
        """Project one already-formatted selector diagnostic."""

        if type(exception_type) is not str or not exception_type.strip():
            exception_type = BaseException.__name__
        if type(detail) is not str or not detail.strip():
            detail = "<no exception message>"
        return cls(
            code=FinlandParserDenominatorUnavailableSelectionCode.SELECTOR_FAILURE,
            selector_id=FINLAND_PARSER_DENOMINATOR_RECEIVING_SELECTOR_ID,
            exception_type=exception_type[:200],
            detail=detail.strip()[:_MAX_DETAIL_CHARS],
        )


type FinlandParserDenominatorSelectionFact = (
    FinlandOperativeClauseSelection
    | FinlandParserDenominatorSelectionUnavailable
)


def finland_parser_denominator_selection_disposition(
    selection: FinlandParserDenominatorSelectionFact,
) -> FinlandParserDenominatorSelectionDisposition:
    """Project one exact acquisition fact into the closed receiving outcome."""

    if type(selection) is FinlandParserDenominatorSelectionUnavailable:
        return FinlandParserDenominatorSelectionDisposition.UNAVAILABLE
    if type(selection) is not FinlandOperativeClauseSelection:
        raise TypeError("receiving selection must be exactly typed")
    if (
        selection.selection_status
        is FinlandOperativeClauseSelectionStatus.SELECTED
    ):
        return FinlandParserDenominatorSelectionDisposition.SELECTED
    if (
        selection.selection_status
        is FinlandOperativeClauseSelectionStatus.WITHHELD
    ):
        return FinlandParserDenominatorSelectionDisposition.WITHHELD
    raise TypeError("operative clause selection status is outside the closed union")


@final
class FinlandParserDenominatorParseEvidenceUnavailableCode(Enum):
    """Why a parse result could not supply its declared coordinate facts."""

    EVIDENCE_ABSENT = "evidence_absent"
    EVIDENCE_MALFORMED = "evidence_malformed"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParserDenominatorParseEvidenceUnavailable:
    """Typed absence of a usable parser hash/span snapshot."""

    code: FinlandParserDenominatorParseEvidenceUnavailableCode
    detail: str

    def __post_init__(self) -> None:
        if (
            type(self.code)
            is not FinlandParserDenominatorParseEvidenceUnavailableCode
        ):
            raise TypeError("parse-evidence unavailable code must be exactly typed")
        _require_text(
            self.detail,
            field_name="parse-evidence unavailable detail",
            maximum=_MAX_DETAIL_CHARS,
        )


@final
class FinlandParserDenominatorReceivedKind(Enum):
    """Denominator species carried by the exact parse result."""

    ACCOUNT = "account"
    TYPED_ABSENCE = "typed_absence"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParserDenominatorTokenSpan:
    """One normalized-parser token's ordered character coordinate."""

    token_index: int
    text: str
    category: str
    char_start: int
    char_end: int

    def __post_init__(self) -> None:
        if type(self.token_index) is not int or self.token_index < 0:
            raise ValueError("token_index must be an exact non-negative int")
        _require_text(
            self.text,
            field_name="parser token text",
            allow_empty=True,
        )
        _require_text(
            self.category,
            field_name="parser token category",
        )
        if type(self.char_start) is not int or type(self.char_end) is not int:
            raise TypeError("parser token character offsets must be exact ints")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParserDenominatorParseFacts:
    """Immutable snapshot of the parse result's declared hash/span custody."""

    parser_input_text: str
    normalized_parser_text: str
    parser_tokens: tuple[FinlandParserDenominatorTokenSpan, ...]
    normalization_rule_ids: tuple[str, ...]
    received_kind: FinlandParserDenominatorReceivedKind
    received_ref: str
    received_source_hash: str
    received_parser_token_count: int
    parser_input_hash: str = field(init=False)
    normalized_parser_text_hash: str = field(init=False)
    parser_token_span_root: str = field(init=False)
    parse_facts_root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_text(
            self.parser_input_text,
            field_name="parse facts parser_input_text",
            allow_empty=True,
        )
        _require_text(
            self.normalized_parser_text,
            field_name="parse facts normalized_parser_text",
            allow_empty=True,
        )
        if type(self.parser_tokens) is not tuple:
            raise TypeError("parse facts parser_tokens must be exactly tuple")
        for index, token in enumerate(self.parser_tokens):
            if type(token) is not FinlandParserDenominatorTokenSpan:
                raise TypeError(
                    f"parse facts parser_tokens[{index}] must be exactly typed"
                )
            if token.token_index != index:
                raise ValueError("parse facts token indices must be contiguous")
        if type(self.normalization_rule_ids) is not tuple:
            raise TypeError("normalization_rule_ids must be exactly tuple")
        for index, rule_id in enumerate(self.normalization_rule_ids):
            _require_text(
                rule_id,
                field_name=f"normalization_rule_ids[{index}]",
            )
        if type(self.received_kind) is not FinlandParserDenominatorReceivedKind:
            raise TypeError("received denominator kind must be exactly typed")
        if self.received_kind is FinlandParserDenominatorReceivedKind.ACCOUNT:
            _require_root(
                self.received_ref,
                field_name="parse facts denominator account root",
            )
            _require_source_hash(
                self.received_source_hash,
                field_name="parse facts denominator source hash",
            )
            if (
                type(self.received_parser_token_count) is not int
                or self.received_parser_token_count < 0
            ):
                raise ValueError(
                    "parse facts denominator parser token count must be non-negative"
                )
        else:
            _require_text(
                self.received_ref,
                field_name="parse facts denominator absence",
                maximum=200,
            )
            if self.received_source_hash or self.received_parser_token_count != 0:
                raise ValueError(
                    "typed denominator absence cannot carry account hash/count facts"
                )
        parser_input_hash = _text_hash(self.parser_input_text)
        normalized_text_hash = _text_hash(self.normalized_parser_text)
        token_span_root = leaf_hash(
            _TOKEN_SPAN_DOMAIN,
            {
                "tokens": [
                    {
                        "token_index": token.token_index,
                        "text": token.text,
                        "category": token.category,
                        "char_start": token.char_start,
                        "char_end": token.char_end,
                    }
                    for token in self.parser_tokens
                ]
            },
        )
        parse_facts_root = leaf_hash(
            _PARSE_FACTS_DOMAIN,
            {
                "parser_input_hash": parser_input_hash,
                "normalized_parser_text_hash": normalized_text_hash,
                "parser_token_span_root": token_span_root,
                "normalization_rule_ids": list(self.normalization_rule_ids),
                "received_kind": self.received_kind.value,
                "received_ref": self.received_ref,
                "received_source_hash": self.received_source_hash,
                "received_parser_token_count": (
                    self.received_parser_token_count
                ),
            },
        )
        object.__setattr__(self, "parser_input_hash", parser_input_hash)
        object.__setattr__(
            self,
            "normalized_parser_text_hash",
            normalized_text_hash,
        )
        object.__setattr__(self, "parser_token_span_root", token_span_root)
        object.__setattr__(self, "parse_facts_root", parse_facts_root)


type FinlandParserDenominatorParseFact = (
    FinlandParserDenominatorParseFacts
    | FinlandParserDenominatorParseEvidenceUnavailable
)


@final
class FinlandParserDenominatorAccountCheckUnavailable(Enum):
    """Typed account-check disposition for a parse-result denominator absence."""

    RECEIVED_TYPED_ABSENCE = "received_typed_absence"
    EMITTED_RESULT_MISSING = "emitted_result_missing"
    EMITTED_RESULT_SCALAR = "emitted_result_scalar"


type FinlandParserDenominatorReceived = (
    SourceExpressionDenominatorAccount
    | SourceExpressionDenominatorAbsence
)
type FinlandParserDenominatorEmittedAccountCheck = (
    SourceExpressionDenominatorAgreement
    | SourceExpressionDenominatorDisagreement
    | FinlandParserDenominatorAccountCheckUnavailable
)
type FinlandParserDenominatorObservedAccountCheckReturn = (
    FinlandParserDenominatorEmittedAccountCheck
    | None
    | bool
    | int
    | float
    | complex
    | str
    | bytes
)


def retain_finland_parser_denominator_emitted_account_check(
    result: FinlandParserDenominatorObservedAccountCheckReturn,
) -> FinlandParserDenominatorEmittedAccountCheck:
    """Narrow one checker return into the closed receiving channel."""

    if type(result) is SourceExpressionDenominatorAgreement:
        return result
    if type(result) is SourceExpressionDenominatorDisagreement:
        return result
    if type(result) is FinlandParserDenominatorAccountCheckUnavailable:
        return result
    if result is None:
        return (
            FinlandParserDenominatorAccountCheckUnavailable
            .EMITTED_RESULT_MISSING
        )
    if type(result) in (bool, int, float, complex, str, bytes):
        return (
            FinlandParserDenominatorAccountCheckUnavailable
            .EMITTED_RESULT_SCALAR
        )
    raise TypeError(
        "emitted account checker returned an unsupported non-scalar result"
    )


def snapshot_finland_parser_denominator_parse_result(
    parse_result: ClauseParseResult,
) -> FinlandParserDenominatorParseFact:
    """Snapshot declared parse facts without invoking parser or emitter code."""

    if type(parse_result) is not ClauseParseResult:
        return FinlandParserDenominatorParseEvidenceUnavailable(
            code=(
                FinlandParserDenominatorParseEvidenceUnavailableCode
                .EVIDENCE_MALFORMED
            ),
            detail="received parse result is not exactly ClauseParseResult",
        )
    received = parse_result.source_expression_denominator
    if type(received) is SourceExpressionDenominatorAccount:
        received_kind = FinlandParserDenominatorReceivedKind.ACCOUNT
        received_ref = received.account_root
        received_source_hash = received.source_hash
        received_parser_token_count = received.parser_token_count
    elif type(received) is SourceExpressionDenominatorAbsence:
        received_kind = FinlandParserDenominatorReceivedKind.TYPED_ABSENCE
        received_ref = received.value
        received_source_hash = ""
        received_parser_token_count = 0
    else:
        return FinlandParserDenominatorParseEvidenceUnavailable(
            code=(
                FinlandParserDenominatorParseEvidenceUnavailableCode
                .EVIDENCE_MALFORMED
            ),
            detail="parse-result denominator species is outside the closed union",
        )
    evidence = parse_result.parser_evidence
    if evidence is None:
        return FinlandParserDenominatorParseEvidenceUnavailable(
            code=(
                FinlandParserDenominatorParseEvidenceUnavailableCode
                .EVIDENCE_ABSENT
            ),
            detail="parse result does not carry its normalized parser evidence",
        )
    if type(evidence) is not ClauseParserEvidenceTape:
        return FinlandParserDenominatorParseEvidenceUnavailable(
            code=(
                FinlandParserDenominatorParseEvidenceUnavailableCode
                .EVIDENCE_MALFORMED
            ),
            detail="parse-result parser evidence is not exactly typed",
        )
    if type(evidence.parser_tokens) is not list:
        return FinlandParserDenominatorParseEvidenceUnavailable(
            code=(
                FinlandParserDenominatorParseEvidenceUnavailableCode
                .EVIDENCE_MALFORMED
            ),
            detail="parser evidence token population is not exactly list",
        )
    parser_tokens: list[FinlandParserDenominatorTokenSpan] = []
    for index, token in enumerate(evidence.parser_tokens):
        if type(token) is not Token:
            return FinlandParserDenominatorParseEvidenceUnavailable(
                code=(
                    FinlandParserDenominatorParseEvidenceUnavailableCode
                    .EVIDENCE_MALFORMED
                ),
                detail=f"parser evidence token {index} is not exactly Token",
            )
        parser_tokens.append(
            FinlandParserDenominatorTokenSpan(
                token_index=index,
                text=token.text,
                category=token.cat,
                char_start=token.char_start,
                char_end=token.char_end,
            )
        )
    if type(evidence.normalization_rule_ids) is not tuple or any(
        type(rule_id) is not str for rule_id in evidence.normalization_rule_ids
    ):
        return FinlandParserDenominatorParseEvidenceUnavailable(
            code=(
                FinlandParserDenominatorParseEvidenceUnavailableCode
                .EVIDENCE_MALFORMED
            ),
            detail="parser evidence normalization rules are malformed",
        )
    if (
        type(parse_result.parser_input_text) is not str
        or type(evidence.parser_text) is not str
    ):
        return FinlandParserDenominatorParseEvidenceUnavailable(
            code=(
                FinlandParserDenominatorParseEvidenceUnavailableCode
                .EVIDENCE_MALFORMED
            ),
            detail="parser input or normalized parser text is not exactly str",
        )
    return FinlandParserDenominatorParseFacts(
        parser_input_text=parse_result.parser_input_text,
        normalized_parser_text=evidence.parser_text,
        parser_tokens=tuple(parser_tokens),
        normalization_rule_ids=evidence.normalization_rule_ids,
        received_kind=received_kind,
        received_ref=received_ref,
        received_source_hash=received_source_hash,
        received_parser_token_count=received_parser_token_count,
    )


def _selection_projection(
    selection: FinlandParserDenominatorSelectionFact,
) -> dict[str, object]:
    if type(selection) is FinlandParserDenominatorSelectionUnavailable:
        return {
            "disposition": (
                FinlandParserDenominatorSelectionDisposition.UNAVAILABLE.value
            ),
            "code": selection.code.value,
            "selector_id": selection.selector_id,
            "exception_type": selection.exception_type,
            "detail": selection.detail,
        }
    if type(selection) is not FinlandOperativeClauseSelection:
        raise TypeError("relation selection must be exactly typed")
    return {
        "disposition": finland_parser_denominator_selection_disposition(
            selection
        ).value,
        "rule_id": selection.rule_id,
        "formula_xml_path": [list(step) for step in selection.formula_xml_path],
        "block_container_xml_path": [
            list(step) for step in selection.block_container_xml_path
        ],
        "block_xml_path": [list(step) for step in selection.block_xml_path],
        "candidate_count": selection.candidate_count,
        "detail": selection.detail,
    }


def _parse_fact_projection(
    parse_facts: FinlandParserDenominatorParseFact,
) -> dict[str, object]:
    if type(parse_facts) is FinlandParserDenominatorParseEvidenceUnavailable:
        return {
            "kind": "unavailable",
            "code": parse_facts.code.value,
            "detail": parse_facts.detail,
        }
    if type(parse_facts) is not FinlandParserDenominatorParseFacts:
        raise TypeError("relation parse facts must be exactly typed")
    return {
        "kind": "facts",
        "parse_facts_root": parse_facts.parse_facts_root,
    }


def _received_projection(
    received: FinlandParserDenominatorReceived,
) -> dict[str, object]:
    if type(received) is SourceExpressionDenominatorAccount:
        return {"kind": "account", "account_root": received.account_root}
    if type(received) is SourceExpressionDenominatorAbsence:
        return {"kind": "typed_absence", "absence": received.value}
    raise TypeError("received denominator must be in the closed union")


def _account_check_projection(
    account_check: FinlandParserDenominatorEmittedAccountCheck,
) -> dict[str, object]:
    if type(account_check) is SourceExpressionDenominatorAgreement:
        return {
            "kind": "agreement",
            "account_root": account_check.account_root,
            "expression_count": account_check.expression_count,
            "residual_count": account_check.residual_count,
            "unit_count": account_check.unit_count,
            "source_hash_binding": account_check.source_hash_binding.value,
            "guard_count": account_check.guard_count,
        }
    if type(account_check) is SourceExpressionDenominatorDisagreement:
        return {
            "kind": "disagreement",
            "findings": [
                {
                    "code": finding.code.value,
                    "detail": finding.detail,
                }
                for finding in account_check.findings
            ],
        }
    if (
        type(account_check)
        is FinlandParserDenominatorAccountCheckUnavailable
    ):
        return {"kind": "unavailable", "code": account_check.value}
    raise TypeError("emitted account check must be in the closed union")


def _relation_projection(
    *,
    source_xml_hash: str,
    acquired_clause_text: str,
    acquisition_raw_clause_text: str,
    acquisition_preamble_text: str,
    acquisition_selected_lane: str,
    selection: FinlandParserDenominatorSelectionFact,
    received_denominator: FinlandParserDenominatorReceived,
    parse_facts: FinlandParserDenominatorParseFact,
    emitted_account_check: FinlandParserDenominatorEmittedAccountCheck,
    affecting_work_id: str,
    affected_work_id: str,
) -> dict[str, object]:
    return {
        "schema": FINLAND_PARSER_DENOMINATOR_RECEIVING_SCHEMA,
        "rule_id": FINLAND_PARSER_DENOMINATOR_RECEIVING_RULE_ID,
        "source_xml_hash": source_xml_hash,
        "acquired_clause_hash": _text_hash(acquired_clause_text),
        "acquisition_raw_clause_hash": _text_hash(acquisition_raw_clause_text),
        "acquisition_preamble_hash": _text_hash(acquisition_preamble_text),
        "acquisition_selected_lane": acquisition_selected_lane,
        "selection": _selection_projection(selection),
        "received_denominator": _received_projection(received_denominator),
        "parse_facts": _parse_fact_projection(parse_facts),
        "emitted_account_check": _account_check_projection(
            emitted_account_check
        ),
        "affecting_work_id": affecting_work_id,
        "affected_work_id": affected_work_id,
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParserDenominatorReceivingRelation:
    """Detached, process-local candidate relation checked by the sibling."""

    source_xml_hash: str
    acquired_clause_text: str
    acquisition_raw_clause_text: str
    acquisition_preamble_text: str
    acquisition_selected_lane: str
    selection: FinlandParserDenominatorSelectionFact
    received_denominator: FinlandParserDenominatorReceived
    parse_facts: FinlandParserDenominatorParseFact
    emitted_account_check: FinlandParserDenominatorEmittedAccountCheck
    affecting_work_id: str
    affected_work_id: str
    relation_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_source_hash(
            self.source_xml_hash,
            field_name="receiving source_xml_hash",
        )
        _require_text(
            self.acquired_clause_text,
            field_name="receiving acquired_clause_text",
            allow_empty=True,
        )
        _require_text(
            self.acquisition_raw_clause_text,
            field_name="receiving acquisition_raw_clause_text",
            allow_empty=True,
        )
        _require_text(
            self.acquisition_preamble_text,
            field_name="receiving acquisition_preamble_text",
            allow_empty=True,
        )
        _require_text(
            self.acquisition_selected_lane,
            field_name="receiving acquisition_selected_lane",
            allow_empty=True,
        )
        finland_parser_denominator_selection_disposition(self.selection)
        if type(self.received_denominator) not in (
            SourceExpressionDenominatorAccount,
            SourceExpressionDenominatorAbsence,
        ):
            raise TypeError("relation denominator must be in the closed union")
        if type(self.parse_facts) not in (
            FinlandParserDenominatorParseFacts,
            FinlandParserDenominatorParseEvidenceUnavailable,
        ):
            raise TypeError("relation parse facts must be in the closed union")
        _account_check_projection(self.emitted_account_check)
        _require_text(
            self.affecting_work_id,
            field_name="receiving affecting_work_id",
        )
        _require_text(
            self.affected_work_id,
            field_name="receiving affected_work_id",
        )
        object.__setattr__(
            self,
            "relation_root",
            leaf_hash(
                _RELATION_DOMAIN,
                _relation_projection(
                    source_xml_hash=self.source_xml_hash,
                    acquired_clause_text=self.acquired_clause_text,
                    acquisition_raw_clause_text=(
                        self.acquisition_raw_clause_text
                    ),
                    acquisition_preamble_text=self.acquisition_preamble_text,
                    acquisition_selected_lane=self.acquisition_selected_lane,
                    selection=self.selection,
                    received_denominator=self.received_denominator,
                    parse_facts=self.parse_facts,
                    emitted_account_check=self.emitted_account_check,
                    affecting_work_id=self.affecting_work_id,
                    affected_work_id=self.affected_work_id,
                ),
            ),
        )

    @property
    def selection_disposition(
        self,
    ) -> FinlandParserDenominatorSelectionDisposition:
        return finland_parser_denominator_selection_disposition(self.selection)


def build_finland_parser_denominator_receiving_relation(
    *,
    raw_source_bytes: bytes,
    acquired_clause_text: str,
    acquisition_raw_clause_text: str,
    acquisition_preamble_text: str,
    acquisition_selected_lane: str,
    selection: FinlandParserDenominatorSelectionFact,
    received_denominator: FinlandParserDenominatorReceived,
    parse_result: ClauseParseResult,
    emitted_account_check: FinlandParserDenominatorEmittedAccountCheck,
    affecting_work_id: str,
    affected_work_id: str,
) -> FinlandParserDenominatorReceivingRelation:
    """Record independent receiving facts without deciding their agreement."""

    if type(raw_source_bytes) is not bytes:
        raise TypeError("receiving raw source must be exactly bytes")
    return FinlandParserDenominatorReceivingRelation(
        source_xml_hash=hashlib.sha256(raw_source_bytes).hexdigest(),
        acquired_clause_text=acquired_clause_text,
        acquisition_raw_clause_text=acquisition_raw_clause_text,
        acquisition_preamble_text=acquisition_preamble_text,
        acquisition_selected_lane=acquisition_selected_lane,
        selection=selection,
        received_denominator=received_denominator,
        parse_facts=snapshot_finland_parser_denominator_parse_result(
            parse_result
        ),
        emitted_account_check=emitted_account_check,
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
    )
