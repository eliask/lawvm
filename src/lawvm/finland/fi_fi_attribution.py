"""Typed, evidence-only FI–FI structural comparison ledger.

This module is the first accounting waist for the FI–FI divergence plan.  It
consumes the live typed structural comparison produced by
``lawvm.tools.structural_review`` and emits one statute row plus one row for
every semantic diff event.  It deliberately does not infer a replay operation,
alter either side, or promote an attribution into execution authority.

The JSON projection is re-derivable from the typed rows. Evidence that has no
stronger source/oracle/temporal owner is routed to the named
``SOURCE_FOOTING_GAP`` residual with its blocking proof list; explicit
``UNCLASSIFIED`` rows remain fail-closed for malformed/manual carriers.
"""

import argparse
import csv
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from enum import StrEnum
import hashlib
import json
import multiprocessing as mp
from pathlib import Path
import re
from typing import Any, Literal, cast
from collections.abc import Iterable, Mapping, Sequence

from rapidfuzz.distance import Indel

from lawvm.core.ctsf import (
    CTSFElisionWitness,
    CTSFNode,
    CTSFResidual,
    collect_elisions,
    ctsf_normalize_wording,
    to_ctsf,
)
from lawvm.core.agreement_residual import AgreementResidualFamily
from lawvm.core.ctsf_residual_report import CTSFResidualReport, residual_set_report
from lawvm.core.ctsf_state_index import StateIndex, StateIndexResidual
from lawvm.core.ir import IRNode, LegalOperation
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.provenance import MigrationEvent, SourceAnchor
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_event_account import (
    SemanticEventAccount,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.table_model import TableBody, TableRow
from lawvm.core.timeline_results import TombstoneRecord
from lawvm.core.timeline_selection import VersionSelectionAmbiguityError
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.ctsf_fi_rules import FI_CTSF_WORDING_ELISIONS, FinlexSemanticEventAccount, fi_printed_ordinal_wording
from lawvm.finland.fi_fi_checkpoints import (
    FiFiCheckpointCapture,
    FiFiCheckpointResidual,
    FiFiFirstTransitionCheckpointCollector,
    FiFiOracleCheckpointRoots,
    FiFiTransitionAccountRoots,
)
from lawvm.finland.oracle_comparison import strip_promulgation_closure_tail
from lawvm.finland.process_acquisition import FiSourceWitnessProjection
from lawvm.finland.ops import LawLevelTextPatchApplyObservation
from lawvm.finland.no_write_observation import (
    FI_NORMAL_NO_WRITE_OBSERVATION_KIND,
    FiNormalNoWriteObservation,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiPromotionApplyOccurrence,
    FiPromotionApplyTerminalStatus,
)
from lawvm.replay_adjudication import (
    OracleCommensurability,
    OracleCommensurabilityStatus,
)
from lawvm.semantic.model import (
    SemanticDiffEvent,
    SemanticPath,
    SemanticStructureNode,
    is_semantic_facet_kind,
)
from lawvm.finland.structural_section_comparison import StructuralSectionComparison

FI_FI_ATTRIBUTION_RULE_ID = "fi.fi.difference_attribution.v1"
FI_FI_EXPORT_VERSION = "fi-fi-ledger-v1"
FI_SOURCE_FOOTING_GAP_RULE_ID = "fi.fi.source_footing_gap.v1"
FI_SOURCE_FURNITURE_RULE_ID = "fi.source_furniture.promulgation_closure.v1"
FI_TABLE_PROJECTION_RULE_ID = "fi.table_projection.comparison.v1"
FI_TABLE_ANCHOR_INTRO_ELISION_RULE_ID = "fi.table_projection.anchor_intro_elision.v1"
FI_TABLE_SELECTOR_RULE_ID = "fi.fi.table_selector.v1"
FI_TABLE_ROW_CELL_MATCH_RULE_ID = "fi.fi.table_row_cell_match.v1"
FI_TABLE_ROW_CELL_RESIDUAL_RULE_ID = "fi.fi.table_row_cell_residual.v1"
FI_EVENT_CTSF_EQUALITY_RULE_ID = "fi.fi.event_ctsf_equality.v1"
FI_TEMPORAL_CHECKPOINT_RULE_ID = "fi.fi.temporal_checkpoint_noncommensurate.v1"
FI_REPEAL_TOMBSTONE_RULE_ID = "fi.fi.repeal_tombstone_account.v1"
FI_EXACT_TEXT_PATCH_RULE_ID = "fi.fi.exact_text_patch_account.v1"
FI_PARAMETER_UPDATE_RULE_ID = "fi.fi.parameter_update_account.v1"
FI_PARAMETER_SOURCE_JOIN_RULE_ID = "fi.fi.parameter_source_join.v1"
FI_FIRST_DIVERGENT_TRANSITION_RULE_ID = "fi.fi.first_divergent_transition.v1"
FI_FIRST_TRANSITION_CAPTURE_RULE_ID = "fi.fi.first_divergent_transition_capture.v1"
FI_IDEMPOTENT_REPEAT_RULE_ID = "fi.fi.idempotent_repeat.v1"
FI_TEXT_PATCH_MATCH_RULE_ID = "fi.fi.text_patch_match.v1"


def _wire_mapping(value: object, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if type(encoded) is not dict:
        raise TypeError(f"{path} must encode to a mapping")
    return encoded
FI_RECEIPT_SOURCE_ANCHOR_JOIN_RULE_ID = "fi.fi.receipt_source_anchor_join.v1"
FI_SOURCE_TEXT_QUALITY_RULE_ID = "fi.fi.source_text_quality_candidate.v1"
FI_ALIGNMENT_ORDINAL_RULE_ID = "fi.fi.alignment_ordinal_residual.v1"
FI_VERSION_SELECTION_RESIDUAL_RULE_ID = "fi.fi.version_selection_precedence_unproved.v1"
FI_PARENT_COMPOSITION_RESIDUAL_RULE_ID = "fi.fi.parent_composition_receiving_refused.v1"
FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_REFUSED_RULE_ID = (
    "fi.fi.transparent_direct_section_family_assembly_refused.v1"
)
FI_TRANSPARENT_DIRECT_SECTION_FAMILY_OUTSIDE_FRAGMENT_RULE_ID = (
    "fi.fi.transparent_direct_section_family_outside_fragment.v1"
)
FI_TRANSPARENT_DIRECT_SECTION_FAMILY_CHECK_VIOLATION_RULE_ID = (
    "fi.fi.transparent_direct_section_family_check_violation.v1"
)
# ``WriteReceipt`` permits the explicit root path ``()`` when an immutable
# tree replacement is the only observable footprint (for example a relabel
# whose sibling identity keys are ambiguous).  It is still a typed footprint,
# not a LegalAddress target.  Keep it visible in the evidence carrier rather
# than rejecting the whole statute comparison or manufacturing a child path.
FI_FI_ROOT_FOOTPRINT_RULE_ID = "fi.fi.operation_occurrence.root_footprint.v1"

_NEGATION_SALIENCE_RE = compile_classifier_regex(
    r"\b(?:ei|eikä|ainoastaan|vain|kielletty|kielletään|ilman)\b",
    classifier_id="fi.fi.salience.negation_prefilter",
)
_QUANTITY_SALIENCE_RE = compile_classifier_regex(
    r"\b\d{1,9}\b",
    classifier_id="fi.fi.salience.quantity_prefilter",
)
_DATE_SALIENCE_RE = compile_classifier_regex(
    r"\b\d{1,2}\.\d{1,2}\.\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b",
    classifier_id="fi.fi.salience.date_prefilter",
)
_MODALITY_SALIENCE_RE = compile_classifier_regex(
    r"\b(?:saa|on oikeus|tulee|on velvollinen|voidaan|on noudatettava)\b",
    flags=re.IGNORECASE,
    classifier_id="fi.fi.salience.modality_prefilter",
)
_SOURCE_TEXT_TOKEN_RE = compile_classifier_regex(
    r"\b[^\W\d_][\w]*\b",
    classifier_id="fi.fi.source_text_quality.token_prefilter",
)
_SOURCE_TEXT_PROTECTED_TOKENS = frozenset(
    {
        "ainoastaan",
        "eikä",
        "ei",
        "ilman",
        "kielletty",
        "kielletään",
        "on",
        "saa",
        "tulee",
        "vain",
        "voidaan",
    }
)


class FiFiCause(StrEnum):
    """Closed, comparison-only FI–FI attribution vocabulary."""

    AGREEMENT = "AGREEMENT"
    REPRESENTATION_ONLY = "REPRESENTATION_ONLY"
    ORACLE_EDITORIAL_PATHOLOGY = "ORACLE_EDITORIAL_PATHOLOGY"
    SOURCE_FOOTING_GAP = "SOURCE_FOOTING_GAP"
    TEMPORAL_MISMATCH = "TEMPORAL_MISMATCH"
    STATE_INDEX = "STATE_INDEX"
    CNF_UNSUPPORTED = "CNF_UNSUPPORTED"
    REPLAY_BUG = "REPLAY_BUG"
    UNCLASSIFIED = "UNCLASSIFIED"


class FiFiEvidenceReason(StrEnum):
    """Evidence-plane reason for the current descriptive disposition."""

    STATE_INDEX_RESIDUAL = "state_index_residual"
    EXACT_TEXT_RELAYOUT = "exact_text_relayout"
    SEGMENTATION_DISPLACEMENT = "segmentation_displacement"
    AMBIGUOUS_ORACLE_MATCH = "ambiguous_oracle_match"
    CTSF_UNSUPPORTED = "ctsf_unsupported"
    CTSF_EQUAL = "ctsf_equal"
    EDITORIAL_REPEAL_NOTICE = "editorial_repeal_notice"
    ORACLE_DIAGNOSIS_UNPROMOTED = "oracle_diagnosis_unpromoted"
    SOURCE_FURNITURE_CANDIDATE = "source_furniture_candidate"
    TABLE_PROJECTION_CANDIDATE = "table_projection_candidate"
    EVENT_CTSF_EQUAL = "event_ctsf_equal"
    SOURCE_TEXT_QUALITY_CANDIDATE = "source_text_quality_candidate"
    TABLE_ROW_CELL_UNPROVED = "table_row_cell_unproved"
    TEMPORAL_CHECKPOINT_NONCOMMENSURATE = "temporal_checkpoint_noncommensurate"
    ALIGNMENT_ORDINAL_UNPROVED = "alignment_ordinal_unproved"
    STRUCTURAL_OCCUPANCY_UNJOINED = "structural_occupancy_unjoined"
    TEXT_SOURCE_JOIN_UNPROVED = "text_source_join_unproved"
    TYPED_EVENT_CAUSE_UNJOINED = "typed_event_cause_unjoined"


_CAUSE_TO_FAMILY: dict[FiFiCause, AgreementResidualFamily] = {
    FiFiCause.AGREEMENT: "agreement",
    FiFiCause.REPRESENTATION_ONLY: "topology_granularity_mismatch",
    FiFiCause.ORACLE_EDITORIAL_PATHOLOGY: "oracle_editorial_pathology",
    FiFiCause.SOURCE_FOOTING_GAP: "source_footing_gap",
    FiFiCause.TEMPORAL_MISMATCH: "temporal_mismatch",
    FiFiCause.STATE_INDEX: "temporal_mismatch",
    FiFiCause.CNF_UNSUPPORTED: "accepted_non_executable_frontier",
    FiFiCause.REPLAY_BUG: "replay_bug",
    FiFiCause.UNCLASSIFIED: "unknown",
}


class FiFiStatuteStatus(StrEnum):
    AGREEMENT = "AGREEMENT"
    DIVERGENCE = "DIVERGENCE"
    ORACLE_CONTENT_ABSENT = "ORACLE_CONTENT_ABSENT"
    NO_COMPARABLE_SECTIONS = "NO_COMPARABLE_SECTIONS"
    ERROR = "ERROR"


@dataclass(frozen=True, slots=True)
class FiFiStateCoordinate:
    """The state-selection witness carried into a FI–FI row."""

    mode: str
    selector_mode: str
    as_of: str = ""
    oracle_cutoff: str = ""
    oracle_version_amendment_id: str = ""
    oracle_version_tag: str = ""
    source_bundle_version_id: str = ""
    prior_history_status: str = ""
    oracle_manifestation_id: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "mode": self.mode,
            "selector_mode": self.selector_mode,
            "as_of": self.as_of,
            "oracle_cutoff": self.oracle_cutoff,
            "oracle_version_amendment_id": self.oracle_version_amendment_id,
            "oracle_version_tag": self.oracle_version_tag,
            "source_bundle_version_id": self.source_bundle_version_id,
            "prior_history_status": self.prior_history_status,
            "oracle_manifestation_id": self.oracle_manifestation_id,
        }


@dataclass(frozen=True, slots=True)
class FiFiStatuteResidual:
    """Typed statute-level residual when comparison cannot start.

    A blocking amendment-selection pathology is not a Python comparison error
    and must not be flattened into ``FiFiStatuteStatus.ERROR``.  The residual
    carries the bounded source witness and remains comparison/evidence-plane
    data; it never supplies a replay operation or authority.
    """

    rule_id: str
    family: str
    phase: str
    source_statute: str
    reason: str
    source_snippet: str = ""
    blocking: bool = True
    safe_default: str = "preserve_residual_without_replay_mutation"

    def __post_init__(self) -> None:
        for field_name in ("rule_id", "family", "phase", "source_statute", "reason"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"FI-FI statute residual {field_name} is required")
        if type(self.source_snippet) is not str or len(self.source_snippet) > 400:
            raise ValueError("FI-FI statute residual source snippet must be bounded text")
        if type(self.blocking) is not bool:
            raise TypeError("FI-FI statute residual blocking must be bool")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "family": self.family,
                "phase": self.phase,
                "source_statute": self.source_statute,
                "reason": self.reason,
                "source_snippet": self.source_snippet,
                "blocking": self.blocking,
                "safe_default": self.safe_default,
                "replay_authorized": False,
            },
            path="FiFiStatuteResidual",
        )


@dataclass(frozen=True, slots=True)
class FiFiRepealWitness:
    """Evidence-only D5 account for a repeal or editorial repeal notice.

    A repeal operation, landed receipt, and materialized tombstone are kept as
    separate typed joins.  Missing links remain visible; this carrier never
    infers a repeal from Finlex display text and never authorizes a mutation.
    """

    rule_id: str
    operation_occurrence_id: str
    target_paths: tuple[tuple[tuple[str, str], ...], ...]
    removed_paths: tuple[tuple[tuple[str, str], ...], ...] = ()
    placeholder_created_paths: tuple[tuple[tuple[str, str], ...], ...] = ()
    tombstone_addresses: tuple[str, ...] = ()
    repeat_status: Literal["proved", "unproved", "not_observed"] = "not_observed"
    mutation_footprint_status: Literal["proved", "unproved", "not_observed"] = "not_observed"
    missing_proofs: tuple[str, ...] = ()
    safe_default: str = "preserve_residual_without_replay_mutation"

    def __post_init__(self) -> None:
        if self.rule_id != FI_REPEAL_TOMBSTONE_RULE_ID:
            raise ValueError("unexpected FI repeal/tombstone witness rule")
        if type(self.operation_occurrence_id) is not str:
            raise TypeError("repeal operation occurrence id must be text")
        if not self.target_paths:
            raise ValueError("repeal witness requires typed target paths")
        if self.repeat_status not in {"proved", "unproved", "not_observed"}:
            raise ValueError("unsupported repeal repeat status")
        if self.mutation_footprint_status not in {"proved", "unproved", "not_observed"}:
            raise ValueError("unsupported repeal mutation-footprint status")
        if any(type(item) is not str or not item.strip() for item in self.tombstone_addresses):
            raise TypeError("repeal tombstone addresses must be non-empty strings")
        if any(type(item) is not str or not item.strip() for item in self.missing_proofs):
            raise TypeError("repeal missing proofs must be non-empty strings")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "operation_occurrence_id": self.operation_occurrence_id,
                "target_paths": [list(path) for path in self.target_paths],
                "removed_paths": [list(path) for path in self.removed_paths],
                "placeholder_created_paths": [list(path) for path in self.placeholder_created_paths],
                "tombstone_addresses": list(self.tombstone_addresses),
                "repeat_status": self.repeat_status,
                "mutation_footprint_status": self.mutation_footprint_status,
                "missing_proofs": list(self.missing_proofs),
                "safe_default": self.safe_default,
                "replay_authorized": False,
            },
            path="FiFiRepealWitness",
        )


@dataclass(frozen=True, slots=True)
class FiFiIdempotentRepeatProof:
    """Typed proof that a repeated repeal produced an exact no-write state.

    This carrier is intentionally narrower than a generic no-op claim: both
    executions must bind the same FI operation occurrence and the immutable
    state root must remain unchanged.  It is evidence only and cannot turn a
    repeat into an executable mutation.
    """

    rule_id: str
    operation_occurrence_id: str
    target_path: tuple[tuple[str, str], ...]
    before_state_root: str
    after_state_root: str
    repeat_operation_id: str
    noop_code: str
    no_write_observed: bool = True

    def __post_init__(self) -> None:
        if self.rule_id != FI_IDEMPOTENT_REPEAT_RULE_ID:
            raise ValueError("unexpected FI idempotent-repeat proof rule")
        for field_name in (
            "operation_occurrence_id",
            "repeat_operation_id",
            "noop_code",
            "before_state_root",
            "after_state_root",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"idempotent-repeat {field_name} is required")
        if type(self.target_path) is not tuple or not self.target_path:
            raise TypeError("idempotent-repeat target_path must be non-empty")
        if any(
            type(step) is not tuple
            or len(step) != 2
            or type(step[0]) is not str
            or not step[0]
            or type(step[1]) is not str
            for step in self.target_path
        ):
            raise TypeError("idempotent-repeat target_path must be typed")
        if type(self.no_write_observed) is not bool or not self.no_write_observed:
            raise ValueError("idempotent-repeat proof requires no_write_observed=True")
        if self.before_state_root != self.after_state_root:
            raise ValueError("idempotent-repeat proof requires unchanged state root")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "operation_occurrence_id": self.operation_occurrence_id,
                "target_path": list(self.target_path),
                "before_state_root": self.before_state_root,
                "after_state_root": self.after_state_root,
                "repeat_operation_id": self.repeat_operation_id,
                "noop_code": self.noop_code,
                "no_write_observed": self.no_write_observed,
                "replay_authorized": False,
            },
            path="FiFiIdempotentRepeatProof",
        )


@dataclass(frozen=True, slots=True)
class FiFiTextPatchMatchProof:
    """Typed selector cardinality and footprint proof for D6."""

    rule_id: str
    operation_occurrence_id: str
    match_count: int
    expected_match_count: int
    matched_paths: tuple[tuple[tuple[str, str], ...], ...]
    preimage_hashes: tuple[tuple[str, str], ...]
    postimage_hashes: tuple[tuple[str, str], ...]
    source_anchor_present: bool

    def __post_init__(self) -> None:
        if self.rule_id != FI_TEXT_PATCH_MATCH_RULE_ID:
            raise ValueError("unexpected FI text-patch match proof rule")
        if type(self.operation_occurrence_id) is not str or not self.operation_occurrence_id:
            raise ValueError("text-patch match proof operation occurrence is required")
        for field_name in ("match_count", "expected_match_count"):
            value = getattr(self, field_name)
            if type(value) is not int or value < 0:
                raise ValueError(f"text-patch match proof {field_name} must be non-negative")
        if type(self.matched_paths) is not tuple or any(
            type(path) is not tuple
            or any(
                type(step) is not tuple
                or len(step) != 2
                or type(step[0]) is not str
                or type(step[1]) is not str
                for step in path
            )
            for path in self.matched_paths
        ):
            raise TypeError("text-patch match proof paths must be typed")
        for field_name in ("preimage_hashes", "postimage_hashes"):
            values = getattr(self, field_name)
            if type(values) is not tuple or any(
                type(pair) is not tuple
                or len(pair) != 2
                or type(pair[0]) is not str
                or type(pair[1]) is not str
                for pair in values
            ):
                raise TypeError(f"text-patch match proof {field_name} must be string pairs")
        if type(self.source_anchor_present) is not bool:
            raise TypeError("text-patch match proof source anchor must be bool")
        if self.match_count != self.expected_match_count:
            raise ValueError("proved text-patch match proof requires exact cardinality")
        if not self.matched_paths or not self.preimage_hashes or not self.postimage_hashes:
            raise ValueError("proved text-patch match proof requires mutation footprint")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "operation_occurrence_id": self.operation_occurrence_id,
                "match_count": self.match_count,
                "expected_match_count": self.expected_match_count,
                "matched_paths": [list(path) for path in self.matched_paths],
                "preimage_hashes": [list(pair) for pair in self.preimage_hashes],
                "postimage_hashes": [list(pair) for pair in self.postimage_hashes],
                "source_anchor_present": self.source_anchor_present,
                "replay_authorized": False,
            },
            path="FiFiTextPatchMatchProof",
        )


@dataclass(frozen=True, slots=True)
class FiFiFirstTransitionWitness:
    """Proof that one typed transition is the first replay/oracle mismatch."""

    rule_id: str
    transition_id: str
    source_statute: str
    sequence: int
    operation_occurrence_id: str
    event_ids: tuple[str, ...]
    replay_before_state_root: str
    oracle_before_state_root: str
    replay_after_state_root: str
    oracle_after_state_root: str

    def __post_init__(self) -> None:
        if self.rule_id != FI_FIRST_DIVERGENT_TRANSITION_RULE_ID:
            raise ValueError("unexpected FI first-transition proof rule")
        for field_name in (
            "transition_id",
            "source_statute",
            "operation_occurrence_id",
            "replay_before_state_root",
            "oracle_before_state_root",
            "replay_after_state_root",
            "oracle_after_state_root",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"first-transition {field_name} is required")
        if type(self.sequence) is not int or self.sequence < 0:
            raise ValueError("first-transition sequence must be non-negative")
        if type(self.event_ids) is not tuple or not self.event_ids or any(
            type(event_id) is not str or not event_id.strip() for event_id in self.event_ids
        ):
            raise ValueError("first-transition proof requires event ids")
        if self.replay_before_state_root != self.oracle_before_state_root:
            raise ValueError("first-transition proof requires equal pre-state roots")
        if self.replay_after_state_root == self.oracle_after_state_root:
            raise ValueError("first-transition proof requires divergent post-state roots")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "transition_id": self.transition_id,
                "source_statute": self.source_statute,
                "sequence": self.sequence,
                "operation_occurrence_id": self.operation_occurrence_id,
                "event_ids": list(self.event_ids),
                "replay_before_state_root": self.replay_before_state_root,
                "oracle_before_state_root": self.oracle_before_state_root,
                "replay_after_state_root": self.replay_after_state_root,
                "oracle_after_state_root": self.oracle_after_state_root,
                "replay_authorized": False,
            },
            path="FiFiFirstTransitionWitness",
        )


@dataclass(frozen=True, slots=True)
class FiFiFirstTransitionCapture:
    """Raw typed before/after capture awaiting first-transition validation.

    A capture is produced by a replay/oracle checkpoint runner, not by the
    comparison renderer.  It carries both sides' state roots at one operation
    boundary.  Calling :meth:`prove` is the explicit proof boundary: it accepts
    only equal pre-state roots and divergent post-state roots and then returns
    the existing evidence-only ``FiFiFirstTransitionWitness``.  No latest-state
    similarity or checkpoint ordinal can be promoted through this carrier.
    """

    rule_id: str
    transition_id: str
    source_statute: str
    sequence: int
    operation_occurrence_id: str
    event_ids: tuple[str, ...]
    replay_before_state_root: str
    oracle_before_state_root: str
    replay_after_state_root: str
    oracle_after_state_root: str

    def __post_init__(self) -> None:
        if self.rule_id != FI_FIRST_TRANSITION_CAPTURE_RULE_ID:
            raise ValueError("unexpected FI first-transition capture rule")
        for field_name in (
            "transition_id",
            "source_statute",
            "operation_occurrence_id",
            "replay_before_state_root",
            "oracle_before_state_root",
            "replay_after_state_root",
            "oracle_after_state_root",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"first-transition capture {field_name} is required")
        if type(self.sequence) is not int or self.sequence < 0:
            raise ValueError("first-transition capture sequence must be non-negative")
        if type(self.event_ids) is not tuple or not self.event_ids or any(
            type(event_id) is not str or not event_id.strip()
            for event_id in self.event_ids
        ):
            raise ValueError("first-transition capture requires event ids")

    def prove(self) -> FiFiFirstTransitionWitness:
        """Validate the capture and cross the explicit D9 proof boundary."""

        return FiFiFirstTransitionWitness(
            rule_id=FI_FIRST_DIVERGENT_TRANSITION_RULE_ID,
            transition_id=self.transition_id,
            source_statute=self.source_statute,
            sequence=self.sequence,
            operation_occurrence_id=self.operation_occurrence_id,
            event_ids=self.event_ids,
            replay_before_state_root=self.replay_before_state_root,
            oracle_before_state_root=self.oracle_before_state_root,
            replay_after_state_root=self.replay_after_state_root,
            oracle_after_state_root=self.oracle_after_state_root,
        )

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "transition_id": self.transition_id,
                "source_statute": self.source_statute,
                "sequence": self.sequence,
                "operation_occurrence_id": self.operation_occurrence_id,
                "event_ids": list(self.event_ids),
                "replay_before_state_root": self.replay_before_state_root,
                "oracle_before_state_root": self.oracle_before_state_root,
                "replay_after_state_root": self.replay_after_state_root,
                "oracle_after_state_root": self.oracle_after_state_root,
                "replay_authorized": False,
            },
            path="FiFiFirstTransitionCapture",
        )


@dataclass(frozen=True, slots=True)
class FiFiExactTextPatchWitness:
    """Evidence-only D6 account for a typed ``TextPatchSpec`` join."""

    rule_id: str
    operation_occurrence_id: str
    selector_text: str
    replacement_text: str
    selector_occurrence: int
    expected_match_count: int
    exact_match_status: Literal["proved", "unproved", "not_observed"]
    source_anchor_present: bool
    preimage_hashes: tuple[tuple[str, str], ...] = ()
    postimage_hashes: tuple[tuple[str, str], ...] = ()
    missing_proofs: tuple[str, ...] = ()
    safe_default: str = "preserve_residual_without_replay_mutation"

    def __post_init__(self) -> None:
        if self.rule_id != FI_EXACT_TEXT_PATCH_RULE_ID:
            raise ValueError("unexpected FI exact-text-patch witness rule")
        if type(self.operation_occurrence_id) is not str:
            raise TypeError("text-patch operation occurrence id must be text")
        if not self.selector_text:
            raise ValueError("text-patch witness requires selector text")
        if self.selector_occurrence < -1 or self.expected_match_count < 0:
            raise ValueError("text-patch occurrence/count is invalid")
        if self.exact_match_status not in {"proved", "unproved", "not_observed"}:
            raise ValueError("unsupported exact text-patch status")
        if type(self.source_anchor_present) is not bool:
            raise TypeError("text-patch source_anchor_present must be bool")
        for name, values in (("preimage_hashes", self.preimage_hashes), ("postimage_hashes", self.postimage_hashes)):
            if any(
                type(pair) is not tuple
                or len(pair) != 2
                or type(pair[0]) is not str
                or type(pair[1]) is not str
                for pair in values
            ):
                raise TypeError(f"text-patch {name} must contain string pairs")
        if any(type(item) is not str or not item.strip() for item in self.missing_proofs):
            raise TypeError("text-patch missing proofs must be non-empty strings")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "operation_occurrence_id": self.operation_occurrence_id,
                "selector_text": self.selector_text,
                "replacement_text": self.replacement_text,
                "selector_occurrence": self.selector_occurrence,
                "expected_match_count": self.expected_match_count,
                "exact_match_status": self.exact_match_status,
                "source_anchor_present": self.source_anchor_present,
                "preimage_hashes": [list(pair) for pair in self.preimage_hashes],
                "postimage_hashes": [list(pair) for pair in self.postimage_hashes],
                "missing_proofs": list(self.missing_proofs),
                "safe_default": self.safe_default,
                "replay_authorized": False,
            },
            path="FiFiExactTextPatchWitness",
        )


@dataclass(frozen=True, slots=True)
class FiFiParameterUpdateWitness:
    """Evidence-only D7 account for quantity/date/modality candidates."""

    rule_id: str
    salience_flags: tuple[str, ...]
    operation_occurrence_id: str
    source_statute: str
    source_manifestation_id: str
    source_anchor_present: bool
    typed_parameter_operation: bool
    missing_proofs: tuple[str, ...]
    safe_default: str = "preserve_residual_without_replay_mutation"

    def __post_init__(self) -> None:
        if self.rule_id != FI_PARAMETER_UPDATE_RULE_ID:
            raise ValueError("unexpected FI parameter-update witness rule")
        if not self.salience_flags:
            raise ValueError("parameter witness requires at least one salience flag")
        if not self.source_statute:
            raise ValueError("parameter witness requires source statute")
        if type(self.source_anchor_present) is not bool or type(self.typed_parameter_operation) is not bool:
            raise TypeError("parameter witness boolean fields must be bool")
        if any(type(item) is not str or not item.strip() for item in self.missing_proofs):
            raise TypeError("parameter missing proofs must be non-empty strings")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "salience_flags": list(self.salience_flags),
                "operation_occurrence_id": self.operation_occurrence_id,
                "source_statute": self.source_statute,
                "source_manifestation_id": self.source_manifestation_id,
                "source_anchor_present": self.source_anchor_present,
                "typed_parameter_operation": self.typed_parameter_operation,
                "missing_proofs": list(self.missing_proofs),
                "safe_default": self.safe_default,
                "replay_authorized": False,
            },
            path="FiFiParameterUpdateWitness",
        )


@dataclass(frozen=True, slots=True)
class FiFiParameterSourceProof:
    """Typed source/operation join for one salient parameter update.

    Numeric or modal surface text is only a prioritisation hint.  This proof
    requires the source parser to identify the parameter family and bind it to
    one operation occurrence and one anchored source manifestation.
    """

    rule_id: str
    operation_occurrence_id: str
    source_statute: str
    source_manifestation_id: str
    parameter_kind: Literal["quantity", "date", "modality"]
    source_anchor_present: bool
    source_clause_digest: str

    def __post_init__(self) -> None:
        if self.rule_id != FI_PARAMETER_SOURCE_JOIN_RULE_ID:
            raise ValueError("unexpected FI parameter source-join proof rule")
        for field_name in (
            "operation_occurrence_id",
            "source_statute",
            "source_manifestation_id",
            "source_clause_digest",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"parameter source proof {field_name} is required")
        if self.parameter_kind not in {"quantity", "date", "modality"}:
            raise ValueError("unsupported parameter source proof kind")
        if type(self.source_anchor_present) is not bool or not self.source_anchor_present:
            raise ValueError("parameter source proof requires a source anchor")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "operation_occurrence_id": self.operation_occurrence_id,
                "source_statute": self.source_statute,
                "source_manifestation_id": self.source_manifestation_id,
                "parameter_kind": self.parameter_kind,
                "source_anchor_present": self.source_anchor_present,
                "source_clause_digest": self.source_clause_digest,
                "replay_authorized": False,
            },
            path="FiFiParameterSourceProof",
        )


@dataclass(frozen=True, slots=True)
class FiFiCheckpointWitness:
    """Typed D9 checkpoint coordinates for one comparison event."""

    rule_id: str
    status: str
    source_account_head: str
    last_effect_event_id: str
    oracle_manifestation_id: str
    oracle_version_tag: str
    latest_common_event_id: str
    proof_id: str
    reason: str
    missing_proofs: tuple[str, ...] = ()
    safe_default: str = "preserve_residual_without_replay_mutation"

    def __post_init__(self) -> None:
        if self.rule_id != FI_TEMPORAL_CHECKPOINT_RULE_ID:
            raise ValueError("unexpected FI checkpoint witness rule")
        if not self.status or not self.reason:
            raise ValueError("checkpoint witness requires status and reason")
        if type(self.missing_proofs) is not tuple or any(
            type(item) is not str or not item.strip() for item in self.missing_proofs
        ):
            raise TypeError("checkpoint missing proofs must be non-empty strings")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "status": self.status,
                "source_account_head": self.source_account_head,
                "last_effect_event_id": self.last_effect_event_id,
                "oracle_manifestation_id": self.oracle_manifestation_id,
                "oracle_version_tag": self.oracle_version_tag,
                "latest_common_event_id": self.latest_common_event_id,
                "proof_id": self.proof_id,
                "reason": self.reason,
                "missing_proofs": list(self.missing_proofs),
                "safe_default": self.safe_default,
                "replay_authorized": False,
            },
            path="FiFiCheckpointWitness",
        )


@dataclass(frozen=True, slots=True)
class FiFiOperationOccurrence:
    """One stable, typed replay-operation occurrence for comparison joins.

    The occurrence is an evidence-plane projection of a canonical
    ``LegalOperation`` and its landed ``WriteReceipt`` rows.  Its identity is
    content-addressed from the source act, operation id, sequence, action, and
    target path; it is never a list ordinal.  ``compiled_unlanded`` is kept
    distinct from ``applied`` so a comparison can show that an operation was
    compiled but did not produce a landed write without turning that fact into
    a replay bug.
    """

    operation_occurrence_id: str
    operation_id: str
    source_statute: str
    sequence: int
    action: str
    target_paths: tuple[tuple[tuple[str, str], ...], ...]
    terminal_status: str
    receipt_rule_ids: tuple[str, ...] = ()
    source_manifestation_id: str = ""
    removed_paths: tuple[tuple[tuple[str, str], ...], ...] = ()
    replaced_paths: tuple[tuple[tuple[str, str], ...], ...] = ()
    placeholder_created_paths: tuple[tuple[tuple[str, str], ...], ...] = ()
    pre_hashes: tuple[tuple[str, str], ...] = ()
    post_hashes: tuple[tuple[str, str], ...] = ()
    text_patch_kind: str = ""
    text_selector_text: str = ""
    text_selector_occurrence: int = 0
    text_patch_replacement: str = ""
    expected_apply_count: int = 0
    source_anchor_present: bool = False
    typed_table_payload: bool = False

    def __post_init__(self) -> None:
        if not self.operation_occurrence_id or not self.operation_id:
            raise ValueError("FI-FI operation occurrence identity is required")
        if not self.source_statute:
            raise ValueError("FI-FI operation occurrence requires source statute")
        if self.sequence < 0:
            raise ValueError("FI-FI operation occurrence sequence must be non-negative")
        if self.terminal_status not in {"applied", "compiled_unlanded"}:
            raise ValueError(
                "FI-FI operation occurrence has unsupported terminal status: "
                f"{self.terminal_status!r}"
            )
        if not self.target_paths:
            raise ValueError("FI-FI operation occurrence requires target paths")
        if not all(path for path in self.target_paths):
            raise ValueError("FI-FI operation occurrence target paths cannot be empty")
        if self.source_manifestation_id and not self.source_manifestation_id.strip():
            raise ValueError("FI-FI source manifestation id cannot be whitespace")
        for field_name in (
            "removed_paths",
            "replaced_paths",
            "placeholder_created_paths",
        ):
            values = getattr(self, field_name)
            if any(type(path) is not tuple for path in values):
                raise TypeError(f"FI-FI occurrence {field_name} must contain typed paths")
            for path in values:
                # The empty tuple is the explicit, typed tree root accepted by
                # the core receipt boundary.  It is allowed only for landed
                # footprint fields; operation target_paths remain non-empty
                # LegalAddress projections above.
                if any(
                    type(step) is not tuple
                    or len(step) != 2
                    or type(step[0]) is not str
                    or type(step[1]) is not str
                    for step in path
                ):
                    raise TypeError(
                        f"FI-FI occurrence {field_name} must contain typed paths"
                    )
        for field_name in ("pre_hashes", "post_hashes"):
            values = getattr(self, field_name)
            if any(
                type(pair) is not tuple
                or len(pair) != 2
                or type(pair[0]) is not str
                or type(pair[1]) is not str
                for pair in values
            ):
                raise TypeError(f"FI-FI occurrence {field_name} must contain string pairs")
        if self.text_patch_kind and not self.text_selector_text:
            raise ValueError("FI-FI text-patch occurrence requires selector text")
        if self.text_selector_occurrence < -1 or self.expected_apply_count < 0:
            raise ValueError("FI-FI text-patch occurrence selector/count is invalid")
        if type(self.source_anchor_present) is not bool:
            raise TypeError("FI-FI occurrence source_anchor_present must be bool")
        if type(self.typed_table_payload) is not bool:
            raise TypeError("FI-FI occurrence typed_table_payload must be bool")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "operation_occurrence_id": self.operation_occurrence_id,
                "operation_id": self.operation_id,
                "source_statute": self.source_statute,
                "sequence": self.sequence,
                "action": self.action,
                "target_paths": [list(path) for path in self.target_paths],
                "terminal_status": self.terminal_status,
                "receipt_rule_ids": list(self.receipt_rule_ids),
                "source_manifestation_id": self.source_manifestation_id,
                "removed_paths": [list(path) for path in self.removed_paths],
                "replaced_paths": [list(path) for path in self.replaced_paths],
                "placeholder_created_paths": [list(path) for path in self.placeholder_created_paths],
                "root_footprint_rule_id": (
                    FI_FI_ROOT_FOOTPRINT_RULE_ID
                    if any(
                        not path
                        for paths in (
                            self.removed_paths,
                            self.replaced_paths,
                            self.placeholder_created_paths,
                        )
                        for path in paths
                    )
                    else ""
                ),
                "pre_hashes": [list(pair) for pair in self.pre_hashes],
                "post_hashes": [list(pair) for pair in self.post_hashes],
                "text_patch_kind": self.text_patch_kind,
                "text_selector_text": self.text_selector_text,
                "text_selector_occurrence": self.text_selector_occurrence,
                "text_patch_replacement": self.text_patch_replacement,
                "expected_apply_count": self.expected_apply_count,
                "source_anchor_present": self.source_anchor_present,
                "typed_table_payload": self.typed_table_payload,
            },
            path="FiFiOperationOccurrence",
        )


@dataclass(frozen=True, slots=True)
class FiFiReplayEvidence:
    """Typed replay evidence available to the FI-FI comparison ledger.

    A unique operation/receipt join is useful evidence; it is not authority to
    classify a semantic disagreement as a replay defect.  Optional proof
    carriers close exact D5/D6/D7/table/first-transition joins only after their
    own typed invariants pass.  Migration events are carried separately so
    lineage can be attached without re-deriving it from rendered/oracle text.
    """

    operation_occurrences: tuple[FiFiOperationOccurrence, ...] = ()
    migration_events: tuple[MigrationEvent, ...] = ()
    source_manifestation_ids: tuple[tuple[str, str], ...] = ()
    commensurability: OracleCommensurability | None = None
    tombstones: tuple[TombstoneRecord, ...] = ()
    idempotent_repeat_proofs: tuple[FiFiIdempotentRepeatProof, ...] = ()
    text_patch_match_proofs: tuple[FiFiTextPatchMatchProof, ...] = ()
    parameter_source_proofs: tuple[FiFiParameterSourceProof, ...] = ()
    table_selector_proofs: tuple[FiFiTableSelectorProof, ...] = ()
    first_transition_witnesses: tuple[FiFiFirstTransitionWitness, ...] = ()
    law_level_text_patch_observations: tuple[
        LawLevelTextPatchApplyObservation, ...
    ] = ()
    table_row_cell_match_proofs: tuple[FiFiTableRowCellMatchProof, ...] = ()
    normal_no_write_observations: tuple[FiNormalNoWriteObservation, ...] = ()

    def __post_init__(self) -> None:
        if not all(
            isinstance(item, FiFiOperationOccurrence)
            for item in self.operation_occurrences
        ):
            raise TypeError("FI-FI replay evidence operations must be typed occurrences")
        if not all(isinstance(item, MigrationEvent) for item in self.migration_events):
            raise TypeError("FI-FI replay evidence migrations must be MigrationEvent records")
        if self.commensurability is not None and type(
            self.commensurability
        ) is not OracleCommensurability:
            raise TypeError(
                "FI-FI commensurability must be OracleCommensurability or None"
            )
        if any(
            type(pair) is not tuple
            or len(pair) != 2
            or type(pair[0]) is not str
            or not pair[0]
            or type(pair[1]) is not str
            or not pair[1]
            for pair in self.source_manifestation_ids
        ):
            raise TypeError("FI-FI source manifestation joins must be non-empty string pairs")
        if not all(isinstance(item, TombstoneRecord) for item in self.tombstones):
            raise TypeError("FI-FI replay tombstones must be TombstoneRecord values")
        if not all(
            isinstance(item, FiFiIdempotentRepeatProof)
            for item in self.idempotent_repeat_proofs
        ):
            raise TypeError("FI-FI idempotent repeat proofs must be typed records")
        if not all(
            isinstance(item, FiFiTextPatchMatchProof)
            for item in self.text_patch_match_proofs
        ):
            raise TypeError("FI-FI text patch match proofs must be typed records")
        if not all(
            isinstance(item, FiFiParameterSourceProof)
            for item in self.parameter_source_proofs
        ):
            raise TypeError("FI-FI parameter source proofs must be typed records")
        if not all(
            isinstance(item, FiFiTableSelectorProof)
            for item in self.table_selector_proofs
        ):
            raise TypeError("FI-FI table selector proofs must be typed records")
        if not all(
            isinstance(item, FiFiTableRowCellMatchProof)
            for item in self.table_row_cell_match_proofs
        ):
            raise TypeError("FI-FI table row/cell proofs must be typed records")
        if not all(
            isinstance(item, FiFiFirstTransitionWitness)
            for item in self.first_transition_witnesses
        ):
            raise TypeError("FI-FI first-transition witnesses must be typed records")
        if not all(
            isinstance(item, LawLevelTextPatchApplyObservation)
            for item in self.law_level_text_patch_observations
        ):
            raise TypeError("FI-FI text patch observations must be typed records")
        if not all(
            isinstance(item, FiNormalNoWriteObservation)
            for item in self.normal_no_write_observations
        ):
            raise TypeError("FI-FI normal no-write observations must be typed records")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "operation_occurrences": [
                    item.to_dict() for item in self.operation_occurrences
                ],
                "migration_event_ids": [item.event_id for item in self.migration_events],
                "source_manifestation_ids": [list(item) for item in self.source_manifestation_ids],
                "commensurability": (
                    self.commensurability.to_dict()
                    if self.commensurability is not None
                    else None
                ),
                "tombstones": [
                    {
                        "address": str(item.address),
                        "source_statute": item.source_statute,
                        "effective": item.effective,
                        "enacted": item.enacted,
                        "op_id": item.op_id,
                        "disposition": item.disposition,
                    }
                    for item in self.tombstones
                ],
                "idempotent_repeat_proofs": [
                    item.to_dict() for item in self.idempotent_repeat_proofs
                ],
                "text_patch_match_proofs": [
                    item.to_dict() for item in self.text_patch_match_proofs
                ],
                "parameter_source_proofs": [
                    item.to_dict() for item in self.parameter_source_proofs
                ],
                "table_selector_proofs": [
                    item.to_dict() for item in self.table_selector_proofs
                ],
                "table_row_cell_match_proofs": [
                    item.to_dict() for item in self.table_row_cell_match_proofs
                ],
                "first_transition_witnesses": [
                    item.to_dict() for item in self.first_transition_witnesses
                ],
                "law_level_text_patch_observations": [
                    item.to_dict()
                    for item in self.law_level_text_patch_observations
                ],
                "normal_no_write_observations": [
                    item.to_observation()
                    for item in self.normal_no_write_observations
                ],
                "safe_default": "preserve_residual_without_replay_mutation",
            },
            path="FiFiReplayEvidence",
        )


@dataclass(frozen=True, slots=True)
class FiFiSourceFurnitureWitness:
    """Typed, comparison-only witness for a trailing promulgation formula.

    The witness never changes replay state.  It records why one source-side
    child is a candidate for the existing FI source-furniture projection: the
    exact known closure formula is trailing in the typed semantic tree and the
    oracle side contains the same parent wording without that formula.  The
    candidate remains evidence until a source-document owner proves a stronger
    classification.
    """

    rule_id: str
    semantic_path: tuple[str, ...]
    source_text: str
    oracle_text: str
    position: str = "trailing"

    def __post_init__(self) -> None:
        if self.rule_id != FI_SOURCE_FURNITURE_RULE_ID:
            raise ValueError("unexpected FI source-furniture witness rule")
        if not self.semantic_path or not self.source_text:
            raise ValueError("source-furniture witness lacks its typed subject")
        if self.position != "trailing":
            raise ValueError("source-furniture witness must be trailing")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "semantic_path": list(self.semantic_path),
                "source_text": self.source_text,
                "oracle_text": self.oracle_text,
                "position": self.position,
            },
            path="FiFiSourceFurnitureWitness",
        )


@dataclass(frozen=True, slots=True)
class FiFiEventCTSFEqualityWitness:
    """Typed witness for one event whose texts are equal under CTSF.

    A section may still contain a real divergence, so section-level
    ``ctsf_equal`` cannot account for every presentational event.  This
    comparison-only witness records the event path, the normalization lane,
    and the normalized text pair.  It never authorizes a replay mutation and
    the raw event texts remain the source witness.
    """

    rule_id: str
    semantic_path: tuple[str, ...]
    event_kind: str
    unit_label: str
    heading: bool
    left_normalized_text: str
    right_normalized_text: str

    def __post_init__(self) -> None:
        if self.rule_id != FI_EVENT_CTSF_EQUALITY_RULE_ID:
            raise ValueError("unexpected event-level CTSF witness rule")
        if not self.semantic_path:
            raise ValueError("event-level CTSF witness lacks semantic path")
        if not self.event_kind or (not self.unit_label and not self.heading):
            raise ValueError("event-level CTSF witness lacks event identity")
        if type(self.heading) is not bool:
            raise TypeError("event-level CTSF witness heading must be bool")
        if self.left_normalized_text != self.right_normalized_text:
            raise ValueError("event-level CTSF witness requires equal normalized text")

    @property
    def normalization_basis(self) -> str:
        return "ctsf.heading+wording" if self.heading else "ctsf.wording"

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "semantic_path": list(self.semantic_path),
                "event_kind": self.event_kind,
                "unit_label": self.unit_label,
                "heading": self.heading,
                "normalization_basis": self.normalization_basis,
                "left_normalized_text": self.left_normalized_text,
                "right_normalized_text": self.right_normalized_text,
                "safe_default": "preserve_residual_without_replay_mutation",
            },
            path="FiFiEventCTSFEqualityWitness",
        )


@dataclass(frozen=True, slots=True)
class FiFiSourceTextQualityWitness:
    """Conservative source-quality candidate for one long one-edit wording span.

    A single alphabetic substitution in a long, digit-preserving span is useful
    triage evidence for OCR/transcription/keeper review, but it is not proof that
    either side is authoritative.  The witness therefore carries digests and the
    changed token, keeps the source-unit/correction joins explicitly open, and
    never changes a comparison cause or supplies a replay operation.
    """

    rule_id: str
    semantic_path: tuple[str, ...]
    event_kind: str
    candidate_kind: Literal["single_alphabetic_substitution"]
    left_text_digest: str
    right_text_digest: str
    changed_left_token: str
    changed_right_token: str
    source_manifestation_id: str = ""
    missing_proofs: tuple[str, ...] = (
        "source_unit_join",
        "keeper_or_corrigendum_witness",
    )
    safe_default: str = "preserve_residual_without_replay_mutation"

    def __post_init__(self) -> None:
        if self.rule_id != FI_SOURCE_TEXT_QUALITY_RULE_ID:
            raise ValueError("unexpected FI source-text-quality witness rule")
        if not self.semantic_path or any(
            type(part) is not str or not part.strip() for part in self.semantic_path
        ):
            raise ValueError("source-text-quality witness requires a semantic path")
        if not self.event_kind.strip():
            raise ValueError("source-text-quality witness requires an event kind")
        if self.candidate_kind != "single_alphabetic_substitution":
            raise ValueError("unsupported FI source-text-quality candidate kind")
        for field_name in (
            "left_text_digest",
            "right_text_digest",
            "changed_left_token",
            "changed_right_token",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"source-text-quality {field_name} is required")
        if self.source_manifestation_id and not self.source_manifestation_id.strip():
            raise ValueError("source-text-quality manifestation id cannot be whitespace")
        if not self.missing_proofs or any(
            type(item) is not str or not item.strip() for item in self.missing_proofs
        ):
            raise ValueError("source-text-quality witness must preserve missing proofs")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "semantic_path": list(self.semantic_path),
                "event_kind": self.event_kind,
                "candidate_kind": self.candidate_kind,
                "left_text_digest": self.left_text_digest,
                "right_text_digest": self.right_text_digest,
                "changed_left_token": self.changed_left_token,
                "changed_right_token": self.changed_right_token,
                "source_manifestation_id": self.source_manifestation_id,
                "missing_proofs": list(self.missing_proofs),
                "safe_default": self.safe_default,
                "replay_authorized": False,
            },
            path="FiFiSourceTextQualityWitness",
        )


@dataclass(frozen=True, slots=True)
class FiFiAlignmentOrdinalWitness:
    """Typed owner for an ordinal-fallback alignment residual.

    Ordinal alignment is a comparison pairing, not a legal identity.  This
    witness records the bounded text evidence and a conservative surface
    profile so external review can distinguish punctuation, citation digits,
    and source-quality candidates without promoting any of them to replay.
    """

    rule_id: str
    semantic_path: tuple[str, ...]
    event_kind: str
    match_basis: Literal["ordinal_fallback"]
    change_profile: Literal[
        "single_token_source_quality_candidate",
        "punctuation_or_spacing",
        "citation_digit_discrepancy",
        "mixed_surface",
    ]
    left_text_digest: str
    right_text_digest: str
    left_preview: str
    right_preview: str
    left_digit_sequence: str
    right_digit_sequence: str
    source_manifestation_id: str = ""
    related_source_quality_rule_id: str = ""
    missing_proofs: tuple[str, ...] = (
        "alignment_source_join",
        "oracle_edition_join",
    )
    safe_default: str = "preserve_residual_without_replay_mutation"

    def __post_init__(self) -> None:
        if self.rule_id != FI_ALIGNMENT_ORDINAL_RULE_ID:
            raise ValueError("unexpected FI ordinal-alignment witness rule")
        if not self.semantic_path or not self.event_kind.strip():
            raise ValueError("ordinal-alignment witness lacks its typed subject")
        if self.match_basis != "ordinal_fallback":
            raise ValueError("ordinal-alignment witness requires ordinal_fallback")
        if self.change_profile not in {
            "single_token_source_quality_candidate",
            "punctuation_or_spacing",
            "citation_digit_discrepancy",
            "mixed_surface",
        }:
            raise ValueError("unsupported ordinal-alignment change profile")
        for field_name in ("left_text_digest", "right_text_digest"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
                raise ValueError(f"ordinal-alignment {field_name} must be sha256")
        for field_name in ("left_preview", "right_preview"):
            value = getattr(self, field_name)
            if type(value) is not str or len(value) > 400:
                raise ValueError(f"ordinal-alignment {field_name} must be bounded text")
        if any(
            type(value) is not str or not value.strip() for value in self.missing_proofs
        ):
            raise ValueError("ordinal-alignment witness must preserve missing proofs")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "semantic_path": list(self.semantic_path),
                "event_kind": self.event_kind,
                "match_basis": self.match_basis,
                "change_profile": self.change_profile,
                "left_text_digest": self.left_text_digest,
                "right_text_digest": self.right_text_digest,
                "left_preview": self.left_preview,
                "right_preview": self.right_preview,
                "left_digit_sequence": self.left_digit_sequence,
                "right_digit_sequence": self.right_digit_sequence,
                "source_manifestation_id": self.source_manifestation_id,
                "related_source_quality_rule_id": self.related_source_quality_rule_id,
                "missing_proofs": list(self.missing_proofs),
                "safe_default": self.safe_default,
                "replay_authorized": False,
            },
            path="FiFiAlignmentOrdinalWitness",
        )


@dataclass(frozen=True, slots=True)
class FiFiTableRowCellResidual:
    """Bounded evidence for a non-exact table/list row or cell comparison.

    The residual names the typed table witness, the content-addressed row
    differences, and the cell selectors that still need a source-backed join.
    It is deliberately comparison-only: row/cell digest agreement is not a
    legal operation and this carrier never authorizes replay.
    """

    rule_id: str
    table_witness_id: str
    semantic_path: tuple[str, ...]
    table_side: Literal["replay", "oracle"]
    mismatch_kind: Literal["row_count", "row_content", "row_count_and_content"]
    table_row_count: int
    counterpart_row_count: int
    unmatched_table_rows: tuple[tuple[str, str], ...]
    unmatched_counterpart_rows: tuple[tuple[str, str], ...]
    unmatched_table_cells: tuple[tuple[str, str, str], ...] = ()
    cell_selector_keys: tuple[str, ...] = ()
    selector_proof_ids: tuple[str, ...] = ()
    row_cell_proof_ids: tuple[str, ...] = ()
    missing_proofs: tuple[str, ...] = (
        "table_row_or_cell_match",
        "typed_table_selector",
    )
    safe_default: str = "preserve_residual_without_replay_mutation"

    def __post_init__(self) -> None:
        if self.rule_id != FI_TABLE_ROW_CELL_RESIDUAL_RULE_ID:
            raise ValueError("unexpected FI table row/cell residual rule")
        if not self.table_witness_id.strip() or not self.semantic_path:
            raise ValueError("table row/cell residual lacks its typed subject")
        if self.table_side not in {"replay", "oracle"}:
            raise ValueError("table row/cell residual has an invalid side")
        if self.mismatch_kind not in {
            "row_count",
            "row_content",
            "row_count_and_content",
        }:
            raise ValueError("unsupported table row/cell mismatch kind")
        if self.table_row_count < 1 or self.counterpart_row_count < 0:
            raise ValueError("table row/cell residual row counts must be non-negative")
        for field_name in (
            "unmatched_table_rows",
            "unmatched_counterpart_rows",
        ):
            values = getattr(self, field_name)
            if type(values) is not tuple:
                raise TypeError(f"{field_name} must be a tuple")
            if any(
                type(pair) is not tuple
                or len(pair) != 2
                or type(pair[0]) is not str
                or not pair[0].strip()
                or type(pair[1]) is not str
                or len(pair[1]) != 64
                for pair in values
            ):
                raise ValueError(f"{field_name} must contain selector/sha256 pairs")
        if any(
            type(entry) is not tuple
            or len(entry) != 3
            or type(entry[0]) is not str
            or not entry[0].strip()
            or type(entry[1]) is not str
            or not entry[1].strip()
            or type(entry[2]) is not str
            or len(entry[2]) != 64
            for entry in self.unmatched_table_cells
        ):
            raise ValueError("unmatched table cells must be row/column/sha256 triples")
        for field_name in (
            "cell_selector_keys",
            "selector_proof_ids",
            "row_cell_proof_ids",
            "missing_proofs",
        ):
            values = getattr(self, field_name)
            if type(values) is not tuple or any(
                type(value) is not str or not value.strip() for value in values
            ):
                raise TypeError(f"{field_name} must contain non-empty strings")
        if not self.missing_proofs and self.mismatch_kind != "row_count":
            raise ValueError("table row/cell residual must preserve missing proofs")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "table_witness_id": self.table_witness_id,
                "semantic_path": list(self.semantic_path),
                "table_side": self.table_side,
                "mismatch_kind": self.mismatch_kind,
                "table_row_count": self.table_row_count,
                "counterpart_row_count": self.counterpart_row_count,
                "unmatched_table_rows": [list(item) for item in self.unmatched_table_rows],
                "unmatched_counterpart_rows": [
                    list(item) for item in self.unmatched_counterpart_rows
                ],
                "unmatched_table_cells": [
                    list(item) for item in self.unmatched_table_cells
                ],
                "cell_selector_keys": list(self.cell_selector_keys),
                "selector_proof_ids": list(self.selector_proof_ids),
                "row_cell_proof_ids": list(self.row_cell_proof_ids),
                "missing_proofs": list(self.missing_proofs),
                "safe_default": self.safe_default,
                "replay_authorized": False,
            },
            path="FiFiTableRowCellResidual",
        )


@dataclass(frozen=True, slots=True)
class FiFiTableRowCellMatchProof:
    """Source-anchored proof that one table's rows match its flat counterpart.

    The proof is intentionally stricter than selector ownership: it requires
    equal ordered row digests on both typed sides.  A source anchor and
    manifestation are still required, so a caller cannot manufacture a proof
    from the comparison projection alone.
    """

    rule_id: str
    table_witness_id: str
    row_selector_keys: tuple[str, ...]
    cell_selector_keys: tuple[str, ...]
    table_row_digests: tuple[tuple[str, str], ...]
    counterpart_row_digests: tuple[tuple[str, str], ...]
    source_manifestation_id: str
    source_anchor_present: bool

    def __post_init__(self) -> None:
        if self.rule_id != FI_TABLE_ROW_CELL_MATCH_RULE_ID:
            raise ValueError("unexpected FI table row/cell match proof rule")
        if not self.table_witness_id.strip() or not self.source_manifestation_id.strip():
            raise ValueError("table row/cell match proof requires typed identities")
        if type(self.source_anchor_present) is not bool or not self.source_anchor_present:
            raise ValueError("table row/cell match proof requires a source anchor")
        for field_name in ("row_selector_keys", "cell_selector_keys"):
            values = getattr(self, field_name)
            if type(values) is not tuple or any(
                type(value) is not str or not value.strip() for value in values
            ):
                raise TypeError(f"{field_name} must contain non-empty strings")
        if not self.table_row_digests or not self.counterpart_row_digests:
            raise ValueError("table row/cell match proof requires row digests")
        for field_name in ("table_row_digests", "counterpart_row_digests"):
            values = getattr(self, field_name)
            if type(values) is not tuple or any(
                type(pair) is not tuple
                or len(pair) != 2
                or type(pair[0]) is not str
                or not pair[0].strip()
                or type(pair[1]) is not str
                or len(pair[1]) != 64
                for pair in values
            ):
                raise ValueError(f"{field_name} must contain selector/sha256 pairs")
        if tuple(digest for _key, digest in self.table_row_digests) != tuple(
            digest for _key, digest in self.counterpart_row_digests
        ):
            raise ValueError("table row/cell match proof requires equal row digests")

    @property
    def proof_id(self) -> str:
        payload = "|".join(
            (
                self.rule_id,
                self.table_witness_id,
                *self.row_selector_keys,
                *self.cell_selector_keys,
                *(f"{key}:{digest}" for key, digest in self.table_row_digests),
                self.source_manifestation_id,
            )
        )
        return f"fi-fi-table-row-cell:{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:24]}"

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "proof_id": self.proof_id,
                "rule_id": self.rule_id,
                "table_witness_id": self.table_witness_id,
                "row_selector_keys": list(self.row_selector_keys),
                "cell_selector_keys": list(self.cell_selector_keys),
                "table_row_digests": [list(item) for item in self.table_row_digests],
                "counterpart_row_digests": [
                    list(item) for item in self.counterpart_row_digests
                ],
                "source_manifestation_id": self.source_manifestation_id,
                "source_anchor_present": self.source_anchor_present,
                "replay_authorized": False,
            },
            path="FiFiTableRowCellMatchProof",
        )


@dataclass(frozen=True, slots=True)
class FiFiTableProjectionWitness:
    """Comparison-only witness for one typed table versus a flat list run.

    Finlex and the replay source can carry the same logical rows in different
    document shapes: one side has a ``TableBody`` while the other has numbered
    semantic children.  This carrier records the exact typed paths, row
    fingerprints, and coverage result.  It never declares the rows
    non-legal, changes an operation, or authorizes replay.
    """

    rule_id: str
    statute_id: str
    semantic_path: tuple[str, ...]
    table_side: Literal["replay", "oracle"]
    table_id: str
    row_count: int
    row_digest: str
    row_key_preview: tuple[str, ...]
    counterpart_paths: tuple[tuple[str, ...], ...]
    counterpart_digest: str
    counterpart_preview: tuple[str, ...]
    coverage: Literal["exact_sequence", "content_mismatch", "counterpart_absent"]
    covered_paths: tuple[tuple[str, ...], ...]
    normalization_rule_ids: tuple[str, ...] = ()
    row_selector_keys: tuple[str, ...] = ()
    cell_selector_keys: tuple[str, ...] = ()
    selector_proof_ids: tuple[str, ...] = ()
    row_entry_digests: tuple[tuple[str, str], ...] = ()
    counterpart_entry_digests: tuple[tuple[str, str], ...] = ()
    cell_entry_digests: tuple[tuple[str, str, str], ...] = ()
    row_cell_proof_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.rule_id != FI_TABLE_PROJECTION_RULE_ID:
            raise ValueError("unexpected FI table projection witness rule")
        if not self.statute_id or not self.semantic_path or not self.table_id:
            raise ValueError("table projection witness lacks its typed subject")
        if self.table_side not in {"replay", "oracle"}:
            raise ValueError("table projection witness has an invalid side")
        if self.row_count < 1:
            raise ValueError("table projection witness must contain at least one row")
        if len(self.row_digest) != 64:
            raise ValueError("table projection witness row digest must be sha256")
        if self.coverage == "exact_sequence" and not self.counterpart_paths:
            raise ValueError("exact table projection witness lacks counterpart paths")
        if self.coverage == "exact_sequence" and len(self.counterpart_digest) != 64:
            raise ValueError("exact table projection counterpart digest must be sha256")
        if not self.covered_paths:
            raise ValueError("table projection witness lacks covered paths")
        if not all(
            isinstance(rule_id, str) and rule_id for rule_id in self.normalization_rule_ids
        ):
            raise TypeError("table projection normalization rules must be non-empty strings")
        if any(type(key) is not str or not key.strip() for key in self.row_selector_keys):
            raise TypeError("table row selector keys must be non-empty strings")
        if any(type(key) is not str or not key.strip() for key in self.cell_selector_keys):
            raise TypeError("table cell selector keys must be non-empty strings")
        if any(type(proof_id) is not str or not proof_id.strip() for proof_id in self.selector_proof_ids):
            raise TypeError("table selector proof ids must be non-empty strings")
        for field_name in ("row_entry_digests", "counterpart_entry_digests"):
            values = getattr(self, field_name)
            if type(values) is not tuple or any(
                type(pair) is not tuple
                or len(pair) != 2
                or type(pair[0]) is not str
                or not pair[0].strip()
                or type(pair[1]) is not str
                or len(pair[1]) != 64
                for pair in values
            ):
                raise ValueError(f"{field_name} must contain selector/sha256 pairs")
        if self.row_entry_digests and len(self.row_entry_digests) != self.row_count:
            raise ValueError("table row entry digests must cover every table row")
        if any(
            type(entry) is not tuple
            or len(entry) != 3
            or type(entry[0]) is not str
            or not entry[0].strip()
            or type(entry[1]) is not str
            or not entry[1].strip()
            or type(entry[2]) is not str
            or len(entry[2]) != 64
            for entry in self.cell_entry_digests
        ):
            raise ValueError("table cell entry digests must be row/column/sha256 triples")
        if any(
            type(proof_id) is not str or not proof_id.strip()
            for proof_id in self.row_cell_proof_ids
        ):
            raise TypeError("table row/cell proof ids must be non-empty strings")

    @property
    def witness_id(self) -> str:
        """Stable identity derived from typed witness content, not ordinals."""

        payload = "|".join(
            (
                self.rule_id,
                self.statute_id,
                "/".join(self.semantic_path),
                self.table_side,
                self.table_id,
                self.row_digest,
                self.coverage,
                *self.normalization_rule_ids,
            )
        )
        return f"fi-fi-table:{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:24]}"

    @property
    def exact(self) -> bool:
        return self.coverage == "exact_sequence"

    @property
    def missing_proofs(self) -> tuple[str, ...]:
        """Proofs still needed before a non-exact table projection can close."""

        if self.coverage == "exact_sequence":
            return ()
        if self.coverage == "counterpart_absent":
            return (
                "table_counterpart_join",
                *(() if self.selector_proof_ids else ("typed_table_selector",)),
            )
        return (
            *(() if self.row_cell_proof_ids else ("table_row_or_cell_match",)),
            *(() if self.selector_proof_ids else ("typed_table_selector",)),
        )

    @property
    def row_cell_residual(self) -> FiFiTableRowCellResidual | None:
        """Return bounded unmatched row/cell evidence for a content mismatch."""

        if self.coverage != "content_mismatch":
            return None
        if not self.row_entry_digests or not self.counterpart_entry_digests:
            return None
        unmatched_table, unmatched_counterpart = _unmatched_digest_pairs(
            self.row_entry_digests,
            self.counterpart_entry_digests,
        )
        count_mismatch = self.row_count != len(self.counterpart_entry_digests)
        content_mismatch = bool(unmatched_table or unmatched_counterpart)
        if not count_mismatch and not content_mismatch:
            return None
        if count_mismatch and content_mismatch:
            mismatch_kind: Literal[
                "row_count", "row_content", "row_count_and_content"
            ] = "row_count_and_content"
        elif count_mismatch:
            mismatch_kind = "row_count"
        else:
            mismatch_kind = "row_content"
        unmatched_row_keys = {key for key, _digest in unmatched_table}
        unmatched_cells = tuple(
            entry
            for entry in self.cell_entry_digests
            if entry[0] in unmatched_row_keys
        )
        missing = tuple(
            proof
            for proof in (
                *(() if self.row_cell_proof_ids else ("table_row_or_cell_match",)),
                *(() if self.selector_proof_ids else ("typed_table_selector",)),
            )
        )
        return FiFiTableRowCellResidual(
            rule_id=FI_TABLE_ROW_CELL_RESIDUAL_RULE_ID,
            table_witness_id=self.witness_id,
            semantic_path=self.semantic_path,
            table_side=self.table_side,
            mismatch_kind=mismatch_kind,
            table_row_count=self.row_count,
            counterpart_row_count=len(self.counterpart_entry_digests),
            unmatched_table_rows=unmatched_table,
            unmatched_counterpart_rows=unmatched_counterpart,
            unmatched_table_cells=unmatched_cells,
            cell_selector_keys=self.cell_selector_keys,
            selector_proof_ids=self.selector_proof_ids,
            row_cell_proof_ids=self.row_cell_proof_ids,
            missing_proofs=missing,
        )

    def applies_to(self, semantic_path: tuple[str, ...]) -> bool:
        """Return whether this witness covers an event path or its facet."""

        return any(
            semantic_path == covered
            or semantic_path[: len(covered)] == covered
            for covered in self.covered_paths
        )

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "witness_id": self.witness_id,
                "rule_id": self.rule_id,
                "statute_id": self.statute_id,
                "semantic_path": list(self.semantic_path),
                "table_side": self.table_side,
                "table_id": self.table_id,
                "row_count": self.row_count,
                "row_digest": self.row_digest,
                "row_key_preview": list(self.row_key_preview),
                "counterpart_paths": [list(path) for path in self.counterpart_paths],
                "counterpart_digest": self.counterpart_digest,
                "counterpart_preview": list(self.counterpart_preview),
                "coverage": self.coverage,
                "covered_paths": [list(path) for path in self.covered_paths],
                "normalization_rule_ids": list(self.normalization_rule_ids),
                "missing_proofs": list(self.missing_proofs),
                "row_selector_keys": list(self.row_selector_keys),
                "cell_selector_keys": list(self.cell_selector_keys),
                "selector_proof_ids": list(self.selector_proof_ids),
                "row_entry_digests": [list(item) for item in self.row_entry_digests],
                "counterpart_entry_digests": [
                    list(item) for item in self.counterpart_entry_digests
                ],
                "cell_entry_digests": [list(item) for item in self.cell_entry_digests],
                "row_cell_proof_ids": list(self.row_cell_proof_ids),
                "row_cell_residual": (
                    self.row_cell_residual.to_dict()
                    if self.row_cell_residual is not None
                    else None
                ),
                "safe_default": "preserve_residual_without_replay_mutation",
            },
            path="FiFiTableProjectionWitness",
        )


@dataclass(frozen=True, slots=True)
class FiFiTableSelectorProof:
    """Typed row/cell selector ownership for a table projection witness."""

    rule_id: str
    table_witness_id: str
    selector_kind: Literal["row", "cell", "schedule_entry"]
    selector_keys: tuple[str, ...]
    source_manifestation_id: str
    source_anchor_present: bool

    def __post_init__(self) -> None:
        if self.rule_id != FI_TABLE_SELECTOR_RULE_ID:
            raise ValueError("unexpected FI table selector proof rule")
        for field_name in ("table_witness_id", "source_manifestation_id"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"table selector proof {field_name} is required")
        if self.selector_kind not in {"row", "cell", "schedule_entry"}:
            raise ValueError("unsupported FI table selector kind")
        if type(self.selector_keys) is not tuple or not self.selector_keys or any(
            type(key) is not str or not key.strip() for key in self.selector_keys
        ):
            raise ValueError("table selector proof requires non-empty selector keys")
        if type(self.source_anchor_present) is not bool or not self.source_anchor_present:
            raise ValueError("table selector proof requires a source anchor")

    @property
    def proof_id(self) -> str:
        payload = "|".join(
            (
                self.rule_id,
                self.table_witness_id,
                self.selector_kind,
                *self.selector_keys,
                self.source_manifestation_id,
            )
        )
        return f"fi-fi-table-selector:{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:24]}"

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "proof_id": self.proof_id,
                "rule_id": self.rule_id,
                "table_witness_id": self.table_witness_id,
                "selector_kind": self.selector_kind,
                "selector_keys": list(self.selector_keys),
                "source_manifestation_id": self.source_manifestation_id,
                "source_anchor_present": self.source_anchor_present,
                "replay_authorized": False,
            },
            path="FiFiTableSelectorProof",
        )


@dataclass(frozen=True, slots=True)
class FiFiEventRow:
    """One semantic event with raw and CTSF evidence.

    ``ctsf_edit_mass`` is a section-level canonical residual mass.  It is
    intentionally not presented as a per-event legal edit: CTSF v0 owns the
    whole structural section, while event attribution remains a diagnostic
    witness.  ``cause`` is descriptive only and cannot authorize replay.
    Identical semantic events produced by duplicate source labels are carried
    once with ``occurrence_count`` rather than being assigned positional IDs;
    the multiplicity keeps the input-event account total without pretending
    that indistinguishable duplicate nodes have intrinsic identity.
    """

    event_id: str
    statute_id: str
    section_key: str
    event_kind: str
    oracle_diagnosis: str
    semantic_path: tuple[str, ...]
    match_basis: str
    unit_kind: str
    unit_label: str
    facet_kind: str
    left_text: str
    right_text: str
    raw_edit_mass: int
    ctsf_edit_mass: int | None
    section_ctsf_equal: bool | None
    commensurable: bool
    ctsf_verdict: tuple[tuple[str, int], ...]
    replay_ctsf_residuals: tuple[CTSFResidual, ...]
    oracle_ctsf_residuals: tuple[CTSFResidual, ...]
    replay_ctsf_elisions: tuple[CTSFElisionWitness, ...]
    oracle_ctsf_elisions: tuple[CTSFElisionWitness, ...]
    state_index_residuals: tuple[StateIndexResidual, ...]
    cause: FiFiCause
    agreement_family: AgreementResidualFamily
    coordinate: FiFiStateCoordinate
    replay_manifestation_id: str = ""
    oracle_manifestation_id: str = ""
    source_bundle_version_id: str = ""
    account_head: str = ""
    operation_occurrence_id: str = ""
    operation_terminal_status: str = ""
    commensurability_status: str = ""
    commensurability_reason: str = ""
    commensurability_proof_id: str = ""
    finding_ids: tuple[str, ...] = ()
    migration_ids: tuple[str, ...] = ()
    first_divergent_transition_id: str = ""
    oracle_adjudication_id: str = ""
    adjudication_status: str = ""
    adjudication_detail: str = ""
    evidence_reason: FiFiEvidenceReason = FiFiEvidenceReason.TYPED_EVENT_CAUSE_UNJOINED
    source_furniture_witness: FiFiSourceFurnitureWitness | None = None
    event_ctsf_witness: FiFiEventCTSFEqualityWitness | None = None
    source_text_quality_witness: FiFiSourceTextQualityWitness | None = None
    alignment_ordinal_witness: FiFiAlignmentOrdinalWitness | None = None
    table_projection_witness_ids: tuple[str, ...] = ()
    repeal_witness: FiFiRepealWitness | None = None
    idempotent_repeat_proof: FiFiIdempotentRepeatProof | None = None
    text_patch_witness: FiFiExactTextPatchWitness | None = None
    text_patch_match_proof: FiFiTextPatchMatchProof | None = None
    parameter_witness: FiFiParameterUpdateWitness | None = None
    parameter_source_proof: FiFiParameterSourceProof | None = None
    checkpoint_witness: FiFiCheckpointWitness | None = None
    first_transition_witness: FiFiFirstTransitionWitness | None = None
    missing_proofs: tuple[str, ...] = (
        "source_manifestation_join",
        "operation_receipt_join",
        "first_divergent_transition",
    )
    owner_phase: str = "fi.fi.compare.attribute"
    safe_default: str = "preserve_residual_without_replay_mutation"
    legal_salience_flags: tuple[str, ...] = ()
    exact_text_relayout: bool = False
    amb_alternate_match: bool = False
    seg_displacement_match: bool = False
    occurrence_count: int = 1
    witness_rule_id: str = FI_FI_ATTRIBUTION_RULE_ID

    def __post_init__(self) -> None:
        if not self.event_id or not self.statute_id or not self.section_key:
            raise ValueError("FI-FI event identity fields must be non-empty")
        if self.raw_edit_mass < 0 or (
            self.ctsf_edit_mass is not None and self.ctsf_edit_mass < 0
        ):
            raise ValueError("FI-FI edit masses must be non-negative")
        if self.occurrence_count < 1:
            raise ValueError("FI-FI event occurrence_count must be positive")
        if not isinstance(self.cause, FiFiCause):
            raise TypeError("cause must be FiFiCause")
        if not isinstance(self.coordinate, FiFiStateCoordinate):
            raise TypeError("coordinate must be FiFiStateCoordinate")
        if not isinstance(self.evidence_reason, FiFiEvidenceReason):
            raise TypeError("evidence_reason must be FiFiEvidenceReason")
        if (
            self.source_furniture_witness is not None
            and not isinstance(self.source_furniture_witness, FiFiSourceFurnitureWitness)
        ):
            raise TypeError("source_furniture_witness must be FiFiSourceFurnitureWitness")
        if (
            self.event_ctsf_witness is not None
            and not isinstance(self.event_ctsf_witness, FiFiEventCTSFEqualityWitness)
        ):
            raise TypeError("event_ctsf_witness must be FiFiEventCTSFEqualityWitness")
        if (
            self.source_text_quality_witness is not None
            and not isinstance(
                self.source_text_quality_witness, FiFiSourceTextQualityWitness
            )
        ):
            raise TypeError(
                "source_text_quality_witness must be FiFiSourceTextQualityWitness"
            )
        if (
            self.alignment_ordinal_witness is not None
            and not isinstance(self.alignment_ordinal_witness, FiFiAlignmentOrdinalWitness)
        ):
            raise TypeError(
                "alignment_ordinal_witness must be FiFiAlignmentOrdinalWitness"
            )
        if not all(isinstance(item, str) and item for item in self.table_projection_witness_ids):
            raise TypeError("table_projection_witness_ids must contain non-empty strings")
        for field_name, expected_type in (
            ("repeal_witness", FiFiRepealWitness),
            ("idempotent_repeat_proof", FiFiIdempotentRepeatProof),
            ("text_patch_witness", FiFiExactTextPatchWitness),
            ("text_patch_match_proof", FiFiTextPatchMatchProof),
            ("parameter_witness", FiFiParameterUpdateWitness),
            ("parameter_source_proof", FiFiParameterSourceProof),
            ("checkpoint_witness", FiFiCheckpointWitness),
            ("first_transition_witness", FiFiFirstTransitionWitness),
        ):
            value = getattr(self, field_name)
            if value is not None and not isinstance(value, expected_type):
                raise TypeError(f"{field_name} has the wrong typed witness")
        if self.cause is FiFiCause.SOURCE_FOOTING_GAP:
            if self.witness_rule_id != FI_SOURCE_FOOTING_GAP_RULE_ID:
                raise ValueError(
                    "source-footing FI-FI rows must carry the source-footing rule id"
                )
            if self.owner_phase != "fi.fi.compare.source_footing_gap":
                raise ValueError(
                    "source-footing FI-FI rows must carry their owning phase"
                )
            if not self.missing_proofs:
                raise ValueError(
                    "source-footing FI-FI rows must preserve missing proofs"
                )
        if self.agreement_family != _CAUSE_TO_FAMILY[self.cause]:
            raise ValueError(
                "agreement_family must be the existing AgreementResidual projection "
                f"for {self.cause.value}: expected {_CAUSE_TO_FAMILY[self.cause]!r}"
            )

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
            "record_type": "event",
            "rule_id": self.witness_rule_id,
            "event_id": self.event_id,
            "statute_id": self.statute_id,
            "section_key": self.section_key,
            "event_kind": self.event_kind,
            "oracle_diagnosis": self.oracle_diagnosis,
            "semantic_path": list(self.semantic_path),
            "match_basis": self.match_basis,
            "unit_kind": self.unit_kind,
            "unit_label": self.unit_label,
            "facet_kind": self.facet_kind,
            "left_text": self.left_text,
            "right_text": self.right_text,
            "raw_edit_mass": self.raw_edit_mass,
            "ctsf_edit_mass": self.ctsf_edit_mass,
            "section_ctsf_equal": self.section_ctsf_equal,
            "commensurable": self.commensurable,
            "ctsf_verdict": dict(self.ctsf_verdict),
            "replay_ctsf_residuals": [r.to_dict() for r in self.replay_ctsf_residuals],
            "oracle_ctsf_residuals": [r.to_dict() for r in self.oracle_ctsf_residuals],
            "replay_ctsf_elisions": [e.to_dict() for e in self.replay_ctsf_elisions],
            "oracle_ctsf_elisions": [e.to_dict() for e in self.oracle_ctsf_elisions],
            "state_index_residuals": [r.to_dict() for r in self.state_index_residuals],
            "cause": self.cause.value,
            "agreement_family": self.agreement_family,
            "coordinate": self.coordinate.to_dict(),
            "replay_manifestation_id": self.replay_manifestation_id,
            "oracle_manifestation_id": self.oracle_manifestation_id,
            "source_bundle_version_id": self.source_bundle_version_id,
            "account_head": self.account_head,
            "operation_occurrence_id": self.operation_occurrence_id,
            "operation_terminal_status": self.operation_terminal_status,
            "commensurability_status": self.commensurability_status,
            "commensurability_reason": self.commensurability_reason,
            "commensurability_proof_id": self.commensurability_proof_id,
            "finding_ids": list(self.finding_ids),
            "migration_ids": list(self.migration_ids),
            "first_divergent_transition_id": self.first_divergent_transition_id,
            "oracle_adjudication_id": self.oracle_adjudication_id,
            "adjudication_status": self.adjudication_status,
            "adjudication_detail": self.adjudication_detail,
            "evidence_reason": self.evidence_reason.value,
            "source_furniture_witness": (
                self.source_furniture_witness.to_dict()
                if self.source_furniture_witness is not None
                else None
            ),
            "event_ctsf_witness": (
                self.event_ctsf_witness.to_dict()
                if self.event_ctsf_witness is not None
                else None
            ),
            "source_text_quality_witness": (
                self.source_text_quality_witness.to_dict()
                if self.source_text_quality_witness is not None
                else None
            ),
            "alignment_ordinal_witness": (
                self.alignment_ordinal_witness.to_dict()
                if self.alignment_ordinal_witness is not None
                else None
            ),
            "table_projection_witness_ids": list(self.table_projection_witness_ids),
            "repeal_witness": (
                self.repeal_witness.to_dict() if self.repeal_witness is not None else None
            ),
            "idempotent_repeat_proof": (
                self.idempotent_repeat_proof.to_dict()
                if self.idempotent_repeat_proof is not None
                else None
            ),
            "text_patch_witness": (
                self.text_patch_witness.to_dict()
                if self.text_patch_witness is not None
                else None
            ),
            "text_patch_match_proof": (
                self.text_patch_match_proof.to_dict()
                if self.text_patch_match_proof is not None
                else None
            ),
            "parameter_witness": (
                self.parameter_witness.to_dict()
                if self.parameter_witness is not None
                else None
            ),
            "parameter_source_proof": (
                self.parameter_source_proof.to_dict()
                if self.parameter_source_proof is not None
                else None
            ),
            "checkpoint_witness": (
                self.checkpoint_witness.to_dict()
                if self.checkpoint_witness is not None
                else None
            ),
            "first_transition_witness": (
                self.first_transition_witness.to_dict()
                if self.first_transition_witness is not None
                else None
            ),
            "missing_proofs": list(self.missing_proofs),
            "owner_phase": self.owner_phase,
            "safe_default": self.safe_default,
            "legal_salience_flags": list(self.legal_salience_flags),
            "exact_text_relayout": self.exact_text_relayout,
            "amb_alternate_match": self.amb_alternate_match,
            "seg_displacement_match": self.seg_displacement_match,
                "occurrence_count": self.occurrence_count,
            },
            path="FiFiEventRow",
        )


@dataclass(frozen=True, slots=True)
class FiFiStatuteRow:
    """One total-accounting row for every requested FI statute."""

    statute_id: str
    status: FiFiStatuteStatus
    section_count: int
    event_count: int
    coordinate: FiFiStateCoordinate
    table_projection_witnesses: tuple[FiFiTableProjectionWitness, ...] = ()
    residuals: tuple[FiFiStatuteResidual, ...] = ()
    error_code: str = ""
    error_detail: str = ""

    def __post_init__(self) -> None:
        if not self.statute_id:
            raise ValueError("statute_id must be non-empty")
        if self.section_count < 0 or self.event_count < 0:
            raise ValueError("section and event counts must be non-negative")
        if not isinstance(self.status, FiFiStatuteStatus):
            raise TypeError("status must be FiFiStatuteStatus")
        if not isinstance(self.coordinate, FiFiStateCoordinate):
            raise TypeError("coordinate must be FiFiStateCoordinate")
        if not all(
            isinstance(witness, FiFiTableProjectionWitness)
            for witness in self.table_projection_witnesses
        ):
            raise TypeError(
                "table_projection_witnesses must contain FiFiTableProjectionWitness records"
            )
        if not all(isinstance(residual, FiFiStatuteResidual) for residual in self.residuals):
            raise TypeError("residuals must contain FiFiStatuteResidual records")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
            "record_type": "statute",
            "rule_id": FI_FI_ATTRIBUTION_RULE_ID,
            "statute_id": self.statute_id,
            "status": self.status.value,
            "section_count": self.section_count,
            "event_count": self.event_count,
            "coordinate": self.coordinate.to_dict(),
            "table_projection_witnesses": [
                witness.to_dict() for witness in self.table_projection_witnesses
            ],
            "residuals": [residual.to_dict() for residual in self.residuals],
            "error_code": self.error_code,
                "error_detail": self.error_detail,
            },
            path="FiFiStatuteRow",
        )


@dataclass(frozen=True, slots=True)
class _FiFiStatuteWorkRequest:
    """Pickle-safe request for one isolated FI-FI comparison worker."""

    statute_id: str
    mode: str
    oracle_selector_mode: str
    as_of: str | None


@dataclass(frozen=True, slots=True)
class _FiFiStatuteWorkResult:
    """Total result of one statute comparison, including its residual row."""

    statute_row: FiFiStatuteRow
    event_rows: tuple[FiFiEventRow, ...]


@dataclass(frozen=True, slots=True)
class FiFiCorpusLedger:
    """Complete FI–FI ledger with explicit conservation checks."""

    statute_rows: tuple[FiFiStatuteRow, ...]
    event_rows: tuple[FiFiEventRow, ...]
    expected_statute_ids: tuple[str, ...]
    source: str = "data/finland/bench_corpus.csv"
    export_version: str = FI_FI_EXPORT_VERSION

    def validate(self) -> None:
        expected = tuple(self.expected_statute_ids)
        if len(set(expected)) != len(expected):
            raise ValueError("FI-FI expected statute ids contain duplicates")
        actual = tuple(row.statute_id for row in self.statute_rows)
        if set(actual) != set(expected) or len(actual) != len(expected):
            missing = sorted(set(expected) - set(actual))
            extra = sorted(set(actual) - set(expected))
            raise ValueError(
                f"FI-FI statute conservation failure: missing={missing[:5]} extra={extra[:5]}"
            )
        known = set(expected)
        unknown_events = sorted({row.statute_id for row in self.event_rows} - known)
        if unknown_events:
            raise ValueError(f"FI-FI event rows reference unknown statutes: {unknown_events[:5]}")
        missing_alignment_witnesses = tuple(
            event.event_id
            for event in self.event_rows
            if event.evidence_reason is FiFiEvidenceReason.ALIGNMENT_ORDINAL_UNPROVED
            and event.alignment_ordinal_witness is None
        )
        if missing_alignment_witnesses:
            raise ValueError(
                "FI-FI ordinal-alignment ownership failure: "
                f"missing={missing_alignment_witnesses[:5]}"
            )
        missing_source_quality_witnesses = tuple(
            event.event_id
            for event in self.event_rows
            if event.evidence_reason is FiFiEvidenceReason.SOURCE_TEXT_QUALITY_CANDIDATE
            and event.source_text_quality_witness is None
        )
        if missing_source_quality_witnesses:
            raise ValueError(
                "FI-FI source-quality ownership failure: "
                f"missing={missing_source_quality_witnesses[:5]}"
            )
        table_witness_ids = {
            row.statute_id: {witness.witness_id for witness in row.table_projection_witnesses}
            for row in self.statute_rows
        }
        orphan_table_witness_refs = sorted(
            {
                witness_id
                for event in self.event_rows
                for witness_id in event.table_projection_witness_ids
                if witness_id not in (table_witness_ids[event.statute_id] if event.statute_id in table_witness_ids else set())
            }
        )
        if orphan_table_witness_refs:
            raise ValueError(
                "FI-FI table witness conservation failure: "
                f"orphan={orphan_table_witness_refs[:5]}"
            )
        event_ids = [row.event_id for row in self.event_rows]
        duplicate_event_ids = sorted(
            event_id for event_id, count in Counter(event_ids).items() if count > 1
        )
        if duplicate_event_ids:
            raise ValueError(
                "FI-FI event identity conservation failure: duplicate event ids "
                f"{duplicate_event_ids[:5]}"
            )
        count_by_statute = Counter()
        for row in self.event_rows:
            count_by_statute[row.statute_id] += row.occurrence_count
        for row in self.statute_rows:
            if count_by_statute[row.statute_id] != row.event_count:
                raise ValueError(
                    f"FI-FI event conservation failure for {row.statute_id}: "
                    f"row={row.event_count} actual={count_by_statute[row.statute_id]}"
                )

    def summary(self) -> dict[str, WireValue]:
        self.validate()
        section_masses: dict[tuple[str, str], int] = {}
        for row in self.event_rows:
            if row.ctsf_edit_mass is not None:
                section_masses[(row.statute_id, row.section_key)] = row.ctsf_edit_mass

        def weighted_counts(values: Iterable[tuple[str, int]]) -> dict[str, int]:
            counts: Counter[str] = Counter()
            for value, multiplicity in values:
                counts[value] += multiplicity
            return dict(counts)

        return _wire_mapping(
            {
            "export_version": self.export_version,
            "source": self.source,
            "statute_count": len(self.statute_rows),
            "event_count": sum(row.occurrence_count for row in self.event_rows),
            "event_row_count": len(self.event_rows),
            "table_projection_witness_count": sum(
                len(row.table_projection_witnesses) for row in self.statute_rows
            ),
            "table_projection_exact_count": sum(
                sum(witness.exact for witness in row.table_projection_witnesses)
                for row in self.statute_rows
            ),
            "table_projection_mismatch_count": sum(
                sum(not witness.exact for witness in row.table_projection_witnesses)
                for row in self.statute_rows
            ),
            "table_row_cell_residual_count": sum(
                sum(witness.row_cell_residual is not None for witness in row.table_projection_witnesses)
                for row in self.statute_rows
            ),
            "alignment_ordinal_witness_count": sum(
                event.occurrence_count
                for event in self.event_rows
                if event.alignment_ordinal_witness is not None
            ),
            "source_text_quality_witness_count": sum(
                event.occurrence_count
                for event in self.event_rows
                if event.source_text_quality_witness is not None
            ),
            "statute_residual_count": sum(
                len(row.residuals) for row in self.statute_rows
            ),
            "statute_blocking_residual_count": sum(
                sum(residual.blocking for residual in row.residuals)
                for row in self.statute_rows
            ),
            "statute_residual_rule_counts": dict(
                Counter(
                    residual.rule_id
                    for row in self.statute_rows
                    for residual in row.residuals
                )
            ),
            "statute_status_counts": dict(
                Counter(row.status.value for row in self.statute_rows)
            ),
            "cause_counts": weighted_counts(
                (row.cause.value, row.occurrence_count) for row in self.event_rows
            ),
            "agreement_family_counts": weighted_counts(
                (row.agreement_family, row.occurrence_count)
                for row in self.event_rows
            ),
            "event_kind_counts": weighted_counts(
                (row.event_kind, row.occurrence_count) for row in self.event_rows
            ),
            "match_basis_counts": weighted_counts(
                (row.match_basis, row.occurrence_count) for row in self.event_rows
            ),
            "commensurability_counts": weighted_counts(
                (
                    "commensurable"
                    if row.commensurable
                    else "non_commensurable",
                    row.occurrence_count,
                )
                for row in self.event_rows
            ),
            "commensurability_status_counts": weighted_counts(
                (
                    row.commensurability_status or "unjoined",
                    row.occurrence_count,
                )
                for row in self.event_rows
            ),
            "ctsf_verdict_counts": dict(
                Counter(
                    verdict
                    for row in self.event_rows
                    for verdict, count in row.ctsf_verdict
                    for _ in range(count * row.occurrence_count)
                )
            ),
            "legal_salience_counts": dict(
                Counter(
                    flag
                    for row in self.event_rows
                    for flag in row.legal_salience_flags
                    for _ in range(row.occurrence_count)
                )
            ),
            "adjudication_status_counts": weighted_counts(
                (
                    row.adjudication_status or "unjoined",
                    row.occurrence_count,
                )
                for row in self.event_rows
            ),
            "evidence_reason_counts": weighted_counts(
                (row.evidence_reason.value, row.occurrence_count)
                for row in self.event_rows
            ),
            "unresolved_event_count": sum(
                row.occurrence_count
                for row in self.event_rows
                if row.cause is FiFiCause.UNCLASSIFIED
            ),
            "replay_attributable_event_count": sum(
                row.occurrence_count
                for row in self.event_rows
                if row.cause is FiFiCause.REPLAY_BUG
            ),
            "replay_attributable_edit_mass": sum(
                row.raw_edit_mass * row.occurrence_count
                for row in self.event_rows
                if row.cause is FiFiCause.REPLAY_BUG
            ),
            "exact_text_relayout_event_count": sum(
                row.occurrence_count for row in self.event_rows if row.exact_text_relayout
            ),
            "event_ctsf_equal_count": sum(
                row.occurrence_count
                for row in self.event_rows
                if row.event_ctsf_witness is not None
            ),
            "ambiguous_alternate_event_count": sum(
                row.occurrence_count
                for row in self.event_rows
                if row.amb_alternate_match
            ),
            "segmentation_displacement_event_count": sum(
                row.occurrence_count
                for row in self.event_rows
                if row.seg_displacement_match
            ),
            "raw_edit_mass": sum(
                row.raw_edit_mass * row.occurrence_count for row in self.event_rows
            ),
            # Event rows repeat the section-level CTSF mass by design; sum one
            # witness per divergent section so the summary is not inflated by
            # event fan-out.
                "ctsf_edit_mass": sum(section_masses.values()),
            },
            path="FiFiCorpusLedger.summary",
        )

    def records(self) -> tuple[dict[str, WireValue], ...]:
        self.validate()
        return tuple(
            [row.to_dict() for row in self.statute_rows]
            + [row.to_dict() for row in self.event_rows]
        )


@dataclass(frozen=True, slots=True)
class FiFiShardManifest:
    """Evidence-only manifest for one bounded FI--FI export shard.

    A manifest is not a coverage claim by itself.  The typed merger below
    proves that every requested statute appears exactly once before producing
    a corpus ledger.  Paths are retained only as projection metadata so a
    reviewer can locate the shard; they never select or authorize replay.
    """

    shard_id: str
    statute_ids: tuple[str, ...]
    ledger_path: str
    export_version: str = FI_FI_EXPORT_VERSION

    def __post_init__(self) -> None:
        if type(self.shard_id) is not str or not self.shard_id.strip():
            raise ValueError("FI-FI shard manifest requires a shard id")
        if type(self.statute_ids) is not tuple:
            raise TypeError("FI-FI shard manifest statute_ids must be a tuple")
        if not self.statute_ids or any(
            type(statute_id) is not str or not statute_id.strip()
            for statute_id in self.statute_ids
        ):
            raise ValueError("FI-FI shard manifest requires non-empty statute ids")
        if len(set(self.statute_ids)) != len(self.statute_ids):
            raise ValueError("FI-FI shard manifest contains duplicate statute ids")
        if type(self.ledger_path) is not str or not self.ledger_path.strip():
            raise ValueError("FI-FI shard manifest requires a ledger path")
        if type(self.export_version) is not str or not self.export_version.strip():
            raise ValueError("FI-FI shard manifest requires an export version")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "record_type": "fi_fi_shard_manifest",
                "shard_id": self.shard_id,
                "statute_ids": list(self.statute_ids),
                "ledger_path": self.ledger_path,
                "export_version": self.export_version,
                "replay_authorized": False,
            },
            path="FiFiShardManifest",
        )


def partition_fi_fi_statute_ids(
    statute_ids: Iterable[str],
    *,
    shard_size: int,
) -> tuple[tuple[str, ...], ...]:
    """Partition an explicit FI id list without dropping or reordering ids."""

    if shard_size < 1:
        raise ValueError("FI-FI shard_size must be positive")
    ordered = tuple(statute_ids)
    if any(type(statute_id) is not str or not statute_id.strip() for statute_id in ordered):
        raise ValueError("FI-FI statute ids must be non-empty strings")
    if len(set(ordered)) != len(ordered):
        raise ValueError("FI-FI statute ids contain duplicates")
    return tuple(
        ordered[index : index + shard_size]
        for index in range(0, len(ordered), shard_size)
    )


def merge_fi_fi_ledgers(
    ledgers: Iterable[FiFiCorpusLedger],
    *,
    expected_statute_ids: Iterable[str],
    source: str = "data/finland/bench_corpus.csv",
) -> FiFiCorpusLedger:
    """Merge validated shards and fail closed on partial/duplicate coverage."""

    expected = tuple(expected_statute_ids)
    if any(type(statute_id) is not str or not statute_id.strip() for statute_id in expected):
        raise ValueError("FI-FI expected statute ids must be non-empty strings")
    if len(set(expected)) != len(expected):
        raise ValueError("FI-FI expected statute ids contain duplicates")
    if type(source) is not str or not source.strip():
        raise ValueError("FI-FI shard merge requires a non-empty source")
    shards = tuple(ledgers)
    if not shards and expected:
        raise ValueError("FI-FI shard merge has no ledgers for a non-empty corpus")
    for ledger in shards:
        if type(ledger) is not FiFiCorpusLedger:
            raise TypeError("FI-FI shard merge accepts FiFiCorpusLedger records only")
        ledger.validate()
        if ledger.export_version != FI_FI_EXPORT_VERSION:
            raise ValueError(
                "FI-FI shard export version mismatch: "
                f"{ledger.export_version!r}"
            )
        if ledger.source != source:
            raise ValueError(
                "FI-FI shard source mismatch: "
                f"{ledger.source!r} != {source!r}"
            )
    rows_by_statute: dict[str, FiFiStatuteRow] = {}
    events_by_statute: dict[str, list[FiFiEventRow]] = {}
    for ledger in shards:
        for row in ledger.statute_rows:
            if row.statute_id in rows_by_statute:
                raise ValueError(
                    "FI-FI shard merge duplicate statute: " f"{row.statute_id}"
                )
            rows_by_statute[row.statute_id] = row
        for event in ledger.event_rows:
            events_by_statute.setdefault(event.statute_id, []).append(event)
    actual = set(rows_by_statute)
    expected_set = set(expected)
    missing = sorted(expected_set - actual)
    extra = sorted(actual - expected_set)
    if missing or extra:
        raise ValueError(
            "FI-FI shard merge coverage mismatch: "
            f"missing={missing[:10]} extra={extra[:10]}"
        )
    ordered_rows = tuple(rows_by_statute[statute_id] for statute_id in expected)
    ordered_events = tuple(
        event
        for statute_id in expected
        for event in (events_by_statute[statute_id] if statute_id in events_by_statute else ())
    )
    merged = FiFiCorpusLedger(
        statute_rows=ordered_rows,
        event_rows=ordered_events,
        expected_statute_ids=expected,
        source=source,
    )
    merged.validate()
    return merged


def _event_path(event: SemanticDiffEvent) -> tuple[str, ...]:
    path = event.semantic_path
    if isinstance(path, SemanticPath):
        return tuple(path.to_tokens())
    return tuple(str(part) for part in path)


def _canonical_join_path(
    path: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    """Normalize only typed structural aliases used by the FI join.

    Finnish semantic items are represented as ``item`` while the replay IR
    commonly exposes the same numbered level as ``paragraph``.  The alias is
    a representation mapping at this evidence seam; it does not change the
    canonical address stored on an operation or receipt.  Facet markers are
    also omitted because ``LegalAddress.special`` is not part of ``path``.
    """

    aliases = {
        "item": "paragraph",
        "subitem": "subparagraph",
    }
    return tuple(
        (aliases.get(str(kind), str(kind)), str(label).strip())
        for kind, label in path
        if kind != "special"
    )


def _typed_table_payload_present(payload: IRNode | None) -> bool:
    """Return whether a canonical operation payload owns a table node.

    This is deliberately restricted to the typed IR payload.  It is an
    evidence-side fact used by the D8 selector join; it never scans source,
    rendered, or oracle text and therefore cannot acquire replay authority.
    """

    if payload is None:
        return False
    if payload.kind is IRNodeKind.TABLE:
        return True
    return any(_typed_table_payload_present(child) for child in payload.children)


def _source_anchored_receipt_join(
    operation: LegalOperation,
    *,
    receipts: tuple[WriteReceipt, ...],
    operation_key_counts: Mapping[
        tuple[SourceAnchor, str, tuple[tuple[str, str], ...]], int
    ],
) -> tuple[WriteReceipt, ...]:
    """Join a normalized operation to one receipt through exact source footing.

    The FI apply fold uses local ``op_0``/``op_1`` ids while the later timeline
    projection gives the same operation a source-qualified id.  Reusing the
    local id would either leave every landed write unjoined or, worse, attach a
    receipt from another amendment.  A receipt may cross this seam only when
    the typed source anchor, action, and target footprint identify exactly one
    canonical operation.  Missing anchors and repeated candidates remain
    unjoined residuals; no address or source text is inferred here.
    """

    source = operation.source
    if source is None or source.source_anchor is None:
        return ()
    primary_path = tuple(operation.target.path)
    key = (source.source_anchor, operation.action.value.casefold(), primary_path)
    if operation_key_counts.get(key, 0) != 1:
        return ()
    matches = tuple(
        receipt
        for receipt in receipts
        if receipt.source_anchor == source.source_anchor
        and receipt.action.casefold() == operation.action.value.casefold()
        and primary_path
        in tuple(
            path
            for path in (
                receipt.bound_target_path,
                receipt.landed_primary_path,
                *receipt.declared_footprint(),
            )
            if path is not None
        )
    )
    return matches if len(matches) == 1 else ()


def _semantic_structural_path(
    semantic_path: tuple[str, ...],
) -> tuple[tuple[str, str], ...] | None:
    """Parse a semantic witness path into the typed structural join shape."""

    structural: list[tuple[str, str]] = []
    for token in semantic_path:
        kind, separator, label = token.partition(":")
        if not separator or not kind or not label:
            if token in {"heading", "intro", "wrapUp", "wording"}:
                continue
            return None
        if kind in {"heading", "intro", "wrapUp", "wording"}:
            continue
        structural.append((kind, label))
    return tuple(structural) if structural else None


def _operation_covers_event_path(
    operation_path: tuple[tuple[str, str], ...],
    event_path: tuple[tuple[str, str], ...],
) -> bool:
    """Return whether a typed operation target is a prefix of one event.

    The direction is intentional: a section replacement may own descendant
    semantic events, while an item operation must not be credited for a
    sibling/parent heading event merely because the paths are related.
    """

    operation = _canonical_join_path(operation_path)
    event = _canonical_join_path(event_path)
    return bool(operation) and len(operation) <= len(event) and event[: len(operation)] == operation


def _section_event_structural_path(
    section_key: str,
    event: SemanticDiffEvent,
) -> tuple[tuple[str, str], ...] | None:
    """Lift a typed semantic event path into the comparison section address."""

    section_path: list[tuple[str, str]] = []
    for token in section_key.split("/"):
        kind, separator, label = token.partition(":")
        if not separator or not kind or not label:
            return None
        section_path.append((kind, label))
    if not section_path:
        return None
    event_tokens = _event_path(event)
    if event_tokens and event_tokens[0] == f"section:{section_path[-1][1]}":
        event_tokens = event_tokens[1:]
    for token in event_tokens:
        kind, separator, label = token.partition(":")
        if not separator:
            # ``heading``, ``intro`` and ``wrapUp`` are typed facets carried by
            # LegalAddress.special; the structural path remains at the host.
            if token in {"heading", "intro", "wrapUp", "wording"}:
                continue
            return None
        if kind in {"heading", "intro", "wrapUp", "wording"}:
            continue
        section_path.append((kind, label))
    return tuple(section_path)


def _stable_operation_occurrence_id(
    *,
    operation_id: str,
    source_statute: str,
    sequence: int,
    action: str,
    target_path: tuple[tuple[str, str], ...],
) -> str:
    payload = {
        "rule_id": "fi.fi.operation_occurrence.v1",
        "operation_id": operation_id,
        "source_statute": source_statute,
        "sequence": sequence,
        "action": action,
        "target_path": list(target_path),
    }
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return f"fi-fi-operation:{digest[:32]}"


def _derive_idempotent_repeat_proofs(
    *,
    apply_occurrences: Iterable[FiPromotionApplyOccurrence],
    operation_occurrences: Mapping[str, FiFiOperationOccurrence],
) -> tuple[FiFiIdempotentRepeatProof, ...]:
    """Join apply-bound exact no-write observations to source operations.

    The apply boundary is the sole owner of the no-write fact.  This helper
    only transports an already validated observation into the FI-FI evidence
    waist; it never infers a repeat from a missing receipt or from comparison
    text.  An occurrence that cannot join its source-backed operation is a
    broken evidence seam and fails loudly rather than minting an orphan proof.
    """

    derived: list[FiFiIdempotentRepeatProof] = []
    for apply_occurrence in apply_occurrences:
        if type(apply_occurrence) is not FiPromotionApplyOccurrence:
            raise TypeError(
                "FI-FI promotion apply occurrences must be typed records"
            )
        observation = apply_occurrence.idempotent_no_write_observation
        if observation is None:
            continue
        operation = apply_occurrence.operation_frame.legal_operation
        source_statute = apply_occurrence.resolved_op.resolved_source_statute
        if not source_statute:
            raise ValueError(
                "FI-FI idempotent no-write observation lacks a source statute"
            )
        occurrence_id = _stable_operation_occurrence_id(
            operation_id=operation.op_id,
            source_statute=source_statute,
            sequence=operation.sequence,
            action=operation.action.value,
            target_path=tuple(operation.target.path),
        )
        operation_occurrence = operation_occurrences.get(occurrence_id)
        if operation_occurrence is None:
            raise ValueError(
                "FI-FI idempotent no-write observation has no source operation "
                f"occurrence: {operation.op_id}"
            )
        if operation_occurrence.source_statute != source_statute:
            raise ValueError(
                "FI-FI idempotent no-write source statute disagrees with its "
                f"operation occurrence: {operation.op_id}"
            )
        derived.append(
            FiFiIdempotentRepeatProof(
                rule_id=FI_IDEMPOTENT_REPEAT_RULE_ID,
                operation_occurrence_id=occurrence_id,
                target_path=tuple(observation.target_path),
                before_state_root=observation.before_state_root,
                after_state_root=observation.after_state_root,
                repeat_operation_id=operation.op_id,
                noop_code=observation.noop_code,
            )
        )
    return tuple(derived)


def _derive_normal_no_write_repeat_proofs(
    *,
    observations: Iterable[FiNormalNoWriteObservation],
    operation_occurrences: Mapping[str, FiFiOperationOccurrence],
) -> tuple[FiFiIdempotentRepeatProof, ...]:
    """Promote only source-joined normal-fold repeat observations.

    The normal fold does not own an execution-subject member, so its narrower
    no-write carrier is accepted here only after it has independently proved a
    prior same-target repeal and the source operation occurrence is present.
    Equal state roots alone remain a D5 residual and never mint a repeat proof.
    """

    derived: list[FiFiIdempotentRepeatProof] = []
    for observation in observations:
        if type(observation) is not FiNormalNoWriteObservation:
            raise TypeError("FI-FI normal no-write observations must be typed records")
        if not observation.repeat_proven:
            continue
        matches = tuple(
            item
            for item in operation_occurrences.values()
            if item.operation_id == observation.operation_id
            and item.source_statute == observation.source_statute
        )
        if len(matches) != 1:
            if not matches:
                raise ValueError(
                    "FI-FI normal no-write observation has no source operation "
                    f"occurrence: {observation.operation_id}"
                )
            raise ValueError(
                "FI-FI normal no-write observation has ambiguous source operation "
                f"occurrence: {observation.operation_id}"
            )
        occurrence = matches[0]
        if occurrence.terminal_status not in {"compiled_unlanded", "applied"}:
            raise ValueError(
                "FI-FI normal no-write observation has unsupported operation "
                f"terminal status: {observation.operation_id}"
            )
        if occurrence.action != "repeal":
            raise ValueError(
                "FI-FI normal no-write observation is not joined to a repeal "
                f"operation: {observation.operation_id}"
            )
        if observation.target_path not in occurrence.target_paths:
            raise ValueError(
                "FI-FI normal no-write observation target disagrees with its "
                f"operation occurrence: {observation.operation_id}"
            )
        if observation.operation_id in observation.prior_repeal_operation_ids:
            raise ValueError(
                "FI-FI normal no-write observation lists itself as a prior repeal: "
                f"{observation.operation_id}"
            )
        derived.append(
            FiFiIdempotentRepeatProof(
                rule_id=FI_IDEMPOTENT_REPEAT_RULE_ID,
                operation_occurrence_id=occurrence.operation_occurrence_id,
                target_path=observation.target_path,
                before_state_root=observation.before_state_root,
                after_state_root=observation.after_state_root,
                repeat_operation_id=observation.operation_id,
                noop_code="FI.REPEAL.TARGET_ABSENT_IDEMPOTENT",
            )
        )
    return tuple(derived)


def build_fi_fi_replay_evidence(
    operations: Iterable[LegalOperation],
    write_receipts: Iterable[WriteReceipt],
    migration_events: Iterable[MigrationEvent] = (),
    source_witnesses: Iterable[FiSourceWitnessProjection] = (),
    commensurability: OracleCommensurability | None = None,
    tombstones: Iterable[TombstoneRecord] = (),
    idempotent_repeat_proofs: Iterable[FiFiIdempotentRepeatProof] = (),
    text_patch_match_proofs: Iterable[FiFiTextPatchMatchProof] = (),
    parameter_source_proofs: Iterable[FiFiParameterSourceProof] = (),
    table_selector_proofs: Iterable[FiFiTableSelectorProof] = (),
    first_transition_witnesses: Iterable[FiFiFirstTransitionWitness] = (),
    first_transition_captures: Iterable[FiFiFirstTransitionCapture] = (),
    law_level_text_patch_observations: Iterable[
        LawLevelTextPatchApplyObservation
    ] = (),
    promotion_apply_occurrences: Iterable[FiPromotionApplyOccurrence] = (),
    table_row_cell_match_proofs: Iterable[FiFiTableRowCellMatchProof] = (),
    normal_no_write_observations: Iterable[FiNormalNoWriteObservation] = (),
) -> FiFiReplayEvidence:
    """Project typed replay captures into a conservative FI-FI join index.

    Snapshot/timeline bookkeeping operations and source-less operations are not
    comparison owners: admitting them would make every section appear to have
    an operation merely because a product snapshot was emitted.  A canonical
    source-backed operation is marked ``applied`` only when a receipt with its
    operation id exists; otherwise it remains ``compiled_unlanded`` evidence.
    """

    operation_rows = tuple(operations)
    receipt_rows = tuple(write_receipts)

    receipts_by_operation: dict[str, list[WriteReceipt]] = {}
    for receipt in receipt_rows:
        if not isinstance(receipt, WriteReceipt):
            raise TypeError("FI-FI replay receipts must be WriteReceipt records")
        receipts_by_operation.setdefault(receipt.op_id, []).append(receipt)

    # The promotion apply boundary owns an exact landed receipt even when a
    # replay sink did not copy that receipt into its aggregate product.  Join
    # that typed carrier before projecting operation occurrences; otherwise an
    # operation that demonstrably landed is downgraded to
    # ``compiled_unlanded`` and D5 cannot distinguish a sink omission from a
    # failed write.  Only the normal APPLIED arm is eligible here.  Exception
    # and failed arms retain their own typed terminal evidence and must not be
    # promoted into a write receipt.
    apply_occurrences = tuple(promotion_apply_occurrences)
    for apply_occurrence in apply_occurrences:
        if type(apply_occurrence) is not FiPromotionApplyOccurrence:
            raise TypeError(
                "FI-FI promotion apply occurrences must be typed records"
            )
        if (
            apply_occurrence.terminal_status
            is not FiPromotionApplyTerminalStatus.APPLIED
            or apply_occurrence.landed_write_evidence is None
        ):
            continue
        landed_receipt = apply_occurrence.landed_write_evidence.receipt
        operation = apply_occurrence.operation_frame.legal_operation
        if landed_receipt.op_id != operation.op_id:
            raise ValueError(
                "FI-FI landed promotion receipt disagrees with its typed "
                f"operation frame: {operation.op_id}"
            )
        existing_receipts = (receipts_by_operation[landed_receipt.op_id] if landed_receipt.op_id in receipts_by_operation else ())
        if existing_receipts and landed_receipt not in existing_receipts:
            raise ValueError(
                "FI-FI replay receipt conflicts with the exact landed "
                f"promotion receipt: {landed_receipt.op_id}"
            )
        if not existing_receipts:
            receipts_by_operation[landed_receipt.op_id] = [landed_receipt]

    source_manifestations: dict[str, set[str]] = {}
    for projection in source_witnesses:
        if not isinstance(projection, FiSourceWitnessProjection):
            raise TypeError(
                "FI-FI source witnesses must be FiSourceWitnessProjection records"
            )
        if not projection.qualified or projection.record is None:
            continue
        manifestation_id = projection.record.manifestation.manifestation_id()
        if manifestation_id:
            source_manifestations.setdefault(projection.source_statute, set()).add(
                manifestation_id
            )
    source_manifestation_pairs = tuple(
        sorted(
            (statute_id, next(iter(manifestations)))
            for statute_id, manifestations in source_manifestations.items()
            if len(manifestations) == 1
        )
    )
    source_manifestation_by_statute = dict(source_manifestation_pairs)

    # Canonical timeline ids are minted after the apply fold, while receipts
    # retain the local per-amendment id.  Pre-compute the exact source-anchor
    # operation keys so a shared receipt can never be credited to two repeated
    # writes at the same target.  Ambiguous keys intentionally stay residual.
    operation_key_counts: Counter[
        tuple[SourceAnchor, str, tuple[tuple[str, str], ...]]
    ] = Counter()
    for operation in operation_rows:
        source = operation.source
        if source is None or source.source_anchor is None:
            continue
        operation_key_counts[
            (
                source.source_anchor,
                operation.action.value.casefold(),
                tuple(operation.target.path),
            )
        ] += 1

    occurrences: list[FiFiOperationOccurrence] = []
    for operation in operation_rows:
        if not isinstance(operation, LegalOperation):
            raise TypeError("FI-FI replay operations must be LegalOperation records")
        source = operation.source
        if source is None or not source.statute_id:
            continue
        if operation.op_id.startswith("snapshot_section_"):
            continue
        target_paths: list[tuple[tuple[str, str], ...]] = [tuple(operation.target.path)]
        receipt_rule_ids: list[str] = []
        matched_receipts = (receipts_by_operation[operation.op_id] if operation.op_id in receipts_by_operation else ())
        if not matched_receipts:
            matched_receipts = _source_anchored_receipt_join(
                operation,
                receipts=receipt_rows,
                operation_key_counts=operation_key_counts,
            )
            if matched_receipts:
                receipt_rule_ids.append(FI_RECEIPT_SOURCE_ANCHOR_JOIN_RULE_ID)
        for receipt in matched_receipts:
            for candidate in (
                receipt.bound_target_path,
                receipt.landed_primary_path,
                *receipt.declared_footprint(),
            ):
                if candidate:
                    target_paths.append(tuple(candidate))
            receipt_rule_ids.extend(receipt.named_rule_ids())
        unique_paths = tuple(dict.fromkeys(sorted(target_paths)))
        action = operation.action.value
        primary_path = tuple(operation.target.path)
        removed_paths = tuple(
            path
            for receipt in matched_receipts
            for path in receipt.removed_paths
        )
        replaced_paths = tuple(
            path
            for receipt in matched_receipts
            for path in receipt.replaced_paths
        )
        placeholder_created_paths = tuple(
            path
            for receipt in matched_receipts
            for path in receipt.placeholder_created_paths
        )
        pre_hashes = tuple(
            sorted(
                (key, value)
                for receipt in matched_receipts
                for key, value in receipt.pre_hashes.items()
            )
        )
        post_hashes = tuple(
            sorted(
                (key, value)
                for receipt in matched_receipts
                for key, value in receipt.post_hashes.items()
            )
        )
        text_patch_kind = ""
        text_selector_text = ""
        text_selector_occurrence = 0
        text_patch_replacement = ""
        if operation.text_patch is not None:
            text_patch_kind = operation.text_patch.kind.value
            text_selector_text = operation.text_patch.selector.match_text
            text_selector_occurrence = operation.text_patch.selector.occurrence
            text_patch_replacement = operation.text_patch.replacement or ""
        expected_apply_count = (
            operation.source.expected_apply_count if operation.source is not None else 0
        )
        source_anchor_present = bool(
            operation.source is not None and operation.source.source_anchor is not None
        )
        # The apply boundary is an independent typed owner of the source
        # anchor.  Some recovery/legacy operation producers do not copy the
        # anchor back onto ``LegalOperation.source``; a landed receipt with an
        # exact source anchor still proves the operation's source footing.  Do
        # not infer an anchor from raw text or an operation id: only the typed
        # receipt carrier may widen this boolean.
        if not source_anchor_present:
            source_anchor_present = any(
                receipt.source_anchor is not None for receipt in matched_receipts
            )
        typed_table_payload = _typed_table_payload_present(operation.payload)
        occurrences.append(
            FiFiOperationOccurrence(
                operation_occurrence_id=_stable_operation_occurrence_id(
                    operation_id=operation.op_id,
                    source_statute=source.statute_id,
                    sequence=operation.sequence,
                    action=action,
                    target_path=primary_path,
                ),
                operation_id=operation.op_id,
                source_statute=source.statute_id,
                sequence=operation.sequence,
                action=action,
                target_paths=unique_paths,
                terminal_status="applied" if matched_receipts else "compiled_unlanded",
                receipt_rule_ids=tuple(dict.fromkeys(receipt_rule_ids)),
                source_manifestation_id=source_manifestation_by_statute.get(
                    source.statute_id, ""
                ),
                removed_paths=tuple(dict.fromkeys(removed_paths)),
                replaced_paths=tuple(dict.fromkeys(replaced_paths)),
                placeholder_created_paths=tuple(dict.fromkeys(placeholder_created_paths)),
                pre_hashes=tuple(dict.fromkeys(pre_hashes)),
                post_hashes=tuple(dict.fromkeys(post_hashes)),
                text_patch_kind=text_patch_kind,
                text_selector_text=text_selector_text,
                text_selector_occurrence=text_selector_occurrence,
                text_patch_replacement=text_patch_replacement,
                expected_apply_count=expected_apply_count,
                source_anchor_present=source_anchor_present,
                typed_table_payload=typed_table_payload,
            )
        )
    migrations = tuple(migration_events)
    if not all(isinstance(event, MigrationEvent) for event in migrations):
        raise TypeError("FI-FI replay migrations must be MigrationEvent records")
    tombstone_rows = tuple(tombstones)
    if not all(isinstance(item, TombstoneRecord) for item in tombstone_rows):
        raise TypeError("FI-FI replay tombstones must be TombstoneRecord records")
    supplied_repeat_proofs = tuple(idempotent_repeat_proofs)
    if not all(
        isinstance(item, FiFiIdempotentRepeatProof)
        for item in supplied_repeat_proofs
    ):
        raise TypeError("FI-FI idempotent repeat proofs must be typed records")
    transition_captures = tuple(first_transition_captures)
    if not all(
        isinstance(item, FiFiFirstTransitionCapture)
        for item in transition_captures
    ):
        raise TypeError("FI-FI first-transition captures must be typed records")
    captured_transition_witnesses = tuple(
        capture.prove() for capture in transition_captures
    )
    transition_witnesses = tuple(
        (*first_transition_witnesses, *captured_transition_witnesses)
    )
    if not all(
        isinstance(item, FiFiFirstTransitionWitness) for item in transition_witnesses
    ):
        raise TypeError("FI-FI first-transition witnesses must be typed records")
    supplied_match_proofs = tuple(text_patch_match_proofs)
    if not all(
        isinstance(item, FiFiTextPatchMatchProof) for item in supplied_match_proofs
    ):
        raise TypeError("FI-FI text patch match proofs must be typed records")
    supplied_parameter_proofs = tuple(parameter_source_proofs)
    if not all(
        isinstance(item, FiFiParameterSourceProof)
        for item in supplied_parameter_proofs
    ):
        raise TypeError("FI-FI parameter source proofs must be typed records")
    supplied_table_selector_proofs = tuple(table_selector_proofs)
    if not all(
        isinstance(item, FiFiTableSelectorProof)
        for item in supplied_table_selector_proofs
    ):
        raise TypeError("FI-FI table selector proofs must be typed records")
    supplied_table_row_cell_proofs = tuple(table_row_cell_match_proofs)
    if not all(
        isinstance(item, FiFiTableRowCellMatchProof)
        for item in supplied_table_row_cell_proofs
    ):
        raise TypeError("FI-FI table row/cell proofs must be typed records")
    observations = tuple(law_level_text_patch_observations)
    if not all(
        isinstance(item, LawLevelTextPatchApplyObservation) for item in observations
    ):
        raise TypeError("FI-FI text patch observations must be typed records")
    normal_no_write_rows = tuple(normal_no_write_observations)
    if not all(
        isinstance(item, FiNormalNoWriteObservation)
        for item in normal_no_write_rows
    ):
        raise TypeError("FI-FI normal no-write observations must be typed records")
    occurrence_by_operation = {item.operation_id: item for item in occurrences}
    occurrence_by_id = {
        item.operation_occurrence_id: item for item in occurrences
    }
    # The FI clause parser owns the parameter-family carrier.  Promote it to a
    # source/operation proof only when the same operation has a unique source
    # manifestation and an independently typed source anchor (operation or
    # landed receipt).  A generic text patch, numeric-looking rendered text, or
    # missing anchor remains a D7 residual.
    derived_parameter_proofs: list[FiFiParameterSourceProof] = []
    for operation in operation_rows:
        parameter_update = operation.parameter_update
        if parameter_update is None or operation.source is None:
            continue
        occurrence = occurrence_by_operation.get(operation.op_id)
        if occurrence is None:
            continue
        if not occurrence.source_manifestation_id or not occurrence.source_anchor_present:
            continue
        derived_parameter_proofs.append(
            FiFiParameterSourceProof(
                rule_id=FI_PARAMETER_SOURCE_JOIN_RULE_ID,
                operation_occurrence_id=occurrence.operation_occurrence_id,
                source_statute=occurrence.source_statute,
                source_manifestation_id=occurrence.source_manifestation_id,
                parameter_kind=parameter_update.kind,
                source_anchor_present=True,
                source_clause_digest=parameter_update.source_clause_digest,
            )
        )
    parameter_proof_by_occurrence: dict[str, FiFiParameterSourceProof] = {}
    for proof in (*supplied_parameter_proofs, *derived_parameter_proofs):
        prior = parameter_proof_by_occurrence.get(proof.operation_occurrence_id)
        if prior is not None and prior != proof:
            raise ValueError(
                "FI-FI parameter source proofs conflict for operation occurrence "
                f"{proof.operation_occurrence_id}"
            )
        parameter_proof_by_occurrence[proof.operation_occurrence_id] = proof
    derived_repeat_proofs = _derive_idempotent_repeat_proofs(
        apply_occurrences=apply_occurrences,
        operation_occurrences=occurrence_by_id,
    )
    derived_normal_repeat_proofs = _derive_normal_no_write_repeat_proofs(
        observations=normal_no_write_rows,
        operation_occurrences=occurrence_by_id,
    )
    repeat_proofs: list[FiFiIdempotentRepeatProof] = []
    repeat_proof_by_occurrence: dict[str, FiFiIdempotentRepeatProof] = {}
    for proof in (
        *supplied_repeat_proofs,
        *derived_repeat_proofs,
        *derived_normal_repeat_proofs,
    ):
        prior = repeat_proof_by_occurrence.get(proof.operation_occurrence_id)
        if prior is not None:
            if prior != proof:
                raise ValueError(
                    "FI-FI idempotent repeat proofs conflict for operation "
                    f"occurrence {proof.operation_occurrence_id}"
                )
            continue
        repeat_proof_by_occurrence[proof.operation_occurrence_id] = proof
        repeat_proofs.append(proof)
    observation_proofs: list[FiFiTextPatchMatchProof] = []
    for observation in observations:
        occurrence = occurrence_by_operation.get(observation.op_id)
        if occurrence is None:
            raise ValueError(
                "FI-FI text patch observation has no source operation occurrence: "
                f"{observation.op_id}"
            )
        if (
            not observation.exact_match
            or not observation.matched_paths
            or not observation.preimage_hashes
            or not observation.postimage_hashes
        ):
            # Preserve the typed observation as a residual, but do not mint a
            # proof carrier from a zero/ambiguous selector or a zero-footprint
            # expected-count claim.
            continue
        observation_proofs.append(
            FiFiTextPatchMatchProof(
                rule_id=FI_TEXT_PATCH_MATCH_RULE_ID,
                operation_occurrence_id=occurrence.operation_occurrence_id,
                match_count=observation.match_count,
                expected_match_count=observation.expected_match_count,
                matched_paths=observation.matched_paths,
                preimage_hashes=observation.preimage_hashes,
                postimage_hashes=observation.postimage_hashes,
                source_anchor_present=observation.source_anchor_present,
            )
        )
    return FiFiReplayEvidence(
        operation_occurrences=tuple(occurrences),
        migration_events=migrations,
        source_manifestation_ids=source_manifestation_pairs,
        commensurability=commensurability,
        tombstones=tombstone_rows,
        idempotent_repeat_proofs=tuple(repeat_proofs),
        text_patch_match_proofs=tuple((*supplied_match_proofs, *observation_proofs)),
        parameter_source_proofs=tuple(parameter_proof_by_occurrence.values()),
        table_selector_proofs=supplied_table_selector_proofs,
        table_row_cell_match_proofs=supplied_table_row_cell_proofs,
        first_transition_witnesses=transition_witnesses,
        law_level_text_patch_observations=observations,
        normal_no_write_observations=normal_no_write_rows,
    )


def _join_replay_evidence(
    *,
    replay_evidence: FiFiReplayEvidence | None,
    section_key: str,
    event: SemanticDiffEvent,
) -> tuple[str, str, str, tuple[str, ...], tuple[str, ...]]:
    """Join one event to a unique typed operation and related migrations."""

    if replay_evidence is None:
        return "", "", "", (), ()
    structural_path = _section_event_structural_path(section_key, event)
    if structural_path is None:
        return "", "", "", (), ()
    matches = tuple(
        occurrence
        for occurrence in replay_evidence.operation_occurrences
        if any(
            _operation_covers_event_path(path, structural_path)
            for path in occurrence.target_paths
        )
    )
    migration_ids = tuple(
        sorted(
            {
                migration.event_id
                for migration in replay_evidence.migration_events
                if _operation_covers_event_path(
                    tuple(migration.from_address.path), structural_path
                )
                or _operation_covers_event_path(
                    tuple(migration.to_address.path), structural_path
                )
            }
        )
    )
    if len(matches) != 1:
        return (
            "",
            "",
            "",
            migration_ids,
            ("operation_occurrence_ambiguity",) if len(matches) > 1 else (),
        )
    match = matches[0]
    return (
        match.operation_occurrence_id,
        match.terminal_status,
        match.source_manifestation_id,
        migration_ids,
        (),
    )


def _surface_salience_flags(left_text: str, right_text: str) -> tuple[str, ...]:
    """Return prioritization hints only; these predicates never classify cause."""
    text = f"{left_text}\n{right_text}"
    flags: list[str] = []
    # lawvm-regex: diagnostic salience hint feeding the D7 lint witness and legal_salience_counts report only
    if _NEGATION_SALIENCE_RE.search(text):
        flags.append("negation_candidate")
    # lawvm-regex: diagnostic salience hint feeding the D7 lint witness and legal_salience_counts report only
    if _QUANTITY_SALIENCE_RE.search(text):
        flags.append("quantity_candidate")
    # lawvm-regex: diagnostic salience hint feeding the D7 lint witness and legal_salience_counts report only
    if _DATE_SALIENCE_RE.search(text):
        flags.append("date_candidate")
    # lawvm-regex: diagnostic salience hint feeding the D7 lint witness and legal_salience_counts report only
    if _MODALITY_SALIENCE_RE.search(text):
        flags.append("modality_candidate")
    return tuple(flags)


def _occurrence_for_id(
    replay_evidence: FiFiReplayEvidence | None,
    occurrence_id: str,
) -> FiFiOperationOccurrence | None:
    if replay_evidence is None or not occurrence_id:
        return None
    return next(
        (
            occurrence
            for occurrence in replay_evidence.operation_occurrences
            if occurrence.operation_occurrence_id == occurrence_id
        ),
        None,
    )


def _idempotent_repeat_for_occurrence(
    replay_evidence: FiFiReplayEvidence | None,
    occurrence: FiFiOperationOccurrence | None,
) -> FiFiIdempotentRepeatProof | None:
    if replay_evidence is None or occurrence is None:
        return None
    matches = tuple(
        proof
        for proof in replay_evidence.idempotent_repeat_proofs
        if proof.operation_occurrence_id == occurrence.operation_occurrence_id
        and proof.target_path in occurrence.target_paths
    )
    return matches[0] if len(matches) == 1 else None


def _text_patch_match_for_occurrence(
    replay_evidence: FiFiReplayEvidence | None,
    occurrence: FiFiOperationOccurrence | None,
) -> FiFiTextPatchMatchProof | None:
    if replay_evidence is None or occurrence is None:
        return None
    matches = tuple(
        proof
        for proof in replay_evidence.text_patch_match_proofs
        if proof.operation_occurrence_id == occurrence.operation_occurrence_id
    )
    return matches[0] if len(matches) == 1 else None


def _parameter_source_for_occurrence(
    replay_evidence: FiFiReplayEvidence | None,
    occurrence: FiFiOperationOccurrence | None,
) -> FiFiParameterSourceProof | None:
    if replay_evidence is None or occurrence is None:
        return None
    matches = tuple(
        proof
        for proof in replay_evidence.parameter_source_proofs
        if proof.operation_occurrence_id == occurrence.operation_occurrence_id
    )
    return matches[0] if len(matches) == 1 else None


def _first_transition_for_event(
    replay_evidence: FiFiReplayEvidence | None,
    *,
    event_id: str,
    occurrence: FiFiOperationOccurrence | None,
) -> FiFiFirstTransitionWitness | None:
    if replay_evidence is None:
        return None
    matches = tuple(
        witness
        for witness in replay_evidence.first_transition_witnesses
        if event_id in witness.event_ids
        and (
            occurrence is None
            or witness.operation_occurrence_id == occurrence.operation_occurrence_id
        )
    )
    return matches[0] if len(matches) == 1 else None


def _repeal_witness(
    event: SemanticDiffEvent,
    *,
    structural_path: tuple[tuple[str, str], ...] | None,
    occurrence: FiFiOperationOccurrence | None,
    replay_evidence: FiFiReplayEvidence | None,
    idempotent_repeat_proof: FiFiIdempotentRepeatProof | None = None,
) -> FiFiRepealWitness | None:
    """Build the D5 receipt/tombstone account from typed replay carriers."""

    occurrence_is_repeal = occurrence is not None and occurrence.action == "repeal"
    if event.kind != "editorial_repeal_notice" and not occurrence_is_repeal:
        return None
    target_paths = (
        occurrence.target_paths
        if occurrence is not None
        else ((structural_path,) if structural_path else ())
    )
    if not target_paths:
        return None
    tombstones = tuple(replay_evidence.tombstones) if replay_evidence is not None else ()
    canonical_targets = tuple(_canonical_join_path(path) for path in target_paths)
    matched_tombstones = tuple(
        tombstone
        for tombstone in tombstones
        if any(
            _operation_covers_event_path(target, tuple(tombstone.address.path))
            for target in canonical_targets
        )
    )
    missing: list[str] = []
    if occurrence is None:
        missing.extend(("repeal_operation_join", "mutation_receipt"))
    elif occurrence.terminal_status != "applied":
        missing.append("mutation_receipt")
    if not matched_tombstones:
        missing.append("tombstone_or_lineage")
    if idempotent_repeat_proof is None:
        # The comparison stream does not contain a second execution, so repeat
        # idempotence is explicitly unproved rather than inferred from one receipt.
        missing.append("idempotent_repeat")
    elif occurrence is None or (
        idempotent_repeat_proof.operation_occurrence_id
        != occurrence.operation_occurrence_id
    ):
        missing.append("idempotent_repeat_join")
    footprint = (
        "proved"
        if occurrence is not None
        and occurrence.terminal_status == "applied"
        and (occurrence.replaced_paths or occurrence.removed_paths or occurrence.placeholder_created_paths)
        and occurrence.pre_hashes
        and occurrence.post_hashes
        else "unproved"
        if occurrence is not None
        else "not_observed"
    )
    return FiFiRepealWitness(
        rule_id=FI_REPEAL_TOMBSTONE_RULE_ID,
        operation_occurrence_id=(occurrence.operation_occurrence_id if occurrence else ""),
        target_paths=target_paths,
        removed_paths=occurrence.removed_paths if occurrence else (),
        placeholder_created_paths=(occurrence.placeholder_created_paths if occurrence else ()),
        tombstone_addresses=tuple(str(item.address) for item in matched_tombstones),
        repeat_status=(
            "proved"
            if idempotent_repeat_proof is not None
            and occurrence is not None
            and idempotent_repeat_proof.operation_occurrence_id
            == occurrence.operation_occurrence_id
            else "unproved"
            if occurrence_is_repeal
            else "not_observed"
        ),
        mutation_footprint_status=footprint,
        missing_proofs=tuple(dict.fromkeys(missing)),
    )


def _text_patch_witness(
    *,
    occurrence: FiFiOperationOccurrence | None,
    match_proof: FiFiTextPatchMatchProof | None = None,
) -> FiFiExactTextPatchWitness | None:
    """Build the D6 exact-selector account without rescanning target text."""

    if occurrence is None or not occurrence.text_patch_kind:
        return None
    missing: list[str] = []
    exact_match_status: Literal["proved", "unproved", "not_observed"] = "unproved"
    expected_match_count = occurrence.expected_apply_count
    preimage_hashes = occurrence.pre_hashes
    postimage_hashes = occurrence.post_hashes
    source_anchor_present = occurrence.source_anchor_present
    if match_proof is None:
        missing.append("exact_match_count")
    elif match_proof.operation_occurrence_id != occurrence.operation_occurrence_id:
        missing.append("exact_match_proof_join")
    else:
        exact_match_status = "proved"
        expected_match_count = match_proof.expected_match_count
        preimage_hashes = match_proof.preimage_hashes
        postimage_hashes = match_proof.postimage_hashes
        source_anchor_present = match_proof.source_anchor_present
    if occurrence.terminal_status != "applied":
        missing.append("mutation_receipt")
    if not source_anchor_present:
        missing.append("source_anchor")
    if not preimage_hashes or not postimage_hashes:
        missing.append("preimage_postimage_hash")
    return FiFiExactTextPatchWitness(
        rule_id=FI_EXACT_TEXT_PATCH_RULE_ID,
        operation_occurrence_id=occurrence.operation_occurrence_id,
        selector_text=occurrence.text_selector_text,
        replacement_text=occurrence.text_patch_replacement,
        selector_occurrence=occurrence.text_selector_occurrence,
        expected_match_count=expected_match_count,
        exact_match_status=exact_match_status,
        source_anchor_present=source_anchor_present,
        preimage_hashes=preimage_hashes,
        postimage_hashes=postimage_hashes,
        missing_proofs=tuple(dict.fromkeys(missing)),
    )


def _parameter_witness(
    event: SemanticDiffEvent,
    *,
    statute_id: str,
    occurrence: FiFiOperationOccurrence | None,
    source_proof: FiFiParameterSourceProof | None = None,
) -> FiFiParameterUpdateWitness | None:
    """Build the D7 salience/source-join account as a non-authorizing lint."""

    flags = _surface_salience_flags(event.left_text, event.right_text)
    if not flags or event.kind not in {
        "wording_text_changed",
        "heading_text_changed",
        "intro_text_changed",
        "wrapup_text_changed",
    }:
        return None
    missing: list[str] = []
    typed_operation = source_proof is not None
    if not typed_operation:
        missing.append("typed_parameter_operation")
    source_manifestation = (
        source_proof.source_manifestation_id
        if source_proof is not None
        else occurrence.source_manifestation_id
        if occurrence
        else ""
    )
    if not source_manifestation:
        missing.append("source_manifestation_join")
    source_anchor_present = (
        source_proof.source_anchor_present
        if source_proof is not None
        else occurrence.source_anchor_present
        if occurrence
        else False
    )
    if not source_anchor_present:
        missing.append("source_anchor")
    # A quantity/date/modal surface flag is only a prioritisation hint.  The
    # source parser still has to emit a parameter-specific operation.
    if source_proof is None:
        missing.append("parameter_source_join")
    return FiFiParameterUpdateWitness(
        rule_id=FI_PARAMETER_UPDATE_RULE_ID,
        salience_flags=flags,
        operation_occurrence_id=(occurrence.operation_occurrence_id if occurrence else ""),
        source_statute=(
            source_proof.source_statute
            if source_proof is not None
            else occurrence.source_statute
            if occurrence
            else statute_id
        ),
        source_manifestation_id=source_manifestation,
        source_anchor_present=source_anchor_present,
        typed_parameter_operation=typed_operation,
        missing_proofs=tuple(dict.fromkeys(missing)),
    )


def _checkpoint_witness(
    commensurability: OracleCommensurability | None,
) -> FiFiCheckpointWitness | None:
    """Project the typed D9 checkpoint metadata for non-commensurate rows."""

    if commensurability is None or commensurability.status is OracleCommensurabilityStatus.EXACT_COMMENSURATE:
        return None
    missing: list[str] = []
    if not commensurability.source_account_head:
        missing.append("source_bundle_head")
    if not commensurability.effect_event_id:
        missing.append("last_effect_event")
    if not commensurability.observed_manifestation_id:
        missing.append("oracle_manifestation")
    # The current checkpoint carrier's effect event is the latest typed common
    # boundary available to this comparison.  Keep that fact explicit instead
    # of pretending a later event was selected from raw Finlex text.
    latest_common = commensurability.effect_event_id
    if not latest_common:
        missing.append("latest_common_event")
    if not commensurability.checkpoint_proof:
        missing.append("checkpoint_proof")
    return FiFiCheckpointWitness(
        rule_id=FI_TEMPORAL_CHECKPOINT_RULE_ID,
        status=commensurability.status.value,
        source_account_head=commensurability.source_account_head,
        last_effect_event_id=commensurability.effect_event_id,
        oracle_manifestation_id=commensurability.observed_manifestation_id,
        oracle_version_tag=commensurability.keeper_version_tag,
        latest_common_event_id=latest_common,
        proof_id=(
            commensurability.checkpoint_proof.proof_id
            if commensurability.checkpoint_proof is not None
            else ""
        ),
        reason=commensurability.reason or commensurability.status.value,
        missing_proofs=tuple(dict.fromkeys(missing)),
    )


def _event_id(statute_id: str, section_key: str, event: SemanticDiffEvent) -> str:
    payload = {
        "rule_id": FI_FI_ATTRIBUTION_RULE_ID,
        "statute_id": statute_id,
        "section_key": section_key,
        "kind": event.kind,
        "path": list(_event_path(event)),
        "match_basis": event.match_basis,
        "unit_kind": event.unit_kind,
        "unit_label": event.unit_label,
        "facet_kind": event.facet_kind,
        "left_text": event.left_text,
        "right_text": event.right_text,
    }
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return f"fi-fi-event:{digest[:32]}"


def _ctsf_serialized_mass(left: CTSFNode | None, right: CTSFNode | None) -> int | None:
    if left is None and right is None:
        return 0
    left_text = json.dumps(left.to_dict() if left is not None else {}, ensure_ascii=False, sort_keys=True)
    right_text = json.dumps(right.to_dict() if right is not None else {}, ensure_ascii=False, sort_keys=True)
    return int(Indel.distance(left_text, right_text))


def _semantic_child_for_path(
    root: SemanticStructureNode | None,
    path: tuple[str, ...],
) -> tuple[SemanticStructureNode | None, SemanticStructureNode | None]:
    """Resolve one typed semantic path and its parent without raw-text lookup."""

    if root is None or not path:
        return None, None
    root_token = f"{root.kind}:{root.label}"
    if path[0] != root_token:
        return None, None
    current = root
    parent: SemanticStructureNode | None = None
    for token in path[1:]:
        kind, separator, label = token.partition(":")
        if not separator:
            return None, None
        child = next(
            (
                candidate
                for candidate in current.children
                if candidate.kind == kind and candidate.label == label
            ),
            None,
        )
        if child is None:
            return None, None
        parent, current = current, child
    return parent, current


def _semantic_node_for_path(
    root: SemanticStructureNode | None,
    path: tuple[str, ...],
) -> SemanticStructureNode | None:
    """Resolve a typed semantic node, including the root path itself."""

    if root is None or not path:
        return None
    if path == (f"{root.kind}:{root.label}",):
        return root
    _, node = _semantic_child_for_path(root, path)
    return node


def _table_row_value(row: TableRow) -> str:
    """Return one normalized logical row value without using visual layout."""

    raw = " ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
    return ctsf_normalize_wording(raw)


def _table_row_entries(table: TableBody) -> tuple[tuple[str, str], ...]:
    return tuple((row.row_key.value, _table_row_value(row)) for row in table.rows)


def _digest_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _digest_entries(
    entries: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    return tuple((key, _digest_text(value)) for key, value in entries)


def _unmatched_digest_pairs(
    left: tuple[tuple[str, str], ...],
    right: tuple[tuple[str, str], ...],
) -> tuple[tuple[tuple[str, str], ...], tuple[tuple[str, str], ...]]:
    """Return content-addressed unmatched entries without treating keys as identity."""

    remaining = Counter(digest for _key, digest in right)
    unmatched_left: list[tuple[str, str]] = []
    for entry in left:
        digest = entry[1]
        if remaining[digest]:
            remaining[digest] -= 1
        else:
            unmatched_left.append(entry)
    unmatched_right: list[tuple[str, str]] = []
    consumed: Counter[str] = Counter()
    for entry in right:
        digest = entry[1]
        if consumed[digest] < remaining[digest]:
            consumed[digest] += 1
            unmatched_right.append(entry)
    # ``remaining`` counts unmatched occurrences after the left-side pass;
    # the second pass above emits exactly those occurrences in right order.
    return tuple(unmatched_left), tuple(unmatched_right)


def _table_cell_entry_digests(
    table: TableBody,
) -> tuple[tuple[str, str, str], ...]:
    return tuple(
        (
            row.row_key.value,
            cell.column_key,
            _digest_text(ctsf_normalize_wording(cell.text)),
        )
        for row in table.rows
        for cell in row.cells
    )


def _counterpart_entry_digests(
    paths: tuple[tuple[str, ...], ...],
    values: tuple[str, ...],
) -> tuple[tuple[str, str], ...]:
    if len(paths) != len(values):
        raise ValueError(
            "counterpart paths and values must have equal length: "
            f"{len(paths)} paths vs {len(values)} values"
        )
    return tuple(
        (
            "/".join(path) if path else f"counterpart:{index}",
            _digest_text(value),
        )
        for index, (path, value) in enumerate(zip(paths, values, strict=True))
    )


def _table_digest(entries: tuple[tuple[str, str], ...]) -> str:
    # Digest logical row values, not the table's local row-key basis.  A flat
    # counterpart intentionally has positional keys while a table may expose
    # named anchors; exact content should therefore produce the same digest.
    payload = "\n".join(value for _key, value in entries)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _table_preview(values: Sequence[str]) -> tuple[str, ...]:
    if len(values) <= 6:
        return tuple(values)
    return tuple(values[:3]) + ("…",) + tuple(values[-3:])


def _semantic_node_value(node: SemanticStructureNode) -> str:
    wording = next((facet for facet in node.facets if facet.kind == "wording"), None)
    return ctsf_normalize_wording(
        wording.text if wording is not None else node.text,
        label=node.label, ordinal_reader=fi_printed_ordinal_wording,
    )


def _table_anchor_intro_elision(
    table_values: tuple[str, ...],
    counterpart_values: tuple[str, ...],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Elide one typed table/list introduction from a counterpart anchor.

    A small FI source shape places prose such as ``... ovat seuraavat:`` and
    the first logical row in the same subsection.  The table carries that row
    as a cell value, while the flat counterpart carries the introduction as a
    prefix on its anchor node.  Only an exact, length-preserving suffix proof
    admits the comparison-only elision; replay state and source payloads are
    untouched.
    """

    if len(table_values) != len(counterpart_values) or not counterpart_values:
        return counterpart_values, ()
    if counterpart_values == table_values:
        return counterpart_values, ()
    prefix, separator, first_row = counterpart_values[0].partition(":")
    if not separator or first_row != table_values[0]:
        return counterpart_values, ()
    if not ctsf_normalize_wording(prefix).casefold().endswith("seuraavat"):
        return counterpart_values, ()
    if counterpart_values[1:] != table_values[1:]:
        return counterpart_values, ()
    return table_values, (FI_TABLE_ANCHOR_INTRO_ELISION_RULE_ID,)


def _counterpart_runs(
    root: SemanticStructureNode | None,
    path: tuple[str, ...],
) -> tuple[tuple[tuple[str, ...], ...], ...]:
    """Return typed child runs that may be the table's flat counterpart.

    The first candidate is the same node's direct semantic children.  The
    second is the sibling run following the same labelled node, which covers
    the FI pattern where one subsection introduces a table and later
    subsections carry its rows.
    """

    if root is None or not path:
        return ()
    node = _semantic_node_for_path(root, path)
    candidates: list[tuple[tuple[str, ...], ...]] = []
    if node is not None:
        children = tuple(child for child in node.children if not is_semantic_facet_kind(child.kind))
        if children:
            candidates.append(
                tuple(path + (f"{child.kind}:{child.label}",) for child in children)
            )
    if len(path) > 1:
        parent = _semantic_node_for_path(root, path[:-1])
        if parent is not None:
            token = path[-1]
            siblings = tuple(
                child
                for child in parent.children
                if not is_semantic_facet_kind(child.kind)
            )
            for index, child in enumerate(siblings):
                if f"{child.kind}:{child.label}" == token and index + 1 < len(siblings):
                    # Some Finnish tables put the caption and first logical
                    # row in the same subsection that owns the table facet;
                    # the remaining rows are its following siblings.  Keep
                    # the anchor in a separate typed candidate so exact
                    # coverage can be proved without treating an ordinal
                    # shift as identity.
                    candidates.append(
                        tuple(
                            path[:-1] + (f"{sibling.kind}:{sibling.label}",)
                            for sibling in siblings[index:]
                        )
                    )
                    candidates.append(
                        tuple(
                            path[:-1] + (f"{sibling.kind}:{sibling.label}",)
                            for sibling in siblings[index + 1 :]
                        )
                    )
                    break
    return tuple(candidates)


def _table_projection_witnesses(
    comparison: StructuralSectionComparison,
    *,
    statute_id: str,
) -> tuple[FiFiTableProjectionWitness, ...]:
    """Build typed table/list witnesses without changing semantic events."""

    witnesses: list[FiFiTableProjectionWitness] = []
    for table_side, table_root, counterpart_root in (
        ("replay", comparison.replay, comparison.oracle),
        ("oracle", comparison.oracle, comparison.replay),
    ):
        if table_root is None:
            continue
        stack: list[tuple[SemanticStructureNode, tuple[str, ...]]] = [
            (table_root, (f"{table_root.kind}:{table_root.label}",))
        ]
        while stack:
            node, path = stack.pop()
            for facet in node.facets:
                for table in facet.tables:
                    if not table.rows:
                        continue
                    table_entries = _table_row_entries(table)
                    table_values = tuple(value for _, value in table_entries)
                    candidates = _counterpart_runs(counterpart_root, path)
                    counterpart_paths: tuple[tuple[str, ...], ...] = ()
                    counterpart_values: tuple[str, ...] = ()
                    coverage: Literal[
                        "exact_sequence", "content_mismatch", "counterpart_absent"
                    ] = "counterpart_absent"
                    normalization_rule_ids: tuple[str, ...] = ()
                    for candidate_paths in candidates:
                        # Keep path/value sequences positionally aligned: a
                        # missing node drops that path rather than truncating
                        # a later value onto an earlier path key.
                        resolved_paths: list[tuple[str, ...]] = []
                        values_list: list[str] = []
                        for candidate_path in candidate_paths:
                            candidate_node = _semantic_node_for_path(
                                counterpart_root, candidate_path
                            )
                            if candidate_node is not None:
                                resolved_paths.append(candidate_path)
                                values_list.append(_semantic_node_value(candidate_node))
                        values = tuple(values_list)
                        resolved = tuple(resolved_paths)
                        comparable_values, candidate_rule_ids = _table_anchor_intro_elision(
                            table_values, values
                        )
                        if comparable_values == table_values:
                            counterpart_paths = resolved
                            # Store the proof's comparable sequence for the
                            # digest/preview.  The raw anchor wording remains
                            # available on the semantic event witness, while
                            # this carrier must demonstrate equal logical rows.
                            counterpart_values = comparable_values
                            coverage = "exact_sequence"
                            normalization_rule_ids = candidate_rule_ids
                            break
                        if not counterpart_values or abs(len(values) - len(table_values)) < abs(
                            len(counterpart_values) - len(table_values)
                        ):
                            counterpart_paths = resolved
                            counterpart_values = values
                            coverage = "content_mismatch"
                    row_keys = tuple(key for key, _ in table_entries)
                    cell_selector_keys = tuple(
                        sorted(
                            {
                                cell.column_key
                                for row in table.rows
                                for cell in row.cells
                            }
                        )
                    )
                    row_entry_digests = _digest_entries(table_entries)
                    counterpart_entry_digests = _counterpart_entry_digests(
                        counterpart_paths,
                        counterpart_values,
                    )
                    covered_paths = (path,) + counterpart_paths
                    witnesses.append(
                        FiFiTableProjectionWitness(
                            rule_id=FI_TABLE_PROJECTION_RULE_ID,
                            statute_id=statute_id,
                            semantic_path=path,
                            table_side=table_side,
                            table_id=table.table_id,
                            row_count=len(table_entries),
                            row_digest=_table_digest(table_entries),
                            row_key_preview=_table_preview(row_keys),
                            counterpart_paths=counterpart_paths,
                            counterpart_digest=_table_digest(
                                tuple((str(index), value) for index, value in enumerate(counterpart_values))
                            )
                            if counterpart_values
                            else "",
                            counterpart_preview=_table_preview(counterpart_values),
                            coverage=coverage,
                            covered_paths=covered_paths,
                            normalization_rule_ids=normalization_rule_ids,
                            row_selector_keys=row_keys,
                            cell_selector_keys=cell_selector_keys,
                            row_entry_digests=row_entry_digests,
                            counterpart_entry_digests=counterpart_entry_digests,
                            cell_entry_digests=_table_cell_entry_digests(table),
                        )
                    )
            for child in reversed(node.children):
                if not is_semantic_facet_kind(child.kind):
                    stack.append((child, path + (f"{child.kind}:{child.label}",)))
    return tuple(witnesses)


def _table_witnesses_for_event(
    witnesses: tuple[FiFiTableProjectionWitness, ...],
    event_path: tuple[str, ...],
) -> tuple[FiFiTableProjectionWitness, ...]:
    return tuple(witness for witness in witnesses if witness.applies_to(event_path))


def _derive_table_selector_proofs(
    witnesses: tuple[FiFiTableProjectionWitness, ...],
    replay_evidence: FiFiReplayEvidence | None,
) -> tuple[FiFiTableSelectorProof, ...]:
    """Promote uniquely joined typed table payloads into D8 selector proofs.

    The join is intentionally narrow: only a replay-side witness with a
    non-empty row selector can be owned by exactly one *applied*,
    source-anchored operation whose canonical payload contains a table and
    whose typed target covers the witness path.  Missing anchors, source
    manifestations, payload ownership, or uniqueness leave the residual in
    place.  No comparison text or oracle rendering participates in this
    promotion.
    """

    if replay_evidence is None:
        return ()
    derived: list[FiFiTableSelectorProof] = []
    for witness in witnesses:
        if witness.table_side != "replay" or not witness.row_selector_keys:
            continue
        structural_path = _semantic_structural_path(witness.semantic_path)
        if structural_path is None:
            continue
        matches = tuple(
            occurrence
            for occurrence in replay_evidence.operation_occurrences
            if occurrence.terminal_status == "applied"
            and occurrence.typed_table_payload
            and occurrence.source_manifestation_id
            and occurrence.source_anchor_present
            and any(
                _operation_covers_event_path(path, structural_path)
                for path in occurrence.target_paths
            )
        )
        if len(matches) != 1:
            continue
        occurrence = matches[0]
        derived.append(
            FiFiTableSelectorProof(
                rule_id=FI_TABLE_SELECTOR_RULE_ID,
                table_witness_id=witness.witness_id,
                selector_kind="row",
                selector_keys=witness.row_selector_keys,
                source_manifestation_id=occurrence.source_manifestation_id,
                source_anchor_present=True,
            )
        )
    return tuple(derived)


def _derive_table_row_cell_match_proofs(
    witnesses: tuple[FiFiTableProjectionWitness, ...],
    replay_evidence: FiFiReplayEvidence | None,
) -> tuple[FiFiTableRowCellMatchProof, ...]:
    """Promote exact typed table/list row digests into D8 match proofs.

    This is narrower than the selector join: both typed projections must
    already have an exact ordered row sequence, and one applied, source-
    anchored operation must own the replay table payload.  A content mismatch
    cannot be repaired by this producer; it remains a row/cell residual for
    adjudication.  No rendered/oracle text is inspected here.
    """

    if replay_evidence is None:
        return ()
    derived: list[FiFiTableRowCellMatchProof] = []
    for witness in witnesses:
        if (
            witness.table_side != "replay"
            or witness.coverage != "exact_sequence"
            or not witness.row_entry_digests
            or not witness.counterpart_entry_digests
            or tuple(digest for _key, digest in witness.row_entry_digests)
            != tuple(digest for _key, digest in witness.counterpart_entry_digests)
        ):
            continue
        structural_path = _semantic_structural_path(witness.semantic_path)
        if structural_path is None:
            continue
        matches = tuple(
            occurrence
            for occurrence in replay_evidence.operation_occurrences
            if occurrence.terminal_status == "applied"
            and occurrence.typed_table_payload
            and occurrence.source_manifestation_id
            and occurrence.source_anchor_present
            and any(
                _operation_covers_event_path(path, structural_path)
                for path in occurrence.target_paths
            )
        )
        if len(matches) != 1:
            continue
        occurrence = matches[0]
        derived.append(
            FiFiTableRowCellMatchProof(
                rule_id=FI_TABLE_ROW_CELL_MATCH_RULE_ID,
                table_witness_id=witness.witness_id,
                row_selector_keys=witness.row_selector_keys,
                cell_selector_keys=witness.cell_selector_keys,
                table_row_digests=witness.row_entry_digests,
                counterpart_row_digests=witness.counterpart_entry_digests,
                source_manifestation_id=occurrence.source_manifestation_id,
                source_anchor_present=True,
            )
        )
    return tuple(derived)


def _attach_table_selector_proofs(
    witnesses: tuple[FiFiTableProjectionWitness, ...],
    proofs: tuple[FiFiTableSelectorProof, ...],
) -> tuple[FiFiTableProjectionWitness, ...]:
    """Attach only exact witness-id/key selector proofs.

    A proof for a different table, or keys not owned by the typed table
    witness, remains unjoined evidence and cannot clear ``typed_table_selector``.
    """

    attached: list[FiFiTableProjectionWitness] = []
    for witness in witnesses:
        selector_ids: list[str] = []
        for proof in proofs:
            if proof.table_witness_id != witness.witness_id:
                continue
            owned_keys = (
                set(witness.row_selector_keys)
                if proof.selector_kind in {"row", "schedule_entry"}
                else set(witness.cell_selector_keys)
            )
            if set(proof.selector_keys).issubset(owned_keys):
                selector_ids.append(proof.proof_id)
        attached.append(
            replace(
                witness,
                selector_proof_ids=tuple(dict.fromkeys(selector_ids)),
            )
        )
    return tuple(attached)


def _attach_table_row_cell_match_proofs(
    witnesses: tuple[FiFiTableProjectionWitness, ...],
    proofs: tuple[FiFiTableRowCellMatchProof, ...],
) -> tuple[FiFiTableProjectionWitness, ...]:
    """Attach only source-anchored exact row/cell digest proofs."""

    attached: list[FiFiTableProjectionWitness] = []
    for witness in witnesses:
        proof_ids: list[str] = []
        for proof in proofs:
            if proof.table_witness_id != witness.witness_id:
                continue
            if not witness.row_entry_digests or not witness.counterpart_entry_digests:
                continue
            if tuple(digest for _key, digest in proof.table_row_digests) != tuple(
                digest for _key, digest in witness.row_entry_digests
            ):
                continue
            if tuple(digest for _key, digest in proof.counterpart_row_digests) != tuple(
                digest for _key, digest in witness.counterpart_entry_digests
            ):
                continue
            if not set(proof.row_selector_keys).issubset(set(witness.row_selector_keys)):
                continue
            if not set(proof.cell_selector_keys).issubset(set(witness.cell_selector_keys)):
                continue
            proof_ids.append(proof.proof_id)
        attached.append(
            replace(
                witness,
                row_cell_proof_ids=tuple(dict.fromkeys(proof_ids)),
            )
        )
    return tuple(attached)


def _source_furniture_witness(
    event: SemanticDiffEvent,
    *,
    comparison: StructuralSectionComparison,
) -> FiFiSourceFurnitureWitness | None:
    """Return a self-validating source-furniture candidate, if one exists.

    This deliberately consumes the typed semantic event and both side texts.
    It does not scan source bytes, broaden a target, or authorize a mutation.
    The formula must be either the complete trailing source-only child or a
    suffix whose removal produces the exact oracle-side wording.
    """

    event_kind = event.kind
    if event_kind not in {"unit_missing_right", "wording_text_changed"}:
        return None
    left_text = event.left_text
    right_text = event.right_text
    stripped_left = strip_promulgation_closure_tail(left_text)
    if stripped_left == left_text:
        return None
    if event_kind == "unit_missing_right":
        if stripped_left:
            return None
    elif " ".join(stripped_left.split()) != " ".join(right_text.split()):
        return None

    path = _event_path(event)
    parent, node = _semantic_child_for_path(comparison.replay, path)
    if parent is None or node is None:
        return None
    if node.kind != event.unit_kind:
        return None
    if node.label != event.unit_label:
        return None
    addressable_children = tuple(
        child
        for child in parent.children
        if child.kind not in {"heading", "intro", "wrapUp"}
    )
    if not addressable_children or addressable_children[-1] is not node:
        return None
    return FiFiSourceFurnitureWitness(
        rule_id=FI_SOURCE_FURNITURE_RULE_ID,
        semantic_path=path,
        source_text=left_text,
        oracle_text=right_text,
    )


def _event_ctsf_equality_witness(
    event: SemanticDiffEvent,
    *,
    account: SemanticEventAccount,
) -> FiFiEventCTSFEqualityWitness | None:
    """Prove event-local CTSF equality without weakening section accounting.

    The semantic diff can retain a heading event because its heading lane only
    applies heading normalization, while CTSF also applies the wording
    presentation grammar (for example, a line-break hyphen).  This helper
    consumes only the typed event fields and emits a witness when both sides
    are non-empty and normalize to exactly the same event text.  Empty
    structural events and genuine wording changes remain unresolved.
    """

    event_kind = event.kind
    if event_kind not in {
        "wording_text_changed",
        "heading_text_changed",
        "intro_text_changed",
        "wrapup_text_changed",
    }:
        return None
    left_text = account.left_text
    right_text = account.right_text
    if not left_text or not right_text or left_text == right_text:
        return None
    heading = event.is_heading
    label = event.unit_label
    left_normalized = account.left_ctsf_text
    right_normalized = account.right_ctsf_text
    if not left_normalized or not account.ctsf_equal:
        return None
    return FiFiEventCTSFEqualityWitness(
        rule_id=FI_EVENT_CTSF_EQUALITY_RULE_ID,
        semantic_path=_event_path(event),
        event_kind=event_kind,
        unit_label=label,
        heading=heading,
        left_normalized_text=left_normalized,
        right_normalized_text=right_normalized,
    )


def _source_text_quality_witness(
    event: SemanticDiffEvent,
    *,
    source_manifestation_id: str = "",
) -> FiFiSourceTextQualityWitness | None:
    """Recognize a narrow source-quality candidate without classifying it.

    The candidate is deliberately stricter than a character-distance hint:
    both spans must be long, preserve their digit sequence, have the same word
    population/order except for one alphabetic token, and that token must differ
    by exactly one character.  Legal cue words are excluded because a one-word
    negation/modality change is legally salient even when its edit mass is tiny.
    This helper consumes the typed event only; it never scans source bytes or
    chooses a replay operation.
    """

    event_kind = event.kind
    if event_kind not in {
        "wording_text_changed",
        "heading_text_changed",
        "intro_text_changed",
        "wrapup_text_changed",
    }:
        return None
    left_text = event.left_text
    right_text = event.right_text
    if min(len(left_text), len(right_text)) < 80:
        return None
    if tuple(character for character in left_text if character.isdigit()) != tuple(
        character for character in right_text if character.isdigit()
    ):
        return None
    left_tokens = _SOURCE_TEXT_TOKEN_RE.findall(left_text)
    right_tokens = _SOURCE_TEXT_TOKEN_RE.findall(right_text)
    if len(left_tokens) != len(right_tokens):
        return None
    differing = [
        (left_token, right_token)
        for left_token, right_token in zip(left_tokens, right_tokens, strict=True)
        if left_token != right_token
    ]
    if len(differing) != 1:
        return None
    left_token, right_token = differing[0]
    # ``findall`` is typed as ``str | tuple[str, ...]``; this prefilter has no groups.
    if not isinstance(left_token, str) or not isinstance(right_token, str):
        return None
    if (
        len(left_token) < 4
        or len(left_token) != len(right_token)
        or left_token.casefold() in _SOURCE_TEXT_PROTECTED_TOKENS
        or right_token.casefold() in _SOURCE_TEXT_PROTECTED_TOKENS
    ):
        return None
    if (
        sum(
            left_char != right_char
            for left_char, right_char in zip(left_token, right_token, strict=True)
        )
        != 1
    ):
        return None
    return FiFiSourceTextQualityWitness(
        rule_id=FI_SOURCE_TEXT_QUALITY_RULE_ID,
        semantic_path=_event_path(event),
        event_kind=event_kind,
        candidate_kind="single_alphabetic_substitution",
        left_text_digest="sha256:" + hashlib.sha256(left_text.encode("utf-8")).hexdigest(),
        right_text_digest="sha256:" + hashlib.sha256(right_text.encode("utf-8")).hexdigest(),
        changed_left_token=left_token,
        changed_right_token=right_token,
        source_manifestation_id=source_manifestation_id,
    )


def _alignment_ordinal_witness(
    event: SemanticDiffEvent,
    *,
    source_manifestation_id: str = "",
    source_text_quality_witness: FiFiSourceTextQualityWitness | None = None,
) -> FiFiAlignmentOrdinalWitness | None:
    """Own ordinal-fallback pairings as bounded, unresolved evidence."""

    if event.match_basis != "ordinal_fallback":
        return None
    left_text = event.left_text
    right_text = event.right_text
    left_alphanumeric = "".join(character.casefold() for character in left_text if character.isalnum())
    right_alphanumeric = "".join(character.casefold() for character in right_text if character.isalnum())
    left_digits = "".join(character for character in left_text if character.isdigit())
    right_digits = "".join(character for character in right_text if character.isdigit())
    left_letters = "".join(character.casefold() for character in left_text if character.isalpha())
    right_letters = "".join(character.casefold() for character in right_text if character.isalpha())
    if source_text_quality_witness is not None:
        profile: Literal[
            "single_token_source_quality_candidate",
            "punctuation_or_spacing",
            "citation_digit_discrepancy",
            "mixed_surface",
        ] = "single_token_source_quality_candidate"
    elif left_alphanumeric == right_alphanumeric:
        profile = "punctuation_or_spacing"
    elif left_digits != right_digits and left_letters == right_letters:
        profile = "citation_digit_discrepancy"
    else:
        profile = "mixed_surface"
    return FiFiAlignmentOrdinalWitness(
        rule_id=FI_ALIGNMENT_ORDINAL_RULE_ID,
        semantic_path=_event_path(event),
        event_kind=event.kind,
        match_basis="ordinal_fallback",
        change_profile=profile,
        left_text_digest="sha256:" + hashlib.sha256(left_text.encode("utf-8")).hexdigest(),
        right_text_digest="sha256:" + hashlib.sha256(right_text.encode("utf-8")).hexdigest(),
        left_preview=left_text[:400],
        right_preview=right_text[:400],
        left_digit_sequence=left_digits,
        right_digit_sequence=right_digits,
        source_manifestation_id=source_manifestation_id,
        related_source_quality_rule_id=(
            source_text_quality_witness.rule_id
            if source_text_quality_witness is not None
            else ""
        ),
    )


def _coordinate(
    *,
    mode: str,
    selector_mode: str,
    as_of: str | None,
    oracle_cutoff: str = "",
    oracle_version_amendment_id: str = "",
    oracle_version_tag: str = "",
    source_bundle_version_id: str = "",
    prior_history_status: str = "",
    oracle_manifestation_id: str = "",
) -> FiFiStateCoordinate:
    return FiFiStateCoordinate(
        mode=mode,
        selector_mode=selector_mode,
        as_of=as_of or "",
        oracle_cutoff=oracle_cutoff,
        oracle_version_amendment_id=oracle_version_amendment_id,
        oracle_version_tag=oracle_version_tag,
        source_bundle_version_id=source_bundle_version_id,
        prior_history_status=prior_history_status,
        oracle_manifestation_id=oracle_manifestation_id,
    )


def _state_indexes(
    *,
    coordinate: FiFiStateCoordinate,
    comparison: StructuralSectionComparison,
) -> tuple[StateIndex, StateIndex]:
    """Build only coordinates we can prove from the selected artifacts."""
    oracle_selection = (
        comparison.amb_witness if comparison.amb_alternate_match else None
    )
    return (
        StateIndex(as_of=coordinate.as_of or None),
        StateIndex(
            as_of=coordinate.oracle_cutoff or None,
            version_amendment_id=coordinate.oracle_version_amendment_id or None,
            version_selection=oracle_selection,
        ),
    )


def _classify_event(
    event: SemanticDiffEvent,
    *,
    comparison: StructuralSectionComparison,
    report: CTSFResidualReport,
    source_furniture_witness: FiFiSourceFurnitureWitness | None = None,
    event_ctsf_witness: FiFiEventCTSFEqualityWitness | None = None,
    table_projection_witnesses: tuple[FiFiTableProjectionWitness, ...] = (),
    commensurability: OracleCommensurability | None = None,
) -> FiFiCause:
    """Conservative evidence classification; never infer a replay bug."""
    if report.state_index_residuals:
        return FiFiCause.STATE_INDEX
    if source_furniture_witness is not None:
        return FiFiCause.REPRESENTATION_ONLY
    if any(witness.exact for witness in table_projection_witnesses):
        return FiFiCause.REPRESENTATION_ONLY
    if event_ctsf_witness is not None:
        return FiFiCause.REPRESENTATION_ONLY
    if comparison.exact_text_relayout or comparison.seg_displacement_match:
        return FiFiCause.REPRESENTATION_ONLY
    if comparison.amb_alternate_match:
        return FiFiCause.TEMPORAL_MISMATCH
    if event.kind == "editorial_repeal_notice":
        return FiFiCause.REPRESENTATION_ONLY
    if report.verdict.get("cnf_unsupported", 0):
        return FiFiCause.CNF_UNSUPPORTED
    if report.ctsf_equal is True:
        return FiFiCause.REPRESENTATION_ONLY
    # A typed checkpoint mismatch is a terminal comparison disposition only
    # after stronger event-local evidence has been considered.  It does not
    # claim that replay is correct; it says the two selected manifestations
    # are not the same legal-time/source population, so this event cannot be
    # billed as a replay defect at this checkpoint.
    if (
        commensurability is not None
        and commensurability.status
        is not OracleCommensurabilityStatus.EXACT_COMMENSURATE
    ):
        return FiFiCause.TEMPORAL_MISMATCH
    # Every comparison event must have an accountable owner. This terminal
    # residual is deliberately not a replay diagnosis: it records that the
    # source/operation/transition proof needed to decide the row is absent.
    # The original event text, typed alignment basis, and missing-proof list
    # remain carried for external adjudication.
    return FiFiCause.SOURCE_FOOTING_GAP


def _evidence_reason(
    event: SemanticDiffEvent,
    *,
    comparison: StructuralSectionComparison,
    report: CTSFResidualReport,
    source_furniture_witness: FiFiSourceFurnitureWitness | None = None,
    event_ctsf_witness: FiFiEventCTSFEqualityWitness | None = None,
    source_text_quality_witness: FiFiSourceTextQualityWitness | None = None,
    table_projection_witnesses: tuple[FiFiTableProjectionWitness, ...] = (),
    commensurability: OracleCommensurability | None = None,
) -> FiFiEvidenceReason:
    """Name the strongest current evidence without promoting a cause."""

    if report.state_index_residuals:
        return FiFiEvidenceReason.STATE_INDEX_RESIDUAL
    if source_furniture_witness is not None:
        return FiFiEvidenceReason.SOURCE_FURNITURE_CANDIDATE
    if any(witness.exact for witness in table_projection_witnesses):
        return FiFiEvidenceReason.TABLE_PROJECTION_CANDIDATE
    if event_ctsf_witness is not None:
        return FiFiEvidenceReason.EVENT_CTSF_EQUAL
    if source_text_quality_witness is not None:
        return FiFiEvidenceReason.SOURCE_TEXT_QUALITY_CANDIDATE
    if comparison.exact_text_relayout:
        return FiFiEvidenceReason.EXACT_TEXT_RELAYOUT
    if comparison.seg_displacement_match:
        return FiFiEvidenceReason.SEGMENTATION_DISPLACEMENT
    if comparison.amb_alternate_match:
        return FiFiEvidenceReason.AMBIGUOUS_ORACLE_MATCH
    if any(witness.row_cell_residual is not None for witness in table_projection_witnesses):
        return FiFiEvidenceReason.TABLE_ROW_CELL_UNPROVED
    if report.verdict.get("cnf_unsupported", 0):
        return FiFiEvidenceReason.CTSF_UNSUPPORTED
    if report.ctsf_equal is True:
        return FiFiEvidenceReason.CTSF_EQUAL
    if event.kind == "editorial_repeal_notice":
        return FiFiEvidenceReason.EDITORIAL_REPEAL_NOTICE
    if (
        commensurability is not None
        and commensurability.status
        is not OracleCommensurabilityStatus.EXACT_COMMENSURATE
    ):
        return FiFiEvidenceReason.TEMPORAL_CHECKPOINT_NONCOMMENSURATE
    if event.oracle_diagnosis:
        return FiFiEvidenceReason.ORACLE_DIAGNOSIS_UNPROMOTED
    if event.match_basis == "ordinal_fallback":
        return FiFiEvidenceReason.ALIGNMENT_ORDINAL_UNPROVED
    if event.kind in {
        "unit_missing_left",
        "unit_missing_right",
        "facet_added",
        "facet_removed",
        "empty_oracle_shell",
    }:
        return FiFiEvidenceReason.STRUCTURAL_OCCUPANCY_UNJOINED
    if event.kind in {
        "wording_text_changed",
        "heading_text_changed",
        "intro_text_changed",
        "wrapup_text_changed",
    }:
        return FiFiEvidenceReason.TEXT_SOURCE_JOIN_UNPROVED
    return FiFiEvidenceReason.TYPED_EVENT_CAUSE_UNJOINED


def attribute_fi_fi_comparisons(
    statute_id: str,
    comparisons: Mapping[str, StructuralSectionComparison],
    *,
    coordinate: FiFiStateCoordinate,
    replay_evidence: FiFiReplayEvidence | None = None,
) -> tuple[FiFiStatuteRow, tuple[FiFiEventRow, ...]]:
    """Attribute one typed row per comparison event for a statute."""
    events: list[FiFiEventRow] = []
    table_projection_witnesses = tuple(
        witness
        for comparison in comparisons.values()
        for witness in _table_projection_witnesses(comparison, statute_id=statute_id)
    )
    derived_table_selector_proofs = _derive_table_selector_proofs(
        table_projection_witnesses,
        replay_evidence,
    )
    derived_table_row_cell_match_proofs = _derive_table_row_cell_match_proofs(
        table_projection_witnesses,
        replay_evidence,
    )
    table_selector_proofs = (
        tuple(replay_evidence.table_selector_proofs)
        if replay_evidence is not None
        else ()
    )
    table_selector_proofs = tuple(
        dict.fromkeys((*table_selector_proofs, *derived_table_selector_proofs))
    )
    if table_selector_proofs:
        table_projection_witnesses = _attach_table_selector_proofs(
            table_projection_witnesses,
            table_selector_proofs,
        )
    if replay_evidence is not None and replay_evidence.table_row_cell_match_proofs:
        supplied_row_cell_match_proofs = replay_evidence.table_row_cell_match_proofs
    else:
        supplied_row_cell_match_proofs = ()
    row_cell_match_proofs = tuple(
        dict.fromkeys(
            (*supplied_row_cell_match_proofs, *derived_table_row_cell_match_proofs)
        )
    )
    if row_cell_match_proofs:
        table_projection_witnesses = _attach_table_row_cell_match_proofs(
            table_projection_witnesses,
            row_cell_match_proofs,
        )
    for section_key in sorted(comparisons):
        comparison = comparisons[section_key]
        replay_ctsf = (
            to_ctsf(comparison.replay, wording_elisions=FI_CTSF_WORDING_ELISIONS)
            if comparison.replay is not None
            else None
        )
        oracle_ctsf = (
            to_ctsf(comparison.oracle, wording_elisions=FI_CTSF_WORDING_ELISIONS)
            if comparison.oracle is not None
            else None
        )
        replay_index, oracle_index = _state_indexes(
            coordinate=coordinate,
            comparison=comparison,
        )
        report = residual_set_report(
            comparison.replay,
            comparison.oracle,
            sid=f"{statute_id}:{section_key}",
            replay_index=replay_index,
            oracle_index=oracle_index,
            wording_elisions=FI_CTSF_WORDING_ELISIONS,
        )
        ctsf_mass = _ctsf_serialized_mass(replay_ctsf, oracle_ctsf)
        verdict = tuple(sorted(report.verdict.items()))
        # Duplicate labels can make the structural comparator emit the same
        # typed event twice.  Keep the event's semantic fingerprint stable and
        # carry the duplicate multiplicity explicitly instead of minting an
        # ordinal/positional identity for indistinguishable nodes.
        event_groups: dict[str, tuple[SemanticDiffEvent, int]] = {}
        for event in comparison.events:
            fingerprint = _event_id(statute_id, section_key, event)
            prior = event_groups.get(fingerprint)
            if prior is None:
                event_groups[fingerprint] = (event, 1)
            else:
                event_groups[fingerprint] = (prior[0], prior[1] + 1)
        for fingerprint, (event, occurrence_count) in event_groups.items():
            event_account = FinlexSemanticEventAccount.from_event(event)
            left_text = event_account.left_text
            right_text = event_account.right_text
            (
                operation_occurrence_id,
                operation_terminal_status,
                replay_manifestation_id,
                migration_ids,
                join_residuals,
            ) = _join_replay_evidence(
                replay_evidence=replay_evidence,
                section_key=section_key,
                event=event,
            )
            structural_path = _section_event_structural_path(section_key, event)
            occurrence = _occurrence_for_id(replay_evidence, operation_occurrence_id)
            first_transition_witness = _first_transition_for_event(
                replay_evidence,
                event_id=fingerprint,
                occurrence=occurrence,
            )
            missing_proofs = (
                ()
                if first_transition_witness is not None
                else ("first_divergent_transition",)
            )
            if not replay_manifestation_id:
                missing_proofs = ("source_manifestation_join", *missing_proofs)
            if not operation_occurrence_id:
                missing_proofs = (
                    "source_manifestation_join",
                    "operation_receipt_join",
                    *(() if first_transition_witness is not None else ("first_divergent_transition",)),
                    *join_residuals,
                )
            source_furniture_witness = _source_furniture_witness(
                event,
                comparison=comparison,
            )
            event_ctsf_witness = _event_ctsf_equality_witness(
                event,
                account=event_account,
            )
            commensurability = (
                replay_evidence.commensurability
                if replay_evidence is not None
                else None
            )
            commensurable = (
                commensurability.status is OracleCommensurabilityStatus.EXACT_COMMENSURATE
                if commensurability is not None
                else report.commensurable
            )
            event_table_witnesses = _table_witnesses_for_event(
                table_projection_witnesses,
                _event_path(event),
            )
            idempotent_repeat_proof = _idempotent_repeat_for_occurrence(
                replay_evidence,
                occurrence,
            )
            text_patch_match_proof = _text_patch_match_for_occurrence(
                replay_evidence,
                occurrence,
            )
            parameter_source_proof = _parameter_source_for_occurrence(
                replay_evidence,
                occurrence,
            )
            repeal_witness = _repeal_witness(
                event,
                structural_path=structural_path,
                occurrence=occurrence,
                replay_evidence=replay_evidence,
                idempotent_repeat_proof=idempotent_repeat_proof,
            )
            text_patch_witness = _text_patch_witness(
                occurrence=occurrence,
                match_proof=text_patch_match_proof,
            )
            parameter_witness = _parameter_witness(
                event,
                statute_id=statute_id,
                occurrence=occurrence,
                source_proof=parameter_source_proof,
            )
            checkpoint_witness = _checkpoint_witness(commensurability)
            witness_missing_proofs = tuple(
                proof
                for witness in (
                    repeal_witness,
                    text_patch_witness,
                    parameter_witness,
                    checkpoint_witness,
                )
                if witness is not None
                for proof in witness.missing_proofs
            )
            table_missing_proofs = tuple(
                proof
                for witness in event_table_witnesses
                for proof in witness.missing_proofs
            )
            missing_proofs = tuple(
                dict.fromkeys(
                    (*missing_proofs, *witness_missing_proofs, *table_missing_proofs)
                )
            )
            cause = _classify_event(
                event,
                comparison=comparison,
                report=report,
                source_furniture_witness=source_furniture_witness,
                event_ctsf_witness=event_ctsf_witness,
                table_projection_witnesses=event_table_witnesses,
                commensurability=commensurability,
            )
            source_text_quality_witness = (
                _source_text_quality_witness(
                    event,
                    source_manifestation_id=replay_manifestation_id,
                )
                if cause is FiFiCause.SOURCE_FOOTING_GAP and commensurable
                else None
            )
            alignment_ordinal_witness = _alignment_ordinal_witness(
                event,
                source_manifestation_id=replay_manifestation_id,
                source_text_quality_witness=source_text_quality_witness,
            )
            if alignment_ordinal_witness is not None:
                missing_proofs = tuple(
                    dict.fromkeys(
                        (*missing_proofs, *alignment_ordinal_witness.missing_proofs)
                    )
                )
            events.append(
                FiFiEventRow(
                    event_id=fingerprint,
                    statute_id=statute_id,
                    section_key=section_key,
                    event_kind=event.kind or "unknown",
                    oracle_diagnosis=event.oracle_diagnosis,
                    semantic_path=_event_path(event),
                    match_basis=event.match_basis,
                    unit_kind=event.unit_kind,
                    unit_label=event.unit_label,
                    facet_kind=event.facet_kind,
                    left_text=left_text,
                    right_text=right_text,
                    raw_edit_mass=event_account.raw_edit_mass,
                    ctsf_edit_mass=ctsf_mass,
                    section_ctsf_equal=report.ctsf_equal,
                    commensurable=commensurable,
                    ctsf_verdict=verdict,
                    replay_ctsf_residuals=report.replay_cnf_residuals,
                    oracle_ctsf_residuals=report.oracle_cnf_residuals,
                    replay_ctsf_elisions=collect_elisions(replay_ctsf)
                    if replay_ctsf is not None
                    else (),
                    oracle_ctsf_elisions=collect_elisions(oracle_ctsf)
                    if oracle_ctsf is not None
                    else (),
                    state_index_residuals=report.state_index_residuals,
                    cause=cause,
                    agreement_family=_CAUSE_TO_FAMILY[cause],
                    coordinate=coordinate,
                    evidence_reason=_evidence_reason(
                        event,
                        comparison=comparison,
                        report=report,
                        source_furniture_witness=source_furniture_witness,
                        event_ctsf_witness=event_ctsf_witness,
                        source_text_quality_witness=source_text_quality_witness,
                        table_projection_witnesses=event_table_witnesses,
                        commensurability=commensurability,
                    ),
                    source_furniture_witness=source_furniture_witness,
                    event_ctsf_witness=event_ctsf_witness,
                    source_text_quality_witness=source_text_quality_witness,
                    alignment_ordinal_witness=alignment_ordinal_witness,
                    table_projection_witness_ids=tuple(
                        witness.witness_id for witness in event_table_witnesses
                    ),
                    repeal_witness=repeal_witness,
                    text_patch_witness=text_patch_witness,
                    parameter_witness=parameter_witness,
                    parameter_source_proof=parameter_source_proof,
                    checkpoint_witness=checkpoint_witness,
                    first_transition_witness=first_transition_witness,
                    idempotent_repeat_proof=idempotent_repeat_proof,
                    text_patch_match_proof=text_patch_match_proof,
                    replay_manifestation_id=replay_manifestation_id,
                    oracle_manifestation_id=coordinate.oracle_manifestation_id,
                    source_bundle_version_id=(
                        commensurability.source_account_head
                        if commensurability is not None
                        else coordinate.source_bundle_version_id
                    ),
                    account_head=(
                        commensurability.source_account_head
                        if commensurability is not None
                        else ""
                    ),
                    operation_occurrence_id=operation_occurrence_id,
                    operation_terminal_status=operation_terminal_status,
                    commensurability_status=(
                        commensurability.status.value
                        if commensurability is not None
                        else ""
                    ),
                    commensurability_reason=(
                        commensurability.reason if commensurability is not None else ""
                    ),
                    commensurability_proof_id=(
                        commensurability.checkpoint_proof.proof_id
                        if (
                            commensurability is not None
                            and commensurability.checkpoint_proof is not None
                        )
                        else ""
                    ),
                    migration_ids=migration_ids,
                    first_divergent_transition_id=(
                        first_transition_witness.transition_id
                        if first_transition_witness is not None
                        else ""
                    ),
                    missing_proofs=missing_proofs,
                    owner_phase=(
                        "fi.fi.compare.source_footing_gap"
                        if cause is FiFiCause.SOURCE_FOOTING_GAP
                        else "fi.fi.compare.attribute"
                    ),
                    exact_text_relayout=comparison.exact_text_relayout,
                    amb_alternate_match=comparison.amb_alternate_match,
                    seg_displacement_match=comparison.seg_displacement_match,
                    legal_salience_flags=_surface_salience_flags(left_text, right_text),
                    occurrence_count=occurrence_count,
                    witness_rule_id=(
                        FI_SOURCE_FOOTING_GAP_RULE_ID
                        if cause is FiFiCause.SOURCE_FOOTING_GAP
                        else FI_FI_ATTRIBUTION_RULE_ID
                    ),
                )
            )
    status = FiFiStatuteStatus.DIVERGENCE if events else FiFiStatuteStatus.AGREEMENT
    return (
        FiFiStatuteRow(
            statute_id=statute_id,
            status=status,
            section_count=len(comparisons),
            event_count=sum(event.occurrence_count for event in events),
            coordinate=coordinate,
            table_projection_witnesses=table_projection_witnesses,
        ),
        tuple(events),
    )


def _parse_ids_file(path: Path) -> list[str]:
    """Read CSV/line-list ids or the compact structural-review projection."""
    ids: list[str] = []
    seen: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        sid = ""
        if stripped.startswith("=== "):
            sid = stripped[4:].split(" — ", 1)[0].strip()
        elif "," in stripped and not stripped.startswith("#"):
            row = next(csv.reader([stripped]))
            sid = row[-1].strip() if row else ""
        elif stripped and not stripped.startswith("#"):
            sid = stripped
        if sid and sid not in seen:
            seen.add(sid)
            ids.append(sid)
    return ids


def default_fi_fi_statute_ids() -> tuple[str, ...]:
    """Return the 3,546-row FI-FI bench corpus, not the Swedish lane."""
    path = Path(__file__).resolve().parents[3] / "data" / "finland" / "bench_corpus.csv"
    if not path.exists():
        raise FileNotFoundError(f"FI-FI corpus source is missing: {path}")
    return tuple(_parse_ids_file(path))


def _selected_coordinate(
    statute_id: str,
    *,
    corpus: Any,
    selector: ConsolidatedArtifactSelector,
    mode: str,
    as_of: str | None,
) -> FiFiStateCoordinate:
    from lawvm.finland.corpus import get_consolidated_oracle_inspection

    inspection = get_consolidated_oracle_inspection(
        statute_id,
        corpus=corpus,
        selector=selector,
        lang="fin",
    )
    cutoff = inspection.cutoff_date.isoformat() if inspection.cutoff_date else ""
    return _coordinate(
        mode=mode,
        selector_mode=inspection.selector_mode or selector.mode.value,
        as_of=as_of,
        oracle_cutoff=cutoff,
        oracle_version_amendment_id=inspection.oracle_version_amendment_id,
        oracle_version_tag=inspection.version_tag,
        oracle_manifestation_id=(
            f"sha256:{inspection.manifestation_digest}"
            if inspection.manifestation_digest
            else ""
        ),
    )


def _parent_composition_residual_from_refusal(
    statute_id: str,
    exc: Any,
) -> FiFiStatuteResidual:
    """Project a retained FI parent refusal into the FI-FI evidence ledger."""

    findings = exc.finland_disagreement.findings
    primary_finding = findings[0]
    terminals = exc.parent_receiving_input.source_terminals
    witness = {
        "finding_count": len(findings),
        "primary_code": primary_finding.code.value,
        "primary_path": primary_finding.path,
        "source_terminal_count": len(terminals),
        "source_work_ids": [terminal.source_work_id for terminal in terminals[:12]],
    }
    return FiFiStatuteResidual(
        rule_id=FI_PARENT_COMPOSITION_RESIDUAL_RULE_ID,
        family="parent_composition_receiving",
        phase="replay_products",
        source_statute=statute_id,
        reason=str(exc),
        source_snippet=json.dumps(
            witness,
            ensure_ascii=False,
            sort_keys=True,
        )[:400],
        blocking=True,
    )


def _diagnostic_token(name: str, value: object) -> str:
    """Format one diagnostic name/value so separators in values stay distinct."""

    return f"{name}={json.dumps(value, ensure_ascii=False)}"


def _optional_outcome_token(name: str, outcome: object | None) -> str:
    if outcome is None:
        return _diagnostic_token(name, None)
    outcome_value = getattr(outcome, "value", outcome)
    if type(outcome_value) is not str:
        raise TypeError(f"FI-FI assembly refusal {name} outcome must be text")
    return _diagnostic_token(name, outcome_value)


def _bounded_witness_snippet(raw: str | None) -> tuple[str, bool]:
    """Bound a witness snippet; mark truncation instead of presenting a raw cut."""

    if raw is None:
        return "", False
    if type(raw) is not str:
        raise TypeError("outside-fragment witness_snippet must be text or None")
    if len(raw) <= 400:
        return raw, False
    marker = "…[truncated]"
    keep = 400 - len(marker)
    if keep < 0:
        raise ValueError("FI-FI residual truncation marker exceeds snippet bound")
    return raw[:keep] + marker, True


def _bounded_assembly_refusal_summary(
    summary: Mapping[str, object],
) -> tuple[str, bool]:
    """Emit valid ≤400 JSON summary text; never a broken raw slice."""

    text = json.dumps(dict(summary), ensure_ascii=False, sort_keys=True)
    if len(text) <= 400:
        return text, False
    digest = summary.get("binding_digest")
    if type(digest) is not str:
        raise ValueError(
            "FI-FI assembly refusal summary overflow requires a text binding_digest"
        )
    # Shrink only the digest value inside a still-valid JSON object; full
    # promised facts remain in the unbounded terminal reason.
    marker = "…[truncated]"
    low = 0
    high = len(digest)
    best: str | None = None
    while low <= high:
        mid = (low + high) // 2
        candidate_digest = digest[:mid] + marker if mid < len(digest) else digest
        candidate = json.dumps(
            {**dict(summary), "binding_digest": candidate_digest},
            ensure_ascii=False,
            sort_keys=True,
        )
        if len(candidate) <= 400:
            best = candidate
            low = mid + 1
        else:
            high = mid - 1
    if best is None:
        raise ValueError(
            "FI-FI assembly refusal summary cannot fit a valid truncated JSON snippet"
        )
    return best, True


def _outside_fragment_residual_from_witness(
    *,
    statute_id: str,
    witness: object,
) -> FiFiStatuteResidual:
    """Project one outside-fragment witness into a statute residual row."""

    from lawvm.finland.enactment_genesis import InterpretationResidualWitnessRow

    if type(witness) is not InterpretationResidualWitnessRow:
        raise TypeError(
            "outside-fragment projection requires InterpretationResidualWitnessRow"
        )
    snippet, snippet_truncated = _bounded_witness_snippet(witness.witness_snippet)
    reason_parts = [
        _diagnostic_token("stage", "outside_fragment"),
        _diagnostic_token("revision_id", witness.revision_id),
        _diagnostic_token("occurrence_id", witness.occurrence_id),
        _diagnostic_token("residual_rule_id", str(witness.residual_rule_id)),
        _diagnostic_token("residual_root", witness.residual_root),
        _diagnostic_token("scope_kind", str(witness.scope_kind)),
        _diagnostic_token("section_candidate_id", witness.section_candidate_id),
        _diagnostic_token(
            "section_source_occurrence_id", witness.section_source_occurrence_id
        ),
        _diagnostic_token(
            "source_region_root_occurrence_id",
            witness.source_region_root_occurrence_id,
        ),
        _diagnostic_token(
            "source_body_occurrence_id", witness.source_body_occurrence_id
        ),
        _diagnostic_token("syntax_unit_id", witness.syntax_unit_id),
        _diagnostic_token("source_occurrence_leaf", witness.source_occurrence_leaf),
        _diagnostic_token(
            "local_syntax_evidence_root", witness.local_syntax_evidence_root
        ),
        _diagnostic_token("snippet_truncated", snippet_truncated),
    ]
    return FiFiStatuteResidual(
        rule_id=FI_TRANSPARENT_DIRECT_SECTION_FAMILY_OUTSIDE_FRAGMENT_RULE_ID,
        family="transparent_direct_section_family_outside_fragment",
        phase="replay_products",
        source_statute=statute_id,
        reason=";".join(reason_parts),
        source_snippet=snippet,
        blocking=True,
    )


def _check_violation_residual(
    *,
    statute_id: str,
    stage: str,
    member: object,
) -> FiFiStatuteResidual:
    """Project one checker-channel member with stage + nominal owner identity."""

    member_value = getattr(member, "value", None)
    if type(member_value) is not str:
        raise TypeError("checker violation projection requires a StrEnum member")
    reason = ";".join(
        (
            _diagnostic_token("stage", stage),
            _diagnostic_token("owner", type(member).__name__),
            _diagnostic_token("value", member_value),
        )
    )
    return FiFiStatuteResidual(
        rule_id=FI_TRANSPARENT_DIRECT_SECTION_FAMILY_CHECK_VIOLATION_RULE_ID,
        family="transparent_direct_section_family_check",
        phase="replay_products",
        source_statute=statute_id,
        reason=reason,
        source_snippet="",
        blocking=True,
    )


def _assembly_refusal_residuals_from_refusal(
    statute_id: str,
    exc: object,
) -> tuple[FiFiStatuteResidual, ...]:
    """Project a typed transparent-family assembly refusal into residual rows.

    Diagnostic string custody only: retained tokens are not typed binding,
    admission, checker, or evidence-store fields, and this helper is not a
    production decoder of those objects from residual text.
    """

    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
        TransparentFamilyAssemblyEvaluation,
    )

    if type(exc) is not TransparentDirectSectionFamilyAssemblyRefusal:
        raise TypeError(
            "assembly refusal projection requires "
            "TransparentDirectSectionFamilyAssemblyRefusal"
        )
    evaluation = exc.evaluation
    if type(evaluation) is not TransparentFamilyAssemblyEvaluation:
        raise TypeError(
            "assembly refusal projection requires TransparentFamilyAssemblyEvaluation"
        )
    if evaluation.admission is None:
        raise ValueError(
            "assembly refusal projection requires a non-positive admission terminal"
        )

    projected_outside = evaluation.outside_fragment_residuals
    projected_count = len(projected_outside)
    declared_count = evaluation.outside_fragment_residual_count
    if declared_count != projected_count:
        raise ValueError(
            "FI-FI transparent-family assembly refusal projection count mismatch: "
            f"outside_fragment_residual_count={declared_count} "
            f"outside_fragment_projected_count={projected_count} "
            "relation=outside_fragment_residual_count_equals_projected_row_count"
        )

    binding = evaluation.binding
    topology_n = len(evaluation.topology_check_violations)
    genesis_n = len(evaluation.genesis_check_violations)
    composition_n = len(evaluation.composition_check_violations)
    summary = {
        "binding_digest": binding.content_digest,
        "composition": (
            None
            if evaluation.composition_outcome is None
            else evaluation.composition_outcome.value
        ),
        "composition_n": composition_n,
        "cut2": (
            None
            if evaluation.cut2_outcome is None
            else evaluation.cut2_outcome.value
        ),
        "genesis_n": genesis_n,
        "outside_fragment_projected_count": projected_count,
        "outside_fragment_residual_count": declared_count,
        "positive_carrier_count": evaluation.positive_carrier_count,
        "selected_legal_state_present": evaluation.selected_legal_state_present,
        "topology_n": topology_n,
    }
    snippet, summary_truncated = _bounded_assembly_refusal_summary(summary)

    terminal_reason_parts = [
        str(exc),
        _diagnostic_token("stage", "terminal"),
        _diagnostic_token("route", evaluation.route.value),
        _diagnostic_token("admission", evaluation.admission.value),
        _diagnostic_token("reason_code", evaluation.reason_code),
        _diagnostic_token("detail", evaluation.detail),
        _diagnostic_token("revision_id", binding.revision_id),
        _diagnostic_token("work_id", binding.work_id),
        _diagnostic_token("content_digest", binding.content_digest),
        _diagnostic_token("topology_profile_id", binding.topology_profile_id),
        _diagnostic_token("parser_freeze_policy_id", binding.parser_freeze_policy_id),
        _diagnostic_token("genesis_profile_id", binding.genesis_profile_id),
        _diagnostic_token("interpretation_policy_id", binding.interpretation_policy_id),
        _diagnostic_token("plain_content_profile_id", binding.plain_content_profile_id),
        _diagnostic_token(
            "fragment_elaboration_profile_id", binding.fragment_elaboration_profile_id
        ),
        _diagnostic_token("composition_profile_id", binding.composition_profile_id),
        _diagnostic_token("assembly_profile_id", binding.assembly_profile_id),
        _diagnostic_token(
            "fragment_profile_pairing_id", binding.fragment_profile_pairing_id
        ),
        _diagnostic_token(
            "outside_family_residual_ids", list(evaluation.outside_family_residual_ids)
        ),
        _diagnostic_token(
            "positive_carrier_count", evaluation.positive_carrier_count
        ),
        _diagnostic_token("outside_fragment_residual_count", declared_count),
        _diagnostic_token("outside_fragment_projected_count", projected_count),
        _diagnostic_token("topology_n", topology_n),
        _diagnostic_token("genesis_n", genesis_n),
        _diagnostic_token("composition_n", composition_n),
        _optional_outcome_token("cut2", evaluation.cut2_outcome),
        _optional_outcome_token("composition", evaluation.composition_outcome),
        _diagnostic_token(
            "selected_legal_state_present", evaluation.selected_legal_state_present
        ),
        _diagnostic_token("summary_truncated", summary_truncated),
    ]
    residuals: list[FiFiStatuteResidual] = [
        FiFiStatuteResidual(
            rule_id=FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_REFUSED_RULE_ID,
            family="transparent_direct_section_family_assembly",
            phase="replay_products",
            source_statute=statute_id,
            reason=";".join(terminal_reason_parts),
            source_snippet=snippet,
            blocking=True,
        )
    ]
    for witness in projected_outside:
        residuals.append(
            _outside_fragment_residual_from_witness(
                statute_id=statute_id,
                witness=witness,
            )
        )
    for member in evaluation.topology_check_violations:
        residuals.append(
            _check_violation_residual(
                statute_id=statute_id,
                stage="check_topology",
                member=member,
            )
        )
    for member in evaluation.genesis_check_violations:
        residuals.append(
            _check_violation_residual(
                statute_id=statute_id,
                stage="check_genesis",
                member=member,
            )
        )
    for member in evaluation.composition_check_violations:
        residuals.append(
            _check_violation_residual(
                statute_id=statute_id,
                stage="check_composition",
                member=member,
            )
        )
    return tuple(residuals)


def _build_fi_fi_statute_result(
    statute_id: str,
    *,
    corpus: Any,
    mode: str,
    oracle_selector_mode: str,
    as_of: str | None,
) -> _FiFiStatuteWorkResult:
    """Build one statute's typed result without dropping any failure lane."""

    from lawvm.finland.structural_section_comparison import (
        _selector_from_mode,
        compute_statute_section_comparisons,
    )
    from lawvm.finland.replay_entrypoint import (
        FinlandParentCompositionReceivingOutcomeRefusal,
        replay_xml,
    )
    from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks
    from lawvm.finland.replay_pipeline import BlockingAmendmentSelectionResiduals
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
    )

    selector = _selector_from_mode(oracle_selector_mode)
    coordinate = _coordinate(
        mode=mode,
        selector_mode=selector.mode.value,
        as_of=as_of,
    )
    try:
        # The comparator resolves the selected oracle internally.  Its cached
        # inspection is cheap to reuse here and gives every row the actual
        # cutoff/version witness instead of an invented default.
        try:
            coordinate = _selected_coordinate(
                statute_id,
                corpus=corpus,
                selector=selector,
                mode=mode,
                as_of=as_of,
            )
        except (OSError, RuntimeError, ValueError, LookupError, TypeError):
            # Metadata absence is an explicit unknown coordinate; it must not
            # turn a comparison into an omitted statute.
            coordinate = _coordinate(
                mode=mode,
                selector_mode=selector.mode.value,
                as_of=as_of,
            )
        canonical_operations: list[LegalOperation] = []
        failed_operations: list[Any] = []
        source_witnesses: list[FiSourceWitnessProjection] = []
        promotion_apply_occurrences: list[FiPromotionApplyOccurrence] = []
        replay_observations: list[Any] = []
        replay_master = replay_xml(
            request=ReplayXmlRequest(
                parent_id=statute_id,
                mode=cast(Literal["official_consolidation", "legal_pit"], mode),
                quiet=True,
                build_full_products=True,
                corpus=corpus,
                oracle_selector=selector,
                as_of=as_of or "",
            ),
            sinks=ReplayXmlSinks(
                lo_ops_out=canonical_operations,
                failed_ops_out=failed_operations,
                source_witness_projections_out=source_witnesses,
                promotion_apply_occurrences_out=promotion_apply_occurrences,
                observations_out=replay_observations,
            ),
        )
        comparisons, oracle_content_absent = compute_statute_section_comparisons(
            statute_id,
            corpus=corpus,
            mode=mode,
            oracle_selector_mode=oracle_selector_mode,
            oracle_selector=selector,
            as_of=as_of,
            replay_master=replay_master,
            lang="fin",
        )
        if oracle_content_absent:
            return _FiFiStatuteWorkResult(
                statute_row=FiFiStatuteRow(
                    statute_id=statute_id,
                    status=FiFiStatuteStatus.ORACLE_CONTENT_ABSENT,
                    section_count=0,
                    event_count=0,
                    coordinate=coordinate,
                ),
                event_rows=(),
            )
        if not comparisons:
            return _FiFiStatuteWorkResult(
                statute_row=FiFiStatuteRow(
                    statute_id=statute_id,
                    status=FiFiStatuteStatus.NO_COMPARABLE_SECTIONS,
                    section_count=0,
                    event_count=0,
                    coordinate=coordinate,
                ),
                event_rows=(),
            )
        commensurability = (
            replay_master.source_adjudication.commensurability
            if replay_master.source_adjudication is not None
            else None
        )
        if commensurability is not None and commensurability.source_account_head:
            coordinate = replace(
                coordinate,
                source_bundle_version_id=commensurability.source_account_head,
            )
        normal_no_write_observations: list[FiNormalNoWriteObservation] = []
        for observation in replay_observations:
            if type(observation) is not dict:
                raise TypeError(
                    "FI-FI replay observations must remain typed projection dicts"
                )
            if observation.get("kind") != FI_NORMAL_NO_WRITE_OBSERVATION_KIND:
                continue
            normal_no_write_observations.append(
                FiNormalNoWriteObservation.from_observation(observation)
            )
        row, event_rows = attribute_fi_fi_comparisons(
            statute_id,
            comparisons,
            coordinate=coordinate,
            replay_evidence=build_fi_fi_replay_evidence(
                canonical_operations,
                replay_master.write_receipts,
                replay_master.migration_events,
                source_witnesses,
                commensurability=commensurability,
                tombstones=replay_master.products.tombstones,
                law_level_text_patch_observations=(
                    replay_master.products.law_level_text_patch_observations
                ),
                promotion_apply_occurrences=promotion_apply_occurrences,
                normal_no_write_observations=normal_no_write_observations,
            ),
        )
        return _FiFiStatuteWorkResult(statute_row=row, event_rows=event_rows)
    except BlockingAmendmentSelectionResiduals as exc:
        # A source-qualified selection blocker is a typed statute residual,
        # not a failed comparison implementation.  Preserve every residual's
        # bounded source snippet and keep the blocker visible to closure.
        residuals = tuple(
            FiFiStatuteResidual(
                rule_id=residual.rule_id,
                family=residual.family,
                phase=residual.phase,
                source_statute=residual.amendment_id,
                reason=residual.reason,
                source_snippet=residual.source_snippet,
                blocking=residual.blocking,
            )
            for residual in exc.residuals
        )
        return _FiFiStatuteWorkResult(
            statute_row=FiFiStatuteRow(
                statute_id=statute_id,
                status=FiFiStatuteStatus.DIVERGENCE,
                section_count=0,
                event_count=0,
                coordinate=coordinate,
                residuals=residuals,
            ),
            event_rows=(),
        )
    except VersionSelectionAmbiguityError as exc:
        # Timeline selection already owns the typed conflict.  Preserve it as
        # a statute-level evidence residual instead of flattening a deliberate
        # precedence refusal into ``ERROR`` or (worse) choosing one candidate.
        # The bounded JSON witness gives external review the exact competing
        # source/effective coordinates without re-scanning source or oracle
        # text and remains non-authorizing.
        conflict_witness = [
            {
                "address": str(conflict.address),
                "conflict_kind": conflict.conflict_kind,
                "effective": conflict.effective,
                "enacted": conflict.enacted,
                "variant_kind": conflict.variant_kind,
                "source_statutes": list(conflict.source_statutes()),
                "operation_sequences": list(conflict.operation_sequences()),
            }
            for conflict in exc.conflicts
        ]
        residual = FiFiStatuteResidual(
            rule_id=FI_VERSION_SELECTION_RESIDUAL_RULE_ID,
            family="temporal_selection",
            phase="compile_timelines",
            source_statute=statute_id,
            reason=str(exc),
            source_snippet=json.dumps(
                {"conflicts": conflict_witness},
                ensure_ascii=False,
                sort_keys=True,
            )[:400],
            blocking=True,
        )
        return _FiFiStatuteWorkResult(
            statute_row=FiFiStatuteRow(
                statute_id=statute_id,
                status=FiFiStatuteStatus.DIVERGENCE,
                section_count=0,
                event_count=0,
                coordinate=coordinate,
                residuals=(residual,),
            ),
            event_rows=(),
        )
    except FinlandParentCompositionReceivingOutcomeRefusal as exc:
        residual = _parent_composition_residual_from_refusal(statute_id, exc)
        return _FiFiStatuteWorkResult(
            statute_row=FiFiStatuteRow(
                statute_id=statute_id,
                status=FiFiStatuteStatus.DIVERGENCE,
                section_count=0,
                event_count=0,
                coordinate=coordinate,
                residuals=(residual,),
            ),
            event_rows=(),
        )
    except TransparentDirectSectionFamilyAssemblyRefusal as exc:
        # Protected-route assembly refusal is a typed pre-comparison blocker.
        # Project its evaluation as diagnostic residual rows before the generic
        # ValueError arm can flatten it into FI_FI_COMPARISON_FAILURE.
        residuals = _assembly_refusal_residuals_from_refusal(statute_id, exc)
        return _FiFiStatuteWorkResult(
            statute_row=FiFiStatuteRow(
                statute_id=statute_id,
                status=FiFiStatuteStatus.DIVERGENCE,
                section_count=0,
                event_count=0,
                coordinate=coordinate,
                residuals=residuals,
            ),
            event_rows=(),
        )
    except (OSError, RuntimeError, ValueError, LookupError, TypeError) as exc:
        # This is a typed total-accounting residual, not a silent continue.
        # Strict mode turns it into a blocking failure after the ledger is
        # assembled; permissive mode preserves the offending statute, any
        # selected oracle coordinate already proven, and clause-sized detail
        # for external adjudication.
        return _FiFiStatuteWorkResult(
            statute_row=FiFiStatuteRow(
                statute_id=statute_id,
                status=FiFiStatuteStatus.ERROR,
                section_count=0,
                event_count=0,
                coordinate=coordinate,
                error_code="FI_FI_COMPARISON_FAILURE",
                error_detail=str(exc)[:400],
            ),
            event_rows=(),
        )


def _build_fi_fi_statute_worker(
    request: _FiFiStatuteWorkRequest,
) -> _FiFiStatuteWorkResult:
    """Process-pool entrypoint; workers reopen the shared FI corpus read-only."""

    from lawvm.finland.corpus import get_corpus

    return _build_fi_fi_statute_result(
        request.statute_id,
        corpus=get_corpus(),
        mode=request.mode,
        oracle_selector_mode=request.oracle_selector_mode,
        as_of=request.as_of,
    )


def _fi_fi_process_pool_kwargs() -> dict[str, Any]:
    """Use fork when available so warmed read-only corpus indexes stay shared."""

    if "fork" in mp.get_all_start_methods():
        return {"mp_context": mp.get_context("fork")}
    return {}


def build_fi_fi_ledger(
    statute_ids: Iterable[str],
    *,
    corpus: Any = None,
    mode: str = "official_consolidation",
    oracle_selector_mode: str = "bench_comparable",
    as_of: str | None = None,
    strict: bool = False,
    workers: int = 1,
) -> FiFiCorpusLedger:
    """Run the typed FI–FI exporter over an explicit, finite id set.

    ``workers`` parallelizes independent statute rows while preserving input
    order in the resulting dossier. The default corpus uses forked workers;
    a caller-supplied corpus uses threads so its source object remains the
    authority instead of being silently replaced by a worker-local corpus.
    """
    from lawvm.finland.corpus import get_corpus

    expected = tuple(statute_ids)
    if len(set(expected)) != len(expected):
        raise ValueError("FI-FI exporter input contains duplicate statute ids")
    if workers < 1:
        raise ValueError("FI-FI exporter workers must be positive")
    caller_corpus = corpus
    if corpus is None:
        corpus = get_corpus()
    if not expected:
        results: list[_FiFiStatuteWorkResult] = []
    elif workers == 1:
        results = [
            _build_fi_fi_statute_result(
                statute_id,
                corpus=corpus,
                mode=mode,
                oracle_selector_mode=oracle_selector_mode,
                as_of=as_of,
            )
            for statute_id in expected
        ]
    else:
        requests = tuple(
            _FiFiStatuteWorkRequest(
                statute_id=statute_id,
                mode=mode,
                oracle_selector_mode=oracle_selector_mode,
                as_of=as_of,
            )
            for statute_id in expected
        )
        # A supplied test/review corpus cannot safely be reconstructed in a
        # forked worker. Threads preserve that exact source authority; the
        # normal corpus uses isolated forked workers for CPU-bound replay.
        if caller_corpus is not None:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {
                    pool.submit(
                        _build_fi_fi_statute_result,
                        request.statute_id,
                        corpus=corpus,
                        mode=request.mode,
                        oracle_selector_mode=request.oracle_selector_mode,
                        as_of=request.as_of,
                    ): index
                    for index, request in enumerate(requests)
                }
                results = cast(list[_FiFiStatuteWorkResult], [None] * len(requests))
                for future in as_completed(futures):
                    results[futures[future]] = future.result()
        else:
            with ProcessPoolExecutor(
                max_workers=workers,
                **_fi_fi_process_pool_kwargs(),
            ) as pool:
                futures = {
                    pool.submit(_build_fi_fi_statute_worker, request): index
                    for index, request in enumerate(requests)
                }
                results = cast(list[_FiFiStatuteWorkResult], [None] * len(requests))
                for future in as_completed(futures):
                    results[futures[future]] = future.result()

    statute_rows = [result.statute_row for result in results]
    event_rows = [event for result in results for event in result.event_rows]
    failures = [
        row for row in statute_rows if row.status is FiFiStatuteStatus.ERROR
    ]
    blocking_residuals = [
        residual
        for row in statute_rows
        for residual in row.residuals
        if residual.blocking
    ]
    ledger = FiFiCorpusLedger(
        statute_rows=tuple(statute_rows),
        event_rows=tuple(event_rows),
        expected_statute_ids=expected,
    )
    ledger.validate()
    if strict:
        unclassified = [row for row in event_rows if row.cause is FiFiCause.UNCLASSIFIED]
        if failures or blocking_residuals or unclassified:
            raise ValueError(
                "FI-FI strict export blocked: "
                f"errors={len(failures)} blocking_statute_residuals="
                f"{len(blocking_residuals)} unclassified_events={len(unclassified)}"
            )
    return ledger


def write_fi_fi_ledger(ledger: FiFiCorpusLedger, path: Path) -> None:
    """Write a re-derivable JSONL dossier plus one terminal summary row."""
    ledger.validate()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in ledger.records():
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        handle.write(
            json.dumps(
                {"record_type": "summary", **ledger.summary()},
                ensure_ascii=False,
                sort_keys=True,
            )
            + "\n"
        )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export typed Finnish FI-FI divergence evidence.")
    parser.add_argument("--ids-file", type=Path, help="CSV, line list, or compact-review file")
    parser.add_argument("--out", type=Path, required=True, help="JSONL dossier path")
    parser.add_argument("--mode", default="official_consolidation")
    parser.add_argument("--oracle-selector", default="bench_comparable")
    parser.add_argument("--as-of")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="parallel FI statute workers (default: 1; output order remains deterministic)",
    )
    args = parser.parse_args(argv)
    ids = (
        tuple(_parse_ids_file(args.ids_file))
        if args.ids_file is not None
        else default_fi_fi_statute_ids()
    )
    ledger = build_fi_fi_ledger(
        ids,
        mode=args.mode,
        oracle_selector_mode=args.oracle_selector,
        as_of=args.as_of,
        strict=args.strict,
        workers=args.workers,
    )
    write_fi_fi_ledger(ledger, args.out)
    print(json.dumps(ledger.summary(), ensure_ascii=False, sort_keys=True))
    return 0


__all__ = [
    "FI_FI_ATTRIBUTION_RULE_ID",
    "FI_FI_EXPORT_VERSION",
    "FI_EVENT_CTSF_EQUALITY_RULE_ID",
    "FI_EXACT_TEXT_PATCH_RULE_ID",
    "FI_FIRST_DIVERGENT_TRANSITION_RULE_ID",
    "FI_FIRST_TRANSITION_CAPTURE_RULE_ID",
    "FI_IDEMPOTENT_REPEAT_RULE_ID",
    "FI_RECEIPT_SOURCE_ANCHOR_JOIN_RULE_ID",
    "FI_PARAMETER_UPDATE_RULE_ID",
    "FI_PARAMETER_SOURCE_JOIN_RULE_ID",
    "FI_REPEAL_TOMBSTONE_RULE_ID",
    "FI_TEXT_PATCH_MATCH_RULE_ID",
    "FI_SOURCE_FOOTING_GAP_RULE_ID",
    "FI_SOURCE_TEXT_QUALITY_RULE_ID",
    "FI_ALIGNMENT_ORDINAL_RULE_ID",
    "FI_VERSION_SELECTION_RESIDUAL_RULE_ID",
    "FI_PARENT_COMPOSITION_RESIDUAL_RULE_ID",
    "FI_TRANSPARENT_DIRECT_SECTION_FAMILY_ASSEMBLY_REFUSED_RULE_ID",
    "FI_TRANSPARENT_DIRECT_SECTION_FAMILY_OUTSIDE_FRAGMENT_RULE_ID",
    "FI_TRANSPARENT_DIRECT_SECTION_FAMILY_CHECK_VIOLATION_RULE_ID",
    "FI_SOURCE_FURNITURE_RULE_ID",
    "FI_TABLE_PROJECTION_RULE_ID",
    "FI_TABLE_ANCHOR_INTRO_ELISION_RULE_ID",
    "FI_TABLE_SELECTOR_RULE_ID",
    "FI_TABLE_ROW_CELL_MATCH_RULE_ID",
    "FI_TABLE_ROW_CELL_RESIDUAL_RULE_ID",
    "FI_TEMPORAL_CHECKPOINT_RULE_ID",
    "FiFiCause",
    "FiFiEvidenceReason",
    "FiFiEventCTSFEqualityWitness",
    "FiFiAlignmentOrdinalWitness",
    "FiFiCheckpointWitness",
    "FiFiCheckpointCapture",
    "FiFiCheckpointResidual",
    "FiFiTransitionAccountRoots",
    "FiFiCorpusLedger",
    "FiFiEventRow",
    "FiFiExactTextPatchWitness",
    "FiFiFirstTransitionCapture",
    "FiFiFirstTransitionWitness",
    "FiFiFirstTransitionCheckpointCollector",
    "FiFiIdempotentRepeatProof",
    "FiFiOperationOccurrence",
    "FiFiOracleCheckpointRoots",
    "FiFiParameterUpdateWitness",
    "FiFiParameterSourceProof",
    "FiFiRepealWitness",
    "FiFiReplayEvidence",
    "FiFiTextPatchMatchProof",
    "FiFiShardManifest",
    "FiFiSourceFurnitureWitness",
    "FiFiSourceTextQualityWitness",
    "FiFiTableProjectionWitness",
    "FiFiTableSelectorProof",
    "FiFiTableRowCellMatchProof",
    "FiFiTableRowCellResidual",
    "FiFiStateCoordinate",
    "FiFiStatuteResidual",
    "FiFiStatuteRow",
    "FiFiStatuteStatus",
    "attribute_fi_fi_comparisons",
    "build_fi_fi_replay_evidence",
    "build_fi_fi_ledger",
    "default_fi_fi_statute_ids",
    "merge_fi_fi_ledgers",
    "partition_fi_fi_statute_ids",
    "write_fi_fi_ledger",
]


if __name__ == "__main__":
    raise SystemExit(main())
