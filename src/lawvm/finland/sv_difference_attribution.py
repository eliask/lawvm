"""Evidence-only attribution of Swedish FI/SV comparison residuals.

The benchmark's structural events are useful for triage, but an event count is
not a loss account: a missing whole section can outweigh many wording events.
This module assigns an indel character mass to every event and a conservative,
closed cause.  It never authorizes replay and it never rewrites either side of
the comparison.  Unknown evidence remains ``UNCLASSIFIED``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
import re
from typing import cast

from rapidfuzz.distance import Indel

from lawvm.finland.helpers import canonical_structural_label
from lawvm.replay_adjudication import OracleCommensurabilityStatus


SV_DIFFERENCE_ATTRIBUTION_RULE_ID = "fi.sv.difference_attribution.v1"


class SvDifferenceCause(StrEnum):
    """Closed comparison-only cause taxonomy for FI/SV residuals."""

    FI_SHARED_CORE_GAP = "FI_SHARED_CORE_GAP"
    SV_OPERATION_SILENTLY_MISSING = "SV_OPERATION_SILENTLY_MISSING"
    SV_OPERATION_UNSUPPORTED = "SV_OPERATION_UNSUPPORTED"
    SV_TARGET_BINDING_GAP = "SV_TARGET_BINDING_GAP"
    SV_PAYLOAD_BINDING_GAP = "SV_PAYLOAD_BINDING_GAP"
    SV_PAYLOAD_SHAPE_DIVERGENCE = "SV_PAYLOAD_SHAPE_DIVERGENCE"
    SV_TEMPORAL_PAIRING_GAP = "SV_TEMPORAL_PAIRING_GAP"
    SV_SOURCE_MISSING = "SV_SOURCE_MISSING"
    SV_SOURCE_INCOMPLETE = "SV_SOURCE_INCOMPLETE"
    SV_SOURCE_EXPRESSION_CONTRADICTION = "SV_SOURCE_EXPRESSION_CONTRADICTION"
    SV_ORACLE_OLDER = "SV_ORACLE_OLDER"
    SV_ORACLE_NEWER = "SV_ORACLE_NEWER"
    SV_KEEPER_CORRECTION = "SV_KEEPER_CORRECTION"
    SV_SOURCE_OCR_OR_TRANSCRIPTION = "SV_SOURCE_OCR_OR_TRANSCRIPTION"
    SV_OFFICIAL_CORRIGENDUM_MISSING = "SV_OFFICIAL_CORRIGENDUM_MISSING"
    SV_TOMBSTONE_PRESENTATION = "SV_TOMBSTONE_PRESENTATION"
    SV_ADDRESS_PRESENTATION = "SV_ADDRESS_PRESENTATION"
    SV_SEGMENTATION_ONLY = "SV_SEGMENTATION_ONLY"
    SV_ORACLE_SUSPECT = "SV_ORACLE_SUSPECT"
    UNCLASSIFIED = "UNCLASSIFIED"


@dataclass(frozen=True, slots=True)
class SvDifferenceEvidence:
    """Typed evidence joined to one comparison address.

    All fields are descriptive.  In particular, a terminal status is not a
    capability and an oracle status does not authorize a replay mutation.
    """

    work_id: str
    address: str
    fi_effect_occurrence_id: str = ""
    sv_source_manifestation_id: str = ""
    sv_target_binding_status: str = ""
    sv_payload_binding_status: str = ""
    operation_terminal_status: str = ""
    temporal_pairing_status: str = ""
    observed_sv_comparison_state: str = ""
    oracle_commensurability: OracleCommensurabilityStatus | None = None
    source_correction_kind: str = ""
    # Typed source-pathology findings are comparison evidence only.  They are
    # carried from the replay finding ledger after an exact target-path join;
    # their presence never authorizes a replay mutation.
    source_pathology_codes: tuple[str, ...] = ()
    exact_text_relayout: bool = False

    def __post_init__(self) -> None:
        for field_name in (
            "work_id",
            "address",
            "fi_effect_occurrence_id",
            "sv_source_manifestation_id",
            "sv_target_binding_status",
            "sv_payload_binding_status",
            "operation_terminal_status",
            "temporal_pairing_status",
            "observed_sv_comparison_state",
            "source_correction_kind",
        ):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
        if not self.work_id.strip():
            raise ValueError("work_id must be non-empty")
        if not self.address.strip():
            raise ValueError("address must be non-empty")
        if self.oracle_commensurability is not None and type(
            self.oracle_commensurability
        ) is not OracleCommensurabilityStatus:
            raise TypeError("oracle_commensurability must be OracleCommensurabilityStatus")
        if type(self.source_pathology_codes) is not tuple or any(
            type(code) is not str for code in self.source_pathology_codes
        ):
            raise TypeError("source_pathology_codes must be a tuple of strings")
        if type(self.exact_text_relayout) is not bool:
            raise TypeError("exact_text_relayout must be bool")


@dataclass(frozen=True, slots=True)
class SvDifferenceAttribution:
    """One event's conservative character-weighted cause row."""

    work_id: str
    state_coordinate: str
    address: str
    event_kind: str
    fi_effect_occurrence_id: str
    sv_source_manifestation_id: str
    operation_terminal_status: str
    temporal_pairing_status: str
    observed_sv_comparison_state: str
    raw_edit_mass: int
    cnf_edit_mass: int
    cause: SvDifferenceCause
    source_pathology_codes: tuple[str, ...] = ()
    witness_rule_id: str = SV_DIFFERENCE_ATTRIBUTION_RULE_ID

    def __post_init__(self) -> None:
        for field_name in (
            "work_id",
            "state_coordinate",
            "address",
            "event_kind",
            "fi_effect_occurrence_id",
            "sv_source_manifestation_id",
            "operation_terminal_status",
            "temporal_pairing_status",
            "observed_sv_comparison_state",
            "witness_rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str:
                raise TypeError(f"{field_name} must be text")
        if self.raw_edit_mass < 0 or self.cnf_edit_mass < 0:
            raise ValueError("edit mass must be non-negative")
        if type(self.cause) is not SvDifferenceCause:
            raise TypeError("cause must be SvDifferenceCause")
        if type(self.source_pathology_codes) is not tuple or any(
            type(code) is not str for code in self.source_pathology_codes
        ):
            raise TypeError("source_pathology_codes must be a tuple of strings")
        canonical_address = _canonical_address(self.address)
        if canonical_address != self.address:
            raise ValueError(
                "SvDifferenceAttribution.address must use canonical structural "
                f"labels; got {self.address!r}, expected {canonical_address!r}"
            )

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.witness_rule_id,
            "work_id": self.work_id,
            "state_coordinate": self.state_coordinate,
            "address": self.address,
            "event_kind": self.event_kind,
            "fi_effect_occurrence_id": self.fi_effect_occurrence_id,
            "sv_source_manifestation_id": self.sv_source_manifestation_id,
            "operation_terminal_status": self.operation_terminal_status,
            "temporal_pairing_status": self.temporal_pairing_status,
            "observed_sv_comparison_state": self.observed_sv_comparison_state,
            "raw_edit_mass": self.raw_edit_mass,
            "cnf_edit_mass": self.cnf_edit_mass,
            "cause": self.cause.value,
            "source_pathology_codes": list(self.source_pathology_codes),
        }


_ADDRESS_TOKEN_RE = re.compile(r"^(?P<kind>[A-Za-z]+):(?P<label>.*)$")
_STRUCTURAL_KINDS = frozenset({"part", "chapter", "section"})
_MARKER_RE = re.compile(r"\b(?:luku|kap|avdelning(?:en)?|osasto|osa)\b", re.IGNORECASE)
_LINEBREAK_HYPHEN_RE = re.compile(r"(?<=[^\W\d_])-\s+(?=[^\W\d_])")
_DIGIT_RE = re.compile(r"\d")
_SPACE_RE = re.compile(r"\s+")


def _canonical_address(value: str) -> str:
    """Canonicalize only structural path presentation in an evidence key."""

    tokens: list[str] = []
    for token in str(value or "").split("/"):
        match = _ADDRESS_TOKEN_RE.match(token.strip())
        if match is None:
            tokens.append(token.strip())
            continue
        kind = match.group("kind").lower()
        label = match.group("label")
        if kind in _STRUCTURAL_KINDS:
            label = canonical_structural_label(kind, label)
        tokens.append(f"{kind}:{label}")
    return "/".join(tokens)


def _event_value(event: Mapping[str, object] | object, name: str) -> str:
    if isinstance(event, Mapping):
        value = cast(Mapping[str, object], event).get(name)
    else:
        value = getattr(event, name, "")
    if name == "semantic_path":
        if isinstance(value, (tuple, list)):
            return "/".join(str(item) for item in value)
        to_tokens = getattr(value, "to_tokens", None)
        if callable(to_tokens):
            return "/".join(str(item) for item in to_tokens())
    return str(value or "")


def _event_text(event: Mapping[str, object] | object, side: str) -> str:
    value = _event_value(event, f"{side}_text")
    return value


def _cnf_text(value: str) -> str:
    lowered = value.casefold()
    # Join a visual line-wrap hyphen only when it is followed by whitespace
    # and both neighbours are letters. Ordinary legal hyphenation remains
    # visible in the comparison witness.
    lowered = _LINEBREAK_HYPHEN_RE.sub("", lowered)
    lowered = _MARKER_RE.sub(" ", lowered)
    return _SPACE_RE.sub(" ", lowered).strip()


def _cause_from_terminal(status: str) -> SvDifferenceCause | None:
    upper = status.strip().upper()
    if not upper:
        return None
    if "UNSUPPORTED_OPERATION_FAMILY" in upper:
        return SvDifferenceCause.SV_OPERATION_UNSUPPORTED
    if "TEMPORAL_BINDING_UNRESOLVED" in upper:
        return SvDifferenceCause.SV_TEMPORAL_PAIRING_GAP
    if "SV_SOURCE_MISSING" in upper:
        return SvDifferenceCause.SV_SOURCE_MISSING
    if "SOURCE_EXPRESSION_CONTRADICTION" in upper:
        return SvDifferenceCause.SV_SOURCE_EXPRESSION_CONTRADICTION
    if "TARGET_BINDING" in upper:
        return SvDifferenceCause.SV_TARGET_BINDING_GAP
    if "PAYLOAD_BINDING" in upper or "PAYLOAD_MISSING" in upper or "PAYLOAD_AMBIGUOUS" in upper:
        return SvDifferenceCause.SV_PAYLOAD_BINDING_GAP
    if "MISSING_AUDIT" in upper:
        return SvDifferenceCause.SV_OPERATION_SILENTLY_MISSING
    return None


def _cause_from_commensurability(
    status: OracleCommensurabilityStatus | None,
) -> SvDifferenceCause | None:
    if status is None:
        return None
    return {
        OracleCommensurabilityStatus.SV_ORACLE_OLDER: SvDifferenceCause.SV_ORACLE_OLDER,
        OracleCommensurabilityStatus.SV_ORACLE_NEWER: SvDifferenceCause.SV_ORACLE_NEWER,
        OracleCommensurabilityStatus.KEEPER_VERSION_SKEW: SvDifferenceCause.SV_KEEPER_CORRECTION,
        OracleCommensurabilityStatus.NO_COMMENSURATE_ORACLE: SvDifferenceCause.SV_ORACLE_SUSPECT,
    }.get(status)


def _cause_from_source_pathology(
    codes: tuple[str, ...],
    *,
    event_kind: str = "",
) -> SvDifferenceCause | None:
    """Map an exact typed source-pathology witness to a comparison cause.

    These are deliberately narrow mappings.  A generic finding kind is not
    enough to classify an event; callers must first join the finding's typed
    target path to the event path.  The mapping explains an already observed
    residual and cannot authorize replay.
    """

    upper_codes = tuple(code.upper() for code in codes)
    if any("ABRIDGED_BASE" in code or "SOURCE_INCOMPLETE" in code for code in upper_codes):
        return SvDifferenceCause.SV_SOURCE_INCOMPLETE
    if any(
        "EXPRESSION_PAIR_STRUCTURE_DIVERGENCE" in code
        or "EXPRESSION_BASE_STRUCTURE_DIVERGENCE" in code
        for code in upper_codes
    ):
        return SvDifferenceCause.SV_SOURCE_EXPRESSION_CONTRADICTION
    has_shape = any(
        code.startswith("BASE_")
        or "DUPLICATE_" in code
        or "UNNUMBERED_" in code
        for code in upper_codes
    )
    has_source_surface = any(
        code.startswith("SCAN.XML_INGEST")
        or "LABEL_EID_DIVERGENCE" in code
        for code in upper_codes
    )
    # A source node may carry both an ingest label/eId witness and a later
    # source-normalization witness.  Charge missing-unit structure to the
    # shape repair that explains the lost/duplicated node; charge wording and
    # intro events to the source-surface witness.  This keeps one event's mass
    # from being silently double-counted or always assigned to whichever code
    # sorts first.
    if has_shape and event_kind.startswith("unit_missing"):
        return SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
    if has_source_surface:
        return SvDifferenceCause.SV_SOURCE_OCR_OR_TRANSCRIPTION
    if has_shape:
        return SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
    if any("UNRESOLVED_DESCENDANT_SCOPE_CUE" in code for code in upper_codes):
        return SvDifferenceCause.SV_TARGET_BINDING_GAP
    if any(
        "TIMELINE_EXPORT_AUTHORITY_UNRESOLVED" in code
        or "SUBSECTION_TARGET_REBOUND" in code
        for code in upper_codes
    ):
        return SvDifferenceCause.SV_TARGET_BINDING_GAP
    if any("UNCOVERED_BODY" in code for code in upper_codes):
        if any(
            marker in code
            for code in upper_codes
            for marker in ("COLLISION", "MISSING_SCOPE", "SCOPE_UNRESOLVED")
        ):
            return SvDifferenceCause.SV_TARGET_BINDING_GAP
        return SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
    if any(
        "DESTRUCTIVE_SHAPE_LOSS_RISK" in code
        or "SNAPSHOT_CHILD_ORIGIN_UNRESOLVED" in code
        for code in upper_codes
    ):
        return SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
    return None


def _is_minimal_source_typo(left_text: str, right_text: str) -> bool:
    """Recognize a conservative one-character source-quality witness.

    A long wording span whose only indel edits are one substitution (or one
    insertion/deletion) and whose digit sequence is unchanged is a likely OCR or
    transcription defect. This remains comparison evidence; it never rewrites
    the source or authorizes replay. Short spans and numeric changes stay
    unclassified until a source-correction carrier proves them.
    """
    if min(len(left_text), len(right_text)) < 80:
        return False
    if _DIGIT_RE.findall(left_text) != _DIGIT_RE.findall(right_text):
        return False
    return int(Indel.distance(left_text, right_text)) <= 2


def _classify_event(
    event: Mapping[str, object] | object,
    *,
    evidence: SvDifferenceEvidence,
    left_text: str,
    right_text: str,
) -> SvDifferenceCause:
    commensurability_cause = _cause_from_commensurability(
        evidence.oracle_commensurability
    )
    if commensurability_cause is not None:
        return commensurability_cause
    if evidence.exact_text_relayout:
        return SvDifferenceCause.SV_SEGMENTATION_ONLY
    correction = evidence.source_correction_kind.strip().lower()
    if correction in {"keeper", "keeper_correction", "ocr", "transcription"}:
        return SvDifferenceCause.SV_SOURCE_OCR_OR_TRANSCRIPTION
    if correction in {"corrigendum", "official_corrigendum"}:
        return SvDifferenceCause.SV_OFFICIAL_CORRIGENDUM_MISSING
    terminal_cause = _cause_from_terminal(evidence.operation_terminal_status)
    if terminal_cause is not None:
        return terminal_cause
    kind = _event_value(event, "kind").strip().lower()
    pathology_cause = _cause_from_source_pathology(
        evidence.source_pathology_codes,
        event_kind=kind,
    )
    if pathology_cause is not None:
        return pathology_cause
    if kind in {"editorial_repeal_notice", "empty_oracle_shell", "editorial_only"}:
        return SvDifferenceCause.SV_TOMBSTONE_PRESENTATION
    if kind in {"canonical_label_changed", "visible_label_changed"}:
        return SvDifferenceCause.SV_ADDRESS_PRESENTATION
    match_basis = _event_value(event, "match_basis").strip().lower()
    if match_basis in {"ordinal_fallback", "sequence_alignment", "content_anchor"}:
        if _cnf_text(left_text) == _cnf_text(right_text):
            return SvDifferenceCause.SV_SEGMENTATION_ONLY
        if kind.startswith("unit_missing"):
            return SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
    if kind.startswith("unit_missing") and (
        "kap" in evidence.address.casefold()
        or "luku" in evidence.address.casefold()
        or "avdelning" in evidence.address.casefold()
    ):
        return SvDifferenceCause.SV_ADDRESS_PRESENTATION
    if kind in {"heading_text_changed", "intro_text_changed", "wording_text_changed"}:
        if _cnf_text(left_text) == _cnf_text(right_text):
            return SvDifferenceCause.SV_SOURCE_OCR_OR_TRANSCRIPTION
        if _is_minimal_source_typo(left_text, right_text):
            return SvDifferenceCause.SV_SOURCE_OCR_OR_TRANSCRIPTION
        diagnosis = _event_value(event, "oracle_diagnosis").casefold()
        if "replay_gap" in diagnosis:
            return SvDifferenceCause.FI_SHARED_CORE_GAP
    return SvDifferenceCause.UNCLASSIFIED


def attribute_sv_difference_events(
    *,
    evidence: SvDifferenceEvidence,
    events: Iterable[Mapping[str, object] | object],
    state_coordinate: str = "",
) -> tuple[SvDifferenceAttribution, ...]:
    """Build one typed attribution row per semantic diff event.

    ``raw_edit_mass`` and ``cnf_edit_mass`` use indel distance over the event's
    two text witnesses.  Missing-side events therefore charge the full witness
    text, while equal-after-CNF events preserve their raw mass and report a
    zero CNF residual.  Empty event streams produce no hidden synthetic rows;
    callers must emit an explicit structural residual when no event witness
    exists.
    """

    rows: list[SvDifferenceAttribution] = []
    canonical_address = _canonical_address(evidence.address)
    coordinate = state_coordinate.strip() or evidence.observed_sv_comparison_state or "unknown"
    for event in events:
        left_text = _event_text(event, "left")
        right_text = _event_text(event, "right")
        raw_mass = int(Indel.distance(left_text, right_text))
        cnf_mass = int(Indel.distance(_cnf_text(left_text), _cnf_text(right_text)))
        rows.append(
            SvDifferenceAttribution(
                work_id=evidence.work_id,
                state_coordinate=coordinate,
                address=canonical_address,
                event_kind=_event_value(event, "kind") or "unknown",
                fi_effect_occurrence_id=evidence.fi_effect_occurrence_id,
                sv_source_manifestation_id=evidence.sv_source_manifestation_id,
                operation_terminal_status=evidence.operation_terminal_status,
                temporal_pairing_status=evidence.temporal_pairing_status,
                observed_sv_comparison_state=evidence.observed_sv_comparison_state,
                raw_edit_mass=raw_mass,
                cnf_edit_mass=cnf_mass,
                cause=_classify_event(
                    event,
                    evidence=evidence,
                    left_text=left_text,
                    right_text=right_text,
                ),
                source_pathology_codes=evidence.source_pathology_codes,
            )
        )
    return tuple(rows)


__all__ = [
    "SV_DIFFERENCE_ATTRIBUTION_RULE_ID",
    "SvDifferenceCause",
    "SvDifferenceEvidence",
    "SvDifferenceAttribution",
    "attribute_sv_difference_events",
]
