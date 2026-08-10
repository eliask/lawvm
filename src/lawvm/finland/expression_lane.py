"""Explicit paired-expression source seam for Finland replay.

The Finland replay kernel is language-neutral at the legal-state boundary.  A
source act may, however, expose more than one authentic expression.  This
module owns the one permitted cross-expression join used by the current
production lane:

* the Finnish expression supplies the johtolause and source metadata;
* the explicitly selected payload expression supplies amendment body text;
* the existing Finland compiler, target resolver, temporal code, and apply
  seam consume the resulting paired source model.

The pair is an evidence-bearing source projection, not a second replay kernel
and not an executable operation.  A missing expression is a typed failure;
there is no implicit language fallback.
"""

from __future__ import annotations

import copy
import hashlib
import re
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import lxml.etree as etree

from lawvm.core.expression_account import LanguageTag, LegalExpressionRef
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.source_witness import DigestWitness
from lawvm.finland.citation_routing import (
    ExpressionCitationWitness,
    parse_source_citation_tokens,
)
from lawvm.finland.helpers import (
    _norm_num_token,
    _sv_label_postprocessor,
    canonical_structural_label,
)
from lawvm.finland.language import FinlandExpressionLanguage, finland_sid_to_work_ref
from lawvm.finland.metadata import get_johtolause_from_tree


# The source pairing seam is Finnish-johtolause + one exact parallel Finlex
# expression.  Swedish is the currently supported production lane, but the
# carrier must not bake that language into the shared pair abstraction.
FI_JOHTO_PAYLOAD_BODY_RULE_ID = "fi.expression_lane.fi_johtolause_payload_body.v1"
# Stable identifier retained for existing FI–SV dossiers and callers.  The
# convenience constructor below continues to emit this historical rule ID.
FI_JOHTO_SV_BODY_RULE_ID = "fi.expression_lane.fi_johtolause_sv_body.v1"
# Deliberately Swedish-local: this is a surface grammar production for the
# Swedish cross-heading marker, not the shared coordinate lexer below the
# payload recognizer.  Other payload languages must register their own marker
# grammar instead of inheriting Swedish wording.
_SWEDISH_PART_MARKER_RE = compile_classifier_regex(
    r"\s*(?P<label>(?:\d+|[IVXLCDM]+))\s+avdelning(?:en)?\.?\s*",
    flags=re.IGNORECASE,
    classifier_id="lawvm.finland.expression_lane.swedish_part_marker",
)


class ExpressionLaneSourceMissing(LookupError):
    """An exact expression required by a paired source lane is absent."""

    def __init__(self, *, statute_id: str, language: FinlandExpressionLanguage) -> None:
        self.statute_id = statute_id
        self.language = language
        super().__init__(
            f"{FI_JOHTO_PAYLOAD_BODY_RULE_ID}: source expression absent for "
            f"{statute_id} ({language.value}); add the exact Finlex expression "
            "or record the lane as unavailable"
        )


class ExpressionLaneSourceMalformed(ValueError):
    """An expression exists but cannot be joined at the XML body seam."""


_STRUCTURAL_CONTAINER_MARKERS = (
    "avdelningen",
    "avdelning",
    "luku",
    "osasto",
    "osa",
    "kap",
)

# These are the typed direct children whose count describes a section's
# source-side shape.  The count is a comparison witness only: unlabeled
# ``subsection`` elements are deliberately counted, but never turned into a
# positional ``LegalAddress``.  A translated expression may legitimately
# segment prose differently; callers therefore emit this as a non-blocking
# qualification rather than using it to authorize replay.
_SECTION_STRUCTURE_UNIT_TAGS = frozenset(
    {"subsection", "paragraph", "item", "subitem", "point"}
)


@dataclass(frozen=True, slots=True)
class ExpressionUnitCount:
    """Count of one typed direct unit kind under a source section."""

    unit_kind: str
    count: int

    def __post_init__(self) -> None:
        if not self.unit_kind:
            raise ValueError("expression unit count requires a unit kind")
        if self.count < 0:
            raise ValueError("expression unit count cannot be negative")

    def as_detail(self) -> dict[str, object]:
        return {"unit_kind": self.unit_kind, "count": self.count}


@dataclass(frozen=True, slots=True)
class ExpressionSectionStructure:
    """Source-side direct-unit shape for one canonically labelled section."""

    section_label: str
    direct_unit_counts: tuple[ExpressionUnitCount, ...]

    def __post_init__(self) -> None:
        if not self.section_label:
            raise ValueError("expression section structure requires a label")
        if type(self.direct_unit_counts) is not tuple or any(
            not isinstance(item, ExpressionUnitCount)
            for item in self.direct_unit_counts
        ):
            raise TypeError("direct_unit_counts must be a tuple of ExpressionUnitCount")

    def as_detail(self) -> dict[str, object]:
        return {
            "section_label": self.section_label,
            "direct_unit_counts": [
                item.as_detail() for item in self.direct_unit_counts
            ],
        }


@dataclass(frozen=True, slots=True)
class ExpressionSectionStructureDivergence:
    """Bounded witness for one paired-expression section-shape disagreement."""

    section_label: str
    operation_structure: ExpressionSectionStructure
    payload_structure: ExpressionSectionStructure

    def __post_init__(self) -> None:
        if not self.section_label:
            raise ValueError("structure divergence requires a section label")
        if self.operation_structure.section_label != self.section_label:
            raise ValueError("operation structure label does not bind divergence")
        if self.payload_structure.section_label != self.section_label:
            raise ValueError("payload structure label does not bind divergence")

    def as_detail(self) -> dict[str, object]:
        return {
            "section_label": self.section_label,
            "operation_structure": self.operation_structure.as_detail(),
            "payload_structure": self.payload_structure.as_detail(),
        }


def _section_label(element: etree._Element) -> str:
    """Return a canonical section label or ``""`` for an unowned marker."""

    num = _first_child(element, "num")
    raw = (
        ""
        if num is None
        else " ".join("".join(str(fragment) for fragment in num.itertext()).split())
    )
    if not raw:
        return ""
    label = canonical_structural_label("section", _norm_num_token(raw))
    # A few historical AKN artifacts encode a chapter/part marker in a
    # ``section`` element.  They are source syntax, not section identity.
    lowered = label.lower()
    if any(
        lowered.startswith(marker) or lowered.endswith(marker)
        for marker in _STRUCTURAL_CONTAINER_MARKERS
    ):
        return ""
    return label


def _section_labels(root: etree._Element) -> tuple[str, ...]:
    """Return source section labels from one expression body.

    This is a source-coverage witness only.  It does not authorize replay and
    deliberately ignores sections without a typed ``<num>`` label rather than
    guessing from an eId or rendered text.
    """

    labels: list[str] = []
    for element in root.iter():
        if _local_name(element) != "section":
            continue
        label = _section_label(element)
        if label and label not in labels:
            labels.append(label)
    return tuple(labels)


def _section_structures(root: etree._Element) -> tuple[ExpressionSectionStructure, ...]:
    """Collect direct source-unit shape without inventing descendant labels."""

    structures: list[ExpressionSectionStructure] = []
    for element in root.iter():
        if _local_name(element) != "section":
            continue
        label = _section_label(element)
        if not label:
            continue
        counts: dict[str, int] = {}
        for child in element:
            kind = _local_name(child)
            if kind in _SECTION_STRUCTURE_UNIT_TAGS:
                counts[kind] = counts.get(kind, 0) + 1
        structures.append(
            ExpressionSectionStructure(
                section_label=label,
                direct_unit_counts=tuple(
                    ExpressionUnitCount(unit_kind=kind, count=count)
                    for kind, count in sorted(counts.items())
                ),
            )
        )
    return tuple(structures)


def _expression_section_coverage(
    operation_tree: etree._Element,
    payload_tree: etree._Element,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Compare typed section-label coverage across paired source bodies."""

    operation_labels = _section_labels(operation_tree)
    payload_labels = _section_labels(payload_tree)
    missing = tuple(label for label in operation_labels if label not in payload_labels)
    return operation_labels, payload_labels, missing


def _expression_structure_coverage(
    operation_tree: etree._Element,
    payload_tree: etree._Element,
) -> tuple[ExpressionSectionStructureDivergence, ...]:
    """Compare direct section shape while keeping unlabeled units source-only."""

    operation_structures = _section_structures(operation_tree)
    payload_structures = _section_structures(payload_tree)
    operation_by_label: dict[str, ExpressionSectionStructure] = {}
    payload_by_label: dict[str, ExpressionSectionStructure] = {}
    operation_duplicates: set[str] = set()
    payload_duplicates: set[str] = set()
    for structure in operation_structures:
        if structure.section_label not in operation_by_label:
            operation_by_label[structure.section_label] = structure
        else:
            # Duplicate source labels are already a separate source pathology;
            # do not merge siblings into one semantic shape witness here.
            operation_duplicates.add(structure.section_label)
    for structure in payload_structures:
        if structure.section_label not in payload_by_label:
            payload_by_label[structure.section_label] = structure
        else:
            payload_duplicates.add(structure.section_label)
    return tuple(
        ExpressionSectionStructureDivergence(
            section_label=structure.section_label,
            operation_structure=structure,
            payload_structure=payload_by_label[structure.section_label],
        )
        for structure in operation_structures
        if operation_by_label.get(structure.section_label) is structure
        and structure.section_label not in operation_duplicates
        and structure.section_label not in payload_duplicates
        and (
            payload_by_label.get(structure.section_label) is None
            or payload_by_label[structure.section_label].direct_unit_counts
            != structure.direct_unit_counts
        )
        and structure.section_label in payload_by_label
    )


def _expression_pair_coverage_from_bytes(
    operation_bytes: bytes,
    payload_bytes: bytes,
) -> tuple[
    tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]],
    tuple[ExpressionSectionStructureDivergence, ...],
]:
    """Parse a paired source exactly once for both coverage witnesses."""

    try:
        operation_tree = _parse_expression_tree(operation_bytes, role="operation")
        payload_tree = _parse_expression_tree(payload_bytes, role="payload")
    except ExpressionLaneSourceMalformed:
        return ((), (), ()), ()
    return (
        _expression_section_coverage(operation_tree, payload_tree),
        _expression_structure_coverage(operation_tree, payload_tree),
    )


@runtime_checkable
class FinlandExpressionSourceReader(Protocol):
    """The expression-aware source surface required by this lane."""

    def read_source_expression(self, ref: LegalExpressionRef) -> bytes | None: ...


def require_expression_source_reader(store: object) -> FinlandExpressionSourceReader:
    """Admit a store to the expression-source seam or fail with its concrete type."""

    if not isinstance(store, FinlandExpressionSourceReader):
        raise TypeError(
            "FI expression lane requires a store implementing "
            "read_source_expression(LegalExpressionRef); "
            f"got {type(store).__name__}"
        )
    return store


def _digest(data: bytes) -> DigestWitness:
    return DigestWitness(
        digest_algorithm="sha256",
        digest=hashlib.sha256(data).hexdigest(),
    )


@dataclass(frozen=True, slots=True)
class FinlandExpressionSourcePair:
    """The two witnessed source artifacts used for one amendment step."""

    statute_id: str
    operation_language: FinlandExpressionLanguage
    payload_language: FinlandExpressionLanguage
    operation_bytes: bytes
    payload_bytes: bytes
    operation_digest: DigestWitness
    payload_digest: DigestWitness
    rule_id: str = FI_JOHTO_PAYLOAD_BODY_RULE_ID
    operation_section_labels: tuple[str, ...] = ()
    payload_section_labels: tuple[str, ...] = ()
    missing_payload_section_labels: tuple[str, ...] = ()
    structure_divergences: tuple[ExpressionSectionStructureDivergence, ...] = ()

    @property
    def divergent_structure_section_labels(self) -> tuple[str, ...]:
        return tuple(item.section_label for item in self.structure_divergences)

    def __post_init__(self) -> None:
        if not self.statute_id:
            raise ValueError("expression source pair requires a statute id")
        if self.operation_language is not FinlandExpressionLanguage.FI:
            raise ValueError("FI johtolause lane requires Finnish operations")
        if type(self.payload_language) is not FinlandExpressionLanguage:
            raise ValueError("FI johtolause lane requires a known Finlex payload language")
        if self.rule_id not in {
            FI_JOHTO_PAYLOAD_BODY_RULE_ID,
            FI_JOHTO_SV_BODY_RULE_ID,
        }:
            raise ValueError("unregistered expression lane rule")
        if (
            self.rule_id == FI_JOHTO_SV_BODY_RULE_ID
            and self.payload_language is not FinlandExpressionLanguage.SV
        ):
            raise ValueError("the historical FI-SV rule requires Swedish payloads")
        if self.operation_digest != _digest(self.operation_bytes):
            raise ValueError("operation source digest does not bind operation bytes")
        if self.payload_digest != _digest(self.payload_bytes):
            raise ValueError("payload source digest does not bind payload bytes")
        for field_name in (
            "operation_section_labels",
            "payload_section_labels",
            "missing_payload_section_labels",
        ):
            value = getattr(self, field_name)
            if type(value) is not tuple or any(type(item) is not str for item in value):
                raise TypeError(f"{field_name} must be a tuple of strings")
        if type(self.structure_divergences) is not tuple or any(
            not isinstance(item, ExpressionSectionStructureDivergence)
            for item in self.structure_divergences
        ):
            raise TypeError(
                "structure_divergences must be a tuple of "
                "ExpressionSectionStructureDivergence"
            )

    def as_detail(self) -> dict[str, object]:
        """Stable evidence projection for findings and bench dossiers."""

        return {
            "rule_id": self.rule_id,
            "statute_id": self.statute_id,
            "operation_language": self.operation_language.value,
            "payload_language": self.payload_language.value,
            "operation_digest": self.operation_digest.to_dict(),
            "payload_digest": self.payload_digest.to_dict(),
            "operation_section_labels": list(self.operation_section_labels),
            "payload_section_labels": list(self.payload_section_labels),
            "missing_payload_section_labels": list(self.missing_payload_section_labels),
            "structure_divergences": [
                item.as_detail() for item in self.structure_divergences
            ],
            "divergent_structure_section_labels": list(
                self.divergent_structure_section_labels
            ),
            "pair_status": (
                "SOURCE_EXPRESSION_CONTRADICTION"
                if self.missing_payload_section_labels
                else "BOUND"
            ),
        }

    def citation_witness(
        self,
        *,
        operation_bytes: bytes | None = None,
        payload_bytes: bytes | None = None,
    ) -> ExpressionCitationWitness:
        """Parse paired johtolause citations as source evidence.

        The optional byte arguments let acquisition bind the witness after a
        named source-correction patch while retaining the original pair
        digests.  This method emits no operation and grants no routing
        authority; the citation router performs the exact-parent proof.
        """

        operation_tree = _parse_expression_tree(
            operation_bytes if operation_bytes is not None else self.operation_bytes,
            role="operation",
        )
        payload_tree = _parse_expression_tree(
            payload_bytes if payload_bytes is not None else self.payload_bytes,
            role="payload",
        )
        operation_johto = get_johtolause_from_tree(operation_tree)
        payload_johto = get_johtolause_from_tree(payload_tree)
        return ExpressionCitationWitness(
            operation_citations=parse_source_citation_tokens(operation_johto),
            payload_citations=parse_source_citation_tokens(payload_johto),
        )


@dataclass(frozen=True, slots=True)
class FinlandExpressionLane:
    """Policy for one explicit pair of authentic Finland expressions."""

    operation_language: FinlandExpressionLanguage
    payload_language: FinlandExpressionLanguage
    rule_id: str = FI_JOHTO_PAYLOAD_BODY_RULE_ID
    # A missing payload expression normally blocks the paired replay: using
    # another language would be an invisible semantic fallback.  The viewer
    # corpus exporter may opt into a conservative gap mode where that one
    # amendment is recorded as a source residual and later available
    # amendments continue to replay.  The base statute remains strict.
    allow_missing_payload_source: bool = False

    def __post_init__(self) -> None:
        if type(self.allow_missing_payload_source) is not bool:
            raise TypeError("allow_missing_payload_source must be bool")

    @classmethod
    def fi_johtolause_sv_body(cls) -> "FinlandExpressionLane":
        return cls(
            operation_language=FinlandExpressionLanguage.FI,
            payload_language=FinlandExpressionLanguage.SV,
            rule_id=FI_JOHTO_SV_BODY_RULE_ID,
        )

    @classmethod
    def fi_johtolause_payload_body(
        cls,
        *,
        payload_language: FinlandExpressionLanguage,
        allow_missing_payload_source: bool = False,
    ) -> "FinlandExpressionLane":
        """Pair FI operations with one exact Finlex payload expression.

        The language is explicit because the source/evidence seam is shared
        across Finland expression lanes.  The archive currently exposes FI
        and SV; callers must choose one rather than silently falling back to
        another expression.  ``fi_johtolause_sv_body`` remains the named
        compatibility constructor for callers that intentionally select the
        historical FI–SV policy identifier.
        """

        if type(payload_language) is not FinlandExpressionLanguage:
            raise TypeError(
                "payload_language must be FinlandExpressionLanguage; "
                f"got {type(payload_language).__name__}"
            )
        return cls(
            operation_language=FinlandExpressionLanguage.FI,
            payload_language=payload_language,
            rule_id=FI_JOHTO_PAYLOAD_BODY_RULE_ID,
            allow_missing_payload_source=allow_missing_payload_source,
        )

    def expression_ref(
        self, statute_id: str, language: FinlandExpressionLanguage
    ) -> LegalExpressionRef:
        return LegalExpressionRef(
            work=finland_sid_to_work_ref(statute_id),
            language=LanguageTag(value=language.value),
        )

    def source_pair(
        self,
        store: FinlandExpressionSourceReader,
        statute_id: str,
        *,
        operation_bytes: bytes | None = None,
    ) -> FinlandExpressionSourcePair:
        """Read exactly the requested operation and payload expressions."""

        fi_bytes = operation_bytes
        if fi_bytes is None:
            fi_bytes = store.read_source_expression(
                self.expression_ref(statute_id, self.operation_language)
            )
        if fi_bytes is None:
            raise ExpressionLaneSourceMissing(
                statute_id=statute_id, language=self.operation_language
            )
        payload_bytes = store.read_source_expression(
            self.expression_ref(statute_id, self.payload_language)
        )
        if payload_bytes is None:
            raise ExpressionLaneSourceMissing(
                statute_id=statute_id, language=self.payload_language
            )
        (
            operation_section_labels,
            payload_section_labels,
            missing,
        ), structure_divergences = _expression_pair_coverage_from_bytes(
            fi_bytes, payload_bytes
        )
        return FinlandExpressionSourcePair(
            statute_id=statute_id,
            operation_language=self.operation_language,
            payload_language=self.payload_language,
            operation_bytes=fi_bytes,
            payload_bytes=payload_bytes,
            operation_digest=_digest(fi_bytes),
            payload_digest=_digest(payload_bytes),
            rule_id=self.rule_id,
            operation_section_labels=operation_section_labels,
            payload_section_labels=payload_section_labels,
            missing_payload_section_labels=missing,
            structure_divergences=structure_divergences,
        )

    def source_pair_from_bytes(
        self,
        statute_id: str,
        *,
        operation_bytes: bytes,
        payload_bytes: bytes,
    ) -> FinlandExpressionSourcePair:
        """Bind already-acquired expression bytes without another source read."""

        (
            operation_section_labels,
            payload_section_labels,
            missing,
        ), structure_divergences = _expression_pair_coverage_from_bytes(
            operation_bytes, payload_bytes
        )
        return FinlandExpressionSourcePair(
            statute_id=statute_id,
            operation_language=self.operation_language,
            payload_language=self.payload_language,
            operation_bytes=operation_bytes,
            payload_bytes=payload_bytes,
            operation_digest=_digest(operation_bytes),
            payload_digest=_digest(payload_bytes),
            rule_id=self.rule_id,
            operation_section_labels=operation_section_labels,
            payload_section_labels=payload_section_labels,
            missing_payload_section_labels=missing,
            structure_divergences=structure_divergences,
        )

    def compose_document_bytes(self, pair: FinlandExpressionSourcePair) -> bytes:
        """Build the read-only compiler projection from a witnessed pair."""

        operation_tree = _parse_expression_tree(
            pair.operation_bytes, role="operation"
        )
        payload_tree = self.normalized_payload_tree(pair.payload_bytes)
        operation_body = self._single_body(operation_tree, role="operation")
        payload_body = self._single_body(payload_tree, role="payload")
        merged = copy.deepcopy(operation_tree)
        merged_body = self._single_body(merged, role="operation projection")
        # Keep the Finnish document/preamble/metadata and replace only the body
        # children.  The original parsed trees remain untouched.
        merged_body.text = payload_body.text
        for child in list(merged_body):
            merged_body.remove(child)
        for child in payload_body:
            merged_body.append(copy.deepcopy(child))
        merged_body.tail = operation_body.tail
        return etree.tostring(merged, encoding="utf-8")

    def normalized_payload_tree(self, payload_bytes: bytes) -> etree._Element:
        """Parse the payload XML and normalize language-local structure.

        For Swedish this changes only structural ``num``/cross-heading syntax
        (``Kap.`` / ``avdelning`` → the canonical Finnish structural
        spelling).  Operative payload prose is preserved byte-for-byte.  The
        Finnish payload lane is already in the canonical structural spelling
        and is therefore parsed without Swedish marker rewriting.
        """

        root = _parse_expression_tree(payload_bytes, role="payload")
        if self.payload_language is not FinlandExpressionLanguage.SV:
            return root
        for element in root.iter():
            local = _local_name(element)
            if local in {"chapter", "part"}:
                num = _first_child(element, "num")
                if num is not None and num.text:
                    normalized = _sv_label_postprocessor(
                        local, _norm_num_token(num.text)
                    )
                    num.text = (
                        f"{normalized} luku"
                        if local == "chapter"
                        else f"{normalized} osa"
                    )
            elif local == "section":
                num = _first_child(element, "num")
                if num is not None and num.text:
                    raw_norm = _norm_num_token(num.text)
                    if raw_norm.endswith("kap"):
                        normalized = _sv_label_postprocessor("chapter", raw_norm)
                        num.text = f"{normalized} luku"
            elif local == "crossHeading":
                # Cross-heading *markers* are structural source syntax. Only a
                # complete ``II avdelningen``-shaped marker is canonicalized;
                # an ordinary Swedish heading containing ``avdelning`` remains
                # untouched legal body text.
                text = "".join(
                    fragment if isinstance(fragment, str) else ""
                    for fragment in element.itertext()
                )
                if _SWEDISH_PART_MARKER_RE.fullmatch(text):
                    element.text = _SWEDISH_PART_MARKER_RE.sub(
                        r"\g<label> osa", text
                    )
                    for child in list(element):
                        element.remove(child)
        return root

    @staticmethod
    def _single_body(root: etree._Element, *, role: str) -> etree._Element:
        if _local_name(root) == "body":
            return root
        bodies = tuple(root.findall(".//{*}body"))
        if len(bodies) != 1:
            raise ExpressionLaneSourceMalformed(
                f"{FI_JOHTO_PAYLOAD_BODY_RULE_ID}: {role} expression has "
                f"{len(bodies)} body elements; expected exactly one"
            )
        return bodies[0]


def _local_name(element: etree._Element) -> str:
    tag = element.tag
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _parse_expression_tree(data: bytes, *, role: str) -> etree._Element:
    """Parse one paired expression and retain a bounded malformed-source witness."""

    try:
        return etree.fromstring(data)
    except etree.XMLSyntaxError as exc:
        snippet = data.decode("utf-8", errors="replace")[:400]
        raise ExpressionLaneSourceMalformed(
            f"{FI_JOHTO_PAYLOAD_BODY_RULE_ID}: {role} expression XML is malformed; "
            f"source_snippet={snippet!r}; parser_error={exc}"
        ) from exc


def _first_child(element: etree._Element, local_name: str) -> etree._Element | None:
    for child in element:
        if _local_name(child) == local_name:
            return child
    return None


__all__ = [
    "FI_JOHTO_PAYLOAD_BODY_RULE_ID",
    "FI_JOHTO_SV_BODY_RULE_ID",
    "ExpressionLaneSourceMalformed",
    "ExpressionLaneSourceMissing",
    "ExpressionSectionStructure",
    "ExpressionSectionStructureDivergence",
    "ExpressionUnitCount",
    "FinlandExpressionLane",
    "FinlandExpressionSourcePair",
    "FinlandExpressionSourceReader",
    "require_expression_source_reader",
]
