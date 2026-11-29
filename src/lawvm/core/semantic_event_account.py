"""Shared, comparison-only accounting for one semantic diff event.

FI–FI and FI–SV both need the same two measurements for an event: raw
character edit mass and the residual after the canonical text-state (CTSF)
normalization.  Keeping this operation in ``core`` prevents a frontend from
quietly inventing a second normalizer or a different distance convention.

The carrier is evidence/projection data only.  It cannot authorize replay and
does not decide a cause, target, operation, or oracle disposition.
"""

from dataclasses import dataclass, field
from typing import ClassVar

from rapidfuzz.distance import Indel

from lawvm.contracts import WireValue
from lawvm.core.ctsf import ctsf_normalize_event_text
from lawvm.semantic.diff import PrintedOrdinalReader
from lawvm.semantic.model import SemanticDiffEvent, SemanticPath

SEMANTIC_EVENT_ACCOUNT_RULE_ID = "core.semantic_event_account.literal_ordinal.v1"


def _indel_edit_mass(left: str, right: str) -> int:
    """Admit the exact int mass returned by ``Indel.distance`` (``bool`` rejected)."""
    mass = Indel.distance(left, right)
    if type(mass) is not int:
        raise TypeError(
            "Indel.distance must return type(x) is int "
            f"(bool rejected); got {type(mass).__name__}"
        )
    return mass


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SemanticEventAccount:
    """Typed text-account witness for one semantic comparison event.

    The original event is represented by its typed identity fields and text
    witnesses rather than a dynamic mapping.  ``replay_authorized`` is a
    fixed false marker so this evidence carrier cannot be mistaken for a
    portable execution permit.
    """

    event_kind: str
    semantic_path: SemanticPath
    match_basis: str
    unit_kind: str
    unit_label: str
    facet_kind: str
    left_text: str
    right_text: str
    left_ctsf_text: str
    right_ctsf_text: str
    raw_edit_mass: int
    ctsf_edit_mass: int
    ctsf_equal: bool
    replay_authorized: bool = False
    rule_id: str = field(init=False, default=SEMANTIC_EVENT_ACCOUNT_RULE_ID)

    _ordinal_reader: ClassVar[PrintedOrdinalReader | None] = None

    @classmethod
    def from_event(cls, event: SemanticDiffEvent) -> SemanticEventAccount:
        """Measure a typed event through the shared CTSF text waist."""

        if type(event) is not SemanticDiffEvent:
            raise TypeError("SemanticEventAccount.from_event expects SemanticDiffEvent")
        heading = event.is_heading
        left_ctsf_text = ctsf_normalize_event_text(
            event.left_text,
            heading=heading,
            label=event.unit_label,
            ordinal_reader=cls._ordinal_reader,
        )
        right_ctsf_text = ctsf_normalize_event_text(
            event.right_text,
            heading=heading,
            label=event.unit_label,
            ordinal_reader=cls._ordinal_reader,
        )
        return cls(
            event_kind=event.kind,
            semantic_path=(
                event.semantic_path
                if isinstance(event.semantic_path, SemanticPath)
                else SemanticPath.from_tokens(event.semantic_path)
            ),
            match_basis=event.match_basis,
            unit_kind=event.unit_kind,
            unit_label=event.unit_label,
            facet_kind=event.facet_kind,
            left_text=event.left_text,
            right_text=event.right_text,
            left_ctsf_text=left_ctsf_text,
            right_ctsf_text=right_ctsf_text,
            raw_edit_mass=_indel_edit_mass(event.left_text, event.right_text),
            ctsf_edit_mass=_indel_edit_mass(left_ctsf_text, right_ctsf_text),
            ctsf_equal=left_ctsf_text == right_ctsf_text,
        )

    def __post_init__(self) -> None:
        text_fields = (
            ("event_kind", self.event_kind),
            ("match_basis", self.match_basis),
            ("unit_kind", self.unit_kind),
            ("unit_label", self.unit_label),
            ("facet_kind", self.facet_kind),
            ("left_text", self.left_text),
            ("right_text", self.right_text),
            ("left_ctsf_text", self.left_ctsf_text),
            ("right_ctsf_text", self.right_ctsf_text),
            ("rule_id", self.rule_id),
        )
        for field_name, value in text_fields:
            if type(value) is not str:
                raise TypeError(f"{field_name} must be text")
        if not self.rule_id.strip():
            raise ValueError("rule_id must be non-empty")
        if type(self.semantic_path) is not SemanticPath:
            raise TypeError("semantic_path must be SemanticPath")
        mass_fields = (
            ("raw_edit_mass", self.raw_edit_mass),
            ("ctsf_edit_mass", self.ctsf_edit_mass),
        )
        for field_name, value in mass_fields:
            if type(value) is not int or value < 0:
                raise ValueError(f"{field_name} must be a non-negative integer")
        if type(self.ctsf_equal) is not bool:
            raise TypeError("ctsf_equal must be bool")
        heading = self.unit_kind == "heading" or self.facet_kind == "heading"
        expected_left_ctsf_text = ctsf_normalize_event_text(
            self.left_text,
            heading=heading,
            label=self.unit_label,
            ordinal_reader=type(self)._ordinal_reader,
        )
        expected_right_ctsf_text = ctsf_normalize_event_text(
            self.right_text,
            heading=heading,
            label=self.unit_label,
            ordinal_reader=type(self)._ordinal_reader,
        )
        if self.left_ctsf_text != expected_left_ctsf_text:
            raise ValueError(
                "left_ctsf_text does not match the canonical CTSF witness"
            )
        if self.right_ctsf_text != expected_right_ctsf_text:
            raise ValueError(
                "right_ctsf_text does not match the canonical CTSF witness"
            )
        expected_raw_edit_mass = _indel_edit_mass(self.left_text, self.right_text)
        if self.raw_edit_mass != expected_raw_edit_mass:
            raise ValueError(
                "raw_edit_mass does not match the typed text witnesses: "
                f"expected {expected_raw_edit_mass}, got {self.raw_edit_mass}"
            )
        expected_ctsf_edit_mass = _indel_edit_mass(
            self.left_ctsf_text, self.right_ctsf_text
        )
        if self.ctsf_edit_mass != expected_ctsf_edit_mass:
            raise ValueError(
                "ctsf_edit_mass does not match the CTSF text witnesses: "
                f"expected {expected_ctsf_edit_mass}, got {self.ctsf_edit_mass}"
            )
        expected_ctsf_equal = self.left_ctsf_text == self.right_ctsf_text
        if self.ctsf_equal is not expected_ctsf_equal:
            raise ValueError(
                "ctsf_equal does not match the CTSF text witnesses: "
                f"expected {expected_ctsf_equal}, got {self.ctsf_equal}"
            )
        if self.replay_authorized is not False:
            raise ValueError("semantic event evidence can never authorize replay")

    def to_dict(self) -> dict[str, WireValue]:
        """Return a projection-safe account row."""

        return {
            "rule_id": self.rule_id,
            "event_kind": self.event_kind,
            "semantic_path": self.semantic_path.to_tokens(),
            "match_basis": self.match_basis,
            "unit_kind": self.unit_kind,
            "unit_label": self.unit_label,
            "facet_kind": self.facet_kind,
            "left_text": self.left_text,
            "right_text": self.right_text,
            "left_ctsf_text": self.left_ctsf_text,
            "right_ctsf_text": self.right_ctsf_text,
            "raw_edit_mass": self.raw_edit_mass,
            "ctsf_edit_mass": self.ctsf_edit_mass,
            "ctsf_equal": self.ctsf_equal,
            "replay_authorized": self.replay_authorized,
        }


def account_semantic_event(event: SemanticDiffEvent) -> SemanticEventAccount:
    """Measure one typed semantic event through the shared account kernel."""

    return SemanticEventAccount.from_event(event)


__all__ = [
    "SEMANTIC_EVENT_ACCOUNT_RULE_ID",
    "SemanticEventAccount",
    "account_semantic_event",
]
