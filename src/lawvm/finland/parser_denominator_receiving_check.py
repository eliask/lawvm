"""Independent check of the Finland parser-denominator receiving relation.

The checker consumes only the candidate relation and detached source,
acquisition, parse-evidence, account-check, and work facts.  It does not call
the parser, denominator emitter, structural selector, process pipeline, or
receiving constructor.  Agreement is evidence only and never authorizes
mutation, replay, eligibility, activation, or a producer-owned subject.
"""

from dataclasses import dataclass, field
from enum import Enum
import hashlib
import json
from typing import ClassVar, final

from lxml import etree

from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.johtolause.lexer import normalize_tokenizer_text
from lawvm.finland.johtolause.lexicon import Token
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAbsence,
    SourceExpressionDenominatorAccount,
)
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
    SourceExpressionDenominatorDisagreement,
    SourceExpressionSourceHashBinding,
    check_source_expression_denominator as _check_received_denominator,
)
from lawvm.finland.metadata import (
    FINLAND_COMPOSED_ENACTING_CLAUSE_RULE_ID,
    FinlandEnactingBlockRole,
    FinlandEnactingBlockBinding,
    FinlandOperativeClauseSelection,
    FinlandOperativeClauseSelectionStatus,
    _normalize_johtolause_verbs,
    get_johtolause_from_tree,
    is_composed_enacting_clause,
)
from lawvm.finland.source_revision_physical_occurrence import (
    extract_xml_physical_spans,
)
from lawvm.finland.parser_denominator_receiving import (
    FINLAND_PARSER_DENOMINATOR_RECEIVING_SCHEMA,
    FINLAND_PARSER_DENOMINATOR_RECEIVING_RULE_ID,
    FINLAND_PARSER_DENOMINATOR_RECEIVING_SELECTOR_ID,
    FinlandParserDenominatorAccountCheckUnavailable,
    FinlandParserDenominatorEmittedAccountCheck,
    FinlandParserDenominatorParseEvidenceUnavailable,
    FinlandParserDenominatorParseFacts,
    FinlandParserDenominatorReceived,
    FinlandParserDenominatorReceivedKind,
    FinlandParserDenominatorReceivingRelation,
    FinlandParserDenominatorSelectionDisposition,
    FinlandParserDenominatorSelectionFact,
    FinlandParserDenominatorSelectionUnavailable,
    FinlandParserDenominatorTokenSpan,
)


FINLAND_PARSER_DENOMINATOR_RECEIVING_CHECKER_ID = (
    "lawvm.finland.parser_denominator_process_receiving_checker.v1"
)
_PARSE_FACTS_DOMAIN = "fi.parser_denominator_receiving.parse_facts.v1"
_TOKEN_SPAN_DOMAIN = "fi.parser_denominator_receiving.token_spans.v1"
_RELATION_DOMAIN = "fi.parser_denominator_receiving.relation.v1"
_COMPOSED_RELATION_DOMAIN = "fi.parser_denominator_receiving.composed_relation.v1"
_GUARD_COUNT = 7
_OPERATIVE_BLOCK_NAMES = frozenset(
    {
        "substitutions",
        "substitutions-originals",
        "repeals",
        "insertions",
        "insertions-originals",
    }
)


@final
class FinlandParserDenominatorReceivingDisagreementCode(Enum):
    """Closed failure families for the process-edge receiving proposition."""

    RELATION_SPECIES = "relation_species"
    AUTHORITY_CONSTANT = "authority_constant"
    SOURCE_ACQUISITION = "source_acquisition"
    SELECTION = "selection"
    WORK_PAIR = "work_pair"
    PARSE_BINDING = "parse_binding"
    ACCOUNT_CHECK = "account_check"
    RELATION_ROOT = "relation_root"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParserDenominatorReceivingFinding:
    """One exact receiving relation that did not reconstruct."""

    code: FinlandParserDenominatorReceivingDisagreementCode
    path: str
    detail: str

    def __post_init__(self) -> None:
        if (
            type(self.code)
            is not FinlandParserDenominatorReceivingDisagreementCode
        ):
            raise TypeError("receiving finding code must be exactly typed")
        if type(self.path) is not str or not self.path:
            raise ValueError("receiving finding path must be non-empty text")
        if (
            type(self.detail) is not str
            or not self.detail
            or len(self.detail) > 400
        ):
            raise ValueError("receiving finding detail must be bounded text")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParserDenominatorReceivingAgreement:
    """All source/work receiving guards held; evidence only."""

    relation: FinlandParserDenominatorReceivingRelation
    relation_root: str = field(init=False)
    selection_disposition: FinlandParserDenominatorSelectionDisposition = (
        field(init=False)
    )
    affecting_work_id: str = field(init=False)
    affected_work_id: str = field(init=False)
    account_root: str = field(init=False)

    checker_id: ClassVar[str] = (
        FINLAND_PARSER_DENOMINATOR_RECEIVING_CHECKER_ID
    )
    guard_count: ClassVar[int] = _GUARD_COUNT
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.relation) is not FinlandParserDenominatorReceivingRelation:
            raise TypeError("receiving agreement relation must be exactly typed")
        account_root = _account_root(self.relation.received_denominator)
        object.__setattr__(
            self,
            "relation_root",
            self.relation.relation_root,
        )
        object.__setattr__(
            self,
            "selection_disposition",
            _selection_disposition(self.relation.selection),
        )
        object.__setattr__(
            self,
            "affecting_work_id",
            self.relation.affecting_work_id,
        )
        object.__setattr__(
            self,
            "affected_work_id",
            self.relation.affected_work_id,
        )
        object.__setattr__(self, "account_root", account_root)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandParserDenominatorReceivingDisagreement:
    """At least one receiving relation failed; never a boolean/default."""

    relation: FinlandParserDenominatorReceivingRelation | None
    findings: tuple[FinlandParserDenominatorReceivingFinding, ...]

    checker_id: ClassVar[str] = (
        FINLAND_PARSER_DENOMINATOR_RECEIVING_CHECKER_ID
    )
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.relation is not None and (
            type(self.relation) is not FinlandParserDenominatorReceivingRelation
        ):
            raise TypeError(
                "receiving disagreement relation must be exactly typed or None"
            )
        if type(self.findings) is not tuple or not self.findings:
            raise ValueError("receiving disagreement needs at least one finding")
        for index, finding in enumerate(self.findings):
            if type(finding) is not FinlandParserDenominatorReceivingFinding:
                raise TypeError(
                    f"receiving disagreement findings[{index}] is not exactly typed"
                )
type FinlandParserDenominatorReceivingResult = (
    FinlandParserDenominatorReceivingAgreement
    | FinlandParserDenominatorReceivingDisagreement
)


class _PathFailure(ValueError):
    """Internal exact-path reconstruction failure."""


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _SelectionSourceProfile:
    formula: etree._Element | None
    container: etree._Element | None
    block: etree._Element | None
    withheld_candidate_count: int
    composed_blocks: tuple[etree._Element, ...] = ()

    @property
    def selected(self) -> bool:
        return bool(self.composed_blocks) or (
            self.formula is not None
            and self.container is not None
            and self.block is not None
        )


def _finding(
    code: FinlandParserDenominatorReceivingDisagreementCode,
    path: str,
    detail: str,
) -> FinlandParserDenominatorReceivingFinding:
    return FinlandParserDenominatorReceivingFinding(
        code=code,
        path=path,
        detail=detail[:400],
    )


def _checker_canonical_bytes(value: object) -> bytes:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    escaped = "".join(
        f"\\u{ord(character):04x}"
        if 0x80 <= ord(character) <= 0xFFFF
        else character
        for character in encoded
    )
    return escaped.encode("utf-8")


def _checker_leaf_hash(domain: str, value: object) -> str:
    digest = hashlib.sha256()
    digest.update(b"lawvm:" + domain.encode("utf-8") + b"\x00")
    digest.update(_checker_canonical_bytes(value))
    return "sha256:" + digest.hexdigest()


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _selection_disposition(
    selection: FinlandParserDenominatorSelectionFact,
) -> FinlandParserDenominatorSelectionDisposition:
    if type(selection) is FinlandParserDenominatorSelectionUnavailable:
        return FinlandParserDenominatorSelectionDisposition.UNAVAILABLE
    if type(selection) is not FinlandOperativeClauseSelection:
        raise TypeError("selection must be in the exact receiving union")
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
    raise TypeError("selection status is outside the closed receiving union")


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
        raise TypeError("selection must be in the exact receiving union")
    projection: dict[str, object] = {
        "disposition": _selection_disposition(selection).value,
        "rule_id": selection.rule_id,
        "formula_xml_path": [list(step) for step in selection.formula_xml_path],
        "block_container_xml_path": [
            list(step) for step in selection.block_container_xml_path
        ],
        "block_xml_path": [list(step) for step in selection.block_xml_path],
        "candidate_count": selection.candidate_count,
        "detail": selection.detail,
    }
    if selection.composed_blocks:
        projection["composed_formula_byte_span"] = selection.composed_formula_byte_span
        projection["composed_blocks"] = [
            {
                "role": block.role.value,
                "xml_path": [list(step) for step in block.xml_path],
                "byte_span": list(block.byte_span),
            }
            for block in selection.composed_blocks
        ]
    return projection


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
    raise TypeError("account check must be in the exact receiving union")


def _received_projection(
    received: FinlandParserDenominatorReceived,
) -> dict[str, object]:
    if type(received) is SourceExpressionDenominatorAccount:
        return {"kind": "account", "account_root": received.account_root}
    if type(received) is SourceExpressionDenominatorAbsence:
        return {"kind": "typed_absence", "absence": received.value}
    raise TypeError("received denominator must be in the exact receiving union")


def _parse_fact_projection(
    parse_facts: (
        FinlandParserDenominatorParseFacts
        | FinlandParserDenominatorParseEvidenceUnavailable
    ),
) -> dict[str, object]:
    if type(parse_facts) is FinlandParserDenominatorParseEvidenceUnavailable:
        return {
            "kind": "unavailable",
            "code": parse_facts.code.value,
            "detail": parse_facts.detail,
        }
    if type(parse_facts) is not FinlandParserDenominatorParseFacts:
        raise TypeError("parse facts must be in the exact receiving union")
    return {
        "kind": "facts",
        "parse_facts_root": parse_facts.parse_facts_root,
    }


def _expected_relation_root(
    relation: FinlandParserDenominatorReceivingRelation,
) -> str:
    return _checker_leaf_hash(
        _COMPOSED_RELATION_DOMAIN
        if type(relation.selection) is FinlandOperativeClauseSelection
        and relation.selection.composed_blocks
        else _RELATION_DOMAIN,
        {
            "schema": FINLAND_PARSER_DENOMINATOR_RECEIVING_SCHEMA,
            "rule_id": FINLAND_PARSER_DENOMINATOR_RECEIVING_RULE_ID,
            "source_xml_hash": relation.source_xml_hash,
            "acquired_clause_hash": _text_hash(
                relation.acquired_clause_text
            ),
            "acquisition_raw_clause_hash": _text_hash(
                relation.acquisition_raw_clause_text
            ),
            "acquisition_preamble_hash": _text_hash(
                relation.acquisition_preamble_text
            ),
            "acquisition_selected_lane": (
                relation.acquisition_selected_lane
            ),
            "selection": _selection_projection(relation.selection),
            "received_denominator": _received_projection(
                relation.received_denominator
            ),
            "parse_facts": _parse_fact_projection(relation.parse_facts),
            "emitted_account_check": _account_check_projection(
                relation.emitted_account_check
            ),
            "affecting_work_id": relation.affecting_work_id,
            "affected_work_id": relation.affected_work_id,
        },
    )


def _resolve_path(
    root: etree._Element,
    path: tuple[tuple[str, str], ...],
) -> etree._Element:
    if type(path) is not tuple or not path:
        raise _PathFailure("path is empty or not exactly tuple")
    first = path[0]
    if (
        type(first) is not tuple
        or len(first) != 2
        or first[0] != root.tag
        or first[1] != "0"
    ):
        raise _PathFailure("path root does not name the source root")
    current = root
    for tag, ordinal_text in path[1:]:
        if type(tag) is not str or type(ordinal_text) is not str:
            raise _PathFailure("path step is not exact text")
        if (
            not ordinal_text.isascii()
            or not ordinal_text.isdecimal()
            or (len(ordinal_text) > 1 and ordinal_text.startswith("0"))
        ):
            raise _PathFailure("path ordinal is not canonical")
        ordinal = int(ordinal_text)
        matches = tuple(child for child in current if child.tag == tag)
        if ordinal >= len(matches):
            raise _PathFailure("path ordinal is outside matching siblings")
        current = matches[ordinal]
    return current


def composed_clause_block_texts(
    root: etree._Element,
    blocks: tuple[FinlandEnactingBlockBinding, ...],
    parse_facts: FinlandParserDenominatorParseFacts,
) -> tuple[str, ...] | None:
    """Align checked source blocks with the parser's character coordinates."""
    try:
        texts = tuple(
            normalize_tokenizer_text(_normalize_johtolause_verbs(
                etree.tostring(_resolve_path(root, block.xml_path), method="text", encoding="unicode", with_tail=False)
            ))
            for block in blocks
        )
    except _PathFailure:
        return None
    return texts if " ".join(texts) == parse_facts.normalized_parser_text else None


def _local_name(element: etree._Element) -> str:
    tag = element.tag
    if type(tag) is not str:
        return ""
    return tag.rsplit("}", 1)[-1].split(":", 1)[-1]


def _has_qualified_name_attribute(element: etree._Element) -> bool:
    return any(
        type(key) is str
        and key != "name"
        and key.rsplit("}", 1)[-1].split(":", 1)[-1] == "name"
        for key in element.attrib
    )


def _is_supported_formula(element: etree._Element) -> bool:
    parent = element.getparent()
    if parent is None:
        return False
    act = parent.getparent()
    return (
        _local_name(element) == "formula"
        and element.get("name") == "enactingClause"
        and not _has_qualified_name_attribute(element)
        and _local_name(parent) == "preamble"
        and act is not None
        and _local_name(act) == "act"
    )


def _selection_source_profile(
    root: etree._Element,
    *,
    acquisition_preamble_text: str,
) -> _SelectionSourceProfile:
    formulas = tuple(
        element
        for element in root.iter()
        if _is_supported_formula(element)
    )
    if len(formulas) != 1:
        return _SelectionSourceProfile(
            formula=None,
            container=None,
            block=None,
            withheld_candidate_count=len(formulas),
        )
    formula = formulas[0]
    blocks = tuple(
        element
        for element in formula.iterdescendants()
        if (
            _local_name(element) == "block"
            and element.get("name") in _OPERATIVE_BLOCK_NAMES
            and not _has_qualified_name_attribute(element)
        )
    )
    if (
        is_composed_enacting_clause(formula, blocks)
        and sum(
            _local_name(element) == "formula" and element.get("name") == "enactingClause"
            for element in root.iter()
        ) == 1
    ):
        return _SelectionSourceProfile(
            formula=formula,
            container=None,
            block=None,
            withheld_candidate_count=len(blocks),
            composed_blocks=blocks,
        )
    if len(blocks) != 1:
        return _SelectionSourceProfile(
            formula=None,
            container=None,
            block=None,
            withheld_candidate_count=len(blocks),
        )
    block = blocks[0]
    container = block.getparent()
    if (
        container is None
        or _local_name(container) != "blockContainer"
        or container.getparent() is not formula
    ):
        return _SelectionSourceProfile(
            formula=None,
            container=None,
            block=None,
            withheld_candidate_count=0,
        )
    selected_block_text = etree.tostring(
        block,
        method="text",
        encoding="unicode",
    ).strip()
    if block.get("name") != "substitutions" or not selected_block_text:
        return _SelectionSourceProfile(
            formula=None,
            container=None,
            block=None,
            withheld_candidate_count=1,
        )
    # Acquisition retains the compatibility johtolause text, which condenses
    # the cited statute title (for example "muutetaan (186/2021) 2 ja 3 §").
    # The raw block text keeps the full title, so compare the same normalized
    # representation instead of raw source bytes.
    try:
        normalized_johtolause = get_johtolause_from_tree(root)
    except (TypeError, ValueError):
        normalized_johtolause = ""
    if normalized_johtolause != acquisition_preamble_text:
        return _SelectionSourceProfile(
            formula=None,
            container=None,
            block=None,
            withheld_candidate_count=1,
        )
    return _SelectionSourceProfile(
        formula=formula,
        container=container,
        block=block,
        withheld_candidate_count=1,
    )


def _guard_authority(
    relation: FinlandParserDenominatorReceivingRelation,
) -> tuple[FinlandParserDenominatorReceivingFinding, ...]:
    owner = type(relation)
    if (
        owner.authorizes_mutation is not False
        or owner.replay_authorized is not False
    ):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .AUTHORITY_CONSTANT,
                "relation",
                "receiving authority constants must both be exactly False",
            ),
        )
    return ()


def _guard_source_acquisition(
    relation: FinlandParserDenominatorReceivingRelation,
    *,
    raw_source_bytes: bytes,
    acquired_clause_text: str,
    acquisition_raw_clause_text: str,
    acquisition_preamble_text: str,
    acquisition_selected_lane: str,
) -> tuple[FinlandParserDenominatorReceivingFinding, ...]:
    if (
        type(raw_source_bytes) is not bytes
        or type(acquired_clause_text) is not str
        or type(acquisition_raw_clause_text) is not str
        or type(acquisition_preamble_text) is not str
        or type(acquisition_selected_lane) is not str
    ):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .SOURCE_ACQUISITION,
                "source_acquisition",
                "detached source/acquisition facts are not exact bytes/text",
            ),
        )
    if (
        relation.source_xml_hash
        != hashlib.sha256(raw_source_bytes).hexdigest()
        or relation.acquired_clause_text != acquired_clause_text
        or relation.acquisition_raw_clause_text
        != acquisition_raw_clause_text
        or relation.acquisition_preamble_text != acquisition_preamble_text
        or relation.acquisition_selected_lane != acquisition_selected_lane
    ):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .SOURCE_ACQUISITION,
                "source_acquisition",
                "relation does not equal the detached acquired source facts",
            ),
        )
    return ()


def _guard_selection(
    relation: FinlandParserDenominatorReceivingRelation,
    *,
    raw_source_bytes: bytes,
    acquisition_raw_clause_text: str,
    acquisition_preamble_text: str,
    acquisition_selected_lane: str,
    selection: FinlandParserDenominatorSelectionFact,
) -> tuple[FinlandParserDenominatorReceivingFinding, ...]:
    if relation.selection != selection:
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
                "relation.selection",
                "relation selection differs from acquisition selection",
            ),
        )
    if type(selection) is FinlandParserDenominatorSelectionUnavailable:
        if (
            selection.selector_id
            != FINLAND_PARSER_DENOMINATOR_RECEIVING_SELECTOR_ID
            or type(selection).authorizes_mutation is not False
            or type(selection).replay_authorized is not False
        ):
            return (
                _finding(
                    FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
                    "selection.unavailable",
                    "unavailable selection owner or authority constants differ",
                ),
            )
        return ()
    if type(selection) is not FinlandOperativeClauseSelection:
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
                "selection",
                "selection is outside the exact acquisition union",
            ),
        )
    try:
        root = parse_corpus_xml(raw_source_bytes)
        source_profile = _selection_source_profile(
            root,
            acquisition_preamble_text=acquisition_preamble_text,
        )
    except (etree.XMLSyntaxError, TypeError, ValueError) as error:
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
                "selection.xml_paths",
                f"selection source did not reconstruct: {type(error).__name__}",
            ),
        )
    if (
        selection.selection_status
        is FinlandOperativeClauseSelectionStatus.WITHHELD
    ):
        if (
            source_profile.selected
            or selection.candidate_count
            != source_profile.withheld_candidate_count
        ):
            return (
                _finding(
                    FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
                    "selection",
                    "withheld selection differs from the detached source profile",
                ),
            )
        return ()
    if (
        selection.selection_status
        is not FinlandOperativeClauseSelectionStatus.SELECTED
    ):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
                "selection.selection_status",
                "selection status is outside the closed acquisition union",
            ),
        )
    if (
        acquisition_selected_lane != "preamble"
        or acquisition_raw_clause_text != acquisition_preamble_text
    ):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
                "acquisition.decision",
                "selected XML clause is not the acquired operative lane",
            ),
        )
    if selection.composed_blocks or source_profile.composed_blocks:
        if relation.acquired_clause_text != _normalize_johtolause_verbs(acquisition_preamble_text):
            return (
                _finding(
                    FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
                    "selection.composed_blocks",
                    "parser input differs from the normalized acquired composed clause",
                ),
            )
        return _guard_composed_selection(
            root,
            raw_source_bytes,
            selection,
            source_profile,
            acquisition_preamble_text,
        )
    try:
        formula = _resolve_path(root, selection.formula_xml_path)
        container = _resolve_path(
            root,
            selection.block_container_xml_path,
        )
        block = _resolve_path(root, selection.block_xml_path)
    except (etree.XMLSyntaxError, TypeError, ValueError, _PathFailure) as error:
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
                "selection.xml_paths",
                f"selected XML paths did not resolve: {type(error).__name__}",
            ),
        )
    if (
        selection.block_container_xml_path[:-1]
        != selection.formula_xml_path
        or selection.block_xml_path[:-1]
        != selection.block_container_xml_path
        or container.getparent() is not formula
        or block.getparent() is not container
        or _local_name(formula) != "formula"
        or formula.get("name") != "enactingClause"
        or _local_name(container) != "blockContainer"
        or _local_name(block) != "block"
        or block.get("name") != "substitutions"
        or formula is not source_profile.formula
        or container is not source_profile.container
        or block is not source_profile.block
    ):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
                "selection.xml_paths",
                "selected paths do not name the exact operative structural chain",
            ),
        )
    return ()


def _guard_composed_selection(
    root: etree._Element,
    raw_source_bytes: bytes,
    selection: FinlandOperativeClauseSelection,
    profile: _SelectionSourceProfile,
    preamble_text: str,
) -> tuple[FinlandParserDenominatorReceivingFinding, ...]:
    try:
        formula = _resolve_path(root, selection.formula_xml_path)
        paths = tuple(block.xml_path for block in selection.composed_blocks)
        nodes = tuple(_resolve_path(root, path) for path in paths)
        spans = {
            span.xml_path: (span.byte_offset, span.byte_offset + span.byte_len)
            for span in extract_xml_physical_spans(
                raw_source_bytes,
                xml_paths=frozenset((selection.formula_xml_path, *paths)),
            )
        }
        exact = (
            formula is profile.formula
            and len(nodes) == len(FinlandEnactingBlockRole)
            and nodes == profile.composed_blocks
            and tuple(block.role for block in selection.composed_blocks)
            == tuple(FinlandEnactingBlockRole)
            and selection.rule_id == FINLAND_COMPOSED_ENACTING_CLAUSE_RULE_ID
            and selection.candidate_count == len(nodes)
            and selection.composed_formula_byte_span == spans[selection.formula_xml_path]
            and all(
                block.byte_span == spans[block.xml_path]
                for block in selection.composed_blocks
            )
            and get_johtolause_from_tree(root) == preamble_text
        )
    except (KeyError, TypeError, ValueError):
        exact = False
    if exact:
        return ()
    return (
        _finding(
            FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
            "selection.composed_blocks",
            "composed block roles, paths, byte spans or clause text differ from the source",
        ),
    )


def _guard_work_pair(
    relation: FinlandParserDenominatorReceivingRelation,
    *,
    affecting_work_id: str,
    affected_work_id: str,
) -> tuple[FinlandParserDenominatorReceivingFinding, ...]:
    if (
        type(affecting_work_id) is not str
        or not affecting_work_id
        or type(affected_work_id) is not str
        or not affected_work_id
        or relation.affecting_work_id != affecting_work_id
        or relation.affected_work_id != affected_work_id
    ):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode.WORK_PAIR,
                "work_pair",
                "receiving work pair differs from the process work pair",
            ),
        )
    return ()


def _expected_parse_roots(
    *,
    parser_input_text: str,
    normalized_parser_text: str,
    parser_tokens: list[Token],
    normalization_rule_ids: tuple[str, ...],
    received_denominator: FinlandParserDenominatorReceived,
) -> tuple[str, str]:
    token_values: list[dict[str, object]] = []
    for index, token in enumerate(parser_tokens):
        token_values.append(
            {
                "token_index": index,
                "text": token.text,
                "category": token.cat,
                "char_start": token.char_start,
                "char_end": token.char_end,
            }
        )
    token_root = _checker_leaf_hash(
        _TOKEN_SPAN_DOMAIN,
        {"tokens": token_values},
    )
    if type(received_denominator) is SourceExpressionDenominatorAccount:
        received_kind = FinlandParserDenominatorReceivedKind.ACCOUNT.value
        received_ref = received_denominator.account_root
        received_source_hash = received_denominator.source_hash
        received_parser_token_count = (
            received_denominator.parser_token_count
        )
    elif type(received_denominator) is SourceExpressionDenominatorAbsence:
        received_kind = (
            FinlandParserDenominatorReceivedKind.TYPED_ABSENCE.value
        )
        received_ref = received_denominator.value
        received_source_hash = ""
        received_parser_token_count = 0
    else:
        raise TypeError("received denominator is outside the exact union")
    parse_root = _checker_leaf_hash(
        _PARSE_FACTS_DOMAIN,
        {
            "parser_input_hash": _text_hash(parser_input_text),
            "normalized_parser_text_hash": _text_hash(
                normalized_parser_text
            ),
            "parser_token_span_root": token_root,
            "normalization_rule_ids": list(normalization_rule_ids),
            "received_kind": received_kind,
            "received_ref": received_ref,
            "received_source_hash": received_source_hash,
            "received_parser_token_count": received_parser_token_count,
        },
    )
    return token_root, parse_root


def _guard_parse_binding(
    relation: FinlandParserDenominatorReceivingRelation,
    *,
    received_denominator: FinlandParserDenominatorReceived,
    parser_input_text: str,
    normalized_parser_text: str | None,
    parser_tokens: list[Token] | None,
    normalization_rule_ids: tuple[str, ...] | None,
    acquired_clause_text: str,
) -> tuple[FinlandParserDenominatorReceivingFinding, ...]:
    parse_facts = relation.parse_facts
    if (
        type(parser_input_text) is not str
        or parser_input_text != acquired_clause_text
        or type(normalized_parser_text) is not str
        or type(parser_tokens) is not list
        or type(normalization_rule_ids) is not tuple
        or type(parse_facts) is not FinlandParserDenominatorParseFacts
    ):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .PARSE_BINDING,
                "parse_facts",
                "exact parse input/evidence facts are absent or unbound",
            ),
        )
    if any(
        type(token) is not Token for token in parser_tokens
    ) or any(type(rule_id) is not str for rule_id in normalization_rule_ids):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .PARSE_BINDING,
                "parse_facts",
                "parse token or normalization-rule species is malformed",
            ),
        )
    if relation.received_denominator != received_denominator:
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .PARSE_BINDING,
                "relation.received_denominator",
                "relation denominator differs from the parse-result denominator",
            ),
        )
    if len(parse_facts.parser_tokens) != len(parser_tokens):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .PARSE_BINDING,
                "parse_facts.parser_tokens",
                "stored and detached parser token counts differ",
            ),
        )
    normalized_length = len(normalized_parser_text)
    for index, (stored, token) in enumerate(
        zip(parse_facts.parser_tokens, parser_tokens, strict=True)
    ):
        if (
            type(stored) is not FinlandParserDenominatorTokenSpan
            or stored.token_index != index
            or stored.text != token.text
            or stored.category != token.cat
            or stored.char_start != token.char_start
            or stored.char_end != token.char_end
        ):
            return (
                _finding(
                    FinlandParserDenominatorReceivingDisagreementCode
                    .PARSE_BINDING,
                    f"parse_facts.parser_tokens[{index}]",
                    "stored token does not equal detached parser evidence",
                ),
            )
        has_synthetic_offsets = (
            token.char_start == -1 and token.char_end == -1
        )
        has_normalized_offsets = (
            0 <= token.char_start < token.char_end <= normalized_length
        )
        if not (has_synthetic_offsets or has_normalized_offsets):
            return (
                _finding(
                    FinlandParserDenominatorReceivingDisagreementCode
                    .PARSE_BINDING,
                    f"parser_tokens[{index}]",
                    "token offsets do not name a normalized-text span",
                ),
            )
    try:
        token_root, parse_root = _expected_parse_roots(
            parser_input_text=parser_input_text,
            normalized_parser_text=normalized_parser_text,
            parser_tokens=parser_tokens,
            normalization_rule_ids=normalization_rule_ids,
            received_denominator=received_denominator,
        )
    except (TypeError, ValueError) as error:
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .PARSE_BINDING,
                "parse_facts",
                f"detached parse custody is malformed: {type(error).__name__}",
            ),
        )
    if (
        parse_facts.parser_input_text != parser_input_text
        or parse_facts.normalized_parser_text != normalized_parser_text
        or parse_facts.normalization_rule_ids != normalization_rule_ids
        or parse_facts.parser_input_hash != _text_hash(parser_input_text)
        or parse_facts.normalized_parser_text_hash
        != _text_hash(normalized_parser_text)
        or parse_facts.parser_token_span_root != token_root
        or parse_facts.parse_facts_root != parse_root
    ):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .PARSE_BINDING,
                "parse_facts",
                "stored parse hash/span custody does not reconstruct",
            ),
        )
    if type(received_denominator) is not SourceExpressionDenominatorAccount:
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .PARSE_BINDING,
                "received_denominator",
                "typed denominator absence cannot form a positive receiving join",
            ),
        )
    if (
        parse_facts.received_kind
        is not FinlandParserDenominatorReceivedKind.ACCOUNT
        or parse_facts.received_ref != received_denominator.account_root
        or parse_facts.received_source_hash
        != received_denominator.source_hash
        or parse_facts.received_parser_token_count
        != received_denominator.parser_token_count
        or received_denominator.parser_token_count != len(parser_tokens)
    ):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .PARSE_BINDING,
                "parse_facts.received_denominator",
                "account root/hash/span denominator does not join parser evidence",
            ),
        )
    return ()


def _guard_account_check(
    relation: FinlandParserDenominatorReceivingRelation,
    *,
    received_denominator: FinlandParserDenominatorReceived,
    acquired_clause_text: str,
    emitted_account_check: FinlandParserDenominatorEmittedAccountCheck,
) -> tuple[FinlandParserDenominatorReceivingFinding, ...]:
    if type(received_denominator) is not SourceExpressionDenominatorAccount:
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .ACCOUNT_CHECK,
                "received_denominator",
                "emitted-account checker requires an exact account",
            ),
        )
    reconstructed = _check_received_denominator(
        received_denominator,
        parser_input_text=acquired_clause_text,
    )
    if (
        type(reconstructed) is not SourceExpressionDenominatorAgreement
        or reconstructed.source_hash_binding
        is not SourceExpressionSourceHashBinding.BOUND_TO_PARSER_INPUT
        or reconstructed.account_root != received_denominator.account_root
        or relation.emitted_account_check != emitted_account_check
        or emitted_account_check != reconstructed
    ):
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .ACCOUNT_CHECK,
                "emitted_account_check",
                "emitted account-check result was non-positive or did not reconstruct",
            ),
        )
    return ()


def _guard_relation_root(
    relation: FinlandParserDenominatorReceivingRelation,
) -> tuple[FinlandParserDenominatorReceivingFinding, ...]:
    try:
        expected = _expected_relation_root(relation)
    except (TypeError, ValueError) as error:
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .RELATION_ROOT,
                "relation.relation_root",
                f"relation projection is malformed: {type(error).__name__}",
            ),
        )
    if relation.relation_root != expected:
        return (
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .RELATION_ROOT,
                "relation.relation_root",
                "stored relation root does not commit the stored fields",
            ),
        )
    return ()


def _species_disagreement(
    detail: str,
) -> FinlandParserDenominatorReceivingDisagreement:
    return FinlandParserDenominatorReceivingDisagreement(
        relation=None,
        findings=(
            _finding(
                FinlandParserDenominatorReceivingDisagreementCode
                .RELATION_SPECIES,
                "relation",
                detail,
            ),
        ),
    )


def _account_root(
    received_denominator: FinlandParserDenominatorReceived,
) -> str:
    if type(received_denominator) is SourceExpressionDenominatorAccount:
        return received_denominator.account_root
    raise TypeError("positive receiving agreement requires an account")


def check_finland_parser_denominator_receiving(
    relation: FinlandParserDenominatorReceivingRelation,
    *,
    raw_source_bytes: bytes,
    acquired_clause_text: str,
    acquisition_raw_clause_text: str,
    acquisition_preamble_text: str,
    acquisition_selected_lane: str,
    selection: FinlandParserDenominatorSelectionFact,
    received_denominator: FinlandParserDenominatorReceived,
    parser_input_text: str,
    normalized_parser_text: str | None,
    parser_tokens: list[Token] | None,
    normalization_rule_ids: tuple[str, ...] | None,
    emitted_account_check: FinlandParserDenominatorEmittedAccountCheck,
    affecting_work_id: str,
    affected_work_id: str,
) -> FinlandParserDenominatorReceivingResult:
    """Reconstruct the finite receiving proposition from detached facts."""

    if type(relation) is not FinlandParserDenominatorReceivingRelation:
        return _species_disagreement(
            "candidate is not exactly FinlandParserDenominatorReceivingRelation"
        )
    findings = (
        *_guard_authority(relation),
        *_guard_source_acquisition(
            relation,
            raw_source_bytes=raw_source_bytes,
            acquired_clause_text=acquired_clause_text,
            acquisition_raw_clause_text=acquisition_raw_clause_text,
            acquisition_preamble_text=acquisition_preamble_text,
            acquisition_selected_lane=acquisition_selected_lane,
        ),
        *_guard_selection(
            relation,
            raw_source_bytes=raw_source_bytes,
            acquisition_raw_clause_text=acquisition_raw_clause_text,
            acquisition_preamble_text=acquisition_preamble_text,
            acquisition_selected_lane=acquisition_selected_lane,
            selection=selection,
        ),
        *_guard_work_pair(
            relation,
            affecting_work_id=affecting_work_id,
            affected_work_id=affected_work_id,
        ),
        *_guard_parse_binding(
            relation,
            received_denominator=received_denominator,
            parser_input_text=parser_input_text,
            normalized_parser_text=normalized_parser_text,
            parser_tokens=parser_tokens,
            normalization_rule_ids=normalization_rule_ids,
            acquired_clause_text=acquired_clause_text,
        ),
        *_guard_account_check(
            relation,
            received_denominator=received_denominator,
            acquired_clause_text=acquired_clause_text,
            emitted_account_check=emitted_account_check,
        ),
        *_guard_relation_root(relation),
    )
    if findings:
        return FinlandParserDenominatorReceivingDisagreement(
            relation=relation,
            findings=findings,
        )
    return FinlandParserDenominatorReceivingAgreement(relation=relation)
