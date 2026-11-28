"""Bounded source-coordinate evidence for one parser-owned FI clause.

The acquisition layer selects the operative XML branch and supplies that typed
selection here.  This module only checks the selected path against a bounded
Expat event walk and joins its detached character coordinates to the already
produced parser evidence and source-expression observation.  It never chooses a
legal clause, scans for a legal phrase, or produces a replay operation.
"""

import hashlib
import re
from dataclasses import dataclass, field
from enum import StrEnum
from collections.abc import Iterable
from xml.parsers import expat

from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.finland.johtolause.api import ClauseParserEvidenceTape
from lawvm.finland.johtolause.lexicon import Token
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionIdentityStatus,
    SourceExpressionPopulation,
    SourceExpressionPopulationStatus,
    is_exact_source_expression_profile,
    validate_source_expression_population,
)
from lawvm.finland.metadata import (
    FI_CROSS_LAW_DESCRIPTION_STRIP_RULE_ID,
    FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
    FinlandOperativeClauseSelection,
    FinlandOperativeClauseSelectionStatus,
    _ENACTING_BLOCK_NAMES,
    _strip_cross_law_description_with_map,
)
from lawvm.finland.source_verb import SourceVerb
from lawvm.substrate.source import Availability, LogicalKind, SourceRole
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

FINLAND_SOURCE_COORDINATE_MAX_BYTES = 16 * 1024 * 1024
FINLAND_SOURCE_COORDINATE_MAX_NESTING = 512
FINLAND_SOURCE_COORDINATE_MAX_EVENTS = 200_000
FINLAND_SOURCE_COORDINATE_MAX_CHUNKS = 100_000
FINLAND_SOURCE_COORDINATE_RULE_ID = (
    "fi.source_coordinate.parser_selected_substitutions.v1"
)
_COORDINATE_PROVENANCE_DOMAIN = "fi.source_coordinate_provenance.v2"
_COORDINATE_OBSERVATION_DOMAIN = "fi.source_coordinate_observation.v2"


class FinlandSourceCoordinateStatus(StrEnum):
    VERIFIED = "verified"
    WITHHELD = "withheld"


class FinlandSourceCoordinateFormulaRole(StrEnum):
    ENACTING_CLAUSE = "enacting_clause"


class FinlandSourceCoordinateRelation(StrEnum):
    SELECTED_FORMULA_SUBSTITUTIONS_BLOCK = "selected_formula_substitutions_block"


class FinlandSourceCoordinateTerminalCode(StrEnum):
    SOURCE_WITNESS_MISMATCH = "source_witness_mismatch"
    SOURCE_WITNESS_RESIDUAL = "source_witness_residual"
    SOURCE_MANIFESTATION_MISMATCH = "source_manifestation_mismatch"
    SOURCE_REVISION_MISMATCH = "source_revision_mismatch"
    SOURCE_ARTIFACT_MISMATCH = "source_artifact_mismatch"
    OPERATIVE_SELECTION_WITHHELD = "operative_selection_withheld"
    FORMULA_CONTEXT_MISSING = "formula_context_missing"
    FORMULA_CONTEXT_AMBIGUOUS = "formula_context_ambiguous"
    FORMULA_CONTEXT_RELATION_MISMATCH = "formula_context_relation_mismatch"
    XML_MALFORMED = "xml_malformed"
    XML_DTD_ENTITY = "xml_dtd_or_entity"
    XML_RESOURCE_LIMIT = "xml_resource_limit"
    XML_CHARACTER_DATA_MAP_MISMATCH = "xml_character_data_map_mismatch"
    PARSER_EVIDENCE_MISSING = "parser_evidence_missing"
    PARSER_DECLINED = "parser_declined"
    PARSER_RESULT_ERROR = "parser_result_error"
    PARSER_RESULT_RESIDUAL = "parser_result_residual"
    SOURCE_EXPRESSION_WITHHELD = "source_expression_withheld"
    SOURCE_EXPRESSION_PROFILE_MISMATCH = "source_expression_profile_mismatch"
    SOURCE_REQUEST_MISMATCH = "source_request_mismatch"
    NORMALIZATION_NONREVERSIBLE = "normalization_nonreversible"
    NORMALIZATION_AMBIGUOUS = "normalization_ambiguous"
    EXPRESSION_SPAN_MISMATCH = "expression_span_mismatch"
    MEMBER_SPAN_MISMATCH = "member_span_mismatch"
    SOURCE_SPAN_MISMATCH = "source_span_mismatch"


@dataclass(frozen=True, slots=True)
class FinlandSourceCoordinateTerminal:
    """One bounded reason why coordinate provenance was withheld."""

    code: FinlandSourceCoordinateTerminalCode
    detail: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, FinlandSourceCoordinateTerminalCode):
            raise TypeError("terminal code must be FinlandSourceCoordinateTerminalCode")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("terminal detail must be non-empty text")
        if len(self.detail) > 400:
            raise ValueError("terminal detail must be at most 400 characters")


@dataclass(frozen=True, slots=True)
class FinlandSourceCoordinateCoverage:
    """One-unit coverage for the requested source-coordinate observation."""

    total: int
    owned: int
    residual: int
    benign: int = 0
    violation: int = 0

    def __post_init__(self) -> None:
        values = (self.total, self.owned, self.residual, self.benign, self.violation)
        if any(type(value) is not int or value < 0 for value in values):
            raise ValueError("coordinate coverage counts must be non-negative integers")
        if self.total != 1:
            raise ValueError("the bounded coordinate request has exactly one unit")
        if self.owned + self.residual + self.benign + self.violation != self.total:
            raise ValueError("coordinate coverage must partition its one requested unit")


@dataclass(frozen=True, slots=True)
class FinlandSourceByteSpan:
    """A detached, possibly non-contiguous UTF-8 source coordinate."""

    segments: tuple[tuple[int, int], ...]

    def __post_init__(self) -> None:
        if type(self.segments) is not tuple or not self.segments:
            raise ValueError("source byte span must contain one or more segments")
        previous_end = -1
        for segment in self.segments:
            if (
                type(segment) is not tuple
                or len(segment) != 2
                or type(segment[0]) is not int
                or type(segment[1]) is not int
                or segment[0] < 0
                or segment[1] <= segment[0]
                or segment[0] < previous_end
            ):
                raise ValueError("source byte span contains invalid or overlapping segments")
            previous_end = segment[1]

    @property
    def contiguous(self) -> tuple[int, int] | None:
        if len(self.segments) == 1:
            return self.segments[0]
        return None


@dataclass(frozen=True, slots=True)
class FinlandSourceCoordinateMember:
    """One parser-owned member joined to detached source byte segments."""

    source_order: int
    label: str
    parser_token_span: tuple[int, int]
    parser_char_span: tuple[int, int]
    source_byte_span: FinlandSourceByteSpan
    quote_hash: str

    def __post_init__(self) -> None:
        if type(self.source_order) is not int or self.source_order < 0:
            raise ValueError("member source_order must be non-negative")
        if type(self.label) is not str or not self.label:
            raise ValueError("member label must be non-empty text")
        _validate_interval(self.parser_token_span, "member parser token span")
        _validate_interval(self.parser_char_span, "member parser character span")
        if type(self.source_byte_span) is not FinlandSourceByteSpan:
            raise TypeError("member source_byte_span must be FinlandSourceByteSpan")
        _validate_hash(self.quote_hash, "member quote_hash")


@dataclass(frozen=True, slots=True)
class FinlandSourceCoordinateProvenance:
    """Verified source-coordinate value with no semantic or replay payload."""

    selection_rule_id: str
    formula_role: FinlandSourceCoordinateFormulaRole
    source_relation: FinlandSourceCoordinateRelation
    source_record_id: str
    source_unit_id: str
    manifestation_id: str
    source_revision_id: str
    source_artifact_id: str
    formula_xml_path: tuple[tuple[str, str], ...]
    block_container_xml_path: tuple[tuple[str, str], ...]
    block_xml_path: tuple[tuple[str, str], ...]
    formula_byte_span: tuple[int, int]
    block_container_byte_span: tuple[int, int]
    block_byte_span: tuple[int, int]
    expression_parser_token_span: tuple[int, int]
    expression_parser_char_span: tuple[int, int]
    expression_source_byte_span: FinlandSourceByteSpan
    expression_last_separator_is_conjunction: bool
    members: tuple[FinlandSourceCoordinateMember, ...]
    parser_normalization_rule_ids: tuple[str, ...]
    parser_witness_rule_ids: tuple[str, ...]
    source_expression_observation_root: str
    evidence_root: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.selection_rule_id) is not str or not self.selection_rule_id:
            raise ValueError("selection_rule_id must be non-empty text")
        if not isinstance(self.formula_role, FinlandSourceCoordinateFormulaRole):
            raise TypeError("formula_role must be FinlandSourceCoordinateFormulaRole")
        if not isinstance(self.source_relation, FinlandSourceCoordinateRelation):
            raise TypeError("source_relation must be FinlandSourceCoordinateRelation")
        for name in (
            "source_record_id",
            "source_unit_id",
            "manifestation_id",
            "source_revision_id",
            "source_artifact_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value:
                raise ValueError(f"{name} must be non-empty text")
        for name in (
            "formula_xml_path",
            "block_container_xml_path",
            "block_xml_path",
        ):
            _validate_xml_path(getattr(self, name), name)
        for name in (
            "formula_byte_span",
            "block_container_byte_span",
            "block_byte_span",
            "expression_parser_token_span",
            "expression_parser_char_span",
        ):
            _validate_interval(getattr(self, name), name)
        if not isinstance(self.expression_source_byte_span, FinlandSourceByteSpan):
            raise TypeError("expression_source_byte_span must be FinlandSourceByteSpan")
        if type(self.expression_last_separator_is_conjunction) is not bool:
            raise TypeError("expression_last_separator_is_conjunction must be bool")
        _validate_hash(
            self.source_expression_observation_root,
            "source_expression_observation_root",
        )
        if type(self.members) is not tuple or not self.members:
            raise ValueError("coordinate provenance must retain at least one member")
        if not all(isinstance(member, FinlandSourceCoordinateMember) for member in self.members):
            raise TypeError("coordinate provenance members must be typed members")
        if tuple(member.source_order for member in self.members) != tuple(range(len(self.members))):
            raise ValueError("coordinate members must retain contiguous source order")
        for name in ("parser_normalization_rule_ids", "parser_witness_rule_ids"):
            values = getattr(self, name)
            if type(values) is not tuple or any(type(value) is not str or not value for value in values):
                raise ValueError(f"{name} must be a tuple of non-empty strings")
        object.__setattr__(self, "evidence_root", self._compute_evidence_root())

    def _evidence_body(self) -> JsonValue:
        return {
            "selection_rule_id": self.selection_rule_id,
            "formula_role": self.formula_role.value,
            "source_relation": self.source_relation.value,
            "source_record_id": self.source_record_id,
            "source_unit_id": self.source_unit_id,
            "manifestation_id": self.manifestation_id,
            "source_revision_id": self.source_revision_id,
            "source_artifact_id": self.source_artifact_id,
            "formula_xml_path": [list(step) for step in self.formula_xml_path],
            "block_container_xml_path": [
                list(step) for step in self.block_container_xml_path
            ],
            "block_xml_path": [list(step) for step in self.block_xml_path],
            "formula_byte_span": list(self.formula_byte_span),
            "block_container_byte_span": list(self.block_container_byte_span),
            "block_byte_span": list(self.block_byte_span),
            "expression_parser_token_span": list(self.expression_parser_token_span),
            "expression_parser_char_span": list(self.expression_parser_char_span),
            "expression_source_byte_span": [
                list(segment) for segment in self.expression_source_byte_span.segments
            ],
            "expression_last_separator_is_conjunction": self.expression_last_separator_is_conjunction,
            "source_expression_observation_root": self.source_expression_observation_root,
            "members": [
                {
                    "source_order": member.source_order,
                    "label": member.label,
                    "parser_token_span": list(member.parser_token_span),
                    "parser_char_span": list(member.parser_char_span),
                    "source_byte_span": [
                        list(segment) for segment in member.source_byte_span.segments
                    ],
                    "quote_hash": member.quote_hash,
                }
                for member in self.members
            ],
            "parser_normalization_rule_ids": list(self.parser_normalization_rule_ids),
            "parser_witness_rule_ids": list(self.parser_witness_rule_ids),
        }

    def _compute_evidence_root(self) -> str:
        return leaf_hash(_COORDINATE_PROVENANCE_DOMAIN, self._evidence_body())

    def recompute_evidence_root(self) -> str:
        """Recompute the detached evidence commitment for tamper checks."""
        return self._compute_evidence_root()

    @property
    def expression_source_byte_span_contiguous(self) -> tuple[int, int] | None:
        return self.expression_source_byte_span.contiguous

    @property
    def authorizes_mutation(self) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class FinlandSourceCoordinateObservation:
    """Evidence-only result of the bounded source-coordinate join."""

    observation_status: FinlandSourceCoordinateStatus
    provenance: FinlandSourceCoordinateProvenance | None
    terminals: tuple[FinlandSourceCoordinateTerminal, ...]
    coverage: FinlandSourceCoordinateCoverage
    source_expression_observation_root: str | None = None
    evidence_root: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.observation_status, FinlandSourceCoordinateStatus):
            raise TypeError("status must be FinlandSourceCoordinateStatus")
        if type(self.terminals) is not tuple:
            raise TypeError("terminals must be a tuple")
        if self.source_expression_observation_root is not None:
            _validate_hash(
                self.source_expression_observation_root,
                "source_expression_observation_root",
            )
        if self.observation_status is FinlandSourceCoordinateStatus.VERIFIED:
            if type(self.provenance) is not FinlandSourceCoordinateProvenance:
                raise TypeError(
                    "verified coordinate observation provenance must be exactly typed"
                )
            if self.provenance is None or self.terminals or self.coverage != FinlandSourceCoordinateCoverage(1, 1, 0):
                raise ValueError("verified coordinate observation must be closed")
            if (
                self.source_expression_observation_root is None
                or self.provenance.source_expression_observation_root
                != self.source_expression_observation_root
            ):
                raise ValueError(
                    "verified coordinate observation must retain the source-expression root"
                )
        else:
            if self.provenance is not None or not self.terminals or self.coverage != FinlandSourceCoordinateCoverage(1, 0, 1):
                raise ValueError("withheld coordinate observation must retain a terminal")
        object.__setattr__(self, "evidence_root", self._compute_evidence_root())

    def _compute_evidence_root(self) -> str:
        return leaf_hash(
            _COORDINATE_OBSERVATION_DOMAIN,
            {
                "observation_status": self.observation_status.value,
                "source_expression_observation_root": self.source_expression_observation_root,
                "provenance_root": (
                    self.provenance.recompute_evidence_root()
                    if self.provenance is not None
                    else None
                ),
                "terminals": [
                    {"code": terminal.code.value, "detail": terminal.detail}
                    for terminal in self.terminals
                ],
                "coverage": {
                    "total": self.coverage.total,
                    "owned": self.coverage.owned,
                    "residual": self.coverage.residual,
                    "benign": self.coverage.benign,
                    "violation": self.coverage.violation,
                },
            },
        )

    def recompute_evidence_root(self) -> str:
        """Recompute the detached observation commitment for tamper checks."""
        return self._compute_evidence_root()

    @property
    def authorizes_mutation(self) -> bool:
        return False


@dataclass(slots=True)
class _CoordinateFrame:
    local_name: str
    path: tuple[tuple[str, str], ...]
    byte_start: int
    attrs: dict[str, str]
    formula_candidate: bool
    block_container: bool
    selected_block: bool
    child_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _SelectedNode:
    path: tuple[tuple[str, str], ...]
    byte_start: int
    byte_end: int


@dataclass(frozen=True, slots=True)
class _CharacterChunk:
    text: str
    segments: tuple[tuple[int, int], ...]


@dataclass(frozen=True, slots=True)
class _TapeChar:
    text: str
    segments: tuple[tuple[int, int], ...]


class _CoordinateScanFailure(Exception):
    def __init__(self, code: FinlandSourceCoordinateTerminalCode, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail)


def _terminal(code: FinlandSourceCoordinateTerminalCode, detail: str) -> FinlandSourceCoordinateTerminal:
    return FinlandSourceCoordinateTerminal(code=code, detail=detail[:400])


def _validate_interval(value: tuple[int, int], name: str) -> None:
    if (
        type(value) is not tuple
        or len(value) != 2
        or type(value[0]) is not int
        or type(value[1]) is not int
        or value[0] < 0
        or value[1] <= value[0]
    ):
        raise ValueError(f"{name} must be a non-empty half-open interval")


def _validate_xml_path(value: tuple[tuple[str, str], ...], name: str) -> None:
    if type(value) is not tuple or not value:
        raise ValueError(f"{name} must be a non-empty XML path")
    for step in value:
        if (
            type(step) is not tuple
            or len(step) != 2
            or type(step[0]) is not str
            or type(step[1]) is not str
            or not step[0]
            or not step[1]
        ):
            raise ValueError(f"{name} contains an invalid XML path step")


def _validate_hash(value: str, name: str) -> None:
    if type(value) is not str or not re.fullmatch(r"sha256:[0-9a-f]{64}", value):
        raise ValueError(f"{name} must be a sha256 content hash")


def _local_name(name: str) -> str:
    return name.rsplit("}", 1)[-1].split(":", 1)[-1]


def _expanded_name(name: str) -> str:
    """Normalize Expat's namespace-expanded name to lxml's path spelling."""

    if "}" in name:
        namespace, local = name.rsplit("}", 1)
        return f"{{{namespace}}}{local}"
    return name.rsplit(":", 1)[-1]


def _attribute_map(attrs: dict[str, str]) -> dict[str, str]:
    return dict(attrs)


def _has_qualified_name_attribute(attrs: dict[str, str]) -> bool:
    return any(
        key != "name" and _local_name(key) == "name"
        for key in attrs
    )


def _merge_segments(segments: Iterable[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    ordered = sorted(segments)
    merged: list[list[int]] = []
    for start, end in ordered:
        if start < 0 or end <= start:
            raise _CoordinateScanFailure(
                FinlandSourceCoordinateTerminalCode.XML_CHARACTER_DATA_MAP_MISMATCH,
                "character data produced an invalid source byte interval",
            )
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return tuple((start, end) for start, end in merged)


def _entity_character(raw_bytes: bytes, start: int) -> tuple[str, int] | None:
    if start >= len(raw_bytes) or raw_bytes[start : start + 1] != b"&":
        return None
    end = raw_bytes.find(b";", start + 1, min(len(raw_bytes), start + 130))
    if end < 0:
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.XML_CHARACTER_DATA_MAP_MISMATCH,
            "entity reference has no bounded semicolon terminator",
        )
    body = raw_bytes[start + 1 : end]
    if body in {b"amp", b"lt", b"gt", b"apos", b"quot"}:
        return {
            b"amp": "&",
            b"lt": "<",
            b"gt": ">",
            b"apos": "'",
            b"quot": '"',
        }[body], end + 1
    if body.startswith(b"#x") or body.startswith(b"#X"):
        number = body[2:]
        base = 16
    elif body.startswith(b"#"):
        number = body[1:]
        base = 10
    else:
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.XML_DTD_ENTITY,
            "undeclared named XML entity is not accepted by the coordinate scanner",
        )
    try:
        codepoint = int(number, base)
        value = chr(codepoint)
    except (ValueError, OverflowError):
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.XML_CHARACTER_DATA_MAP_MISMATCH,
            "numeric XML entity has an invalid Unicode code point",
        ) from None
    return value, end + 1


def _find_markup_end(raw_bytes: bytes, start: int) -> int:
    """Find a structural ``>`` while respecting quoted XML attributes."""

    quote: int | None = None
    for index in range(start, len(raw_bytes)):
        byte = raw_bytes[index]
        if quote is not None:
            if byte == quote:
                quote = None
        elif byte in (ord("'"), ord('"')):
            quote = byte
        elif byte == ord(">"):
            return index + 1
    raise _CoordinateScanFailure(
        FinlandSourceCoordinateTerminalCode.XML_MALFORMED,
        "selected XML tag has no byte-complete structural terminator",
    )


def _map_character_data(
    raw_bytes: bytes,
    start: int,
    text: str,
) -> tuple[tuple[tuple[int, int], ...], ...]:
    """Map one Expat character event without inspecting its legal content."""

    if start < 0 or start >= len(raw_bytes):
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.XML_CHARACTER_DATA_MAP_MISMATCH,
            "character data cursor is outside the supplied XML bytes",
        )
    cursor = start
    mapped: list[tuple[tuple[int, int], ...]] = []
    for character in text:
        entity = _entity_character(raw_bytes, cursor)
        if entity is not None:
            decoded, next_cursor = entity
            if decoded != character:
                raise _CoordinateScanFailure(
                    FinlandSourceCoordinateTerminalCode.XML_CHARACTER_DATA_MAP_MISMATCH,
                    "expanded XML entity does not match Expat character data",
                )
            mapped.append(((cursor, next_cursor),))
            cursor = next_cursor
            continue
        if raw_bytes[cursor : cursor + 2] == b"\r\n" and character == "\n":
            mapped.append(((cursor, cursor + 2),))
            cursor += 2
            continue
        if raw_bytes[cursor : cursor + 1] == b"\r" and character == "\n":
            mapped.append(((cursor, cursor + 1),))
            cursor += 1
            continue
        encoded = character.encode("utf-8")
        end = cursor + len(encoded)
        if end > len(raw_bytes) or raw_bytes[cursor:end] != encoded:
            raise _CoordinateScanFailure(
                FinlandSourceCoordinateTerminalCode.XML_CHARACTER_DATA_MAP_MISMATCH,
                "UTF-8 character data does not round-trip to its Expat byte cursor",
            )
        mapped.append(((cursor, end),))
        cursor = end
    return tuple(mapped)


def _scan_selected_xml(
    raw_bytes: bytes,
    selection: FinlandOperativeClauseSelection,
    *,
    chunk_size: int = 64 * 1024,
) -> tuple[tuple[_SelectedNode, ...], tuple[_CharacterChunk, ...]]:
    """Scan source structure while consuming, never choosing, selection paths."""

    expected_formula = selection.formula_xml_path
    expected_container = selection.block_container_xml_path
    expected_block = selection.block_xml_path
    if not (
        expected_formula
        and expected_container[: len(expected_formula)] == expected_formula
        and expected_block[: len(expected_container)] == expected_container
    ):
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_RELATION_MISMATCH,
            "acquisition selection paths are not a nested formula/blockContainer/block chain",
        )
    if type(raw_bytes) is not bytes:
        raise TypeError("raw_bytes must be exactly bytes")
    if type(chunk_size) is not int or chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer")
    if len(raw_bytes) > FINLAND_SOURCE_COORDINATE_MAX_BYTES:
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.XML_RESOURCE_LIMIT,
            "source XML exceeds the bounded coordinate input size",
        )

    parser = expat.ParserCreate(namespace_separator="}")
    stack: list[_CoordinateFrame] = []
    nodes: list[_SelectedNode] = []
    chunks: list[_CharacterChunk] = []
    formula_candidates: list[tuple[tuple[str, str], ...]] = []
    operative_block_candidates: list[tuple[tuple[str, str], ...]] = []
    block_candidates: list[tuple[tuple[str, str], ...]] = []
    event_count = 0

    def resource_event() -> None:
        nonlocal event_count
        event_count += 1
        if event_count > FINLAND_SOURCE_COORDINATE_MAX_EVENTS:
            raise _CoordinateScanFailure(
                FinlandSourceCoordinateTerminalCode.XML_RESOURCE_LIMIT,
                "source XML event count exceeds the bounded coordinate limit",
            )

    def reject_doctype(*_args: str | bool | None) -> None:
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.XML_DTD_ENTITY,
            "DTD or entity declaration is outside the bounded XML source contract",
        )

    parser.StartDoctypeDeclHandler = reject_doctype
    parser.EntityDeclHandler = reject_doctype
    def reject_external_entity(*_args: str | bool | None) -> bool:
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.XML_DTD_ENTITY,
            "external XML entity is outside the bounded XML source contract",
        )

    parser.ExternalEntityRefHandler = reject_external_entity
    parser.SkippedEntityHandler = reject_doctype

    def start(name: str, attrs: dict[str, str]) -> None:
        resource_event()
        if len(stack) >= FINLAND_SOURCE_COORDINATE_MAX_NESTING:
            raise _CoordinateScanFailure(
                FinlandSourceCoordinateTerminalCode.XML_RESOURCE_LIMIT,
                "source XML nesting exceeds the bounded coordinate limit",
            )
        local = _local_name(name)
        if stack:
            parent = stack[-1]
            expanded = _expanded_name(name)
            ordinal = parent.child_counts.get(expanded, 0)
            parent.child_counts[expanded] = ordinal + 1
            path = parent.path + ((expanded, str(ordinal)),)
        else:
            path = ((_expanded_name(name), "0"),)
        local_attrs = _attribute_map(attrs)
        qualified_name = _has_qualified_name_attribute(local_attrs)
        formula_candidate = (
            local == "formula"
            and local_attrs.get("name") == "enactingClause"
            and not qualified_name
            and len(stack) >= 2
            and stack[-1].local_name == "preamble"
            and stack[-2].local_name == "act"
        )
        block_container = local == "blockContainer"
        inside_formula = any(frame.formula_candidate for frame in stack)
        eligible_block = (
            local == "block"
            and local_attrs.get("name") in _ENACTING_BLOCK_NAMES
            and not qualified_name
            and inside_formula
        )
        if eligible_block:
            operative_block_candidates.append(path)
        block_candidate = (
            eligible_block
            and local_attrs.get("name") == "substitutions"
            and len(stack) >= 2
            and stack[-2].formula_candidate
            and stack[-1].block_container
        )
        if formula_candidate:
            formula_candidates.append(path)
        if block_candidate:
            block_candidates.append(path)
        frame = _CoordinateFrame(
            local_name=local,
            path=path,
            byte_start=parser.CurrentByteIndex,
            attrs=local_attrs,
            formula_candidate=formula_candidate,
            block_container=block_container,
            selected_block=path == expected_block,
        )
        stack.append(frame)
        if path in {expected_formula, expected_container, expected_block}:
            if len(nodes) >= 3:
                raise _CoordinateScanFailure(
                    FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_AMBIGUOUS,
                    "selected structural XML path was emitted more than once",
                )

    def character_data(data: str) -> None:
        resource_event()
        if not stack or not any(frame.selected_block for frame in stack):
            return
        start_offset = parser.CurrentByteIndex
        mapped = _map_character_data(raw_bytes, start_offset, data)
        if len(chunks) >= FINLAND_SOURCE_COORDINATE_MAX_CHUNKS:
            raise _CoordinateScanFailure(
                FinlandSourceCoordinateTerminalCode.XML_RESOURCE_LIMIT,
                "selected XML character-data chunk count exceeds the bounded limit",
            )
        chunks.append(
            _CharacterChunk(
                text=data,
                segments=tuple(segment for char_segments in mapped for segment in char_segments),
            )
        )

    def end(name: str) -> None:
        resource_event()
        local = _local_name(name)
        if not stack:
            raise _CoordinateScanFailure(
                FinlandSourceCoordinateTerminalCode.XML_MALFORMED,
                "XML end event has no matching open element",
            )
        frame = stack.pop()
        if frame.local_name != local:
            raise _CoordinateScanFailure(
                FinlandSourceCoordinateTerminalCode.XML_MALFORMED,
                "XML element stack is inconsistent",
            )
        if frame.path in {expected_formula, expected_container, expected_block}:
            nodes.append(
                _SelectedNode(
                    path=frame.path,
                    byte_start=frame.byte_start,
                    byte_end=_find_markup_end(raw_bytes, parser.CurrentByteIndex),
                )
            )

    parser.StartElementHandler = start
    parser.CharacterDataHandler = character_data
    parser.EndElementHandler = end
    try:
        for offset in range(0, len(raw_bytes), chunk_size):
            parser.Parse(raw_bytes[offset : offset + chunk_size], offset + chunk_size >= len(raw_bytes))
        if not raw_bytes:
            parser.Parse(raw_bytes, True)
    except _CoordinateScanFailure:
        raise
    except expat.ExpatError as error:
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.XML_MALFORMED,
            f"source XML cannot be coordinate-scanned: {error}",
        ) from error

    if formula_candidates != [expected_formula]:
        code = (
            FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_MISSING
            if not formula_candidates
            else FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_AMBIGUOUS
            if len(formula_candidates) > 1
            else FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_RELATION_MISMATCH
        )
        raise _CoordinateScanFailure(code, "source XML does not contain the acquisition-selected formula path")
    if operative_block_candidates != [expected_block]:
        code = (
            FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_MISSING
            if not operative_block_candidates
            else FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_AMBIGUOUS
            if len(operative_block_candidates) > 1
            else FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_RELATION_MISMATCH
        )
        raise _CoordinateScanFailure(code, "source XML does not contain exactly one eligible operative amendment block")
    if block_candidates != [expected_block]:
        code = (
            FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_MISSING
            if not block_candidates
            else FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_AMBIGUOUS
            if len(block_candidates) > 1
            else FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_RELATION_MISMATCH
        )
        raise _CoordinateScanFailure(code, "source XML does not contain the acquisition-selected substitutions path")
    if len(nodes) != 3:
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_MISSING,
            "source XML did not emit all three selected structural spans",
        )
    ordered_nodes = tuple(sorted(nodes, key=lambda node: len(node.path)))
    if tuple(node.path for node in ordered_nodes) != (
        expected_formula,
        expected_container,
        expected_block,
    ):
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_RELATION_MISMATCH,
            "selected XML structural spans do not preserve acquisition path order",
        )
    if not chunks:
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_MISSING,
            "selected substitutions block contains no character data",
        )
    return ordered_nodes, tuple(chunks)


def _build_tape(chunks: tuple[_CharacterChunk, ...]) -> tuple[str, tuple[_TapeChar, ...]]:
    chars: list[_TapeChar] = []
    cursor = 0
    for chunk in chunks:
        if len(chunk.text) == 0:
            continue
        if len(chunk.segments) != len(chunk.text):
            raise _CoordinateScanFailure(
                FinlandSourceCoordinateTerminalCode.XML_CHARACTER_DATA_MAP_MISMATCH,
                "character-data coordinate map is not one-to-one",
            )
        for index, character in enumerate(chunk.text):
            chars.append(
                _TapeChar(
                    text=character,
                    segments=(chunk.segments[index],),
                )
            )
        cursor += len(chunk.text)
    normalized: list[_TapeChar] = []
    for item in chars:
        if item.text.isspace():
            if normalized and normalized[-1].text == " ":
                normalized[-1] = _TapeChar(
                    text=" ",
                    segments=_merge_segments((*normalized[-1].segments, *item.segments)),
                )
            else:
                normalized.append(_TapeChar(text=" ", segments=item.segments))
        else:
            normalized.append(item)
    while normalized and normalized[0].text == " ":
        normalized.pop(0)
    while normalized and normalized[-1].text == " ":
        normalized.pop()
    return "".join(item.text for item in normalized), tuple(normalized)


def _segments_for_char_span(
    tape: tuple[_TapeChar, ...],
    span: tuple[int, int],
) -> FinlandSourceByteSpan:
    _validate_interval(span, "parser character span")
    if span[1] > len(tape):
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.SOURCE_SPAN_MISMATCH,
            "parser character span exceeds selected source tape",
        )
    segments = _merge_segments(
        segment
        for item in tape[span[0] : span[1]]
        for segment in item.segments
    )
    if not segments:
        raise _CoordinateScanFailure(
            FinlandSourceCoordinateTerminalCode.SOURCE_SPAN_MISMATCH,
            "parser character span maps to no source bytes",
        )
    return FinlandSourceByteSpan(segments=segments)


def _quote_hash(raw_bytes: bytes, span: FinlandSourceByteSpan) -> str:
    digest = hashlib.sha256(
        b"".join(raw_bytes[start:end] for start, end in span.segments)
    ).hexdigest()
    return f"sha256:{digest}"


def _exact_profile_tokens(
    parser_text: str,
    tokens: list[Token],
    span: tuple[int, int],
) -> tuple[Token, ...] | None:
    """Validate exact whole-section REPLACE parser-token correspondence.

    Family-generic shapes:

    - one member: ``NUM PYKALA END_SENTINEL_SPAN``
    - two-or-more members: ``NUM (CONJ NUM)+ PYKALA END_SENTINEL_SPAN``
      with each conjunction exactly Finnish ``ja``
    """

    if span[0] < 0 or span[1] > len(tokens) or span[0] >= span[1]:
        return None
    selected = tuple(tokens[span[0] : span[1]])
    if len(selected) < 3:
        return None
    if selected[-1].cat != "END_SENTINEL_SPAN" or selected[-1].text != "[END]":
        return None
    if selected[-2].cat != "PYKALA":
        return None
    body = selected[:-2]
    if not body or body[0].cat != "NUM":
        return None
    index = 1
    while index < len(body):
        if body[index].cat != "CONJ" or body[index].text != "ja" or body[index].lemma != "ja":
            return None
        if index + 1 >= len(body) or body[index + 1].cat != "NUM":
            return None
        index += 2
    if index != len(body):
        return None
    previous_end = -1
    for token in selected[:-1]:
        if token.char_start < previous_end or token.char_end <= token.char_start:
            return None
        if parser_text[token.char_start : token.char_end] != token.text:
            return None
        previous_end = token.char_end
    return selected


def _witness_terminals(
    source_witness: SourceWitnessRecord,
    raw_bytes: bytes,
    statute_id: str,
) -> list[FinlandSourceCoordinateTerminal]:
    terminals: list[FinlandSourceCoordinateTerminal] = []
    try:
        recomputed_residuals = source_witness.recompute_residuals()
        recomputed_leaf = source_witness.recompute_leaf_hash()
    except (AttributeError, TypeError, ValueError) as error:
        terminals.append(
            _terminal(
                FinlandSourceCoordinateTerminalCode.SOURCE_WITNESS_MISMATCH,
                f"source witness cannot be recomputed: {type(error).__name__}",
            )
        )
        return terminals
    if recomputed_residuals != source_witness.residuals or recomputed_leaf != source_witness.record_leaf_hash:
        terminals.append(
            _terminal(
                FinlandSourceCoordinateTerminalCode.SOURCE_WITNESS_MISMATCH,
                "source witness live fields disagree with its stored typed evidence",
            )
        )
    if recomputed_residuals:
        terminals.append(
            _terminal(
                FinlandSourceCoordinateTerminalCode.SOURCE_WITNESS_RESIDUAL,
                "source witness carries blocking source-link residuals",
            )
        )

    record = source_witness.source_record
    unit = source_witness.source_unit
    manifestation = source_witness.manifestation
    raw_digest = f"sha256:{hashlib.sha256(raw_bytes).hexdigest()}"
    if manifestation.raw_witness_hash != raw_digest:
        terminals.append(
            _terminal(
                FinlandSourceCoordinateTerminalCode.SOURCE_REVISION_MISMATCH,
                "source manifestation digest does not match supplied XML bytes",
            )
        )
    if manifestation.locator.byte_count != len(raw_bytes):
        terminals.append(
            _terminal(
                FinlandSourceCoordinateTerminalCode.SOURCE_MANIFESTATION_MISMATCH,
                "source manifestation byte count does not match supplied XML bytes",
            )
        )
    availability = manifestation.availability
    if isinstance(availability, Availability):
        availability = availability.value
    if availability != Availability.AVAILABLE_IN_BUNDLE.value:
        terminals.append(
            _terminal(
                FinlandSourceCoordinateTerminalCode.SOURCE_MANIFESTATION_MISMATCH,
                "source manifestation is not an available-in-bundle byte witness",
            )
        )
    logical_kind = record.logical_kind.value if isinstance(record.logical_kind, LogicalKind) else str(record.logical_kind)
    if logical_kind != LogicalKind.ACT_XML.value or record.logical_key != statute_id:
        terminals.append(
            _terminal(
                FinlandSourceCoordinateTerminalCode.SOURCE_ARTIFACT_MISMATCH,
                "source record is not the requested Finnish amendment XML artifact",
            )
        )
    role = unit.source_role.value if isinstance(unit.source_role, SourceRole) else str(unit.source_role)
    if unit.work_id != statute_id or role != SourceRole.AMENDMENT.value:
        terminals.append(
            _terminal(
                FinlandSourceCoordinateTerminalCode.SOURCE_ARTIFACT_MISMATCH,
                "source unit is not the requested amendment work",
            )
        )
    locator = unit.source_locator
    if (
        locator.artifact_kind != "amendment_xml"
        or locator.source_id != statute_id
        or unit.source_record_id != record.source_record_id()
        or unit.manifestation_id != manifestation.manifestation_id()
        or manifestation.source_record_id != record.source_record_id()
    ):
        terminals.append(
            _terminal(
                FinlandSourceCoordinateTerminalCode.SOURCE_ARTIFACT_MISMATCH,
                "source unit and manifestation do not bind the requested amendment artifact",
            )
        )
    return terminals


def _withheld(
    terminals: Iterable[FinlandSourceCoordinateTerminal],
    *,
    source_expression_observation_root: str | None = None,
) -> FinlandSourceCoordinateObservation:
    retained = tuple(terminals)
    if not retained:
        raise ValueError("a withheld coordinate observation needs a terminal")
    return FinlandSourceCoordinateObservation(
        observation_status=FinlandSourceCoordinateStatus.WITHHELD,
        provenance=None,
        terminals=retained,
        coverage=FinlandSourceCoordinateCoverage(1, 0, 1),
        source_expression_observation_root=source_expression_observation_root,
    )


def _source_expression_root_hint(
    population: SourceExpressionPopulation | None,
) -> str | None:
    """Retain a valid-shaped submitted root even when another lane fails."""
    if type(population) is not SourceExpressionPopulation:
        return None
    candidate = population.observation_root
    try:
        _validate_hash(candidate, "source_expression_observation_root")
    except (TypeError, ValueError):
        return None
    return candidate


def build_finland_source_coordinate_provenance(
    *,
    raw_bytes: bytes,
    statute_id: str,
    source_witness: SourceWitnessRecord,
    selection: FinlandOperativeClauseSelection,
    parser_evidence: ClauseParserEvidenceTape | None,
    source_expression_population: SourceExpressionPopulation | None,
    parser_lane: str = "grammar_owned",
    parser_error: str | None = None,
    parser_residuals: tuple[str, ...] = (),
) -> FinlandSourceCoordinateObservation:
    """Join acquisition selection, parser evidence, and source coordinates.

    The call is deliberately detached from ``ClauseParseResult`` and replay.
    A caller must pass the producer-owned selection and the parser-owned
    evidence explicitly; an omitted/withheld fact becomes a typed terminal.
    """

    if type(raw_bytes) is not bytes:
        raise TypeError("raw_bytes must be exactly bytes")
    if type(statute_id) is not str or not statute_id:
        raise ValueError("statute_id must be non-empty text")
    if type(source_witness) is not SourceWitnessRecord:
        raise TypeError("source_witness must be exactly SourceWitnessRecord")
    if type(selection) is not FinlandOperativeClauseSelection:
        raise TypeError("selection must be exactly FinlandOperativeClauseSelection")
    population = source_expression_population
    root_hint = _source_expression_root_hint(population)
    terminals = _witness_terminals(source_witness, raw_bytes, statute_id)
    if terminals:
        return _withheld(
            terminals,
            source_expression_observation_root=root_hint,
        )
    if selection.selection_status is not FinlandOperativeClauseSelectionStatus.SELECTED:
        return _withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.OPERATIVE_SELECTION_WITHHELD,
                    selection.detail or "acquisition did not select one operative clause path",
                ),
            ),
            source_expression_observation_root=root_hint,
        )
    if parser_evidence is None:
        return _withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.PARSER_EVIDENCE_MISSING,
                    "parser did not provide its canonical evidence tape",
                ),
            ),
            source_expression_observation_root=root_hint,
        )
    if type(parser_evidence) is not ClauseParserEvidenceTape:
        return _withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.PARSER_EVIDENCE_MISSING,
                    "parser evidence is not the canonical typed evidence tape",
                ),
            ),
            source_expression_observation_root=root_hint,
        )
    if parser_lane != "grammar_owned":
        return _withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.PARSER_DECLINED,
                    "coordinate provenance requires the grammar-owned parser lane",
                ),
            ),
            source_expression_observation_root=root_hint,
        )
    if parser_error:
        return _withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.PARSER_RESULT_ERROR,
                    "parser result carries an error terminal",
                ),
            ),
            source_expression_observation_root=root_hint,
        )
    if parser_residuals:
        return _withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.PARSER_RESULT_RESIDUAL,
                    "parser result carries residual evidence",
                ),
            ),
            source_expression_observation_root=root_hint,
        )
    if population is None:
        return _withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.SOURCE_EXPRESSION_WITHHELD,
                    "source-expression population was not produced",
                ),
            ),
            source_expression_observation_root=root_hint,
        )
    if type(population) is not SourceExpressionPopulation:
        return _withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.SOURCE_EXPRESSION_WITHHELD,
                    "source-expression population is not the canonical typed carrier",
                ),
            ),
            source_expression_observation_root=root_hint,
        )
    try:
        validate_source_expression_population(population)
    except (AttributeError, TypeError, ValueError):
        return _withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.SOURCE_EXPRESSION_WITHHELD,
                    "source-expression population failed detached validation",
                ),
            ),
            source_expression_observation_root=root_hint,
        )
    source_expression_observation_root = population.observation_root

    def _population_withheld(
        terminals: Iterable[FinlandSourceCoordinateTerminal],
    ) -> FinlandSourceCoordinateObservation:
        return _withheld(
            terminals,
            source_expression_observation_root=source_expression_observation_root,
        )

    if population.request.statute_id != statute_id:
        return _population_withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.SOURCE_REQUEST_MISMATCH,
                    "source-expression request is for a different statute",
                ),
            ),
        )
    if selection.rule_id != FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID:
        return _withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_RELATION_MISMATCH,
                    "operative structural paths were not produced by the acquisition owner",
                ),
            ),
            source_expression_observation_root=source_expression_observation_root,
        )
    if (
        population.population_status is not SourceExpressionPopulationStatus.SHAPE_MATCHED
        or population.coverage.total != 1
        or population.coverage.owned != 1
        or population.coverage.residual != 0
        or population.terminals
        or len(population.expressions) != 1
    ):
        return _withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.SOURCE_EXPRESSION_WITHHELD,
                    "source-expression population is not one closed qualified observation",
                ),
            ),
            source_expression_observation_root=source_expression_observation_root,
        )
    expression = population.expressions[0]
    expected_labels = population.request.expected_labels
    profile_matches = (
        population.request.expected_action is SourceVerb.MUUTTAA
        and type(expected_labels) is tuple
        and bool(expected_labels)
        and population.identity_status is SourceExpressionIdentityStatus.NOT_COMPUTED
        and is_exact_source_expression_profile(expression, population.request)
    )
    if not profile_matches:
        return _withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.SOURCE_EXPRESSION_PROFILE_MISMATCH,
                    "source-expression evidence is outside the exact whole-section replacement profile",
                ),
            ),
            source_expression_observation_root=source_expression_observation_root,
        )
    if parser_evidence.normalization_rule_ids:
        return _population_withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.NORMALIZATION_NONREVERSIBLE,
                    "parser evidence includes a semantic normalization without a coordinate map",
                ),
            )
        )

    try:
        nodes, chunks = _scan_selected_xml(raw_bytes, selection)
        tape_text, tape = _build_tape(chunks)
    except _CoordinateScanFailure as failure:
        return _population_withheld((_terminal(failure.code, failure.detail),))
    tape_char_map: tuple[int, ...] | None = None
    parser_normalization_rule_ids = parser_evidence.normalization_rule_ids
    if tape_text != parser_evidence.parser_text:
        projected_text, tape_char_map = _strip_cross_law_description_with_map(
            tape_text
        )
        if tape_char_map is None or projected_text != parser_evidence.parser_text:
            return _population_withheld(
                (
                    _terminal(
                        FinlandSourceCoordinateTerminalCode.NORMALIZATION_AMBIGUOUS,
                        "selected source tape is not exactly the parser evidence text after whitespace mapping",
                    ),
                )
            )
        if (
            FI_CROSS_LAW_DESCRIPTION_STRIP_RULE_ID
            not in parser_normalization_rule_ids
        ):
            parser_normalization_rule_ids = (
                *parser_normalization_rule_ids,
                FI_CROSS_LAW_DESCRIPTION_STRIP_RULE_ID,
            )

    def _source_tape_span(
        parser_char_span: tuple[int, int],
    ) -> tuple[int, int]:
        if tape_char_map is None:
            return parser_char_span
        _validate_interval(parser_char_span, "parser character span")
        if parser_char_span[1] > len(tape_char_map):
            raise _CoordinateScanFailure(
                FinlandSourceCoordinateTerminalCode.NORMALIZATION_AMBIGUOUS,
                "parser character span exceeds the named source projection",
            )
        return (
            tape_char_map[parser_char_span[0]],
            tape_char_map[parser_char_span[1] - 1] + 1,
        )

    expression_span = expression.span
    try:
        _validate_interval(expression_span, "source expression token span")
    except ValueError:
        return _population_withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.EXPRESSION_SPAN_MISMATCH,
                    "source-expression token span is not a valid interval",
                ),
            )
        )
    tokens = parser_evidence.parser_tokens
    if expression_span[1] > len(tokens):
        return _population_withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.EXPRESSION_SPAN_MISMATCH,
                    "source-expression token span exceeds parser evidence",
                ),
            )
        )
    expression_tokens = _exact_profile_tokens(
        parser_evidence.parser_text,
        tokens,
        expression_span,
    )
    if expression_tokens is None:
        return _population_withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.EXPRESSION_SPAN_MISMATCH,
                    "bounded source-expression parser token sequence or coordinates are not exact",
                ),
            )
        )
    usable_expression_tokens = tuple(
        token
        for token in expression_tokens
        if token.char_start >= 0 and token.char_end > token.char_start
    )
    if not usable_expression_tokens:
        return _population_withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.EXPRESSION_SPAN_MISMATCH,
                    "source-expression token span contains no parser character coordinates",
                ),
            )
        )
    expression_char_span = (
        min(token.char_start for token in usable_expression_tokens),
        max(token.char_end for token in usable_expression_tokens),
    )
    if expression_char_span[1] > len(parser_evidence.parser_text):
        return _population_withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.EXPRESSION_SPAN_MISMATCH,
                    "parser expression character span exceeds selected source tape",
                ),
            )
        )
    try:
        expression_source_span = _segments_for_char_span(
            tape, _source_tape_span(expression_char_span)
        )
    except _CoordinateScanFailure as failure:
        return _population_withheld((_terminal(failure.code, failure.detail),))

    members: list[FinlandSourceCoordinateMember] = []
    used_token_positions: set[int] = set()
    previous_member_token_index = -1
    for member in expression.members:
        matches = [
            (index, token)
            for index, token in enumerate(expression_tokens, start=expression_span[0])
            if token.cat == "NUM"
            and token.text == member.label
            and token.char_start >= 0
            and token.char_end > token.char_start
        ]
        if (
            len(matches) != 1
            or matches[0][0] in used_token_positions
            or matches[0][0] <= previous_member_token_index
        ):
            return _population_withheld(
                (
                    _terminal(
                        FinlandSourceCoordinateTerminalCode.MEMBER_SPAN_MISMATCH,
                        "source-expression member does not have one ordered parser token",
                    ),
                )
            )
        token_index, token = matches[0]
        used_token_positions.add(token_index)
        previous_member_token_index = token_index
        member_char_span = (token.char_start, token.char_end)
        try:
            member_source_span = _segments_for_char_span(
                tape, _source_tape_span(member_char_span)
            )
        except _CoordinateScanFailure as failure:
            return _population_withheld((_terminal(failure.code, failure.detail),))
        members.append(
            FinlandSourceCoordinateMember(
                source_order=member.source_order,
                label=member.label,
                parser_token_span=(token_index, token_index + 1),
                parser_char_span=member_char_span,
                source_byte_span=member_source_span,
                quote_hash=_quote_hash(raw_bytes, member_source_span),
            )
        )

    selected_by_path = {node.path: node for node in nodes}
    formula_node = selected_by_path[selection.formula_xml_path]
    container_node = selected_by_path[selection.block_container_xml_path]
    block_node = selected_by_path[selection.block_xml_path]
    try:
        provenance = FinlandSourceCoordinateProvenance(
            selection_rule_id=selection.rule_id,
            formula_role=FinlandSourceCoordinateFormulaRole.ENACTING_CLAUSE,
            source_relation=FinlandSourceCoordinateRelation.SELECTED_FORMULA_SUBSTITUTIONS_BLOCK,
            source_record_id=source_witness.source_record.source_record_id(),
            source_unit_id=source_witness.source_unit.source_unit_id(),
            manifestation_id=source_witness.manifestation.manifestation_id(),
            source_revision_id=source_witness.manifestation.raw_witness_hash,
            source_artifact_id=source_witness.source_unit.source_locator.source_id,
            formula_xml_path=selection.formula_xml_path,
            block_container_xml_path=selection.block_container_xml_path,
            block_xml_path=selection.block_xml_path,
            formula_byte_span=(formula_node.byte_start, formula_node.byte_end),
            block_container_byte_span=(container_node.byte_start, container_node.byte_end),
            block_byte_span=(block_node.byte_start, block_node.byte_end),
            expression_parser_token_span=expression_span,
            expression_parser_char_span=expression_char_span,
            expression_source_byte_span=expression_source_span,
            expression_last_separator_is_conjunction=expression.last_separator_is_conjunction,
            members=tuple(members),
            parser_normalization_rule_ids=parser_normalization_rule_ids,
            parser_witness_rule_ids=(expression.witness_rule_id,),
            source_expression_observation_root=source_expression_observation_root,
        )
    except (KeyError, TypeError, ValueError):
        return _population_withheld(
            (
                _terminal(
                    FinlandSourceCoordinateTerminalCode.SOURCE_SPAN_MISMATCH,
                    "selected structural or parser coordinate facts could not be closed",
                ),
            )
        )
    return FinlandSourceCoordinateObservation(
        observation_status=FinlandSourceCoordinateStatus.VERIFIED,
        provenance=provenance,
        terminals=(),
        coverage=FinlandSourceCoordinateCoverage(1, 1, 0),
        source_expression_observation_root=source_expression_observation_root,
    )


__all__ = [
    "FINLAND_SOURCE_COORDINATE_MAX_BYTES",
    "FINLAND_SOURCE_COORDINATE_MAX_EVENTS",
    "FINLAND_SOURCE_COORDINATE_MAX_NESTING",
    "FinlandSourceByteSpan",
    "FinlandSourceCoordinateCoverage",
    "FinlandSourceCoordinateFormulaRole",
    "FinlandSourceCoordinateMember",
    "FinlandSourceCoordinateObservation",
    "FinlandSourceCoordinateProvenance",
    "FinlandSourceCoordinateStatus",
    "FinlandSourceCoordinateRelation",
    "FinlandSourceCoordinateTerminal",
    "FinlandSourceCoordinateTerminalCode",
    "build_finland_source_coordinate_provenance",
]
