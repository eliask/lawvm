"""Evidence-only attribution of Swedish FI/SV comparison residuals.

The benchmark's structural events are useful for triage, but an event count is
not a loss account: a missing whole section can outweigh many wording events.
This module assigns an indel character mass to every event and a conservative,
closed cause.  It never authorizes replay and it never rewrites either side of
the comparison.  Unknown evidence remains ``UNCLASSIFIED``.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
import re

from lawvm.core.effect_lifecycle import EffectRef
from lawvm.core.ir import LegalAddress
from lawvm.finland.ctsf_fi_rules import FinlexSemanticEventAccount
from lawvm.core.semantic_event_account import (
    SemanticEventAccount,
)
from lawvm.substrate.canonical_json import JsonValue

from lawvm.core.ctsf import (
    CTSFElisionWitness,
    CTSFResidual,
)
from lawvm.finland.helpers import canonical_structural_address_text
from lawvm.finland.effect_terminal_account import FiSvEffectTerminalStatus
from lawvm.finland.oracle_comparison import (
    FINLEX_AMENDMENT_ENTRY_INTO_FORCE_PARENTHETICAL_RULE_ID,
)
from lawvm.replay_adjudication import OracleCommensurabilityStatus
from lawvm.semantic.model import SemanticDiffEvent
from lawvm.core.regex_safety import compile_classifier_regex

SV_DIFFERENCE_ATTRIBUTION_RULE_ID = "fi.sv.difference_attribution.v1"
SV_SOURCE_TYPO_CANDIDATE_RULE_ID = "fi.sv.source_typo_candidate.v1"
_SV_SOURCE_TYPO_BENIGN_TYPED_CODES = frozenset(
    {
        "fi.payload_binding.unscoped_scope_reconciled.v1",
        "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION:proved",
    }
)
SV_ORACLE_PRESENTATION_RULE_ID = FINLEX_AMENDMENT_ENTRY_INTO_FORCE_PARENTHETICAL_RULE_ID
SV_SPARSE_EVENT_MAPPING_RULE_ID = "fi.sv.sparse_event_mapping_projection.v1"
SV_ORACLE_SUSPECT_CANDIDATE_RULE_ID = "fi.sv.oracle_suspect_candidate.v1"
# A base-expression unit can remain byte-faithful through replay while the
# selected consolidated manifestation changes the same wording.  This is an
# evidence-only source/oracle candidate: it does not prove that the keeper is
# wrong (a later correction may exist outside the replay account), and it never
# authorizes a replay mutation.
SV_BASE_SOURCE_ORACLE_CANDIDATE_RULE_ID = "fi.sv.base_source_oracle_candidate.v1"
# A selected consolidated manifestation may repeat an immutable base-source
# wording unit at a *different* structural address after a typed FI effect
# replaced the source unit.  This is an evidence-only oracle/editorial
# candidate, distinct from the untouched-base candidate above: the replay is
# expected to retain the replacement, while the oracle appears to retain the
# old text as an extra unit.
SV_BASE_SOURCE_ORACLE_DUPLICATE_CANDIDATE_RULE_ID = (
    "fi.sv.base_source_oracle_duplicate_candidate.v1"
)
# A proved duplicate candidate may neutralize the *comparison projection* only
# when it accounts for every event in an otherwise structural-only section.
# This rule never authorizes replay or deletes either side of the comparison.
SV_BASE_SOURCE_ORACLE_DUPLICATE_PROJECTION_RULE_ID = (
    "fi.sv.base_source_oracle_duplicate_projection.v1"
)
# A selected consolidated manifestation can omit an immutable base-source
# wording unit even though a typed FI renumber/move keeps that wording in the
# replay. This is evidence only: it cannot authorize deleting replay state.
SV_BASE_SOURCE_ORACLE_OMISSION_CANDIDATE_RULE_ID = (
    "fi.sv.base_source_oracle_omission_candidate.v1"
)
# A paired FI→SV checkpoint can be identity-exact while the exact FI effect
# joined to one event enters into force after that checkpoint.  This is a
# comparison-only temporal witness: it explains why the Swedish manifestation
# already shows a repeal/editorial wording that PIT replay must still retain.
SV_EFFECT_AFTER_ORACLE_CUTOFF_RULE_ID = "fi.sv.effect_after_oracle_cutoff.v1"
# The comparison seam can prove that one missing-unit event on each side has
# exactly the same normalized wording and is therefore a displaced structural
# unit.  This is evidence only: it never authorizes replay or neutralizes a
# mixed section's score.
SV_SEGMENTATION_DISPLACEMENT_RULE_ID = "fi.sv.segmentation_displacement.v1"


class SvDifferenceCause(StrEnum):
    """Closed comparison-only cause taxonomy for FI/SV residuals."""

    FI_SHARED_CORE_GAP = "FI_SHARED_CORE_GAP"
    SV_OPERATION_SILENTLY_MISSING = "SV_OPERATION_SILENTLY_MISSING"
    SV_OPERATION_UNSUPPORTED = "SV_OPERATION_UNSUPPORTED"
    SV_TARGET_BINDING_GAP = "SV_TARGET_BINDING_GAP"
    # A compile-timelines export was withheld because the FI operation did not
    # prove its exact target/payload/source.  This is a Finland-side proof
    # frontier, not evidence that the Swedish target resolver chose the wrong
    # address.
    FI_TIMELINE_EXPORT_AUTHORITY_GAP = "FI_TIMELINE_EXPORT_AUTHORITY_GAP"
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
    # The checkpoint could not prove that the replay and official manifestation
    # describe the same legal state.  This is a comparison-accounting stop, not
    # evidence that the oracle is wrong and not a replay diagnosis.
    SV_ORACLE_NONCOMMENSURATE = "SV_ORACLE_NONCOMMENSURATE"
    SV_TOMBSTONE_PRESENTATION = "SV_TOMBSTONE_PRESENTATION"
    SV_ORACLE_PRESENTATION = "SV_ORACLE_PRESENTATION"
    SV_ADDRESS_PRESENTATION = "SV_ADDRESS_PRESENTATION"
    SV_SEGMENTATION_ONLY = "SV_SEGMENTATION_ONLY"
    SV_CTSF_UNSUPPORTED = "SV_CTSF_UNSUPPORTED"
    SV_ORACLE_SUSPECT = "SV_ORACLE_SUSPECT"
    UNCLASSIFIED = "UNCLASSIFIED"


@dataclass(frozen=True, slots=True)
class SvSegmentationDisplacementWitness:
    """Exact comparison witness for one paired displaced unit.

    ``event_id`` and ``counterpart_event_id`` come from the semantic event
    producer, while ``normalized_text`` is the comparison-only normalized
    wording used for the exact multiset match.  The carrier is deliberately
    non-authorizing; it explains an observed residual and cannot mutate legal
    state or forgive an unrelated event in the same section.
    """

    event_id: str
    counterpart_event_id: str
    normalized_text: str
    event_kind: str
    counterpart_kind: str
    rule_id: str = SV_SEGMENTATION_DISPLACEMENT_RULE_ID
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for field_name in (
            "event_id",
            "counterpart_event_id",
            "normalized_text",
            "event_kind",
            "counterpart_kind",
            "rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if self.rule_id != SV_SEGMENTATION_DISPLACEMENT_RULE_ID:
            raise ValueError("unsupported Swedish displacement witness rule id")
        if type(self.replay_authorized) is not bool:
            raise TypeError("replay_authorized must be bool")
        if self.replay_authorized:
            raise ValueError("segmentation displacement witnesses are never replay-authorized")
        if self.event_kind not in {"unit_missing_left", "unit_missing_right"}:
            raise ValueError("displacement witness event kind must be a missing-unit event")
        if self.counterpart_kind not in {"unit_missing_left", "unit_missing_right"}:
            raise ValueError("displacement witness counterpart kind must be a missing-unit event")
        if self.event_kind == self.counterpart_kind:
            raise ValueError("displacement witness must join opposite missing-unit events")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "event_id": self.event_id,
            "counterpart_event_id": self.counterpart_event_id,
            "normalized_text": self.normalized_text,
            "event_kind": self.event_kind,
            "counterpart_kind": self.counterpart_kind,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class SvBaseSourceOracleCandidate:
    """Candidate for a base-source/oracle wording contradiction.

    The candidate is admitted only when the comparison seam proves that one
    semantic unit is unchanged from the immutable Swedish base source, that
    no typed amendment effect covers that unit, and that the exact checkpoint
    is commensurate.  Source and replay text are carried as digests rather than
    as a late raw-text semantic escape hatch.  An independent correction or
    keeper witness is still required before any adjudication.
    """

    source_artifact_id: str
    source_artifact_digest: str
    source_unit_path: str
    source_text_digest: str
    replay_text_digest: str
    oracle_manifestation_id: str
    oracle_cutoff_date: str
    oracle_checkpoint_proof_id: str
    effect_scope_digest: str
    rule_id: str = SV_BASE_SOURCE_ORACLE_CANDIDATE_RULE_ID
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for field_name in (
            "source_artifact_id",
            "source_artifact_digest",
            "source_unit_path",
            "source_text_digest",
            "replay_text_digest",
            "oracle_manifestation_id",
            "oracle_cutoff_date",
            "oracle_checkpoint_proof_id",
            "effect_scope_digest",
            "rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if self.rule_id != SV_BASE_SOURCE_ORACLE_CANDIDATE_RULE_ID:
            raise ValueError("unsupported Swedish base-source candidate rule id")
        if type(self.replay_authorized) is not bool:
            raise TypeError("replay_authorized must be bool")
        if self.replay_authorized:
            raise ValueError("base-source oracle candidates are never replay-authorized")
        try:
            date.fromisoformat(self.oracle_cutoff_date)
        except ValueError as exc:
            raise ValueError("oracle cutoff date must use ISO-8601 YYYY-MM-DD text") from exc
        for field_name in (
            "source_artifact_digest",
            "source_text_digest",
            "replay_text_digest",
            "effect_scope_digest",
        ):
            digest = getattr(self, field_name)
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(f"{field_name} must be a lowercase SHA-256 digest")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "source_artifact_id": self.source_artifact_id,
            "source_artifact_digest": self.source_artifact_digest,
            "source_unit_path": self.source_unit_path,
            "source_text_digest": self.source_text_digest,
            "replay_text_digest": self.replay_text_digest,
            "oracle_manifestation_id": self.oracle_manifestation_id,
            "oracle_cutoff_date": self.oracle_cutoff_date,
            "oracle_checkpoint_proof_id": self.oracle_checkpoint_proof_id,
            "effect_scope_digest": self.effect_scope_digest,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class SvBaseSourceOracleDuplicateCandidate:
    """Candidate for a base-source wording unit duplicated by the oracle.

    The candidate is admitted only when an exact typed effect covers the
    matching base-source unit, the oracle-only event is at another address,
    and the two text witnesses are equal after ordinary whitespace
    normalization.  It never authorizes replay or neutralizes scoring.
    """

    source_artifact_id: str
    source_artifact_digest: str
    source_unit_path: str
    oracle_unit_path: str
    source_text_digest: str
    oracle_text_digest: str
    oracle_manifestation_id: str
    oracle_cutoff_date: str
    oracle_checkpoint_proof_id: str
    effect_scope_digest: str
    rule_id: str = SV_BASE_SOURCE_ORACLE_DUPLICATE_CANDIDATE_RULE_ID
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for field_name in (
            "source_artifact_id",
            "source_artifact_digest",
            "source_unit_path",
            "oracle_unit_path",
            "source_text_digest",
            "oracle_text_digest",
            "oracle_manifestation_id",
            "oracle_cutoff_date",
            "oracle_checkpoint_proof_id",
            "effect_scope_digest",
            "rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if self.rule_id != SV_BASE_SOURCE_ORACLE_DUPLICATE_CANDIDATE_RULE_ID:
            raise ValueError("unsupported Swedish base-source duplicate rule id")
        if type(self.replay_authorized) is not bool:
            raise TypeError("replay_authorized must be bool")
        if self.replay_authorized:
            raise ValueError(
                "base-source oracle duplicate candidates are never replay-authorized"
            )
        try:
            date.fromisoformat(self.oracle_cutoff_date)
        except ValueError as exc:
            raise ValueError(
                "oracle cutoff date must use ISO-8601 YYYY-MM-DD text"
            ) from exc
        for field_name in (
            "source_artifact_digest",
            "source_text_digest",
            "oracle_text_digest",
            "effect_scope_digest",
        ):
            digest = getattr(self, field_name)
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(f"{field_name} must be a lowercase SHA-256 digest")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "source_artifact_id": self.source_artifact_id,
            "source_artifact_digest": self.source_artifact_digest,
            "source_unit_path": self.source_unit_path,
            "oracle_unit_path": self.oracle_unit_path,
            "source_text_digest": self.source_text_digest,
            "oracle_text_digest": self.oracle_text_digest,
            "oracle_manifestation_id": self.oracle_manifestation_id,
            "oracle_cutoff_date": self.oracle_cutoff_date,
            "oracle_checkpoint_proof_id": self.oracle_checkpoint_proof_id,
            "effect_scope_digest": self.effect_scope_digest,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class SvBaseSourceOracleOmissionCandidate:
    """Candidate for a base-source wording unit omitted by the oracle.

    Admission is limited to an exact commensurate checkpoint, one unique
    Swedish base-payload text witness, and one replay-only missing-right event.
    The typed effect scope is carried as a digest for later adjudication; it
    never grants replay authority and never neutralizes a comparison by itself.
    """

    source_artifact_id: str
    source_artifact_digest: str
    source_unit_path: str
    replay_unit_path: str
    source_text_digest: str
    replay_text_digest: str
    oracle_manifestation_id: str
    oracle_cutoff_date: str
    oracle_checkpoint_proof_id: str
    effect_scope_digest: str
    rule_id: str = SV_BASE_SOURCE_ORACLE_OMISSION_CANDIDATE_RULE_ID
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for field_name in (
            "source_artifact_id",
            "source_artifact_digest",
            "source_unit_path",
            "replay_unit_path",
            "source_text_digest",
            "replay_text_digest",
            "oracle_manifestation_id",
            "oracle_cutoff_date",
            "oracle_checkpoint_proof_id",
            "effect_scope_digest",
            "rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if self.rule_id != SV_BASE_SOURCE_ORACLE_OMISSION_CANDIDATE_RULE_ID:
            raise ValueError("unsupported Swedish base-source omission rule id")
        if type(self.replay_authorized) is not bool:
            raise TypeError("replay_authorized must be bool")
        if self.replay_authorized:
            raise ValueError(
                "base-source oracle omission candidates are never replay-authorized"
            )
        try:
            date.fromisoformat(self.oracle_cutoff_date)
        except ValueError as exc:
            raise ValueError(
                "oracle cutoff date must use ISO-8601 YYYY-MM-DD text"
            ) from exc
        for field_name in (
            "source_artifact_digest",
            "source_text_digest",
            "replay_text_digest",
            "effect_scope_digest",
        ):
            digest = getattr(self, field_name)
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(f"{field_name} must be a lowercase SHA-256 digest")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "source_artifact_id": self.source_artifact_id,
            "source_artifact_digest": self.source_artifact_digest,
            "source_unit_path": self.source_unit_path,
            "replay_unit_path": self.replay_unit_path,
            "source_text_digest": self.source_text_digest,
            "replay_text_digest": self.replay_text_digest,
            "oracle_manifestation_id": self.oracle_manifestation_id,
            "oracle_cutoff_date": self.oracle_cutoff_date,
            "oracle_checkpoint_proof_id": self.oracle_checkpoint_proof_id,
            "effect_scope_digest": self.effect_scope_digest,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class SvOracleSuspectCandidate:
    """A bounded source/oracle inconsistency candidate.

    This is deliberately a candidate, not an adjudication and never an
    execution capability.  It is admitted only when an exact typed source
    effect was replayed before the proved oracle cutoff while the selected
    manifestation still differs.  Promotion requires an independent source
    witness; a candidate alone cannot neutralize a comparison or alter legal
    state.
    """

    effect_id: str
    source_manifestation_id: str
    target_address: LegalAddress
    source_effective: str
    oracle_cutoff_date: str
    source_provision_witness_id: str
    checkpoint_proof_id: str
    rule_id: str = SV_ORACLE_SUSPECT_CANDIDATE_RULE_ID
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for field_name in (
            "effect_id",
            "source_manifestation_id",
            "source_effective",
            "oracle_cutoff_date",
            "source_provision_witness_id",
            "checkpoint_proof_id",
            "rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if type(self.target_address) is not LegalAddress:
            raise TypeError("target_address must be LegalAddress")
        if self.rule_id != SV_ORACLE_SUSPECT_CANDIDATE_RULE_ID:
            raise ValueError("unsupported Swedish oracle candidate rule id")
        if type(self.replay_authorized) is not bool:
            raise TypeError("replay_authorized must be bool")
        if self.replay_authorized:
            raise ValueError("oracle-suspect candidates are never replay-authorized")
        try:
            source_effective = date.fromisoformat(self.source_effective)
            oracle_cutoff = date.fromisoformat(self.oracle_cutoff_date)
        except ValueError as exc:
            raise ValueError(
                "oracle candidate dates must use ISO-8601 YYYY-MM-DD text"
            ) from exc
        if source_effective > oracle_cutoff:
            raise ValueError(
                "source effect must be effective no later than the oracle cutoff"
            )

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "effect_id": self.effect_id,
            "source_manifestation_id": self.source_manifestation_id,
            "target_address": str(self.target_address),
            "source_effective": self.source_effective,
            "oracle_cutoff_date": self.oracle_cutoff_date,
            "source_provision_witness_id": self.source_provision_witness_id,
            "checkpoint_proof_id": self.checkpoint_proof_id,
            "replay_authorized": self.replay_authorized,
        }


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
    operation_action_type: str = ""
    temporal_pairing_status: str = ""
    observed_sv_comparison_state: str = ""
    oracle_commensurability: OracleCommensurabilityStatus | None = None
    source_correction_kind: str = ""
    # Typed source-pathology findings are comparison evidence only.  They are
    # carried from the replay finding ledger after an exact target-path join;
    # their presence never authorizes a replay mutation.
    source_pathology_codes: tuple[str, ...] = ()
    oracle_presentation_rule_ids: tuple[str, ...] = ()
    exact_text_relayout: bool = False
    ctsf_equal: bool | None = None
    ctsf_residuals: tuple[CTSFResidual, ...] = ()
    ctsf_elisions: tuple[CTSFElisionWitness, ...] = ()
    source_effect_witnesses: tuple[EffectRef, ...] = ()
    oracle_cutoff_date: str = ""
    oracle_checkpoint_proof_id: str = ""
    base_source_oracle_candidate: SvBaseSourceOracleCandidate | None = None
    base_source_oracle_duplicate_candidate: (
        SvBaseSourceOracleDuplicateCandidate | None
    ) = None
    base_source_oracle_omission_candidate: (
        SvBaseSourceOracleOmissionCandidate | None
    ) = None
    segmentation_displacement_witness: SvSegmentationDisplacementWitness | None = None

    def __post_init__(self) -> None:
        for field_name in (
            "work_id",
            "address",
            "fi_effect_occurrence_id",
            "sv_source_manifestation_id",
            "sv_target_binding_status",
            "sv_payload_binding_status",
            "operation_terminal_status",
            "operation_action_type",
            "temporal_pairing_status",
            "observed_sv_comparison_state",
            "source_correction_kind",
            "oracle_cutoff_date",
            "oracle_checkpoint_proof_id",
        ):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be text")
        if not self.work_id.strip():
            raise ValueError("work_id must be non-empty")
        if not self.address.strip():
            raise ValueError("address must be non-empty")
        canonical_address = _canonical_address(self.address)
        if canonical_address != self.address:
            raise ValueError(
                "SvDifferenceEvidence.address must use canonical structural "
                f"labels; got {self.address!r}, expected {canonical_address!r}"
            )
        if self.oracle_commensurability is not None and type(
            self.oracle_commensurability
        ) is not OracleCommensurabilityStatus:
            raise TypeError("oracle_commensurability must be OracleCommensurabilityStatus")
        if type(self.source_pathology_codes) is not tuple or any(
            type(code) is not str for code in self.source_pathology_codes
        ):
            raise TypeError("source_pathology_codes must be a tuple of strings")
        if type(self.oracle_presentation_rule_ids) is not tuple or any(
            type(rule_id) is not str or not rule_id.strip()
            for rule_id in self.oracle_presentation_rule_ids
        ):
            raise TypeError(
                "oracle_presentation_rule_ids must be a tuple of non-empty strings"
            )
        if type(self.exact_text_relayout) is not bool:
            raise TypeError("exact_text_relayout must be bool")
        if self.ctsf_equal is not None and type(self.ctsf_equal) is not bool:
            raise TypeError("ctsf_equal must be bool or None")
        if type(self.ctsf_residuals) is not tuple or any(
            type(residual) is not CTSFResidual for residual in self.ctsf_residuals
        ):
            raise TypeError("ctsf_residuals must be a tuple of CTSFResidual")
        if type(self.ctsf_elisions) is not tuple or any(
            type(elision) is not CTSFElisionWitness for elision in self.ctsf_elisions
        ):
            raise TypeError("ctsf_elisions must be a tuple of CTSFElisionWitness")
        if type(self.source_effect_witnesses) is not tuple or any(
            type(effect) is not EffectRef for effect in self.source_effect_witnesses
        ):
            raise TypeError("source_effect_witnesses must be a tuple of EffectRef")
        if self.base_source_oracle_candidate is not None and type(
            self.base_source_oracle_candidate
        ) is not SvBaseSourceOracleCandidate:
            raise TypeError(
                "base_source_oracle_candidate must be SvBaseSourceOracleCandidate or None"
            )
        if self.base_source_oracle_duplicate_candidate is not None and type(
            self.base_source_oracle_duplicate_candidate
        ) is not SvBaseSourceOracleDuplicateCandidate:
            raise TypeError(
                "base_source_oracle_duplicate_candidate must be "
                "SvBaseSourceOracleDuplicateCandidate or None"
            )
        if self.base_source_oracle_omission_candidate is not None and type(
            self.base_source_oracle_omission_candidate
        ) is not SvBaseSourceOracleOmissionCandidate:
            raise TypeError(
                "base_source_oracle_omission_candidate must be "
                "SvBaseSourceOracleOmissionCandidate or None"
            )
        if self.segmentation_displacement_witness is not None and type(
            self.segmentation_displacement_witness
        ) is not SvSegmentationDisplacementWitness:
            raise TypeError(
                "segmentation_displacement_witness must be "
                "SvSegmentationDisplacementWitness or None"
            )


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
    oracle_presentation_rule_ids: tuple[str, ...] = ()
    ctsf_equal: bool | None = None
    ctsf_residuals: tuple[CTSFResidual, ...] = ()
    ctsf_elisions: tuple[CTSFElisionWitness, ...] = ()
    witness_rule_id: str = SV_DIFFERENCE_ATTRIBUTION_RULE_ID
    oracle_commensurability: OracleCommensurabilityStatus | None = None
    candidate_rule_ids: tuple[str, ...] = ()
    oracle_suspect_candidates: tuple[SvOracleSuspectCandidate, ...] = ()
    base_source_oracle_candidate: SvBaseSourceOracleCandidate | None = None
    base_source_oracle_duplicate_candidate: (
        SvBaseSourceOracleDuplicateCandidate | None
    ) = None
    base_source_oracle_omission_candidate: (
        SvBaseSourceOracleOmissionCandidate | None
    ) = None
    segmentation_displacement_witness: SvSegmentationDisplacementWitness | None = None

    @property
    def ctsf_edit_mass(self) -> int:
        """Canonical name for the shared CTSF text-state residual mass."""

        return self.cnf_edit_mass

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
        if self.oracle_commensurability is not None and type(
            self.oracle_commensurability
        ) is not OracleCommensurabilityStatus:
            raise TypeError("oracle_commensurability must be OracleCommensurabilityStatus")
        if type(self.candidate_rule_ids) is not tuple or any(
            type(rule_id) is not str or not rule_id.strip()
            for rule_id in self.candidate_rule_ids
        ):
            raise TypeError("candidate_rule_ids must be a tuple of non-empty strings")
        if type(self.oracle_suspect_candidates) is not tuple or any(
            type(candidate) is not SvOracleSuspectCandidate
            for candidate in self.oracle_suspect_candidates
        ):
            raise TypeError(
                "oracle_suspect_candidates must be a tuple of "
                "SvOracleSuspectCandidate"
            )
        if self.base_source_oracle_candidate is not None and type(
            self.base_source_oracle_candidate
        ) is not SvBaseSourceOracleCandidate:
            raise TypeError(
                "base_source_oracle_candidate must be SvBaseSourceOracleCandidate or None"
            )
        if self.base_source_oracle_duplicate_candidate is not None and type(
            self.base_source_oracle_duplicate_candidate
        ) is not SvBaseSourceOracleDuplicateCandidate:
            raise TypeError(
                "base_source_oracle_duplicate_candidate must be "
                "SvBaseSourceOracleDuplicateCandidate or None"
            )
        if self.base_source_oracle_omission_candidate is not None and type(
            self.base_source_oracle_omission_candidate
        ) is not SvBaseSourceOracleOmissionCandidate:
            raise TypeError(
                "base_source_oracle_omission_candidate must be "
                "SvBaseSourceOracleOmissionCandidate or None"
            )
        if self.segmentation_displacement_witness is not None and type(
            self.segmentation_displacement_witness
        ) is not SvSegmentationDisplacementWitness:
            raise TypeError(
                "segmentation_displacement_witness must be "
                "SvSegmentationDisplacementWitness or None"
            )
        if type(self.source_pathology_codes) is not tuple or any(
            type(code) is not str for code in self.source_pathology_codes
        ):
            raise TypeError("source_pathology_codes must be a tuple of strings")
        if type(self.oracle_presentation_rule_ids) is not tuple or any(
            type(rule_id) is not str or not rule_id.strip()
            for rule_id in self.oracle_presentation_rule_ids
        ):
            raise TypeError(
                "oracle_presentation_rule_ids must be a tuple of non-empty strings"
            )
        if self.ctsf_equal is not None and type(self.ctsf_equal) is not bool:
            raise TypeError("ctsf_equal must be bool or None")
        if type(self.ctsf_residuals) is not tuple or any(
            type(residual) is not CTSFResidual for residual in self.ctsf_residuals
        ):
            raise TypeError("ctsf_residuals must be a tuple of CTSFResidual")
        if type(self.ctsf_elisions) is not tuple or any(
            type(elision) is not CTSFElisionWitness for elision in self.ctsf_elisions
        ):
            raise TypeError("ctsf_elisions must be a tuple of CTSFElisionWitness")
        canonical_address = _canonical_address(self.address)
        if canonical_address != self.address:
            raise ValueError(
                "SvDifferenceAttribution.address must use canonical structural "
                f"labels; got {self.address!r}, expected {canonical_address!r}"
            )

    def to_dict(self) -> dict[str, JsonValue]:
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
            "ctsf_edit_mass": self.ctsf_edit_mass,
            "cause": self.cause.value,
            "oracle_commensurability": (
                self.oracle_commensurability.value
                if self.oracle_commensurability is not None
                else None
            ),
            "candidate_rule_ids": list(self.candidate_rule_ids),
            "oracle_suspect_candidates": [
                candidate.to_dict() for candidate in self.oracle_suspect_candidates
            ],
            "base_source_oracle_candidate": (
                self.base_source_oracle_candidate.to_dict()
                if self.base_source_oracle_candidate is not None
                else None
            ),
            "base_source_oracle_duplicate_candidate": (
                self.base_source_oracle_duplicate_candidate.to_dict()
                if self.base_source_oracle_duplicate_candidate is not None
                else None
            ),
            "base_source_oracle_omission_candidate": (
                self.base_source_oracle_omission_candidate.to_dict()
                if self.base_source_oracle_omission_candidate is not None
                else None
            ),
            "segmentation_displacement_witness": (
                self.segmentation_displacement_witness.to_dict()
                if self.segmentation_displacement_witness is not None
                else None
            ),
            "source_pathology_codes": list(self.source_pathology_codes),
            "oracle_presentation_rule_ids": list(self.oracle_presentation_rule_ids),
            "ctsf_equal": self.ctsf_equal,
            "ctsf_residuals": [residual.to_dict() for residual in self.ctsf_residuals],
            "ctsf_elisions": [elision.to_dict() for elision in self.ctsf_elisions],
        }


def sv_base_source_oracle_duplicate_projection_rule(
    *,
    event_kind: str,
    attributions: tuple[SvDifferenceAttribution, ...],
) -> str | None:
    """Return the named projection rule for one fully witnessed duplicate event.

    The candidate remains evidence-only.  This helper is the explicit seam by
    which the benchmark may consume that evidence for a comparison score: the
    event must be a one-sided oracle unit and every attribution row must carry
    the typed duplicate candidate.  Callers still have to prove that *all*
    events in the enclosing section satisfy this predicate before neutralizing
    the section; a candidate cannot forgive a mixed section.
    """

    if event_kind.strip().lower() not in {"unit_missing_left", "empty_oracle_shell"}:
        return None
    if not attributions:
        return None
    if any(row.base_source_oracle_duplicate_candidate is None for row in attributions):
        return None
    return SV_BASE_SOURCE_ORACLE_DUPLICATE_PROJECTION_RULE_ID


_DIGIT_RE = compile_classifier_regex(
    r"\d",
    classifier_id="finland.sv_difference_attribution.DIGIT_RE",
    enable_prefilter=True,
)

_ORACLE_EFFECT_PATH_ALIASES = {
    "paragraph": "item",
    "subparagraph": "subitem",
}
_ORACLE_EFFECT_PATH_KINDS = frozenset(
    {"part", "chapter", "section", "subsection", "item", "subitem"}
)


def _canonical_address(value: str) -> str:
    """Canonicalize only structural path presentation in an evidence key."""
    return canonical_structural_address_text(value)


def _coerce_event(event: Mapping[str, object] | SemanticDiffEvent) -> SemanticDiffEvent:
    """Decode projection JSON once, then keep attribution typed."""

    if type(event) is SemanticDiffEvent:
        return event
    if isinstance(event, Mapping):
        # A few historical unit callers provide only the event kind and text.
        # Keep that projection-only compatibility explicit and unresolved; the
        # production semantic contract always supplies these fields.  The
        # placeholders never enter LegalAddress or replay state.
        payload = dict(event)
        payload.setdefault("semantic_path", ())
        payload.setdefault("match_basis", "unresolved")
        payload.setdefault("unit_kind", "unknown")
        return SemanticDiffEvent.from_mapping(payload)
    raise TypeError("Swedish attribution events must be typed semantic events or mappings")


def _cause_from_terminal(terminal_status: str) -> SvDifferenceCause | None:
    normalized = terminal_status.strip()
    if not normalized:
        return None
    # Terminal statuses are emitted by the typed FI→SV account.  The
    # comparison seam may also carry one of the two explicit mixed-history
    # projection statuses produced by ``bench.py``; those are not legal
    # terminal rows and therefore stay a closed, named compatibility map.
    mixed_projection_causes = {
        "MIXED_BLOCKED_SV_SOURCE_MISSING": SvDifferenceCause.SV_SOURCE_MISSING,
    }
    mixed_cause = mixed_projection_causes.get(normalized)
    if mixed_cause is not None:
        return mixed_cause
    try:
        terminal = FiSvEffectTerminalStatus(normalized)
    except ValueError:
        # Unknown or legacy status text is not evidence for a legal family.
        return None
    return {
        FiSvEffectTerminalStatus.UNSUPPORTED_OPERATION_FAMILY: (
            SvDifferenceCause.SV_OPERATION_UNSUPPORTED
        ),
        FiSvEffectTerminalStatus.TEMPORAL_BINDING_UNRESOLVED: (
            SvDifferenceCause.SV_TEMPORAL_PAIRING_GAP
        ),
        FiSvEffectTerminalStatus.BLOCKED_SV_SOURCE_MISSING: (
            SvDifferenceCause.SV_SOURCE_MISSING
        ),
        FiSvEffectTerminalStatus.SOURCE_EXPRESSION_CONTRADICTION: (
            SvDifferenceCause.SV_SOURCE_EXPRESSION_CONTRADICTION
        ),
        FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_MISSING: (
            SvDifferenceCause.SV_TARGET_BINDING_GAP
        ),
        FiSvEffectTerminalStatus.BLOCKED_TARGET_BINDING_AMBIGUOUS: (
            SvDifferenceCause.SV_TARGET_BINDING_GAP
        ),
        FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_MISSING: (
            SvDifferenceCause.SV_PAYLOAD_BINDING_GAP
        ),
        FiSvEffectTerminalStatus.BLOCKED_PAYLOAD_AMBIGUOUS: (
            SvDifferenceCause.SV_PAYLOAD_BINDING_GAP
        ),
    }.get(terminal)


def _cause_from_commensurability(
    commensurability_status: OracleCommensurabilityStatus | None,
) -> SvDifferenceCause | None:
    if commensurability_status is None:
        return None
    return {
        OracleCommensurabilityStatus.SV_ORACLE_OLDER: SvDifferenceCause.SV_ORACLE_OLDER,
        OracleCommensurabilityStatus.SV_ORACLE_NEWER: SvDifferenceCause.SV_ORACLE_NEWER,
        OracleCommensurabilityStatus.KEEPER_VERSION_SKEW: SvDifferenceCause.SV_KEEPER_CORRECTION,
        OracleCommensurabilityStatus.NO_COMMENSURATE_ORACLE: SvDifferenceCause.SV_ORACLE_NONCOMMENSURATE,
    }.get(commensurability_status)


def _has_effect_after_oracle_cutoff(evidence: SvDifferenceEvidence) -> bool:
    """Return whether an exact source-effect witness is future to the checkpoint.

    ``source_effect_witnesses`` are admitted only after the benchmark joins an
    ``EffectRef`` to the event's exact terminal target.  Comparing its typed
    effective date with the typed checkpoint date therefore explains this one
    event's oracle/replay residual without re-reading FI/SV prose or granting
    any replay authority.  Invalid/missing dates remain unresolved rather than
    being treated as a temporal match.
    """

    cutoff_text = evidence.oracle_cutoff_date.strip()
    if not cutoff_text or not evidence.source_effect_witnesses:
        return False
    try:
        cutoff = date.fromisoformat(cutoff_text)
    except ValueError:
        return False
    for effect in evidence.source_effect_witnesses:
        if effect.target_statute != evidence.work_id:
            continue
        effective_text = effect.source_instrument.effective.strip()
        if not effective_text:
            continue
        try:
            effective = date.fromisoformat(effective_text)
        except ValueError:
            continue
        if effective > cutoff:
            return True
    return False


def _has_payload_free_repeal_effect(evidence: SvDifferenceEvidence) -> bool:
    """Return whether the exact event has a typed FI repeal witness.

    Repeals are legal-state effects but carry no Swedish replacement payload.
    Their source-effect witness therefore survives outside the payload terminal
    account.  This helper consumes only that typed carrier; it never inspects
    rendered text or promotes the comparison witness into replay authority.
    """

    if evidence.operation_action_type.strip().lower() == "repeal":
        return True
    return any(
        effect.source_provision is not None
        and (
            effect.source_provision.rule_id
            == "fi.legal_operation.repeal_effect_declaration"
            or any(
                path_part.startswith(
                    (
                        "pure_repeal_",
                        "pure_subsec_repeal_",
                        "pure_item_repeal_",
                    )
                )
                for path_part in effect.source_provision.path
            )
        )
        for effect in evidence.source_effect_witnesses
    )


def _cause_from_source_pathology(
    codes: tuple[str, ...],
    *,
    event_kind: str = "",
    event_has_empty_text: bool = False,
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
    # A relabel wave blocked because the declared head slot has no typed INSERT
    # is a source-expression contradiction when the operation clause claims a
    # new subsection but the paired payload carries no owned body for it.  The
    # apply boundary has already withheld the mutation; classify the comparison
    # residual from that typed failure instead of calling it a generic timeline
    # export gap.  This remains evidence-only and never authorizes replay.
    if any(
        "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED:" in code
        and "VACATED_SOURCE_INSERT_MISSING_OR_AMBIGUOUS" in code
        for code in upper_codes
    ):
        return SvDifferenceCause.SV_SOURCE_EXPRESSION_CONTRADICTION
    has_timeline_authority_gap = any(
        "TIMELINE_EXPORT_AUTHORITY_UNRESOLVED" in code for code in upper_codes
    )
    if has_timeline_authority_gap:
        # This finding is emitted only after the typed FI operation failed to
        # prove an exact export target/payload/source.  It is a direct
        # legal-state accounting gap and therefore outranks a lower-level raw
        # FI/SV shape observation on the same event.
        return SvDifferenceCause.FI_TIMELINE_EXPORT_AUTHORITY_GAP
    has_scope_gap = any(
        "UNRESOLVED_DESCENDANT_SCOPE_CUE" in code
        or "SUBSECTION_TARGET_REBOUND" in code
        for code in upper_codes
    )
    structural_event = event_kind.startswith("unit_missing") or event_kind in {
        "facet_added",
        "facet_removed",
    }
    if not structural_event and has_scope_gap:
        return SvDifferenceCause.SV_TARGET_BINDING_GAP
    # A raw pair-shape witness may be accompanied by a typed source-model
    # reconciliation.  The latter proves that the ordinary FI structural
    # normalizer consumed the shape difference; it must not be charged as a
    # Swedish expression contradiction.  Continue through the remaining
    # event-family checks so an independently witnessed structural residual can
    # still receive its own cause.
    reconciled_pair_shape = any(
        "EXPRESSION_PAIR_STRUCTURE_RECONCILED" in code for code in upper_codes
    )
    proved_operation_structure_projection = any(
        code.startswith(
            "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION:PROVED"
        )
        for code in upper_codes
    )
    pair_shape_divergence = any(
        "EXPRESSION_PAIR_STRUCTURE_DIVERGENCE" in code
        or "EXPRESSION_BASE_STRUCTURE_DIVERGENCE" in code
        for code in upper_codes
    )
    if (
        pair_shape_divergence
        and reconciled_pair_shape
        and event_has_empty_text
        and event_kind in {
            "heading_text_changed",
            "intro_text_changed",
            "wording_text_changed",
        }
    ):
        # A reconciled FI/SV structural seam can still leave one side of a
        # same-labelled event without any text.  The semantic producer calls
        # this ``wording_text_changed`` because the labels align, but the empty
        # witness is structural evidence: charging it as an unresolved wording
        # defect hides a payload-shape residual.  This remains comparison-only
        # and never authorizes replay.
        return SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
    if pair_shape_divergence and not reconciled_pair_shape:
        if proved_operation_structure_projection and (
            event_kind.startswith("unit_missing")
            or event_kind in {"facet_added", "facet_removed"}
        ):
            # The typed elaboration projection proves that FI operation
            # structure and the paired body were reconciled at the source
            # seam.  A remaining structural comparison event is therefore a
            # source-shape residual, not evidence that the Swedish body
            # contradicted the FI operation.  Wording events deliberately do
            # not receive this classification.
            return SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
        if not proved_operation_structure_projection:
            return SvDifferenceCause.SV_SOURCE_EXPRESSION_CONTRADICTION
    has_shape = any(
        code.startswith("BASE_")
        or "DUPLICATE_" in code
        or "UNNUMBERED_" in code
        for code in upper_codes
    )
    has_positional_label = any(
        "SCAN.XML_INGEST_POSITIONAL_LABEL" in code for code in upper_codes
    )
    has_eid_divergence = any("LABEL_EID_DIVERGENCE" in code for code in upper_codes)
    # A source node may carry both an ingest label/eId witness and a later
    # source-normalization witness.  Charge missing-unit structure to the
    # shape repair that explains the lost/duplicated node; charge wording and
    # intro events to the source-surface witness.  This keeps one event's mass
    # from being silently double-counted or always assigned to whichever code
    # sorts first.
    if has_shape and event_kind.startswith("unit_missing"):
        return SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
    # SCAN.XML_INGEST_POSITIONAL_LABEL says that the XML projection had no
    # explicit label and the importer supplied a positional witness.  It is a
    # structural/source-shape fact, not a text typo.  Charging it as OCR made
    # thousands of missing-unit events look like Swedish spelling defects.
    if has_positional_label:
        if event_kind.startswith("unit_missing") or event_kind in {
            "facet_added",
            "facet_removed",
        }:
            return SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
        if event_kind in {"canonical_label_changed", "visible_label_changed"}:
            return SvDifferenceCause.SV_ADDRESS_PRESENTATION
        # A positional label does not explain a wording change.  Leave the
        # event for the exact-text/source-census lanes below.
        if not has_eid_divergence:
            return None
    if has_eid_divergence:
        # ``LABEL_EID_DIVERGENCE`` proves an identity/presentation mismatch in
        # the source projection.  It does not prove that a wording difference
        # is OCR or transcription damage; that requires an exact correction
        # witness on the source/corrigendum lane.  Keep structural events typed
        # while leaving wording events unresolved rather than overclaiming.
        if event_kind.startswith("unit_missing"):
            return SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
        if event_kind in {"canonical_label_changed", "visible_label_changed"}:
            return SvDifferenceCause.SV_ADDRESS_PRESENTATION
        return None
    if has_shape:
        return SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
    if has_scope_gap and any(
        "UNRESOLVED_DESCENDANT_SCOPE_CUE" in code for code in upper_codes
    ):
        return SvDifferenceCause.SV_TARGET_BINDING_GAP
    if any("SUBSECTION_TARGET_REBOUND" in code for code in upper_codes):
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


def _is_minimal_source_typo(account: SemanticEventAccount) -> bool:
    """Recognize a conservative one-character source-quality witness.

    A long wording span whose only indel edits are one substitution (or one
    insertion/deletion) and whose digit sequence is unchanged is a likely OCR or
    transcription defect. This remains comparison evidence; it never rewrites
    the source or authorizes replay. Short spans and numeric changes stay
    unclassified until a source-correction carrier proves them.
    """
    if min(len(account.left_text), len(account.right_text)) < 80:
        return False
    if _DIGIT_RE.findall(account.left_text) != _DIGIT_RE.findall(account.right_text):
        return False
    return account.raw_edit_mass <= 2


def _typed_path_from_address(address: LegalAddress) -> tuple[tuple[str, str], ...]:
    """Project a typed address to the comparison structural path.

    This is an evidence join only.  It deliberately rejects a compartmented
    address and ignores non-structural facet metadata; neither can prove that
    an oracle wording event belongs to the source effect.
    """

    if address.root is not None:
        return ()
    path: list[tuple[str, str]] = []
    for raw_kind, raw_label in address.path:
        kind = _ORACLE_EFFECT_PATH_ALIASES.get(raw_kind, raw_kind)
        if kind not in _ORACLE_EFFECT_PATH_KINDS:
            continue
        label = str(raw_label).strip()
        if not label:
            return ()
        canonical = _canonical_address(f"{kind}:{label}")
        canonical_kind, separator, canonical_label = canonical.partition(":")
        if not separator or canonical_kind not in _ORACLE_EFFECT_PATH_KINDS:
            return ()
        path.append((canonical_kind, canonical_label))
    return tuple(path)


def _typed_path_from_event(account: SemanticEventAccount) -> tuple[tuple[str, str], ...]:
    """Project one semantic event's typed path for an exact evidence join."""

    path: list[tuple[str, str]] = []
    for part in account.semantic_path.parts:
        kind = _ORACLE_EFFECT_PATH_ALIASES.get(part.kind, part.kind)
        if kind not in _ORACLE_EFFECT_PATH_KINDS:
            continue
        label = str(part.label).strip()
        if not label:
            return ()
        canonical = _canonical_address(f"{kind}:{label}")
        canonical_kind, separator, canonical_label = canonical.partition(":")
        if not separator or canonical_kind not in _ORACLE_EFFECT_PATH_KINDS:
            return ()
        path.append((canonical_kind, canonical_label))
    return tuple(path)


def _effect_matches_event_scope(
    effect: EffectRef,
    *,
    account: SemanticEventAccount,
    evidence_address: str,
) -> bool:
    """Require an exact typed source-effect/event scope before candidacy.

    Source effects may retain a part/chapter wrapper that the semantic event
    omits, so the comparison permits an exact section-relative suffix.  It
    never falls back to a bare section label: when both sides carry a part or
    chapter owner, those owners must agree.
    """

    target_path = _typed_path_from_address(effect.target_address) if effect.target_address else ()
    event_path = _typed_path_from_event(account)
    if not target_path or not event_path:
        return False
    if len(target_path) <= len(event_path) and event_path[: len(target_path)] == target_path:
        path_match = True
    else:
        section_index = next(
            (index for index, (kind, _label) in enumerate(target_path) if kind == "section"),
            None,
        )
        if section_index is None:
            return False
        target_suffix = target_path[section_index:]
        path_match = (
            len(target_suffix) <= len(event_path)
            and event_path[: len(target_suffix)] == target_suffix
        )
    if not path_match:
        return False

    canonical_scope = _canonical_address(evidence_address)
    scope_parts: list[tuple[str, str]] = []
    for token in canonical_scope.split("/"):
        kind, separator, label = token.partition(":")
        if separator and kind in {"part", "chapter", "section"} and label:
            scope_parts.append((kind, label))
    if not scope_parts:
        return False
    target_scope = tuple(
        (kind, label)
        for kind, label in target_path
        if kind in {"part", "chapter", "section"}
    )
    target_section = next(
        (label for kind, label in target_scope if kind == "section"), None
    )
    scope_section = next(
        (label for kind, label in scope_parts if kind == "section"), None
    )
    if target_section is None or target_section != scope_section:
        return False
    for owner_kind in ("part", "chapter"):
        target_owner = next(
            (label for kind, label in target_scope if kind == owner_kind), None
        )
        scope_owner = next(
            (label for kind, label in scope_parts if kind == owner_kind), None
        )
        if target_owner is not None and scope_owner is not None and target_owner != scope_owner:
            return False
    return True


def _classify_event(
    event: SemanticDiffEvent,
    *,
    evidence: SvDifferenceEvidence,
    account: SemanticEventAccount,
) -> SvDifferenceCause:
    commensurability_cause = _cause_from_commensurability(
        evidence.oracle_commensurability
    )
    if commensurability_cause is not None:
        return commensurability_cause
    # A paired-expression contradiction is the source-level proof that the
    # Finnish operation expression has no corresponding Swedish payload for
    # this exact section.  It owns the residual even when a lower comparison
    # layer (for example CTSF) also reports that it cannot represent the
    # resulting shape.  Otherwise the more generic CTSF residual hides the
    # phase-local source cause and makes a large table mismatch look like a
    # canonical-form limitation.
    if any(
        "EXPRESSION_PAIR_CONTRADICTION" in code.upper()
        for code in evidence.source_pathology_codes
    ):
        return SvDifferenceCause.SV_SOURCE_EXPRESSION_CONTRADICTION
    if _has_effect_after_oracle_cutoff(evidence):
        return SvDifferenceCause.SV_ORACLE_NEWER
    correction = evidence.source_correction_kind.strip().lower()
    if correction in {"keeper", "keeper_correction", "ocr", "transcription"}:
        return SvDifferenceCause.SV_SOURCE_OCR_OR_TRANSCRIPTION
    if correction in {"corrigendum", "official_corrigendum"}:
        return SvDifferenceCause.SV_OFFICIAL_CORRIGENDUM_MISSING
    if (
        evidence.base_source_oracle_duplicate_candidate is not None
        and event.kind.strip().lower()
        in {"unit_missing_left", "empty_oracle_shell"}
    ):
        # A typed base-source/effect join proves an oracle-only duplicate; it
        # does not authorize deleting either side or changing replay state.
        return SvDifferenceCause.SV_ORACLE_SUSPECT
    repeal_event_kind = event.kind.strip().lower()
    if _has_payload_free_repeal_effect(evidence) and (
        repeal_event_kind
        in {
            "unit_missing_left",
            "unit_missing_right",
            "empty_oracle_shell",
            "editorial_repeal_notice",
        }
        or (
            repeal_event_kind == "wording_text_changed"
            and not str(event.left_text or "").strip()
        )
    ):
        # The FI state has a typed repeal at this exact address, while the SV
        # comparison surface still exposes a shell or body.  This is a
        # presentation/comparison divergence, not an FI timeline gap and not
        # permission to synthesize a Swedish operation.
        return SvDifferenceCause.SV_TOMBSTONE_PRESENTATION
    terminal_cause = _cause_from_terminal(evidence.operation_terminal_status)
    if terminal_cause is not None:
        return terminal_cause
    if evidence.oracle_presentation_rule_ids:
        # The canonical Finlex comparison normalizer proved that the exact
        # event differs only by a named oracle-presentation rule.  This is an
        # evidence/projection cause, never a replay mutation or a source-text
        # correction.
        return SvDifferenceCause.SV_ORACLE_PRESENTATION
    if (
        evidence.base_source_oracle_omission_candidate is not None
        and event.kind.strip().lower() == "unit_missing_right"
        and evidence.operation_action_type.strip().lower() in {"renumber", "move"}
    ):
        # A typed relocation/renumber terminal plus an exact raw-SV base
        # witness explains why replay retains the unit while the selected
        # oracle omits it.  This remains a comparison candidate; no replay
        # state is changed and a mixed section is not neutralized here.
        return SvDifferenceCause.SV_ORACLE_SUSPECT
    if (
        evidence.segmentation_displacement_witness is not None
        and event.kind.strip().lower()
        in {"unit_missing_left", "unit_missing_right"}
    ):
        # The comparison seam has already joined this exact event to its
        # opposite-side counterpart by producer identity and exact normalized
        # wording.  This explains the event's structural residual without
        # forgiving any unmatched event or changing replay state.  Typed
        # terminal failures above remain the owning cause.
        return SvDifferenceCause.SV_SEGMENTATION_ONLY
    if evidence.ctsf_residuals:
        return SvDifferenceCause.SV_CTSF_UNSUPPORTED
    if evidence.ctsf_equal is True:
        return SvDifferenceCause.SV_SEGMENTATION_ONLY
    if evidence.exact_text_relayout:
        return SvDifferenceCause.SV_SEGMENTATION_ONLY
    kind = event.kind.strip().lower()
    pathology_cause = _cause_from_source_pathology(
        evidence.source_pathology_codes,
        event_kind=kind,
        event_has_empty_text=not account.left_text.strip()
        or not account.right_text.strip(),
    )
    if pathology_cause is not None:
        return pathology_cause
    if kind in {"editorial_repeal_notice", "empty_oracle_shell", "editorial_only"}:
        return SvDifferenceCause.SV_TOMBSTONE_PRESENTATION
    if kind in {"canonical_label_changed", "visible_label_changed"}:
        return SvDifferenceCause.SV_ADDRESS_PRESENTATION
    match_basis = event.match_basis.strip().lower()
    if match_basis in {"ordinal_fallback", "sequence_alignment", "content_anchor"}:
        if account.ctsf_equal:
            return SvDifferenceCause.SV_SEGMENTATION_ONLY
        if kind.startswith("unit_missing"):
            return SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
    if kind in {"heading_text_changed", "intro_text_changed", "wording_text_changed"}:
        if account.ctsf_equal:
            # Shared CTSF equality is a constructive comparison fact: after
            # grammar normalization the two text witnesses are equal.  It is
            # not a keeper/corrigendum lineage witness and therefore cannot be
            # called OCR.  Preserve it as a comparison-only segmentation/text
            # presentation residual.
            return SvDifferenceCause.SV_SEGMENTATION_ONLY
        diagnosis = event.oracle_diagnosis.casefold()
        if "replay_gap" in diagnosis:
            return SvDifferenceCause.FI_SHARED_CORE_GAP
        if evidence.base_source_oracle_candidate is not None:
            # The source-state witness is exact but remains a candidate: it
            # explains why the selected manifestation is suspect without
            # turning a source/oracle mismatch into replay authority.
            return SvDifferenceCause.SV_ORACLE_SUSPECT
    return SvDifferenceCause.UNCLASSIFIED


def _candidate_rule_ids(
    event: SemanticDiffEvent,
    *,
    evidence: SvDifferenceEvidence,
    account: SemanticEventAccount,
) -> tuple[str, ...]:
    """Return candidate rules that need an exact source witness to promote.

    Similarity is intentionally kept off the cause axis.  A candidate can
    guide a correction census, but it cannot classify the source or authorize
    a replay repair by itself.
    """

    kind = event.kind.strip().lower()
    # A positional-label ingest witness only says that the XML importer had
    # to supply a structural label; it does not explain a long-span wording
    # difference.  Keep that source fact visible while still registering a
    # conservative typo candidate when the exact-text witness meets the
    # minimal-edit gate.  Other source-pathology families remain excluded:
    # they need their owning correction/source census before a typo candidate
    # can even be proposed.
    source_pathology = frozenset(evidence.source_pathology_codes)
    # These are typed, successful source-seam proofs, not pathologies.  The
    # live bench carries them alongside the positional ingest witness; they
    # must not suppress a conservative text-only typo candidate.  Unresolved
    # projections and every actual recovery/contradiction code remain gated.
    candidate_safe_pathology = (
        source_pathology - _SV_SOURCE_TYPO_BENIGN_TYPED_CODES
    ) <= {
        "SCAN.XML_INGEST_POSITIONAL_LABEL"
    }
    if (
        kind in {"heading_text_changed", "intro_text_changed", "wording_text_changed"}
        and not evidence.source_correction_kind.strip()
        and candidate_safe_pathology
        and _is_minimal_source_typo(account)
    ):
        return (SV_SOURCE_TYPO_CANDIDATE_RULE_ID,)
    return ()


def _oracle_suspect_candidates(
    event: SemanticDiffEvent,
    *,
    evidence: SvDifferenceEvidence,
    account: SemanticEventAccount,
    cause: SvDifferenceCause,
) -> tuple[SvOracleSuspectCandidate, ...]:
    """Build comparison-only candidates from exact typed effect witnesses.

    The source effect and checkpoint are passed in by the benchmark's typed
    join.  Raw Swedish wording, edit distance, and a terminal string are not
    enough to enter this lane.  Ordinary wording candidates remain restricted
    to otherwise-unclassified events so known payload/target/source failures
    stay on their owning cause axis.  One structural exception is admitted:
    an exact, source-backed payload that replay applied while the oracle lacks
    the corresponding right-side unit is recorded as an oracle-omission
    candidate.  That candidate is still comparison evidence only; it neither
    changes the shape-divergence cause nor forgives the score.
    """

    event_kind = event.kind.strip().lower()
    exact_payload_omission = (
        cause is SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
        and event_kind == "unit_missing_right"
    )
    if cause is not SvDifferenceCause.UNCLASSIFIED and not exact_payload_omission:
        return ()
    if event_kind not in {
        "heading_text_changed",
        "intro_text_changed",
        "wording_text_changed",
        "unit_missing_right",
    }:
        return ()
    if account.raw_edit_mass <= 0:
        return ()
    if evidence.oracle_commensurability is not OracleCommensurabilityStatus.EXACT_COMMENSURATE:
        return ()
    if evidence.operation_terminal_status.strip() != "APPLIED_WITH_EXACT_SV_PAYLOAD":
        return ()
    if not evidence.oracle_cutoff_date.strip() or not evidence.oracle_checkpoint_proof_id.strip():
        return ()
    candidates: list[SvOracleSuspectCandidate] = []
    terminal_source_ids = frozenset(
        source_id.strip()
        for source_id in evidence.sv_source_manifestation_id.split("|")
        if source_id.strip()
    )
    if not terminal_source_ids:
        return ()
    for effect in evidence.source_effect_witnesses:
        source_provision = effect.source_provision
        target_address = effect.target_address
        if target_address is None or source_provision is None:
            continue
        if not _effect_matches_event_scope(
            effect,
            account=account,
            evidence_address=evidence.address,
        ):
            continue
        source_manifestation_id = effect.source_instrument.instrument_id.strip()
        source_effective = effect.source_instrument.effective.strip()
        if (
            effect.target_statute != evidence.work_id
            or not source_manifestation_id
            or not source_effective
            or (
                terminal_source_ids
                and source_manifestation_id not in terminal_source_ids
            )
        ):
            continue
        try:
            if date.fromisoformat(source_effective) > date.fromisoformat(
                evidence.oracle_cutoff_date.strip()
            ):
                continue
        except ValueError:
            # An invalid source date is a separate source residual.  It is not
            # evidence for an oracle-suspect candidate.
            continue
        candidates.append(
            SvOracleSuspectCandidate(
                effect_id=effect.effect_id,
                source_manifestation_id=source_manifestation_id,
                target_address=target_address,
                source_effective=source_effective,
                oracle_cutoff_date=evidence.oracle_cutoff_date.strip(),
                source_provision_witness_id=source_provision.witness_id(),
                checkpoint_proof_id=evidence.oracle_checkpoint_proof_id.strip(),
            )
        )
    return tuple(sorted(candidates, key=lambda candidate: candidate.effect_id))


def attribute_sv_difference_events(
    *,
    evidence: SvDifferenceEvidence,
    events: Iterable[Mapping[str, object] | SemanticDiffEvent],
    state_coordinate: str = "",
) -> tuple[SvDifferenceAttribution, ...]:
    """Build one typed attribution row per semantic diff event.

    ``raw_edit_mass`` and the legacy-named ``cnf_edit_mass``/``ctsf_edit_mass``
    use indel distance over the event's
    two text witnesses.  Missing-side events therefore charge the full witness
    text, while equal-after-CNF events preserve their raw mass and report a
    zero CNF residual.  Empty event streams produce no hidden synthetic rows;
    callers must emit an explicit structural residual when no event witness
    exists.
    """

    rows: list[SvDifferenceAttribution] = []
    coordinate = state_coordinate.strip() or evidence.observed_sv_comparison_state or "unknown"
    for raw_event in events:
        event = _coerce_event(raw_event)
        account = FinlexSemanticEventAccount.from_event(event)
        cause = _classify_event(
            event,
            evidence=evidence,
            account=account,
        )
        oracle_suspect_candidates = _oracle_suspect_candidates(
            event,
            evidence=evidence,
            account=account,
            cause=cause,
        )
        base_source_candidates = (
            (evidence.base_source_oracle_candidate,)
            if evidence.base_source_oracle_candidate is not None
            and cause is SvDifferenceCause.SV_ORACLE_SUSPECT
            else ()
        )
        base_source_duplicate_candidates = (
            (evidence.base_source_oracle_duplicate_candidate,)
            if evidence.base_source_oracle_duplicate_candidate is not None
            and event.kind.strip().lower()
            in {"unit_missing_left", "empty_oracle_shell"}
            else ()
        )
        base_source_omission_candidates = (
            (evidence.base_source_oracle_omission_candidate,)
            if evidence.base_source_oracle_omission_candidate is not None
            and event.kind.strip().lower() == "unit_missing_right"
            else ()
        )
        candidate_rule_ids = tuple(
            sorted(
                {
                    *_candidate_rule_ids(
                        event,
                        evidence=evidence,
                        account=account,
                    ),
                    *(candidate.rule_id for candidate in oracle_suspect_candidates),
                    *(candidate.rule_id for candidate in base_source_candidates),
                    *(
                        candidate.rule_id
                        for candidate in base_source_duplicate_candidates
                    ),
                    *(
                        candidate.rule_id
                        for candidate in base_source_omission_candidates
                    ),
                }
            )
        )
        rows.append(
            SvDifferenceAttribution(
                work_id=evidence.work_id,
                state_coordinate=coordinate,
                address=evidence.address,
                event_kind=event.kind or "unknown",
                fi_effect_occurrence_id=evidence.fi_effect_occurrence_id,
                sv_source_manifestation_id=evidence.sv_source_manifestation_id,
                operation_terminal_status=evidence.operation_terminal_status,
                temporal_pairing_status=evidence.temporal_pairing_status,
                observed_sv_comparison_state=evidence.observed_sv_comparison_state,
                raw_edit_mass=account.raw_edit_mass,
                cnf_edit_mass=account.ctsf_edit_mass,
                cause=cause,
                source_pathology_codes=evidence.source_pathology_codes,
                oracle_presentation_rule_ids=evidence.oracle_presentation_rule_ids,
                ctsf_equal=evidence.ctsf_equal,
                ctsf_residuals=evidence.ctsf_residuals,
                ctsf_elisions=evidence.ctsf_elisions,
                oracle_commensurability=evidence.oracle_commensurability,
                candidate_rule_ids=candidate_rule_ids,
                oracle_suspect_candidates=oracle_suspect_candidates,
                base_source_oracle_candidate=(
                    base_source_candidates[0] if base_source_candidates else None
                ),
                base_source_oracle_duplicate_candidate=(
                    base_source_duplicate_candidates[0]
                    if base_source_duplicate_candidates
                    else None
                ),
                base_source_oracle_omission_candidate=(
                    base_source_omission_candidates[0]
                    if base_source_omission_candidates
                    else None
                ),
                segmentation_displacement_witness=(
                    evidence.segmentation_displacement_witness
                ),
            )
        )
    return tuple(rows)


__all__ = [
    "SV_DIFFERENCE_ATTRIBUTION_RULE_ID",
    "SV_SOURCE_TYPO_CANDIDATE_RULE_ID",
    "SV_ORACLE_PRESENTATION_RULE_ID",
    "SV_ORACLE_SUSPECT_CANDIDATE_RULE_ID",
    "SV_BASE_SOURCE_ORACLE_CANDIDATE_RULE_ID",
    "SV_BASE_SOURCE_ORACLE_DUPLICATE_CANDIDATE_RULE_ID",
    "SV_BASE_SOURCE_ORACLE_DUPLICATE_PROJECTION_RULE_ID",
    "SV_BASE_SOURCE_ORACLE_OMISSION_CANDIDATE_RULE_ID",
    "SV_EFFECT_AFTER_ORACLE_CUTOFF_RULE_ID",
    "SV_SPARSE_EVENT_MAPPING_RULE_ID",
    "SvDifferenceCause",
    "SvDifferenceEvidence",
    "SvDifferenceAttribution",
    "SvOracleSuspectCandidate",
    "SvBaseSourceOracleCandidate",
    "SvBaseSourceOracleDuplicateCandidate",
    "SvBaseSourceOracleOmissionCandidate",
    "SvSegmentationDisplacementWitness",
    "attribute_sv_difference_events",
    "sv_base_source_oracle_duplicate_projection_rule",
]
