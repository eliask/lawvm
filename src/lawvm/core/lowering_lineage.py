'Typed, PROVEN lineage-disjointness independence for two-path ``ReferenceExact`` (Sol §4.2).\n\nWHAT THIS REPLACES\n------------------\nThe two-independent-paths promotion used to call two lowering paths "independent" when the\ncaller-supplied ``lowering_id`` STRINGS merely differed (:mod:`lawvm.core.op_dual_apply`, and the\nFI HE ``independent_promotion`` gate). Two arbitrary unequal strings sufficed — nothing PROVED the\ntwo paths shared no components. A shared parser wearing two different id strings would have\nlaundered a false ``ReferenceExact``.\n\nTHE PREDICATE\n-------------\nIndependence is by LINEAGE, not by an id string. A lowering path DECLARES the typed SET of\nengine-lineage component CLASSES it depends on — the engine that ACQUIRED/decoded its source\nbytes and the engine that LOWERED those bytes into amendment ops. Two paths are independent IFF\nthose component-class sets are DISJOINT. A shared component (the same acquisition engine, or the\nsame lowering grammar under two id strings) is a typed :class:`LineageDependent` verdict NAMING\nthe offending shared class — the PROOF that replaces the string inequality.\n\nThe verdict is DATA, not an exception (a closed :data:`LineageIndependenceVerdict` union), so a\ncaller decides the disposition explicitly and can fold the verdict record into a certification\'s\nevidence — nobody has to trust a boolean. Every carrier is a frozen dataclass over plain strings\n(``frozenset``/``tuple`` of registered class ids), content-addressable and round-trippable through\n:meth:`LineageIndependent.to_record` / :meth:`from_record` — it is meant to be exported over the\nwire .\n\n'
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import TypedDict
from lawvm.substrate.canonical_json import JsonValue

__all__ = [
    "IndependenceFailureReason",
    "LineageComponent",
    "LineageComponentKind",
    "LineageDependent",
    "LineageDependentRecord",
    "LineageIndependenceVerdict",
    "LineageIndependent",
    "LineageIndependentRecord",
    "LoweringLineage",
    "LoweringLineageRecord",
    "lineage_independent",
]

class LoweringLineageRecord(TypedDict):
    """The named, wire-safe serialization of a :class:`LoweringLineage` ."""

    path_label: str
    components: list[str]


class LineageIndependentRecord(TypedDict):
    """The named, wire-safe serialization of a passing :class:`LineageIndependent` verdict."""

    verdict: str
    source_components: list[str]
    reference_components: list[str]


class LineageDependentRecord(TypedDict):
    """The named, wire-safe serialization of a refusing :class:`LineageDependent` verdict."""

    verdict: str
    reason: str
    shared_components: list[str]


class LineageComponentKind(Enum):
    """The engine-lineage axes a lowering path depends on (a closed vocabulary).

    - ``ACQUISITION_ENGINE`` — HOW the path obtained + decoded its source bytes (a PDF text
      extractor, an XML parser). Two paths sharing an acquisition engine share its decode failure
      modes.
    - ``LOWERING_ENGINE`` — HOW the path derived amendment ops from those bytes (a clause grammar,
      an AKN structural grammar). Two paths routed through the SAME lowering grammar cannot convict
      a bug in that grammar — agreement proves nothing.
    """

    ACQUISITION_ENGINE = "acquisition_engine"
    LOWERING_ENGINE = "lowering_engine"


@dataclass(frozen=True, slots=True, match_args=False)
class LineageComponent:
    """One engine-lineage axis ``(kind, class_id)`` a lowering path depends on.

    ``class_id`` is a stable CLASS constant (e.g. ``engine:pdfium_text_layer``), NOT a
    per-document hash — two paths that share an engine CLASS produce EQUAL components, which is
    exactly the collision that makes a shared dependency detectable. An empty ``class_id`` is a
    hard error (an unnamed lineage cannot certify independence).
    """

    kind: LineageComponentKind
    class_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.kind, LineageComponentKind):
            raise TypeError("LineageComponent.kind must be a LineageComponentKind")
        if not self.class_id or not self.class_id.strip():
            raise ValueError(
                "LineageComponent.class_id must be a non-empty class constant "
                "(an unnamed lineage cannot certify independence)"
            )

    @property
    def token(self) -> str:
        """The canonical, content-address-safe serialization of this component."""
        return f"{self.kind.value}={self.class_id}"


def _lineage_component_from_token(token: JsonValue) -> LineageComponent:
    """Admit one component token with the lineage record rule.

    Non-strings and strings that are not ``kind=class_id`` are rejected.
    Unknown kinds and empty class ids fail in the component constructor.
    Callers must not stringify a token to make it parse.
    """

    if not isinstance(token, str) or "=" not in token:
        raise ValueError(f"malformed lineage component token {token!r}")
    kind_value, class_id = token.split("=", 1)
    return LineageComponent(LineageComponentKind(kind_value), class_id)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LoweringLineage:
    """The typed engine-lineage a single lowering PATH depends on.

    ``path_label`` names the path for humans/evidence; it does NOT participate in the disjointness
    test (two paths with different labels but a shared component are still dependent). Independence
    is decided ENTIRELY on :meth:`component_tokens`.
    """

    path_label: str
    components: frozenset[LineageComponent]

    def __post_init__(self) -> None:
        if not self.path_label or not self.path_label.strip():
            raise ValueError("LoweringLineage.path_label must be non-empty")
        if not self.components:
            raise ValueError(
                "a LoweringLineage must declare at least one engine-lineage component "
                "(an empty lineage is trivially disjoint from everything — it cannot certify)"
            )

    def component_tokens(self) -> frozenset[str]:
        """The set of canonical component tokens the disjointness test compares."""
        return frozenset(c.token for c in self.components)

    @property
    def lineage_id(self) -> str:
        """A stable content address of this lineage (its sorted component tokens)."""
        blob = "\x1f".join(sorted(self.component_tokens()))
        return "lineage:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]

    def to_record(self) -> LoweringLineageRecord:
        """A record-safe, order-stable serialization (for evidence / the #21 wire export)."""
        return {
            "path_label": self.path_label,
            "components": sorted(self.component_tokens()),
        }

    @classmethod
    def from_record(cls, record: Mapping[str, JsonValue]) -> LoweringLineage:
        """Reconstruct a lineage from its :meth:`to_record` form (producer-free replay)."""
        label = record.get("path_label")
        tokens = record.get("components")
        if not isinstance(label, str) or not isinstance(tokens, (list, tuple)):
            raise ValueError("malformed LoweringLineage record")
        components = frozenset(_lineage_component_from_token(tok) for tok in tokens)
        return cls(path_label=label, components=components)


class IndependenceFailureReason(Enum):
    """Closed vocabulary of why two lowering paths are NOT independent."""

    #: The two paths share ≥1 engine-lineage component class — the shape a shared-acquisition or
    #: shared-parser (or same-lineage-under-two-id-strings) pair collapses to. The reference
    #: carries the same failure modes as the source, so agreement proves nothing.
    SHARED_LINEAGE_COMPONENT = "shared_lineage_component"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LineageIndependent:
    """Verdict: the two lowering paths share NO engine-lineage component — independent by lineage.

    Records the disjoint token sets on both sides, so a certification's evidence can name exactly
    which lineages were compared and found disjoint.
    """

    source_component_tokens: frozenset[str]
    reference_component_tokens: frozenset[str]

    def __post_init__(self) -> None:
        source = self.source_component_tokens
        reference = self.reference_component_tokens
        if not isinstance(source, frozenset) or not isinstance(reference, frozenset):
            raise TypeError("LineageIndependent component tokens must be frozensets")
        if not source or not reference:
            raise ValueError(
                "LineageIndependent requires a non-empty component set on each path; "
                "an empty lineage cannot certify independence"
            )
        shared = source & reference
        if shared:
            raise ValueError(
                "LineageIndependent requires disjoint component sets; "
                f"shared {sorted(shared)}"
            )

    def to_record(self) -> LineageIndependentRecord:
        """A record-safe, order-stable serialization for evidence measurements."""
        return {
            "verdict": "independent",
            "source_components": sorted(self.source_component_tokens),
            "reference_components": sorted(self.reference_component_tokens),
        }

    @classmethod
    def from_record(cls, record: Mapping[str, JsonValue]) -> LineageIndependent:
        """Reconstruct a PASSING verdict from its :meth:`to_record` form.

        Refuses any record that is not a well-formed ``verdict == "independent"`` payload — a
        ``dependent`` (or malformed) record must NEVER round-trip into a passing verdict.
        """
        if record.get("verdict") != "independent":
            raise ValueError(
                "cannot reconstruct a LineageIndependent from a non-independent verdict record "
                f"({record.get('verdict')!r}); a dependent pair cannot certify"
            )
        source = record.get("source_components")
        reference = record.get("reference_components")
        if not isinstance(source, (list, tuple)) or not isinstance(reference, (list, tuple)):
            raise ValueError("malformed LineageIndependent record")
        source_components = frozenset(_lineage_component_from_token(item) for item in source)
        reference_components = frozenset(_lineage_component_from_token(item) for item in reference)
        # Empty sets are disjoint as sets but cannot certify, the same refusal
        # as an empty LoweringLineage. Do not mint LineageIndependent for either.
        if not source_components or not reference_components:
            raise ValueError(
                "cannot reconstruct a LineageIndependent from an empty component set; "
                "an empty lineage cannot certify independence"
            )
        # The verdict record has no path labels. Independence ignores labels
        # and is the same predicate lineage_independent applies to components.
        verdict = lineage_independent(
            LoweringLineage(path_label="source", components=source_components),
            LoweringLineage(path_label="reference", components=reference_components),
        )
        if not isinstance(verdict, LineageIndependent):
            raise ValueError(
                "cannot reconstruct a LineageIndependent from overlapping component sets "
                "that lineage_independent would not certify"
            )
        return verdict


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LineageDependent:
    """Verdict: the two paths share a component — NOT independent, the pair cannot certify.

    ``shared_components`` names the colliding engine-lineage class token(s); ``detail`` is a
    human-readable explanation for the fail-closed disposition the caller emits.
    """

    reason: IndependenceFailureReason
    shared_components: tuple[str, ...]
    detail: str

    def to_record(self) -> LineageDependentRecord:
        """A record-safe, order-stable serialization."""
        return {
            "verdict": "dependent",
            "reason": self.reason.value,
            "shared_components": sorted(self.shared_components),
        }


#: The closed two-state verdict of :func:`lineage_independent`.
LineageIndependenceVerdict = LineageIndependent | LineageDependent


def lineage_independent(
    source_lineage: LoweringLineage, reference_lineage: LoweringLineage
) -> LineageIndependenceVerdict:
    """Decide whether two lowering paths are independent BY LINEAGE.

    Returns :class:`LineageIndependent` iff the two lineages share NO engine-lineage component
    class, else :class:`LineageDependent` naming the shared class(es). This is the typed PROOF
    that replaces the old ``lowering_id`` string inequality: two DIFFERENT id strings over the
    SAME single component now correctly REFUSE (the string difference no longer suffices).
    """
    source_tokens = source_lineage.component_tokens()
    reference_tokens = reference_lineage.component_tokens()
    shared = source_tokens & reference_tokens
    if not shared:
        return LineageIndependent(
            source_component_tokens=source_tokens,
            reference_component_tokens=reference_tokens,
        )
    shared_components = tuple(sorted(shared))
    return LineageDependent(
        reason=IndependenceFailureReason.SHARED_LINEAGE_COMPONENT,
        shared_components=shared_components,
        detail=(
            f"source path {source_lineage.path_label!r} and reference path "
            f"{reference_lineage.path_label!r} share engine-lineage component(s) "
            f"{list(shared_components)}; two paths through a shared acquisition/lowering "
            "component are ONE path, not two (independence is by lineage, not by lowering_id "
            "string) — a shared-lineage pair cannot certify a ReferenceExact"
        ),
    )
