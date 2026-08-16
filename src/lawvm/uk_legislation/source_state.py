"""UK archive source-surface availability classification."""
from __future__ import annotations
from typing import override

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
import hashlib
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit

from lxml import etree as ET

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.frozen_values import require_frozen_diagnostic_mapping
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.core.target_resolution import (
    SCOPE_CONFIDENCE_EXPLICIT_SOURCE,
    SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
    TARGET_AMBIGUOUS,
    TARGET_RECOVERED,
    TargetResolutionCoverage,
)

MIN_UK_XML_SOURCE_BYTES = 100
UK_LEGISLATION_BASE_URL = "https://www.legislation.gov.uk"
UK_MULTIPLE_CHOICE_DOCUMENT_TYPES = frozenset(
    {
        "ukpga",
        "ukla",
        "ukppa",
        "asp",
        "asc",
        "anaw",
        "mwa",
        "ukcm",
        "nia",
        "aosp",
        "aep",
        "aip",
        "apgb",
        "gbla",
        "gbppa",
        "nisi",
        "mnia",
        "apni",
        "uksi",
        "wsi",
        "ssi",
        "nisr",
        "ukci",
        "ukmd",
        "ukmo",
        "uksro",
        "nisro",
        "eur",
        "eudn",
        "eudr",
        "eut",
    }
)
UK_AFFECTING_ACT_XML_SOURCE_RULE_IDS = frozenset(
    {
        "uk_affecting_act_xml_missing_rejected",
        "uk_affecting_act_xml_too_small_rejected",
        "uk_affecting_act_xml_parse_rejected",
        "uk_affecting_act_xml_cached_recorded",
        "uk_affecting_act_current_shell_enacted_source_selected",
        "uk_affecting_act_current_nonoperative_enacted_source_selected",
        "uk_affecting_act_current_embedded_table_gap_enacted_source_selected",
        "uk_affecting_act_current_placement_enacted_source_selected",
        "uk_affecting_act_missing_current_enacted_source_selected",
        "uk_affecting_act_single_amendment_child_source_selected",
        "uk_affecting_act_nonaddressable_schedule_part_context_ignored",
        "uk_affecting_act_single_unnumbered_schedule_context_ignored",
        "uk_affecting_act_implicit_first_subparagraph_context_ignored",
        "uk_affecting_act_parenthesized_range_source_extracted",
        "uk_affecting_act_parenthesized_source_suffix_selected",
        "uk_affecting_act_parenthesized_source_suffix_operational_sibling_selected",
        "uk_affecting_act_duplicate_structural_label_sibling_selected",
        "uk_affecting_act_shared_block_amendment_payload_for_placement_selected",
        "uk_affecting_act_parenthesized_source_suffix_ambiguous_rejected",
        "uk_affecting_act_same_level_parenthetical_source_component_selected",
        "uk_affecting_act_enacted_schedule_table_row_source_extracted",
        "uk_affecting_act_article_schedule_payload_source_extracted",
        "uk_affecting_act_compound_payload_only_block_amendment_selected",
        "uk_affecting_act_block_amendment_payload_descendant_ref_rejected",
        "uk_affecting_act_block_amendment_target_source_selected",
        "uk_affecting_act_compound_reference_split_fallback",
        "uk_affecting_act_schedule_part_standalone_split_rejected",
    }
)


class UKSourceStatus(StrEnum):
    ABSENT = "absent"
    TOO_SMALL = "too_small"
    MULTIPLE_CHOICES = "multiple_choices"
    AVAILABLE = "available"


class UKStatuteXmlContentStatus(StrEnum):
    ABSENT = "absent"
    TOO_SMALL = "too_small"
    MULTIPLE_CHOICES = "multiple_choices"
    PARSE_ERROR = "parse_error"
    METADATA_ONLY = "metadata_only"
    AVAILABLE = "available"


class UKStatuteLegalTreeStatus(StrEnum):
    """Post-parse status of the legal-tree portion of a UK manifestation.

    ``UKStatuteXmlContentStatus.AVAILABLE`` is deliberately only a transport
    and XML-shape result.  A well-formed current manifestation can contain no
    live provisions because the publisher has represented a whole-act repeal
    (or another explicit lifecycle state).  Keeping that fact separate from
    ``metadata_only`` prevents replay and comparison callers from treating a
    typed empty legal state as either a parser failure or an ordinary empty
    enacted base.
    """

    PARSED_NONEMPTY = "parsed_nonempty"
    PARSED_EMPTY_TYPED_LEGAL_STATE = "parsed_empty_typed_legal_state"
    METADATA_ONLY = "metadata_only"
    SCHEMA_UNSUPPORTED = "schema_unsupported"
    MALFORMED = "malformed"
    WRONG_MANIFESTATION = "wrong_manifestation"
    UNREADABLE = "unreadable"


class UKSourceQualityTier(StrEnum):
    """Evidence quality of one post-parse UK manifestation."""

    STRUCTURED_XML = "structured_xml"
    METADATA_ONLY = "metadata_only"
    SCHEMA_UNSUPPORTED = "schema_unsupported"
    MALFORMED = "malformed"
    WRONG_MANIFESTATION = "wrong_manifestation"
    SOURCE_UNAVAILABLE = "source_unavailable"


@dataclass(frozen=True, slots=True)
class UKSourceRootCounts:
    """Root-partitioned structural counts from one parsed manifestation."""

    body_structural: int = 0
    body_live: int = 0
    supplements_structural: int = 0
    supplements_live: int = 0
    other_structural: int = 0
    other_live: int = 0

    def __post_init__(self) -> None:
        values = (
            self.body_structural,
            self.body_live,
            self.supplements_structural,
            self.supplements_live,
            self.other_structural,
            self.other_live,
        )
        if any(type(value) is not int for value in values):
            raise TypeError("UK source root counts must be integers")
        if any(value < 0 for value in values):
            raise ValueError("UK source root counts must be non-negative")

    @property
    def structural(self) -> int:
        return (
            self.body_structural
            + self.supplements_structural
            + self.other_structural
        )

    @property
    def live(self) -> int:
        return self.body_live + self.supplements_live + self.other_live

    def to_dict(self) -> dict[str, int]:
        return {
            "body_structural": self.body_structural,
            "body_live": self.body_live,
            "supplements_structural": self.supplements_structural,
            "supplements_live": self.supplements_live,
            "other_structural": self.other_structural,
            "other_live": self.other_live,
        }


@dataclass(frozen=True, slots=True)
class UKSourceManifestationFinding:
    """Typed source/evidence finding; never a replay authorization."""

    rule_id: str
    blocking: bool
    witness: str = ""

    def __post_init__(self) -> None:
        if type(self.rule_id) is not str or type(self.witness) is not str:
            raise TypeError("source manifestation finding fields must be text")
        if type(self.blocking) is not bool:
            raise TypeError("source manifestation finding blocking must be bool")
        if not self.rule_id.strip():
            raise ValueError("source manifestation finding requires rule_id")


@dataclass(frozen=True, slots=True)
class UKSourceManifestationAssessment:
    """Complete source-plane assessment for one requested manifestation.

    The carrier is deliberately independent of ``IRStatute``.  It records
    what was observed at acquisition/parse time and exposes a derived replay
    base gate, but it contains no operation, target, or execution authority.
    """

    work_id: str
    requested_manifestation: str
    source_locator: str
    retrieved_at: str
    body_sha256: str
    media_type: str
    schema_identity: str
    byte_status: UKStatuteXmlAcquisitionStatus
    content_status: UKStatuteXmlContentStatus
    legal_tree_status: UKStatuteLegalTreeStatus
    root_counts: UKSourceRootCounts
    source_quality_tier: UKSourceQualityTier
    findings: tuple[UKSourceManifestationFinding, ...] = ()

    def __post_init__(self) -> None:
        text_fields = (
            ("work_id", self.work_id),
            ("requested_manifestation", self.requested_manifestation),
            ("source_locator", self.source_locator),
            ("retrieved_at", self.retrieved_at),
            ("body_sha256", self.body_sha256),
            ("media_type", self.media_type),
            ("schema_identity", self.schema_identity),
        )
        for field_name, value in text_fields:
            if type(value) is not str:
                raise TypeError(f"source manifestation {field_name} must be text")
        enum_fields = (
            ("byte_status", self.byte_status, UKStatuteXmlAcquisitionStatus),
            ("content_status", self.content_status, UKStatuteXmlContentStatus),
            ("legal_tree_status", self.legal_tree_status, UKStatuteLegalTreeStatus),
            ("source_quality_tier", self.source_quality_tier, UKSourceQualityTier),
        )
        for field_name, value, enum_type in enum_fields:
            if type(value) is not enum_type:
                raise TypeError(f"source manifestation {field_name} must be {enum_type.__name__}")
        if type(self.root_counts) is not UKSourceRootCounts:
            raise TypeError("source manifestation root_counts must be UKSourceRootCounts")
        if type(self.findings) is not tuple or any(
            type(finding) is not UKSourceManifestationFinding for finding in self.findings
        ):
            raise TypeError("source manifestation findings must be typed tuple")
        required_text_fields = (
            ("work_id", self.work_id),
            ("requested_manifestation", self.requested_manifestation),
            ("source_locator", self.source_locator),
            ("media_type", self.media_type),
        )
        for field_name, value in required_text_fields:
            if not value.strip():
                raise ValueError(
                    f"source manifestation assessment requires {field_name}"
                )
        if self.body_sha256 and (
            len(self.body_sha256) != 64
            or any(char not in "0123456789abcdef" for char in self.body_sha256)
        ):
            raise ValueError("source manifestation body_sha256 must be lowercase SHA-256")

    @property
    def replay_base_admissible(self) -> bool:
        """True only for a parsed nonempty legal tree."""

        return self.legal_tree_status is UKStatuteLegalTreeStatus.PARSED_NONEMPTY

    def replay_base_block_reason(self, *, require_nonempty: bool) -> str | None:
        """Return the stable source-admission reason for this manifestation.

        The assessment is the source-plane owner of the byte/content/legal-tree
        decision.  Review and replay callers must consume this decision rather
        than reconstructing it from a lossy ``xml_content_status`` or treating a
        byte-present envelope as an ordinary empty statute.
        """

        if self.byte_status is not UKStatuteXmlAcquisitionStatus.AVAILABLE:
            return f"{self.byte_status.value}:{self.legal_tree_status.value}"
        if require_nonempty and not self.replay_base_admissible:
            return f"enacted_base_not_replayable:{self.legal_tree_status.value}"
        if self.legal_tree_status in {
            UKStatuteLegalTreeStatus.METADATA_ONLY,
            UKStatuteLegalTreeStatus.SCHEMA_UNSUPPORTED,
            UKStatuteLegalTreeStatus.MALFORMED,
            UKStatuteLegalTreeStatus.WRONG_MANIFESTATION,
            UKStatuteLegalTreeStatus.UNREADABLE,
        }:
            return f"oracle_manifestation_not_legal_tree:{self.legal_tree_status.value}"
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "work_id": self.work_id,
            "requested_manifestation": self.requested_manifestation,
            "source_locator": self.source_locator,
            "retrieved_at": self.retrieved_at,
            "body_sha256": self.body_sha256,
            "media_type": self.media_type,
            "schema_identity": self.schema_identity,
            "byte_status": self.byte_status.value,
            "content_status": self.content_status.value,
            "legal_tree_status": self.legal_tree_status.value,
            "root_counts": self.root_counts.to_dict(),
            "source_quality_tier": self.source_quality_tier.value,
            "replay_base_admissible": self.replay_base_admissible,
            "findings": [
                {
                    "rule_id": finding.rule_id,
                    "blocking": finding.blocking,
                    "witness": finding.witness,
                }
                for finding in self.findings
            ],
        }


class UKStatuteXmlAcquisitionStatus(StrEnum):
    """Admission state for a downloaded/cached act-level XML body."""

    ABSENT = "absent"
    TOO_SMALL = "too_small"
    MULTIPLE_CHOICES = "multiple_choices"
    NON_XML = "non_xml"
    XML_PARSE_ERROR = "xml_parse_error"
    AVAILABLE = "available"


@dataclass(frozen=True)
class UKSourceState:
    source_state_status: UKSourceStatus
    size: int

    def __post_init__(self) -> None:
        if type(self.source_state_status) is not UKSourceStatus:
            raise TypeError("UK source state status must be UKSourceStatus")
        if type(self.size) is not int:
            raise TypeError("UK source state size must be an integer")
        if self.size < 0:
            raise ValueError("UK source state size must be non-negative")

    @property
    def available(self) -> bool:
        return self.source_state_status is UKSourceStatus.AVAILABLE

    @property
    def missing(self) -> bool:
        return not self.available

    def as_legacy_tuple(self) -> tuple[str, int]:
        return self.source_state_status.value, self.size


@dataclass(frozen=True)
class UKMultipleChoiceCandidate:
    href: str
    title: str

    def __post_init__(self) -> None:
        if type(self.href) is not str or type(self.title) is not str:
            raise TypeError("UK multiple-choice candidate fields must be text")
        if not self.href.strip():
            raise ValueError("UK multiple-choice candidate requires href")

    def to_dict(self) -> dict[str, str]:
        return {"href": self.href, "title": self.title}


@dataclass(frozen=True)
class UKStatuteXmlContentState:
    xml_content_status: UKStatuteXmlContentStatus
    size: int
    number_of_provisions: str
    has_body: bool
    has_schedules: bool
    parse_error: str = ""
    multiple_choice_candidates: tuple[UKMultipleChoiceCandidate, ...] = ()
    legal_tree_status: UKStatuteLegalTreeStatus = UKStatuteLegalTreeStatus.UNREADABLE
    structural_node_count: int = 0
    live_structural_node_count: int = 0
    schema_identity: str = ""
    root_counts: UKSourceRootCounts = UKSourceRootCounts()

    def __post_init__(self) -> None:
        if type(self.xml_content_status) is not UKStatuteXmlContentStatus:
            raise TypeError("UK XML content status must be UKStatuteXmlContentStatus")
        if type(self.size) is not int:
            raise TypeError("UK XML content size must be an integer")
        if self.size < 0:
            raise ValueError("UK XML content size must be non-negative")
        for field_name, value in (
            ("number_of_provisions", self.number_of_provisions),
            ("parse_error", self.parse_error),
            ("schema_identity", self.schema_identity),
        ):
            if type(value) is not str:
                raise TypeError(f"UK XML content {field_name} must be text")
        for field_name, value in (
            ("has_body", self.has_body),
            ("has_schedules", self.has_schedules),
        ):
            if type(value) is not bool:
                raise TypeError(f"UK XML content {field_name} must be bool")
        if type(self.multiple_choice_candidates) is not tuple or any(
            type(candidate) is not UKMultipleChoiceCandidate
            for candidate in self.multiple_choice_candidates
        ):
            raise TypeError("UK XML content candidates must be typed tuple")
        if type(self.legal_tree_status) is not UKStatuteLegalTreeStatus:
            raise TypeError("UK XML content legal tree status must be UKStatuteLegalTreeStatus")
        for field_name, value in (
            ("structural_node_count", self.structural_node_count),
            ("live_structural_node_count", self.live_structural_node_count),
        ):
            if type(value) is not int:
                raise TypeError(f"UK XML content {field_name} must be an integer")
            if value < 0:
                raise ValueError(f"UK XML content {field_name} must be non-negative")
        if type(self.root_counts) is not UKSourceRootCounts:
            raise TypeError("UK XML content root_counts must be UKSourceRootCounts")

    @property
    def usable_as_replay_base(self) -> bool:
        return self.xml_content_status is UKStatuteXmlContentStatus.AVAILABLE and self.legal_tree_status is UKStatuteLegalTreeStatus.PARSED_NONEMPTY

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "xml_content_status": self.xml_content_status.value,
            "size": self.size,
            "number_of_provisions": self.number_of_provisions,
            "has_body": self.has_body,
            "has_schedules": self.has_schedules,
            "usable_as_replay_base": self.usable_as_replay_base,
            "legal_tree_status": self.legal_tree_status.value,
            "structural_node_count": self.structural_node_count,
            "live_structural_node_count": self.live_structural_node_count,
            "schema_identity": self.schema_identity,
            "root_counts": self.root_counts.to_dict(),
        }
        if self.parse_error:
            row["parse_error"] = self.parse_error
        if self.multiple_choice_candidates:
            row["multiple_choice_candidates"] = [
                candidate.to_dict() for candidate in self.multiple_choice_candidates
            ]
        return row


@dataclass(frozen=True, slots=True)
class UKStatuteXmlAcquisitionState:
    """Typed source gate shared by UK XML acquisition surfaces.

    ``UKSourceStatus.AVAILABLE`` is only a size/transport observation.  This
    carrier adds the XML-shape and well-formedness checks that authorize a body
    to enter an XML cache. Metadata-only envelopes remain available source
    evidence; they are not silently upgraded to replayable legal text.
    """

    acquisition_status: UKStatuteXmlAcquisitionStatus
    source_status: UKSourceStatus
    content_status: UKStatuteXmlContentStatus
    size: int
    parse_error: str = ""

    def __post_init__(self) -> None:
        if type(self.acquisition_status) is not UKStatuteXmlAcquisitionStatus:
            raise TypeError(
                "UK XML acquisition status must be UKStatuteXmlAcquisitionStatus"
            )
        if type(self.source_status) is not UKSourceStatus:
            raise TypeError("UK XML source status must be UKSourceStatus")
        if type(self.content_status) is not UKStatuteXmlContentStatus:
            raise TypeError("UK XML content status must be UKStatuteXmlContentStatus")
        if type(self.size) is not int:
            raise TypeError("UK XML acquisition size must be an integer")
        if self.size < 0:
            raise ValueError("UK XML acquisition size must be non-negative")
        if type(self.parse_error) is not str:
            raise TypeError("UK XML acquisition parse_error must be text")

    @property
    def available(self) -> bool:
        return self.acquisition_status is UKStatuteXmlAcquisitionStatus.AVAILABLE

    @property
    def error_code(self) -> str | None:
        if self.available:
            return None
        return self.acquisition_status.value

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {
            "acquisition_status": self.acquisition_status.value,
            "source_status": self.source_status.value,
            "content_status": self.content_status.value,
            "size": self.size,
            "available": self.available,
        }
        if self.parse_error:
            row["parse_error"] = self.parse_error
        return row


def classify_uk_source_blob(blob: bytes | None) -> UKSourceState:
    if blob is None:
        return UKSourceState(source_state_status=UKSourceStatus.ABSENT, size=0)
    size = len(blob)
    if _is_uk_multiple_choices_blob(blob):
        return UKSourceState(source_state_status=UKSourceStatus.MULTIPLE_CHOICES, size=size)
    if size < MIN_UK_XML_SOURCE_BYTES:
        return UKSourceState(source_state_status=UKSourceStatus.TOO_SMALL, size=size)
    return UKSourceState(source_state_status=UKSourceStatus.AVAILABLE, size=size)


def uk_source_state_wire_tuple(blob: bytes | None) -> tuple[str, int]:
    """Return the stable CLI/CSV wire shape for UK source availability."""
    return classify_uk_source_blob(blob).as_legacy_tuple()


def classify_uk_statute_xml_content(blob: bytes | None) -> UKStatuteXmlContentState:
    """Classify whether an act-level XML blob contains replayable legal structure.

    Some historical UK ``/enacted/data.xml`` records are metadata envelopes with
    ``NumberOfProvisions="0"`` and no body/schedule payload. Parsing them as an
    empty enacted base is source evidence, not a deterministic replay failure.
    """
    source_state = classify_uk_source_blob(blob)
    if source_state.source_state_status is UKSourceStatus.ABSENT:
        return UKStatuteXmlContentState(
            xml_content_status=UKStatuteXmlContentStatus.ABSENT,
            size=source_state.size,
            number_of_provisions="",
            has_body=False,
            has_schedules=False,
            legal_tree_status=UKStatuteLegalTreeStatus.UNREADABLE,
        )
    if source_state.source_state_status is UKSourceStatus.TOO_SMALL:
        return UKStatuteXmlContentState(
            xml_content_status=UKStatuteXmlContentStatus.TOO_SMALL,
            size=source_state.size,
            number_of_provisions="",
            has_body=False,
            has_schedules=False,
            legal_tree_status=UKStatuteLegalTreeStatus.UNREADABLE,
        )
    if source_state.source_state_status is UKSourceStatus.MULTIPLE_CHOICES:
        return UKStatuteXmlContentState(
            xml_content_status=UKStatuteXmlContentStatus.MULTIPLE_CHOICES,
            size=source_state.size,
            number_of_provisions="",
            has_body=False,
            has_schedules=False,
            multiple_choice_candidates=extract_uk_multiple_choice_candidates(blob),
            legal_tree_status=UKStatuteLegalTreeStatus.UNREADABLE,
        )
    assert blob is not None
    try:
        root = parse_corpus_xml(blob)
    except ET.ParseError as exc:
        return UKStatuteXmlContentState(
            xml_content_status=UKStatuteXmlContentStatus.PARSE_ERROR,
            size=source_state.size,
            number_of_provisions="",
            has_body=False,
            has_schedules=False,
            parse_error=str(exc),
            legal_tree_status=UKStatuteLegalTreeStatus.MALFORMED,
        )
    number_of_provisions = str(root.get("NumberOfProvisions") or "")
    has_body = _uk_xml_has_local_name(root, "Body")
    has_schedules = _uk_xml_has_local_name(root, "Schedules") or _uk_xml_has_local_name(
        root,
        "Schedule",
    )
    schema_identity = _uk_schema_identity(root)
    structural_node_count = 0
    live_structural_node_count = 0
    root_counts = UKSourceRootCounts()
    if _uk_root_is_metadata_only(
        number_of_provisions, has_body=has_body, has_schedules=has_schedules
    ):
        status = UKStatuteXmlContentStatus.METADATA_ONLY
        legal_tree_status = UKStatuteLegalTreeStatus.METADATA_ONLY
    else:
        status = UKStatuteXmlContentStatus.AVAILABLE
        structural_node_count, live_structural_node_count = _uk_legal_tree_counts(root)
        root_counts = _uk_legal_tree_root_counts(root)
        legal_tree_status = _classify_uk_legal_tree_status(
            root,
            has_body=has_body,
            has_schedules=has_schedules,
            structural_node_count=structural_node_count,
            live_structural_node_count=live_structural_node_count,
        )
    if status is UKStatuteXmlContentStatus.METADATA_ONLY:
        structural_node_count = 0
        live_structural_node_count = 0
    return UKStatuteXmlContentState(
        xml_content_status=status,
        size=source_state.size,
        number_of_provisions=number_of_provisions,
        has_body=has_body,
        has_schedules=has_schedules,
        legal_tree_status=legal_tree_status,
        structural_node_count=structural_node_count,
        live_structural_node_count=live_structural_node_count,
        schema_identity=schema_identity,
        root_counts=root_counts,
    )


def classify_uk_statute_xml_acquisition(
    blob: bytes | None,
) -> UKStatuteXmlAcquisitionState:
    """Classify whether a body may enter an act-level XML cache.

    This is the shared acquisition gate for native corpus, single-statute,
    and affecting-act prefetch lanes. It composes the cheap source-status
    check with a transport-shape prefilter and the typed XML-content parser;
    it does not claim that an ``AVAILABLE`` body is replayable legal text.
    """
    source_state = classify_uk_source_blob(blob)
    source_status = source_state.source_state_status
    if source_status is not UKSourceStatus.AVAILABLE:
        return UKStatuteXmlAcquisitionState(
            acquisition_status=UKStatuteXmlAcquisitionStatus(source_status.value),
            source_status=source_status,
            content_status=UKStatuteXmlContentStatus(source_status.value),
            size=source_state.size,
        )
    assert blob is not None
    if not _is_uk_xml_source_shape(blob):
        return UKStatuteXmlAcquisitionState(
            acquisition_status=UKStatuteXmlAcquisitionStatus.NON_XML,
            source_status=source_status,
            content_status=UKStatuteXmlContentStatus.AVAILABLE,
            size=source_state.size,
        )
    content_state = classify_uk_statute_xml_content(blob)
    if content_state.xml_content_status is UKStatuteXmlContentStatus.PARSE_ERROR:
        return UKStatuteXmlAcquisitionState(
            acquisition_status=UKStatuteXmlAcquisitionStatus.XML_PARSE_ERROR,
            source_status=source_status,
            content_status=content_state.xml_content_status,
            size=source_state.size,
            parse_error=content_state.parse_error,
        )
    return UKStatuteXmlAcquisitionState(
        acquisition_status=UKStatuteXmlAcquisitionStatus.AVAILABLE,
        source_status=source_status,
        content_status=content_state.xml_content_status,
        size=source_state.size,
    )


def assess_uk_source_manifestation(
    *,
    work_id: str,
    requested_manifestation: str,
    source_locator: str,
    blob: bytes | None,
    retrieved_at: str = "",
    media_type: str = "application/xml",
) -> UKSourceManifestationAssessment:
    """Build one complete post-parse source manifestation assessment.

    The content classifier is invoked exactly once here.  Acquisition status,
    schema identity, root counts, and the typed finding are derived from that
    same parsed observation; callers must not use this carrier as replay
    authority.
    """

    source_state = classify_uk_source_blob(blob)
    content_state = classify_uk_statute_xml_content(blob)
    if source_state.source_state_status is UKSourceStatus.ABSENT:
        byte_status = UKStatuteXmlAcquisitionStatus.ABSENT
    elif source_state.source_state_status is UKSourceStatus.TOO_SMALL:
        byte_status = UKStatuteXmlAcquisitionStatus.TOO_SMALL
    elif source_state.source_state_status is UKSourceStatus.MULTIPLE_CHOICES:
        byte_status = UKStatuteXmlAcquisitionStatus.MULTIPLE_CHOICES
    elif blob is not None and not _is_uk_xml_source_shape(blob):
        byte_status = UKStatuteXmlAcquisitionStatus.NON_XML
    elif content_state.xml_content_status is UKStatuteXmlContentStatus.PARSE_ERROR:
        byte_status = UKStatuteXmlAcquisitionStatus.XML_PARSE_ERROR
    else:
        byte_status = UKStatuteXmlAcquisitionStatus.AVAILABLE

    manifestation_mismatch = (
        byte_status is UKStatuteXmlAcquisitionStatus.AVAILABLE
        and content_state.xml_content_status is UKStatuteXmlContentStatus.AVAILABLE
        and _uk_manifestation_locator_mismatch(
            requested_manifestation,
            source_locator,
        )
    )
    legal_tree_status = content_state.legal_tree_status
    if manifestation_mismatch:
        # The parsed tree may be perfectly well formed, but it is not the
        # manifestation the caller asked for.  Keep that distinction in the
        # source plane instead of allowing a latest/revised or PIT body to be
        # mistaken for an enacted base (or vice versa).
        legal_tree_status = UKStatuteLegalTreeStatus.WRONG_MANIFESTATION

    if byte_status in {
        UKStatuteXmlAcquisitionStatus.NON_XML,
        UKStatuteXmlAcquisitionStatus.XML_PARSE_ERROR,
    }:
        quality = UKSourceQualityTier.MALFORMED
        finding_rule = "uk_source_manifestation.malformed"
        finding_blocking = True
    elif byte_status is not UKStatuteXmlAcquisitionStatus.AVAILABLE:
        quality = UKSourceQualityTier.SOURCE_UNAVAILABLE
        finding_rule = "uk_source_manifestation.byte_admission_blocked"
        finding_blocking = True
    elif content_state.xml_content_status is UKStatuteXmlContentStatus.METADATA_ONLY:
        quality = UKSourceQualityTier.METADATA_ONLY
        finding_rule = "uk_source_manifestation.metadata_only"
        finding_blocking = True
    elif content_state.legal_tree_status is UKStatuteLegalTreeStatus.MALFORMED:
        quality = UKSourceQualityTier.MALFORMED
        finding_rule = "uk_source_manifestation.malformed"
        finding_blocking = True
    elif content_state.legal_tree_status is UKStatuteLegalTreeStatus.SCHEMA_UNSUPPORTED:
        quality = UKSourceQualityTier.SCHEMA_UNSUPPORTED
        finding_rule = "uk_source_manifestation.schema_unsupported"
        finding_blocking = True
    elif manifestation_mismatch:
        quality = UKSourceQualityTier.WRONG_MANIFESTATION
        finding_rule = "uk_source_manifestation.wrong_manifestation"
        finding_blocking = True
    else:
        quality = UKSourceQualityTier.STRUCTURED_XML
        finding_rule = (
            "uk_source_manifestation.typed_empty_legal_state"
            if legal_tree_status
            is UKStatuteLegalTreeStatus.PARSED_EMPTY_TYPED_LEGAL_STATE
            else "uk_source_manifestation.parsed_nonempty"
        )
        finding_blocking = False

    body_sha256 = hashlib.sha256(blob).hexdigest() if blob is not None else ""
    return UKSourceManifestationAssessment(
        work_id=work_id,
        requested_manifestation=requested_manifestation,
        source_locator=source_locator,
        retrieved_at=retrieved_at,
        body_sha256=body_sha256,
        media_type=media_type,
        schema_identity=content_state.schema_identity,
        byte_status=byte_status,
        content_status=content_state.xml_content_status,
        legal_tree_status=legal_tree_status,
        root_counts=content_state.root_counts,
        source_quality_tier=quality,
        findings=(
            UKSourceManifestationFinding(
                rule_id=finding_rule,
                blocking=finding_blocking,
                witness=source_locator,
            ),
        ),
    )


def _uk_manifestation_locator_mismatch(
    requested_manifestation: str,
    source_locator: str,
) -> bool:
    """Return whether a recognizable UK XML locator contradicts its request.

    This is a source-identity check, not a legal-state predicate.  It only
    judges the canonical legislation.gov.uk-style ``.../data.xml`` paths (and
    equivalent test locators); opaque storage locators remain unclassified
    rather than being guessed.  The recognized requests are the three values
    emitted by the structural-review loader: ``enacted``, ``latest_revised``,
    and ``point_in_time:YYYY-MM-DD``.
    """

    requested = requested_manifestation.strip().lower()
    path = urlsplit(source_locator).path.rstrip("/")
    if not path.endswith("/data.xml"):
        return False
    segments = tuple(segment for segment in path.split("/") if segment)
    if len(segments) < 2 or segments[-1] != "data.xml":
        return False
    manifestation_segment = segments[-2]

    if requested == "enacted":
        return manifestation_segment != "enacted"
    if requested == "latest_revised":
        return manifestation_segment == "enacted" or _is_iso_date_segment(
            manifestation_segment
        )
    if requested.startswith("point_in_time:"):
        expected = requested.removeprefix("point_in_time:")
        if not _is_iso_date_segment(expected):
            return True
        return manifestation_segment != expected
    return False


def _is_iso_date_segment(value: str) -> bool:
    """Recognize the canonical date segment without a surface regex guess."""

    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return len(value) == 10


def _uk_root_is_metadata_only(
    number_of_provisions: str, *, has_body: bool, has_schedules: bool
) -> bool:
    return number_of_provisions == "0" and not has_body and not has_schedules


def _uk_xml_body_schedule_flags(root: ET._Element) -> tuple[bool, bool]:
    """Return body/schedule presence with one document-order source scan."""

    has_body = False
    has_schedules = False
    for element in root.iter():
        tag = element.tag
        if not isinstance(tag, str):
            continue
        local_name = tag.rsplit("}", 1)[-1]
        if local_name == "Body":
            has_body = True
        elif local_name in {"Schedules", "Schedule"}:
            has_schedules = True
        if has_body and has_schedules:
            break
    return has_body, has_schedules


_UK_LEGAL_TREE_TAGS = frozenset(
    {
        "Body",
        "Schedules",
        "Schedule",
        "Part",
        "Chapter",
        "P1",
        "P2",
        "P3",
        "P4",
        "P5",
        "P6",
        "P7",
        "P8",
        "Pblock",
        "P1group",
        "Pgroup",
        "Pparagraph",
        "Psubparagraph",
        "Pitem",
        "Rule",
        "Article",
        "Regulation",
        "Paragraph",
        "Subparagraph",
        "Table",
        "ScheduleEntry",
    }
)
_UK_INACTIVE_STATUS_VALUES = frozenset(
    {"repealed", "revoked", "spent", "abandoned", "omitted"}
)


def _uk_schema_identity(root: ET._Element) -> str:
    """Return the parsed root namespace/local-name identity."""

    tag = root.tag
    if not isinstance(tag, str):
        return ""
    if tag.startswith("{") and "}" in tag:
        namespace, local_name = tag[1:].split("}", 1)
        return f"{namespace}#{local_name}"
    return tag


def _uk_local_name(element: ET._Element) -> str:
    tag = element.tag
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _uk_structural_element(element: ET._Element) -> bool:
    return _uk_local_name(element) in _UK_LEGAL_TREE_TAGS


def _uk_element_is_inactive(element: ET._Element) -> bool:
    status = str(element.get("Status") or "").strip().lower()
    return status in _UK_INACTIVE_STATUS_VALUES


def _uk_legal_tree_counts(root: ET._Element) -> tuple[int, int]:
    """Count source-addressable structural nodes and explicitly live nodes.

    This is a source observation only.  It intentionally does not evaluate
    commencement dates or invent a point-in-time slice; it only recognizes
    publisher lifecycle markers that make a whole-act empty manifestation
    distinguishable from a parser that produced no tree.
    """

    structural = 0
    live = 0
    for element in root.iter():
        if not _uk_structural_element(element):
            continue
        if not (element.get("eId") or element.get("id")):
            continue
        structural += 1
        if not _uk_element_is_inactive(element):
            live += 1
    return structural, live


def _uk_legal_tree_root_counts(root: ET._Element) -> UKSourceRootCounts:
    """Partition source-addressable nodes by body/supplements/other root."""

    body_structural = body_live = 0
    supplements_structural = supplements_live = 0
    other_structural = other_live = 0
    for element in root.iter():
        if not _uk_structural_element(element):
            continue
        if not (element.get("eId") or element.get("id")):
            continue
        local_name = _uk_local_name(element)
        root_kind = "other"
        if local_name in {"Schedule", "Schedules"}:
            root_kind = "supplements"
        else:
            for ancestor in element.iterancestors():
                ancestor_name = _uk_local_name(ancestor)
                if ancestor_name == "Body":
                    root_kind = "body"
                    break
                if ancestor_name in {"Schedule", "Schedules"}:
                    root_kind = "supplements"
                    break
        live = not _uk_element_is_inactive(element)
        if root_kind == "body":
            body_structural += 1
            body_live += int(live)
        elif root_kind == "supplements":
            supplements_structural += 1
            supplements_live += int(live)
        else:
            other_structural += 1
            other_live += int(live)
    return UKSourceRootCounts(
        body_structural=body_structural,
        body_live=body_live,
        supplements_structural=supplements_structural,
        supplements_live=supplements_live,
        other_structural=other_structural,
        other_live=other_live,
    )


def _uk_has_explicit_whole_act_lifecycle_marker(root: ET._Element) -> bool:
    """Return whether a root/container explicitly marks the legal tree inactive."""

    root_status = str(root.get("Status") or "").strip().lower()
    if root_status in _UK_INACTIVE_STATUS_VALUES:
        return True
    if root.get("RestrictStartDate") or root.get("RestrictEndDate"):
        # A restricted manifestation is not automatically empty.  It is a
        # lifecycle witness only when the body/schedule container itself also
        # carries an inactive status.
        pass
    for element in root.iter():
        if _uk_local_name(element) not in {"Body", "Schedules", "Schedule"}:
            continue
        if _uk_element_is_inactive(element):
            return True
    return False


def _classify_uk_legal_tree_status(
    root: ET._Element,
    *,
    has_body: bool,
    has_schedules: bool,
    structural_node_count: int,
    live_structural_node_count: int,
) -> UKStatuteLegalTreeStatus:
    if not has_body and not has_schedules:
        return UKStatuteLegalTreeStatus.SCHEMA_UNSUPPORTED
    if structural_node_count == 0:
        return UKStatuteLegalTreeStatus.SCHEMA_UNSUPPORTED
    if live_structural_node_count > 0:
        return UKStatuteLegalTreeStatus.PARSED_NONEMPTY
    if _uk_has_explicit_whole_act_lifecycle_marker(root):
        return UKStatuteLegalTreeStatus.PARSED_EMPTY_TYPED_LEGAL_STATE
    return UKStatuteLegalTreeStatus.SCHEMA_UNSUPPORTED


def uk_root_is_metadata_only_stub(root: ET._Element) -> bool:
    """True iff an ALREADY-PARSED UK affecting-act root is a PDF-only stub.

    A PDF-only UK Act (~7.8k upstream) admits only a ``NumberOfProvisions="0"``
    metadata envelope with no ``<Body>``/``<Schedule>`` as its ``/data.xml`` and
    ``/enacted/data.xml``.  The size-only :func:`classify_uk_source_blob` gate
    reports such a stub as ``available`` (it is well over
    ``MIN_UK_XML_SOURCE_BYTES``), so the affecting-source extraction parses it into
    an empty tree, finds no source node, and the structural effect lowers to zero
    ops.  This structure-aware predicate distinguishes that PDF-only-affecting-text
    pathology (the amending Act's text is simply not in the archive as XML) from a
    genuine target-geometry miss against a real body, so the missing-payload
    lowering gate can TYPE the gap instead of misattributing it.

    Operates on the ALREADY-PARSED root — the affecting-source builder parses the
    blob exactly once and reuses that root here, so metadata-only detection adds no
    second parse (the per-act single-parse invariant is preserved).  Only the
    ``metadata_only`` shape is a stub here: ``absent``/``too_small``/``parse_error``
    already carry their own typed affecting-source rejections upstream.
    """
    number_of_provisions = str(root.get("NumberOfProvisions") or "")
    has_body, has_schedules = _uk_xml_body_schedule_flags(root)
    return _uk_root_is_metadata_only(
        number_of_provisions, has_body=has_body, has_schedules=has_schedules
    )


def uk_enacted_blob_replay_base_usability(
    blob: bytes | None,
) -> tuple[bool, str]:
    """Return ``(usable_as_replay_base, xml_content_status)`` for an enacted blob.

    Thin wrapper over :func:`classify_uk_statute_xml_content` for callers that
    replay an *enacted* base (the self-consistency projector, and any future
    replay-driver).  A metadata-only enacted envelope (``NumberOfProvisions="0"``
    with no ``Body``/``Schedule`` payload — common for pre-digitisation UK acts
    whose enacted text was never published as structured XML) parses into an
    empty IR tree.  Replaying a rich amendment chain against that empty base
    manufactures target-absent / missing-branch / missing-payload findings that
    are artefacts of the thin source, not chain inconsistencies.  Consulting this
    predicate lets replay drivers skip such bases the same way the oracle-bench
    paths already do via :pyattr:`UKStatuteXmlContentState.usable_as_replay_base`.

    The size/multiple-choices gate (:func:`uk_source_state_wire_tuple`) does *not*
    catch these — a metadata stub is well over ``MIN_UK_XML_SOURCE_BYTES`` — so
    this is a strictly stronger, structure-aware base-usability check.
    """
    state = classify_uk_statute_xml_content(blob)
    return state.usable_as_replay_base, state.xml_content_status.value


def _uk_xml_has_local_name(root: ET._Element, local_name: str) -> bool:
    for el in root.iter():
        # ``ET.QName`` allocates a wrapper for every visited element.  The
        # source parser already exposes Clark-notation tags as strings, so the
        # local-name split is equivalent for namespaced and bare UK XML while
        # keeping this metadata-only predicate allocation-free.
        tag = el.tag
        if isinstance(tag, str) and tag.rsplit("}", 1)[-1] == local_name:
            return True
    return False


def _is_uk_multiple_choices_blob(blob: bytes) -> bool:
    preview = blob[:65536].decode("utf-8", errors="ignore").lower()
    if preview.startswith("http 300 multiple choices"):
        return True
    return (
        "multiple choices" in preview
        and (
            "the link that you've followed could mean either of the following" in preview
            or "the link that you've followed could mean any of the following" in preview
        )
    )


def _is_uk_xml_source_shape(blob: bytes) -> bool:
    """Return whether a response has an XML-like leading shape.

    This is only a transport prefilter. XML well-formedness and content status
    are owned by :func:`classify_uk_statute_xml_content` above.
    """
    head = blob.lstrip(b"\xef\xbb\xbf \t\r\n")
    lower_head = head[:64].lower()
    if lower_head.startswith((b"<!doctype html", b"<html")):
        return False
    return head[:1] == b"<"


class _UKMultipleChoiceHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._active_href = ""
        self._active_text: list[str] = []
        self.candidates: list[UKMultipleChoiceCandidate] = []

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        href = ""
        for name, value in attrs:
            if name.lower() == "href" and value:
                href = value.strip()
                break
        if href.startswith("/") or href.startswith(UK_LEGISLATION_BASE_URL):
            self._active_href = href
            self._active_text = []

    @override
    def handle_data(self, data: str) -> None:
        if self._active_href:
            self._active_text.append(data)

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "a" or not self._active_href:
            return
        title = " ".join("".join(self._active_text).split())
        if title:
            self.candidates.append(
                UKMultipleChoiceCandidate(href=self._active_href, title=title)
            )
        self._active_href = ""
        self._active_text = []


def extract_uk_multiple_choice_candidates(
    blob: bytes | None,
) -> tuple[UKMultipleChoiceCandidate, ...]:
    if not blob:
        return ()
    parser = _UKMultipleChoiceHTMLParser()
    parser.feed(blob.decode("utf-8", errors="ignore"))
    return tuple(parser.candidates)


def uk_multiple_choice_candidate_data_urls(
    blob: bytes | None,
    *,
    include_current: bool = True,
    include_enacted: bool = True,
) -> tuple[str, ...]:
    """Return leaf ``data.xml`` URLs named by a UK Multiple Choices page.

    The ambiguous URL is not canonicalized to one candidate.  Each leaf is
    returned under its own legislation.gov.uk locator so acquisition can store
    all source witnesses without promoting any one candidate for replay.
    """
    urls: list[str] = []
    seen: set[str] = set()
    for candidate in extract_uk_multiple_choice_candidates(blob):
        base_url = _normalise_uk_multiple_choice_candidate_href(candidate.href)
        if not base_url:
            continue
        for url in _candidate_base_data_urls(
            base_url,
            include_current=include_current,
            include_enacted=include_enacted,
        ):
            if url not in seen:
                urls.append(url)
                seen.add(url)
    return tuple(urls)


def fetch_uk_multiple_choice_candidate_sources(
    blob: bytes | None,
    *,
    include_current: bool,
    include_enacted: bool,
    source_url: str = "",
    cached_available: Callable[[str], bool],
    fetch: Callable[[str], tuple[bytes | None, int | None]],
    source_error: Callable[[bytes | None, int | None], str | None],
    store_available: Callable[[str, bytes], bool],
    unresolved_nested_multiple_choice: Callable[[str], None] | None = None,
    max_depth: int = 4,
) -> int:
    """Fetch available leaf XML witnesses named by UK Multiple Choices pages.

    This is an acquisition rule, not target selection.  The ambiguous URL is
    never stored as authoritative XML and no candidate is promoted as canonical.
    Nested Multiple Choices pages are crawled with loop protection so bad aliases
    like self-linking regnal-session pages can still expose real leaf witnesses.
    """

    def crawl(current_blob: bytes | None, origin_url: str, seen: set[str], depth: int) -> int:
        if depth > max_depth:
            return 0
        if origin_url:
            seen.add(origin_url)
        fetched = 0
        for url in uk_multiple_choice_candidate_data_urls(
            current_blob,
            include_current=include_current,
            include_enacted=include_enacted,
        ):
            if url in seen:
                continue
            seen.add(url)
            if cached_available(url):
                continue
            data, status = fetch(url)
            error = source_error(data, status)
            if data and error is None:
                if store_available(url, data):
                    fetched += 1
            elif data and error == UKSourceStatus.MULTIPLE_CHOICES.value:
                nested_fetched = crawl(data, url, seen, depth + 1)
                if nested_fetched == 0 and unresolved_nested_multiple_choice is not None:
                    unresolved_nested_multiple_choice(url)
                fetched += nested_fetched
        return fetched

    return crawl(blob, source_url, set(), 0)


def _normalise_uk_multiple_choice_candidate_href(href: str) -> str:
    raw_href = href.strip()
    if not raw_href:
        return ""
    split = urlsplit(raw_href)
    if split.scheme and split.netloc != "www.legislation.gov.uk":
        return ""
    path = split.path if split.scheme else raw_href.split("?", 1)[0].split("#", 1)[0]
    parts = [part for part in path.strip("/").split("/") if part]
    if len(parts) < 3 or parts[0] not in UK_MULTIPLE_CHOICE_DOCUMENT_TYPES:
        return ""
    if any(_is_timestamp_like_path_segment(part) for part in parts[1:3]):
        return ""
    return f"{UK_LEGISLATION_BASE_URL}/{'/'.join(parts)}"


def _is_timestamp_like_path_segment(part: str) -> bool:
    return ":" in part or "T" in part or part.endswith("Z")


def _candidate_base_data_urls(
    base_url: str,
    *,
    include_current: bool,
    include_enacted: bool,
) -> tuple[str, ...]:
    if base_url.endswith("/data.xml"):
        return (base_url,)
    if base_url.endswith("/enacted"):
        urls: list[str] = []
        current_base = base_url.removesuffix("/enacted")
        if include_enacted:
            urls.append(f"{base_url}/data.xml")
        if include_current:
            urls.append(f"{current_base}/data.xml")
        return tuple(urls)
    urls = []
    if include_current:
        urls.append(f"{base_url}/data.xml")
    if include_enacted:
        urls.append(f"{base_url}/enacted/data.xml")
    return tuple(urls)


def _uk_source_diagnostic(
    *,
    rule_id: str,
    family: str,
    phase: str,
    reason: str,
    blocking: bool,
    **detail: Any,
) -> dict[str, Any]:
    return diagnostic_detail(
        rule_id=rule_id,
        family=family,
        phase=phase,
        reason=reason,
        blocking=blocking,
        detail=detail,
    )


def uk_source_xml_parse_rejection(
    *,
    statute_id: str,
    side: str,
    source_url: str,
    exc: Exception,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id=f"uk_{side}_xml_parse_rejected",
        family="source_pathology",
        phase="parse",
        reason="UK source XML was available but could not be parsed.",
        blocking=True,
        statute_id=statute_id,
        side=side,
        source_url=source_url,
        exception_type=type(exc).__name__,
        exception_message=str(exc),
    )


def uk_source_parse_observations_from_ir(ir: Any) -> list[dict[str, Any]]:
    """Return nonblocking source-parse observations carried by parsed UK IR."""
    metadata = getattr(ir, "metadata", {}) or {}
    rows = metadata.get("source_parse_observations", ())
    if not isinstance(rows, (list, tuple)):
        return []
    return [dict(row) for row in rows if isinstance(row, dict)]


def uk_affecting_act_xml_missing_rejection(
    *,
    effect_id: str,
    affecting_act_id: str,
    locator: str,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_xml_missing_rejected",
        family="source_pathology",
        phase="acquisition",
        reason="UK affecting act XML was missing from the archive, so the effect source fragment could not be extracted.",
        blocking=True,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        locator=locator,
    )


def uk_affecting_act_class_unmapped_rejection(
    *,
    effect_id: str,
    affecting_act_id: str,
    locator: str,
    affecting_class: str,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_class_unmapped_rejected",
        family="source_pathology",
        phase="acquisition",
        reason=(
            "UK affecting act class has no document-type slug mapping and the effect "
            "carried no resolvable URI, so the affecting-act id was guessed and did not "
            "resolve. Add a class-to-slug mapping (or a usable AffectingURI) rather than "
            "treating this as a generic missing-XML case."
        ),
        blocking=True,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        locator=locator,
        affecting_class=affecting_class,
    )


def uk_affecting_act_xml_parse_rejection(
    *,
    effect_id: str,
    affecting_act_id: str,
    locator: str,
    exc: Exception,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_xml_parse_rejected",
        family="source_pathology",
        phase="parse",
        reason="UK affecting act XML was available but could not be parsed, so the effect source fragment could not be extracted.",
        blocking=True,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        locator=locator,
        exception_type=type(exc).__name__,
        exception_message=str(exc),
    )


def uk_affecting_act_xml_too_small_rejection(
    *,
    effect_id: str,
    affecting_act_id: str,
    locator: str,
    source_size: int,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_xml_too_small_rejected",
        family="source_pathology",
        phase="acquisition",
        reason="UK affecting act XML was present but too small to trust, so the effect source fragment could not be extracted.",
        blocking=True,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        locator=locator,
        source_size=int(source_size),
    )


def uk_affecting_act_current_shell_enacted_source_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    current_locator: str,
    enacted_locator: str,
    current_source_size: int,
    enacted_source_size: int,
    current_text_preview: str,
    enacted_text_preview: str,
) -> dict[str, Any]:
    return SourceLaneSelectionEvidence(
        rule_id="uk_affecting_act_current_shell_enacted_source_selected",
        phase="acquisition",
        reason=(
            "UK current affecting-act XML extracted only a non-substantive dot-leader "
            "shell, while the official enacted XML contained substantive text for the "
            "same affecting provision."
        ),
        selected_lane="enacted_xml",
        selected_locator=enacted_locator,
        blocking=False,
        attempts=(
            SourceLaneAttempt(
                lane="current_xml",
                locator=current_locator,
                lane_attempt_status="rejected_non_substantive_shell",
                detail={"source_size": int(current_source_size), "text_preview": current_text_preview},
            ),
            SourceLaneAttempt(
                lane="enacted_xml",
                locator=enacted_locator,
                lane_attempt_status="selected",
                detail={"source_size": int(enacted_source_size), "text_preview": enacted_text_preview},
            ),
        ),
        detail={
            "effect_id": effect_id,
            "affecting_act_id": affecting_act_id,
            "affecting_provisions": affecting_provisions,
            "current_locator": current_locator,
            "enacted_locator": enacted_locator,
            "current_source_size": int(current_source_size),
            "enacted_source_size": int(enacted_source_size),
            "current_text_preview": current_text_preview,
            "enacted_text_preview": enacted_text_preview,
        },
    ).to_diagnostic_detail()


def uk_affecting_act_current_placement_enacted_source_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    current_locator: str,
    enacted_locator: str,
    current_source_size: int,
    enacted_source_size: int,
    current_text_preview: str,
    enacted_text_preview: str,
) -> dict[str, Any]:
    """Record a dated source-lane switch for a shared placement payload.

    Current XML can retain the destination instruction while omitting the
    sibling ``BlockAmendment`` that carries the inserted text.  Enacted XML is
    selected only after the typed placement/payload resolver proves that exact
    sibling geometry; this diagnostic records that acquisition fact without
    granting replay authority by itself.
    """
    return SourceLaneSelectionEvidence(
        rule_id="uk_affecting_act_current_placement_enacted_source_selected",
        phase="acquisition",
        reason=(
            "UK current affecting-act XML exposed the placement instruction but "
            "not its shared sibling BlockAmendment payload; the official enacted "
            "XML preserved the exact payload witness."
        ),
        selected_lane="enacted_xml",
        selected_locator=enacted_locator,
        blocking=False,
        attempts=(
            SourceLaneAttempt(
                lane="current_xml",
                locator=current_locator,
                lane_attempt_status="rejected_shared_payload_missing",
                detail={
                    "source_size": int(current_source_size),
                    "text_preview": current_text_preview,
                },
            ),
            SourceLaneAttempt(
                lane="enacted_xml",
                locator=enacted_locator,
                lane_attempt_status="selected",
                detail={
                    "source_size": int(enacted_source_size),
                    "text_preview": enacted_text_preview,
                },
            ),
        ),
        detail={
            "effect_id": effect_id,
            "affecting_act_id": affecting_act_id,
            "affecting_provisions": affecting_provisions,
            "current_locator": current_locator,
            "enacted_locator": enacted_locator,
            "current_source_size": int(current_source_size),
            "enacted_source_size": int(enacted_source_size),
            "current_text_preview": current_text_preview,
            "enacted_text_preview": enacted_text_preview,
        },
    ).to_diagnostic_detail()


def uk_affecting_act_current_nonoperative_enacted_source_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    current_locator: str,
    enacted_locator: str,
    current_source_size: int,
    enacted_source_size: int,
    current_text_preview: str,
    enacted_text_preview: str,
    trigger: str,
) -> dict[str, Any]:
    """Record an enacted-lane switch when current XML is not amendatory text.

    A current affecting-act snapshot can expose the already-consolidated target
    provision at the cited source id.  For a structural effect, the enacted
    snapshot is admissible only when it carries the corresponding operative
    source language; this receipt records that typed lane comparison.
    """
    return SourceLaneSelectionEvidence(
        rule_id="uk_affecting_act_current_nonoperative_enacted_source_selected",
        phase="acquisition",
        reason=(
            "UK current affecting-act XML exposed a non-operative consolidated "
            "provision (or an editorial ellipsis gap), while the exact enacted "
            "source provision carried the structural amendment instruction."
        ),
        selected_lane="enacted_xml",
        selected_locator=enacted_locator,
        blocking=False,
        attempts=(
            SourceLaneAttempt(
                lane="current_xml",
                locator=current_locator,
                lane_attempt_status="rejected_nonoperative_or_editorial_gap",
                detail={
                    "source_size": int(current_source_size),
                    "text_preview": current_text_preview,
                    "trigger": trigger,
                },
            ),
            SourceLaneAttempt(
                lane="enacted_xml",
                locator=enacted_locator,
                lane_attempt_status="selected",
                detail={
                    "source_size": int(enacted_source_size),
                    "text_preview": enacted_text_preview,
                },
            ),
        ),
        detail={
            "effect_id": effect_id,
            "affecting_act_id": affecting_act_id,
            "affecting_provisions": affecting_provisions,
            "current_locator": current_locator,
            "enacted_locator": enacted_locator,
            "current_source_size": int(current_source_size),
            "enacted_source_size": int(enacted_source_size),
            "current_text_preview": current_text_preview,
            "enacted_text_preview": enacted_text_preview,
            "trigger": trigger,
        },
    ).to_diagnostic_detail()


def uk_affecting_act_current_embedded_table_gap_enacted_source_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    current_locator: str,
    enacted_locator: str,
    current_source_size: int,
    enacted_source_size: int,
    current_text_preview: str,
    enacted_text_preview: str,
    current_table_count: int,
    enacted_table_count: int,
) -> dict[str, Any]:
    """Record a source-lane switch for a table-bearing amendment gap.

    A consolidated affecting-act snapshot can retain the operative instruction
    (for example, ``insert ... in the following table``) while dropping the
    table payload that was present in the enacted XML.  The enacted lane is
    selected only when the typed source comparison proves that exact shape:
    the current provision has no table and the enacted provision has one or
    more.  This receipt records the source pathology; it does not itself grant
    replay authority.
    """
    return SourceLaneSelectionEvidence(
        rule_id="uk_affecting_act_current_embedded_table_gap_enacted_source_selected",
        phase="acquisition",
        reason=(
            "UK current affecting-act XML retained an operative instruction that "
            "refers to a following table but omitted its table payload; the exact "
            "enacted provision carried the table witness."
        ),
        selected_lane="enacted_xml",
        selected_locator=enacted_locator,
        blocking=False,
        attempts=(
            SourceLaneAttempt(
                lane="current_xml",
                locator=current_locator,
                lane_attempt_status="rejected_embedded_table_payload_gap",
                detail={
                    "source_size": int(current_source_size),
                    "text_preview": current_text_preview,
                    "table_count": int(current_table_count),
                },
            ),
            SourceLaneAttempt(
                lane="enacted_xml",
                locator=enacted_locator,
                lane_attempt_status="selected",
                detail={
                    "source_size": int(enacted_source_size),
                    "text_preview": enacted_text_preview,
                    "table_count": int(enacted_table_count),
                },
            ),
        ),
        detail={
            "effect_id": effect_id,
            "affecting_act_id": affecting_act_id,
            "affecting_provisions": affecting_provisions,
            "current_locator": current_locator,
            "enacted_locator": enacted_locator,
            "current_source_size": int(current_source_size),
            "enacted_source_size": int(enacted_source_size),
            "current_text_preview": current_text_preview,
            "enacted_text_preview": enacted_text_preview,
            "current_table_count": int(current_table_count),
            "enacted_table_count": int(enacted_table_count),
        },
    ).to_diagnostic_detail()


def uk_affecting_act_current_editorial_gap_enacted_source_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    current_locator: str,
    enacted_locator: str,
    current_source_size: int,
    enacted_source_size: int,
    current_text_preview: str,
    enacted_text_preview: str,
) -> dict[str, Any]:
    return SourceLaneSelectionEvidence(
        rule_id="uk_affecting_act_current_editorial_gap_enacted_source_selected",
        phase="acquisition",
        reason=(
            "UK current affecting-act XML exposes the requested source provision, "
            "but the extracted specified-provisions list contains editorial omission "
            "dots; the enacted XML preserves the complete operative amendment source."
        ),
        selected_lane="enacted_xml",
        selected_locator=enacted_locator,
        blocking=False,
        attempts=(
            SourceLaneAttempt(
                lane="current_xml",
                locator=current_locator,
                lane_attempt_status="rejected_editorial_omission_gap",
                detail={"source_size": int(current_source_size), "text_preview": current_text_preview},
            ),
            SourceLaneAttempt(
                lane="enacted_xml",
                locator=enacted_locator,
                lane_attempt_status="selected",
                detail={"source_size": int(enacted_source_size), "text_preview": enacted_text_preview},
            ),
        ),
        detail={
            "effect_id": effect_id,
            "affecting_act_id": affecting_act_id,
            "affecting_provisions": affecting_provisions,
            "current_locator": current_locator,
            "enacted_locator": enacted_locator,
            "current_source_size": int(current_source_size),
            "enacted_source_size": int(enacted_source_size),
            "current_text_preview": current_text_preview,
            "enacted_text_preview": enacted_text_preview,
        },
    ).to_diagnostic_detail()


def uk_affecting_act_missing_current_enacted_source_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    current_locator: str,
    enacted_locator: str,
    current_source_size: int,
    enacted_source_size: int,
    enacted_text_preview: str,
) -> dict[str, Any]:
    return SourceLaneSelectionEvidence(
        rule_id="uk_affecting_act_missing_current_enacted_source_selected",
        phase="acquisition",
        reason=(
            "UK current affecting-act XML did not expose an extractable same-provision "
            "source node, while the official enacted XML contained substantive text for "
            "that exact affecting provision."
        ),
        selected_lane="enacted_xml",
        selected_locator=enacted_locator,
        blocking=False,
        attempts=(
            SourceLaneAttempt(
                lane="current_xml",
                locator=current_locator,
                lane_attempt_status="missing_same_provision_source",
                detail={"source_size": int(current_source_size)},
            ),
            SourceLaneAttempt(
                lane="enacted_xml",
                locator=enacted_locator,
                lane_attempt_status="selected",
                detail={"source_size": int(enacted_source_size), "text_preview": enacted_text_preview},
            ),
        ),
        detail={
            "effect_id": effect_id,
            "affecting_act_id": affecting_act_id,
            "affecting_provisions": affecting_provisions,
            "current_locator": current_locator,
            "enacted_locator": enacted_locator,
            "current_source_size": int(current_source_size),
            "enacted_source_size": int(enacted_source_size),
            "enacted_text_preview": enacted_text_preview,
        },
    ).to_diagnostic_detail()


def uk_affecting_act_single_amendment_child_source_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    source_container_id: str,
    selected_child_id: str,
    selected_child_label: str,
    selected_child_text_preview: str,
) -> dict[str, Any]:
    reason = (
        "UK effects metadata named a broad source container whose current "
        "version was only a shell, while the enacted source container had "
        "exactly one child carrying an amendment payload. LawVM selected "
        "that child rather than smuggling the context sibling into the payload."
    )
    return SourceLaneSelectionEvidence(
        rule_id="uk_affecting_act_single_amendment_child_source_selected",
        phase="extraction",
        reason=reason,
        selected_lane="single_amendment_child_payload",
        selected_locator=f"{locator}#{selected_child_id}",
        blocking=False,
        attempts=(
            SourceLaneAttempt(
                lane="source_container_context",
                locator=f"{locator}#{source_container_id}",
                lane_attempt_status="context_selected_not_payload",
            ),
            SourceLaneAttempt(
                lane="single_amendment_child_payload",
                locator=f"{locator}#{selected_child_id}",
                lane_attempt_status="selected",
                detail={
                    "selected_child_label": selected_child_label,
                    "selected_child_text_preview": selected_child_text_preview,
                },
            ),
        ),
        detail={
            "effect_id": effect_id,
            "affecting_act_id": affecting_act_id,
            "affecting_provisions": affecting_provisions,
            "locator": locator,
            "authority_layer": authority_layer,
            "source_container_id": source_container_id,
            "selected_child_id": selected_child_id,
            "selected_child_label": selected_child_label,
            "selected_child_text_preview": selected_child_text_preview,
        },
    ).to_diagnostic_detail()


def uk_affecting_act_nonaddressable_schedule_part_context_ignored(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    requested_part_label: str,
    normalized_affecting_provisions: str,
    extracted_element_id: str,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_nonaddressable_schedule_part_context_ignored",
        family="target_resolution_recovery",
        phase="extraction",
        reason=(
            "UK effects metadata named a schedule Part context that is represented as an "
            "ancestor container in source XML rather than in descendant paragraph IDs; "
            "the normalized paragraph reference was accepted only because the extracted "
            "node has a matching Part ancestor."
        ),
        blocking=False,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affecting_provisions=affecting_provisions,
        normalized_affecting_provisions=normalized_affecting_provisions,
        locator=locator,
        authority_layer=authority_layer,
        requested_part_label=requested_part_label,
        extracted_element_id=extracted_element_id,
        target_resolution=TargetResolutionCoverage(
            rule_id="uk_affecting_act_nonaddressable_schedule_part_context_ignored",
            phase="extraction",
            reason=(
                "UK effects metadata named a schedule Part context represented as "
                "an ancestor in the affecting-source XML."
            ),
            resolution_status=TARGET_RECOVERED,
            source_target=affecting_provisions,
            selected_target=normalized_affecting_provisions,
            candidate_count=1,
            scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
            detail={
                "requested_part_label": requested_part_label,
                "extracted_element_id": extracted_element_id,
                "authority_layer": authority_layer,
                "jurisdiction_status": "nonaddressable_schedule_part_context_ignored",
            },
        ).to_diagnostic_detail(),
    )


def uk_affecting_act_single_unnumbered_schedule_context_ignored(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    requested_schedule_label: str,
    normalized_affecting_provisions: str,
    schedule_element_id: str,
    source_instruction_id: str,
    extracted_element_id: str,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_single_unnumbered_schedule_context_ignored",
        family="target_resolution_recovery",
        phase="extraction",
        reason=(
            "UK effects metadata named Schedule 1, but the affecting XML exposes a "
            "single unnumbered Schedule; LawVM accepted the paragraph reference only "
            "after proving there is exactly one unnumbered first-Schedule context."
        ),
        blocking=False,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affecting_provisions=affecting_provisions,
        locator=locator,
        authority_layer=authority_layer,
        requested_schedule_label=requested_schedule_label,
        normalized_affecting_provisions=normalized_affecting_provisions,
        schedule_element_id=schedule_element_id,
        source_instruction_id=source_instruction_id,
        extracted_element_id=extracted_element_id,
        target_resolution=TargetResolutionCoverage(
            rule_id="uk_affecting_act_single_unnumbered_schedule_context_ignored",
            phase="extraction",
            reason=(
                "UK effects metadata named Schedule 1 while the affecting-source XML "
                "exposes a single unnumbered Schedule context."
            ),
            resolution_status=TARGET_RECOVERED,
            source_target=affecting_provisions,
            selected_target=normalized_affecting_provisions,
            candidate_count=1,
            scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
            detail={
                "requested_schedule_label": requested_schedule_label,
                "schedule_element_id": schedule_element_id,
                "source_instruction_id": source_instruction_id,
                "extracted_element_id": extracted_element_id,
                "authority_layer": authority_layer,
                "jurisdiction_status": "single_unnumbered_schedule_context_ignored",
            },
        ).to_diagnostic_detail(),
    )


def uk_affecting_act_article_schedule_payload_source_extracted(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    article_ref: str,
    article_element_id: str,
    schedule_element_id: str,
    article_text_preview: str,
) -> dict[str, Any]:
    reason = (
        "UK effects metadata cited an article plus an attached Schedule payload; "
        "the article text explicitly points to text set out in the Schedule, so "
        "the unnumbered source Schedule is used as the amendment payload."
    )
    return SourceLaneSelectionEvidence(
        rule_id="uk_affecting_act_article_schedule_payload_source_extracted",
        phase="extraction",
        reason=reason,
        selected_lane="attached_schedule_payload",
        selected_locator=f"{locator}#{schedule_element_id}",
        blocking=False,
        attempts=(
            SourceLaneAttempt(
                lane="article_source_context",
                locator=f"{locator}#{article_element_id}",
                lane_attempt_status="context_selected_not_payload",
                detail={"article_ref": article_ref, "article_text_preview": article_text_preview},
            ),
            SourceLaneAttempt(
                lane="attached_schedule_payload",
                locator=f"{locator}#{schedule_element_id}",
                lane_attempt_status="selected",
                detail={"schedule_element_id": schedule_element_id},
            ),
        ),
        detail={
            "effect_id": effect_id,
            "affecting_act_id": affecting_act_id,
            "affecting_provisions": affecting_provisions,
            "locator": locator,
            "authority_layer": authority_layer,
            "article_ref": article_ref,
            "article_element_id": article_element_id,
            "schedule_element_id": schedule_element_id,
            "article_text_preview": article_text_preview,
        },
    ).to_diagnostic_detail()


def uk_affecting_act_implicit_first_subparagraph_context_ignored(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    normalized_affecting_provisions: str,
    extracted_element_id: str,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_implicit_first_subparagraph_context_ignored",
        family="target_resolution_recovery",
        phase="extraction",
        reason=(
            "UK effects metadata included an inserted first subparagraph context in a "
            "schedule paragraph source reference, but the affecting XML exposes the "
            "lettered child directly under the source paragraph; LawVM accepted the "
            "normalized reference only after the exact source reference missed."
        ),
        blocking=False,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affecting_provisions=affecting_provisions,
        normalized_affecting_provisions=normalized_affecting_provisions,
        locator=locator,
        authority_layer=authority_layer,
        extracted_element_id=extracted_element_id,
        target_resolution=TargetResolutionCoverage(
            rule_id="uk_affecting_act_implicit_first_subparagraph_context_ignored",
            phase="extraction",
            reason=(
                "UK effects metadata included an implicit first-subparagraph source "
                "context while the affecting-source XML exposes the child directly."
            ),
            resolution_status=TARGET_RECOVERED,
            source_target=affecting_provisions,
            selected_target=normalized_affecting_provisions,
            candidate_count=1,
            scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
            detail={
                "extracted_element_id": extracted_element_id,
                "authority_layer": authority_layer,
                "jurisdiction_status": "implicit_first_subparagraph_context_ignored",
            },
        ).to_diagnostic_detail(),
    )


def uk_affecting_act_parenthesized_range_source_extracted(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    normalized_parent_ref: str,
    requested_start_label: str,
    requested_end_label: str,
    extracted_element_ids: list[str],
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_parenthesized_range_source_extracted",
        family="source_range_extraction",
        phase="extraction",
        reason=(
            "UK effects metadata named a parenthesized source range whose individual "
            "children are addressable in the affecting XML; LawVM extracted only the "
            "bounded child range into a synthetic source wrapper instead of widening "
            "to the whole parent provision."
        ),
        blocking=False,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affecting_provisions=affecting_provisions,
        normalized_parent_ref=normalized_parent_ref,
        locator=locator,
        authority_layer=authority_layer,
        requested_start_label=requested_start_label,
        requested_end_label=requested_end_label,
        extracted_element_ids=extracted_element_ids,
    )


def uk_affecting_act_parenthesized_source_suffix_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    normalized_affecting_provisions: str,
    extracted_element_id: str,
    extracted_element_tag: str,
    dropped_parenthesized_prefix: str,
    dropped_parenthesized_suffix: str,
) -> dict[str, Any]:
    """Record a unique structural suffix selected from a flattened citation.

    Some effects-feed citations concatenate sibling source branches (for
    example ``para. 11(1)(2)(a)``) even though the enacted XML exposes one
    addressable branch ``para. 11(2)(a)``.  This observation records the exact
    typed sequence-map match; it is intentionally non-blocking and does not
    authorize replay by itself.
    """
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_parenthesized_source_suffix_selected",
        family="target_resolution_recovery",
        phase="extraction",
        reason=(
            "UK effects metadata flattened a parenthesized sibling path, but the "
            "affecting XML exposed exactly one longer structural suffix. LawVM "
            "selected that typed source node and recorded the dropped prefix; no "
            "raw-text or oracle fallback was used."
        ),
        blocking=False,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affecting_provisions=affecting_provisions,
        normalized_affecting_provisions=normalized_affecting_provisions,
        dropped_parenthesized_prefix=dropped_parenthesized_prefix,
        dropped_parenthesized_suffix=dropped_parenthesized_suffix,
        extracted_element_id=extracted_element_id,
        extracted_element_tag=extracted_element_tag,
        locator=locator,
        authority_layer=authority_layer,
        target_resolution=TargetResolutionCoverage(
            rule_id="uk_affecting_act_parenthesized_source_suffix_selected",
            phase="extraction",
            reason=(
                "The source citation was normalized only to a unique typed "
                "sequence-map suffix present in the official affecting XML."
            ),
            resolution_status=TARGET_RECOVERED,
            source_target=affecting_provisions,
            selected_target=normalized_affecting_provisions,
            candidate_count=1,
            scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
            detail={
                "dropped_parenthesized_prefix": dropped_parenthesized_prefix,
                "dropped_parenthesized_suffix": dropped_parenthesized_suffix,
                "extracted_element_id": extracted_element_id,
                "extracted_element_tag": extracted_element_tag,
                "authority_layer": authority_layer,
            },
        ).to_diagnostic_detail(),
    )


def uk_affecting_act_parenthesized_source_suffix_ambiguous_rejected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    candidate_element_ids: list[str],
    candidate_length: int,
) -> dict[str, Any]:
    """Reject a flattened source citation whose longest suffix is not unique."""
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_parenthesized_source_suffix_ambiguous_rejected",
        family="target_resolution_recovery",
        phase="extraction",
        reason=(
            "UK effects metadata flattened parenthesized source branches, but the "
            "longest structural suffix matched more than one official source node. "
            "LawVM preserved the ambiguity instead of selecting by document order."
        ),
        blocking=True,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affecting_provisions=affecting_provisions,
        locator=locator,
        authority_layer=authority_layer,
        candidate_element_ids=candidate_element_ids,
        candidate_length=int(candidate_length),
        target_resolution=TargetResolutionCoverage(
            rule_id="uk_affecting_act_parenthesized_source_suffix_ambiguous_rejected",
            phase="extraction",
            reason=(
                "More than one official source node matched the longest parsed "
                "parenthesized suffix."
            ),
            resolution_status=TARGET_AMBIGUOUS,
            source_target=affecting_provisions,
            selected_target="",
            candidate_count=len(candidate_element_ids),
            scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE,
            detail=require_frozen_diagnostic_mapping(
                {
                    "candidate_element_ids": tuple(candidate_element_ids),
                    "candidate_length": int(candidate_length),
                    "authority_layer": authority_layer,
                },
                path="TargetResolutionCoverage.detail",
            ),
        ).to_diagnostic_detail(),
    )


def uk_affecting_act_enacted_schedule_table_row_source_extracted(
    *,
    effect_id: str,
    affecting_act_id: str,
    affected_provisions: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    schedule_label: str,
    part_label: str,
    target_label: str,
    source_row_text: str,
) -> dict[str, Any]:
    reason = (
        "UK current affecting-act XML was unavailable, while the official enacted "
        "source exposed a unique table row under the affected schedule Part whose "
        "first cell exactly names the added schedule paragraph; LawVM extracted "
        "only that row as a synthetic paragraph payload instead of admitting the "
        "whole schedule source."
    )
    selected_locator = f"{locator}#schedule-{schedule_label}-part-{part_label}-row-{target_label}"
    return SourceLaneSelectionEvidence(
        rule_id="uk_affecting_act_enacted_schedule_table_row_source_extracted",
        phase="extraction",
        reason=reason,
        selected_lane="enacted_schedule_table_row_payload",
        selected_locator=selected_locator,
        blocking=False,
        attempts=(
            SourceLaneAttempt(
                lane="enacted_schedule_table_row_payload",
                locator=selected_locator,
                lane_attempt_status="selected",
                detail={
                    "schedule_label": schedule_label,
                    "part_label": part_label,
                    "target_label": target_label,
                    "source_row_text": source_row_text,
                },
            ),
        ),
        detail={
            "effect_id": effect_id,
            "affecting_act_id": affecting_act_id,
            "affected_provisions": affected_provisions,
            "affecting_provisions": affecting_provisions,
            "locator": locator,
            "authority_layer": authority_layer,
            "schedule_label": schedule_label,
            "part_label": part_label,
            "target_label": target_label,
            "source_row_text": source_row_text,
        },
    ).to_diagnostic_detail()


def uk_affecting_act_parenthesized_source_suffix_operational_sibling_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    normalized_affecting_provisions: str,
    extracted_element_id: str,
    extracted_element_tag: str,
    candidate_element_ids: list[str],
    non_substantive_candidate_ids: list[str],
    effect_action: str,
) -> dict[str, Any]:
    """Record a typed sibling tie resolved by source payload ownership.

    The effects feed can flatten two sibling branches into one citation.  A
    longest-suffix tie is normally ambiguous, but a narrow source shape is
    deterministic: exactly one candidate contains an effect-family fragment
    accepted by the canonical parser and every other candidate is an official
    dot-placeholder node.  Keep this witness distinct from the unique-suffix
    rule so the recovery remains auditable and strict-mode rejectable.
    """
    return _uk_source_diagnostic(
        rule_id=(
            "uk_affecting_act_parenthesized_source_suffix_"
            "operational_sibling_selected"
        ),
        family="target_resolution_recovery",
        phase="extraction",
        reason=(
            "UK effects metadata flattened parenthesized sibling branches, and "
            "the official XML exposed one candidate whose typed amendment "
            "fragment matches the effect action while every competing candidate "
            "is a non-substantive dot placeholder. LawVM selected that source "
            "instruction and preserved the tie witness; it did not choose by "
            "document order or oracle text."
        ),
        blocking=False,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affecting_provisions=affecting_provisions,
        normalized_affecting_provisions=normalized_affecting_provisions,
        extracted_element_id=extracted_element_id,
        extracted_element_tag=extracted_element_tag,
        candidate_element_ids=candidate_element_ids,
        non_substantive_candidate_ids=non_substantive_candidate_ids,
        effect_action=effect_action,
        locator=locator,
        authority_layer=authority_layer,
        target_resolution=TargetResolutionCoverage(
            rule_id=(
                "uk_affecting_act_parenthesized_source_suffix_"
                "operational_sibling_selected"
            ),
            phase="extraction",
            reason=(
                "A typed effect-family fragment selected one operative source "
                "sibling; all other longest-suffix candidates were dot shells."
            ),
            resolution_status=TARGET_RECOVERED,
            source_target=affecting_provisions,
            selected_target=normalized_affecting_provisions,
            candidate_count=len(candidate_element_ids),
            scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
            detail=require_frozen_diagnostic_mapping(
                {
                    "candidate_element_ids": tuple(candidate_element_ids),
                    "non_substantive_candidate_ids": tuple(non_substantive_candidate_ids),
                    "effect_action": effect_action,
                    "authority_layer": authority_layer,
                },
                path="TargetResolutionCoverage.detail",
            ),
        ).to_diagnostic_detail(),
    )


def uk_affecting_act_compound_payload_only_block_amendment_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    source_row_tag: str,
    source_row_id: str,
    source_row_label: str,
    payload_container_tag: str,
    payload_text_preview: str,
) -> dict[str, Any]:
    reason = (
        "UK compound affecting-source metadata selected a numbered source row whose "
        "only substantive content is a BlockAmendment/InlineAmendment payload. "
        "LawVM uses the amendment payload container rather than smuggling the "
        "source row label into payload text."
    )
    return SourceLaneSelectionEvidence(
        rule_id="uk_affecting_act_compound_payload_only_block_amendment_selected",
        phase="extraction",
        reason=reason,
        selected_lane="block_amendment_payload_container",
        selected_locator=f"{locator}#{source_row_id}/payload",
        blocking=False,
        attempts=(
            SourceLaneAttempt(
                lane="numbered_source_row_context",
                locator=f"{locator}#{source_row_id}",
                lane_attempt_status="context_selected_not_payload",
                detail={"source_row_tag": source_row_tag, "source_row_label": source_row_label},
            ),
            SourceLaneAttempt(
                lane="block_amendment_payload_container",
                locator=f"{locator}#{source_row_id}/payload",
                lane_attempt_status="selected",
                detail={
                    "payload_container_tag": payload_container_tag,
                    "payload_text_preview": payload_text_preview,
                },
            ),
        ),
        detail={
            "effect_id": effect_id,
            "affecting_act_id": affecting_act_id,
            "affecting_provisions": affecting_provisions,
            "locator": locator,
            "authority_layer": authority_layer,
            "source_row_tag": source_row_tag,
            "source_row_id": source_row_id,
            "source_row_label": source_row_label,
            "payload_container_tag": payload_container_tag,
            "payload_text_preview": payload_text_preview,
        },
    ).to_diagnostic_detail()


def uk_affecting_act_duplicate_structural_label_sibling_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affected_provisions: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    parent_element_id: str,
    requested_label: str,
    candidate_element_ids: list[str],
    selected_element_id: str,
    selected_element_tag: str,
    payload_labels: list[str],
    target_suffix_labels: list[str],
    effect_action: str,
) -> dict[str, Any]:
    """Record exact recovery from duplicate official structural labels.

    A few UK XML snapshots give sibling source branches the same visible
    ``Pnumber`` (for example two ``a`` children).  The effects feed still
    supplies a target, and one sibling can be selected when its first-level
    typed payload labels exactly cover that target's suffix.  This is a
    source-lane witness only: replay receives authority only from the normal
    typed lowering validator after extraction.
    """
    rule_id = "uk_affecting_act_duplicate_structural_label_sibling_selected"
    return _uk_source_diagnostic(
        rule_id=rule_id,
        family="target_resolution_recovery",
        phase="extraction",
        reason=(
            "UK official XML exposed duplicate same-parent structural labels. "
            "LawVM selected the unique sibling whose first-level typed amendment "
            "payload labels exactly covered the affected target suffix and whose "
            "source action family matched the effect. The sibling set and target "
            "geometry remain recorded; no document-order or oracle choice was used."
        ),
        blocking=False,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affected_provisions=affected_provisions,
        affecting_provisions=affecting_provisions,
        locator=locator,
        authority_layer=authority_layer,
        parent_element_id=parent_element_id,
        requested_label=requested_label,
        candidate_element_ids=candidate_element_ids,
        selected_element_id=selected_element_id,
        selected_element_tag=selected_element_tag,
        payload_labels=payload_labels,
        target_suffix_labels=target_suffix_labels,
        effect_action=effect_action,
        target_resolution=TargetResolutionCoverage(
            rule_id=rule_id,
            phase="extraction",
            reason=(
                "The exact same-parent candidate set had one sibling whose "
                "typed payload labels matched the affected target suffix."
            ),
            resolution_status=TARGET_RECOVERED,
            source_target=affecting_provisions,
            selected_target=affecting_provisions,
            candidate_count=len(candidate_element_ids),
            scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
            detail=require_frozen_diagnostic_mapping(
                {
                    "parent_element_id": parent_element_id,
                    "requested_label": requested_label,
                    "candidate_element_ids": tuple(candidate_element_ids),
                    "selected_element_id": selected_element_id,
                    "payload_labels": tuple(payload_labels),
                    "target_suffix_labels": tuple(target_suffix_labels),
                    "effect_action": effect_action,
                    "replay_authorized": False,
                },
                path="TargetResolutionCoverage.detail",
            ),
        ).to_diagnostic_detail(),
    )


def uk_affecting_act_shared_block_amendment_payload_for_placement_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affected_provisions: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    placement_instruction_id: str,
    placement_instruction_tag: str,
    placement_instruction_text_preview: str,
    payload_source_id: str,
    payload_source_tag: str,
    payload_container_tag: str,
    payload_container_id: str,
    candidate_source_ids: list[str],
    target_section_label: str,
    target_anchor_subsection_label: str,
    target_inserted_subsection_label: str,
) -> dict[str, Any]:
    """Record a source-owned payload shared by a placement-instruction sibling.

    A narrow UK drafting shape puts the real ``BlockAmendment`` under one
    numbered paragraph and puts the per-target placement instructions under a
    following numbered paragraph.  The effects feed cites the latter.  The
    source witness is deterministic only when one sibling carries exactly one
    blank-labelled structural payload and the typed placement instruction names
    the affected section/subsection.  This record keeps that cross-sibling
    linkage explicit; it is not replay authority by itself.
    """
    rule_id = "uk_affecting_act_shared_block_amendment_payload_for_placement_selected"
    return _uk_source_diagnostic(
        rule_id=rule_id,
        family="target_resolution_recovery",
        phase="extraction",
        reason=(
            "UK source separates one structural amendment payload from its per-target "
            "placement instructions. The cited placement sibling names the affected "
            "section and inserted subsection, while exactly one sibling in the same "
            "source container carries the sole blank-labelled BlockAmendment payload. "
            "LawVM carries both source witnesses and does not select by document order."
        ),
        blocking=False,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affected_provisions=affected_provisions,
        affecting_provisions=affecting_provisions,
        locator=locator,
        authority_layer=authority_layer,
        placement_instruction_id=placement_instruction_id,
        placement_instruction_tag=placement_instruction_tag,
        placement_instruction_text_preview=placement_instruction_text_preview,
        payload_source_id=payload_source_id,
        payload_source_tag=payload_source_tag,
        payload_container_tag=payload_container_tag,
        payload_container_id=payload_container_id,
        candidate_source_ids=candidate_source_ids,
        target_section_label=target_section_label,
        target_anchor_subsection_label=target_anchor_subsection_label,
        target_inserted_subsection_label=target_inserted_subsection_label,
        target_resolution=TargetResolutionCoverage(
            rule_id=rule_id,
            phase="extraction",
            reason=(
                "A typed placement instruction and a unique same-container payload "
                "sibling jointly identify the source payload."
            ),
            resolution_status=TARGET_RECOVERED,
            source_target=affecting_provisions,
            selected_target=affected_provisions,
            candidate_count=len(candidate_source_ids),
            scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
            detail=require_frozen_diagnostic_mapping(
                {
                    "placement_instruction_id": placement_instruction_id,
                    "payload_source_id": payload_source_id,
                    "payload_container_id": payload_container_id,
                    "candidate_source_ids": tuple(candidate_source_ids),
                    "target_section_label": target_section_label,
                    "target_anchor_subsection_label": target_anchor_subsection_label,
                    "target_inserted_subsection_label": target_inserted_subsection_label,
                    "replay_authorized": False,
                },
                path="TargetResolutionCoverage.detail",
            ),
        ).to_diagnostic_detail(),
    )


def uk_affecting_act_block_amendment_payload_descendant_ref_rejection(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    extracted_tag: str,
    extracted_label: str,
    extracted_text_preview: str,
    amendment_container_tag: str,
    source_instruction_ancestor_tag: str,
    source_instruction_ancestor_id: str,
    source_instruction_ancestor_label: str,
    source_instruction_ancestor_text_preview: str,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_block_amendment_payload_descendant_ref_rejected",
        family="source_pathology",
        phase="extraction",
        reason=(
            "UK effects metadata named an affecting source provision, but greedy "
            "source extraction resolved the reference to an anonymous descendant "
            "inside a BlockAmendment/InlineAmendment payload. That payload child is "
            "amended text, not the cited source instruction, so LawVM rejects it "
            "instead of treating it as source context."
        ),
        blocking=True,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affecting_provisions=affecting_provisions,
        locator=locator,
        authority_layer=authority_layer,
        extracted_tag=extracted_tag,
        extracted_label=extracted_label,
        extracted_text_preview=extracted_text_preview,
        amendment_container_tag=amendment_container_tag,
        source_instruction_ancestor_tag=source_instruction_ancestor_tag,
        source_instruction_ancestor_id=source_instruction_ancestor_id,
        source_instruction_ancestor_label=source_instruction_ancestor_label,
        source_instruction_ancestor_text_preview=source_instruction_ancestor_text_preview,
    )


def uk_affecting_act_block_amendment_target_source_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affected_provisions: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    source_instruction_ancestor_tag: str,
    source_instruction_ancestor_id: str,
    source_instruction_ancestor_label: str,
    source_instruction_ancestor_text_preview: str,
    payload_container_tag: str,
    payload_target_tag: str,
    payload_target_id: str,
    payload_target_label: str,
    rejected_extracted_tag: str,
    rejected_extracted_label: str,
    rejected_extracted_text_preview: str,
) -> dict[str, Any]:
    """Record an exact source-instruction recovery from a payload descendant.

    The rejected descendant remains visible in the attempt ledger.  The
    selected node is the source instruction ancestor, and admission is limited
    to a unique first-level payload target whose typed structural kind/label
    matches the effect's affected target.
    """
    selected_locator = f"{locator}#{source_instruction_ancestor_id}"
    payload_locator = f"{selected_locator}/{payload_container_tag}/{payload_target_id}"
    return SourceLaneSelectionEvidence(
        rule_id="uk_affecting_act_block_amendment_target_source_selected",
        phase="extraction",
        reason=(
            "UK greedy source extraction landed inside a BlockAmendment payload, "
            "but the payload contained exactly one first-level structural target "
            "whose typed kind and label matched the affected provision. LawVM "
            "selected the source instruction ancestor while retaining the rejected "
            "descendant as an explicit attempted lane."
        ),
        selected_lane="block_amendment_source_instruction",
        selected_locator=selected_locator,
        blocking=False,
        attempts=(
            SourceLaneAttempt(
                lane="anonymous_payload_descendant",
                locator=f"{locator}#{rejected_extracted_label}",
                lane_attempt_status="rejected_payload_descendant",
                detail={
                    "extracted_tag": rejected_extracted_tag,
                    "extracted_label": rejected_extracted_label,
                    "extracted_text_preview": rejected_extracted_text_preview,
                },
            ),
            SourceLaneAttempt(
                lane="block_amendment_source_instruction",
                locator=selected_locator,
                lane_attempt_status="selected",
                detail={
                    "source_instruction_ancestor_tag": source_instruction_ancestor_tag,
                    "source_instruction_ancestor_label": source_instruction_ancestor_label,
                    "source_instruction_ancestor_text_preview": source_instruction_ancestor_text_preview,
                    "payload_container_tag": payload_container_tag,
                    "payload_target_tag": payload_target_tag,
                    "payload_target_id": payload_target_id,
                    "payload_target_label": payload_target_label,
                    "payload_locator": payload_locator,
                },
            ),
        ),
        detail={
            "effect_id": effect_id,
            "affecting_act_id": affecting_act_id,
            "affected_provisions": affected_provisions,
            "affecting_provisions": affecting_provisions,
            "locator": locator,
            "authority_layer": authority_layer,
            "source_instruction_ancestor_tag": source_instruction_ancestor_tag,
            "source_instruction_ancestor_id": source_instruction_ancestor_id,
            "source_instruction_ancestor_label": source_instruction_ancestor_label,
            "source_instruction_ancestor_text_preview": source_instruction_ancestor_text_preview,
            "payload_container_tag": payload_container_tag,
            "payload_target_tag": payload_target_tag,
            "payload_target_id": payload_target_id,
            "payload_target_label": payload_target_label,
            "rejected_extracted_tag": rejected_extracted_tag,
            "rejected_extracted_label": rejected_extracted_label,
            "rejected_extracted_text_preview": rejected_extracted_text_preview,
            "recovered_from_rule_id": "uk_affecting_act_block_amendment_payload_descendant_ref_rejected",
        },
    ).to_diagnostic_detail()


def uk_affecting_act_outdented_child_source_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    requested_parent_id: str,
    selected_child_id: str,
    selected_child_label: str,
    selected_child_text_preview: str,
    carried_parent_label: str,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_outdented_child_source_selected",
        family="source_context_recovery",
        phase="extraction",
        reason=(
            "UK source XML outdented a lettered source child from the numbered "
            "provision named by the effects metadata. LawVM selected the "
            "outdented child only because it shares the same source parent and "
            "its own instruction explicitly names the carried subsection."
        ),
        blocking=False,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affecting_provisions=affecting_provisions,
        locator=locator,
        authority_layer=authority_layer,
        requested_parent_id=requested_parent_id,
        selected_child_id=selected_child_id,
        selected_child_label=selected_child_label,
        selected_child_text_preview=selected_child_text_preview,
        carried_parent_label=carried_parent_label,
    )


def uk_affecting_act_compound_reference_split_fallback(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    split_first_part: str,
    split_second_part: str,
    split_selected_part: str,
    extracted_element_id: str,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_compound_reference_split_fallback",
        family="target_resolution_recovery",
        phase="extraction",
        reason=(
            "UK affecting provisions contained a compound/combined reference that either "
            "failed to extract as one address or initially resolved only to a gateway "
            "provision. LawVM split the reference at an explicit structural component "
            "boundary and extracted one component without treating the gateway and "
            "payload references as a single address."
        ),
        blocking=False,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affecting_provisions=affecting_provisions,
        locator=locator,
        authority_layer=authority_layer,
        split_first_part=split_first_part,
        split_second_part=split_second_part,
        split_selected_part=split_selected_part,
        extracted_element_id=extracted_element_id,
    )


def uk_affecting_act_same_level_parenthetical_source_component_selected(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    selected_ref: str,
    companion_ref: str,
    greedy_extracted_element_id: str,
    selected_element_id: str,
    companion_element_id: str,
    selected_text_preview: str,
    companion_text_preview: str,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_same_level_parenthetical_source_component_selected",
        family="source_context_recovery",
        phase="extraction",
        reason=(
            "UK effects metadata used a compact same-level source citation such as "
            "s. N(a)(b). Greedy extraction resolved that surface as a nested path, "
            "but the source XML exposes the parenthesized numbers as sibling "
            "provisions. LawVM selected the operative first sibling and recorded "
            "the companion sibling instead of passing an unrelated nested child to "
            "lowering."
        ),
        blocking=False,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affecting_provisions=affecting_provisions,
        locator=locator,
        authority_layer=authority_layer,
        selected_ref=selected_ref,
        companion_ref=companion_ref,
        greedy_extracted_element_id=greedy_extracted_element_id,
        selected_element_id=selected_element_id,
        companion_element_id=companion_element_id,
        selected_text_preview=selected_text_preview,
        companion_text_preview=companion_text_preview,
    )


def uk_affecting_act_schedule_part_standalone_split_rejection(
    *,
    effect_id: str,
    affecting_act_id: str,
    affecting_provisions: str,
    locator: str,
    authority_layer: str,
    split_first_part: str,
    split_second_part: str,
    schedule_component_tag: str,
    schedule_component_id: str,
    schedule_component_label: str,
    standalone_part_candidate_tag: str,
    standalone_part_candidate_id: str,
    standalone_part_candidate_label: str,
) -> dict[str, Any]:
    return _uk_source_diagnostic(
        rule_id="uk_affecting_act_schedule_part_standalone_split_rejected",
        family="source_pathology",
        phase="extraction",
        reason=(
            "UK affecting provisions named a schedule part, but source extraction could "
            "not resolve that part while preserving the schedule container. LawVM rejects "
            "the attempted standalone Part/Pt split because it may select a main-body "
            "Part with the same label and contaminate the amendment payload."
        ),
        blocking=True,
        effect_id=effect_id,
        affecting_act_id=affecting_act_id,
        affecting_provisions=affecting_provisions,
        locator=locator,
        authority_layer=authority_layer,
        split_first_part=split_first_part,
        split_second_part=split_second_part,
        schedule_component_tag=schedule_component_tag,
        schedule_component_id=schedule_component_id,
        schedule_component_label=schedule_component_label,
        standalone_part_candidate_tag=standalone_part_candidate_tag,
        standalone_part_candidate_id=standalone_part_candidate_id,
        standalone_part_candidate_label=standalone_part_candidate_label,
    )


def is_uk_affecting_act_xml_source_observation(row: dict[str, Any]) -> bool:
    return str(row.get("rule_id") or "") in UK_AFFECTING_ACT_XML_SOURCE_RULE_IDS


def is_uk_affecting_act_xml_source_diagnostic(row: dict[str, Any]) -> bool:
    return is_uk_affecting_act_xml_source_observation(row)
