"""Source-backed temporal recovery for UK effects."""
from lxml import etree as ET
from enum import StrEnum
from typing import Any, NamedTuple
from collections.abc import Sequence

from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.core.temporal_resolution import (
    TEMPORAL_RECOVERY_FAMILY,
    TEMPORAL_SOURCE_BACKED_OVERRIDE,
    TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
    TemporalResolutionEvidence,
)
from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.uk_legislation.affecting_act_commencement import (
    START_DATE_PROVENANCE_EXACT,
    START_DATE_PROVENANCE_INHERITED,
    affecting_provision_start_date_witnesses,
)
from lawvm.uk_legislation.effects import UKEffectRecord

UK_UNDATED_APPLIED_SI_COMMENCEMENT_DATE_RULE_ID = (
    "uk_effect_undated_applied_si_commencement_date"
)
UK_UNDATED_APPLIED_SI_COMMENCEMENT_UNRESOLVED_RULE_ID = (
    "uk_effect_undated_applied_si_commencement_unresolved"
)
UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_RULE_ID = (
    "uk_effect_prospective_affecting_provision_start_date_observed"
)
UK_PROSPECTIVE_AFFECTING_PROVISION_INHERITED_START_DATE_RULE_ID = (
    "uk_effect_prospective_affecting_provision_inherited_start_date_observed"
)
UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_AMBIGUOUS_RULE_ID = (
    "uk_effect_prospective_affecting_provision_start_date_ambiguous"
)
UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_MISSING_RULE_ID = (
    "uk_effect_prospective_affecting_provision_start_date_missing"
)
UK_PROSPECTIVE_AFFECTING_PROVISION_SOURCE_UNAVAILABLE_RULE_ID = (
    "uk_effect_prospective_affecting_provision_source_unavailable"
)
UK_PROSPECTIVE_NEVER_IN_FORCE_SOURCE_NOTE_RULE_ID = (
    "uk_effect_prospective_never_in_force_source_note"
)
UK_AFFECTING_SOURCE_EXTENT_WITNESS_RULE_ID = (
    "uk_effect_affecting_source_extent_witness"
)

_LEG_BASE = "https://www.legislation.gov.uk"
_UKM_NS = "http://www.legislation.gov.uk/namespaces/metadata"


class UKAffectingInstrumentXML(NamedTuple):
    xml_bytes: bytes
    source_locator: str


class UKCommencementMetadataStatus(StrEnum):
    """Closed commencement-metadata extraction status for an affecting SI.

    Produced deterministically by ``_instrument_commencement_metadata`` from the
    instrument's ``ComingIntoForce``/``Made`` date metadata. The ``.value``
    tokens are the stable wire shape carried into diagnostic rows
    (``commencement_metadata_status``) and the SI commencement audit, so they
    must not change. ``classify_si_commencement_metadata`` is total over this
    set (compiler-enforced via ``match``/``assert_never``).
    """

    SINGLE_DATE = "single_date"
    MULTIPLE_OR_TEXTUAL = "multiple_or_textual"
    TEXTUAL_OR_MISSING_DATE = "textual_or_missing_date"
    DEFAULT_COMMENCEMENT_MADE_DATE_CANDIDATE = "default_commencement_made_date_candidate"
    SOURCE_XML_UNAVAILABLE = "source_xml_unavailable"
    SOURCE_XML_PARSE_ERROR = "source_xml_parse_error"


class UKCommencementMetadata(NamedTuple):
    effective_date: str
    source_locator: str
    commencement_status: UKCommencementMetadataStatus
    dates: tuple[str, ...] = ()
    made_dates: tuple[str, ...] = ()
    parse_error: str = ""


def _instrument_commencement_metadata(
    xml_bytes: bytes,
    *,
    source_locator: str,
) -> UKCommencementMetadata:
    if not xml_bytes:
        return UKCommencementMetadata(
            effective_date="",
            source_locator="",
            commencement_status=UKCommencementMetadataStatus.SOURCE_XML_UNAVAILABLE,
        )
    try:
        root = parse_corpus_xml(xml_bytes)
    except ET.ParseError as exc:
        return UKCommencementMetadata(
            effective_date="",
            source_locator=source_locator,
            commencement_status=UKCommencementMetadataStatus.SOURCE_XML_PARSE_ERROR,
            parse_error=str(exc),
        )
    dates = {
        str(elem.attrib.get("Date") or "").strip()
        for elem in root.findall(f".//{{{_UKM_NS}}}ComingIntoForce/{{{_UKM_NS}}}DateTime")
        if str(elem.attrib.get("Date") or "").strip()
    }
    made_dates = {
        str(elem.attrib.get("Date") or "").strip()
        for elem in root.findall(f".//{{{_UKM_NS}}}Made")
        if str(elem.attrib.get("Date") or "").strip()
    }
    if len(dates) != 1:
        status = (
            UKCommencementMetadataStatus.TEXTUAL_OR_MISSING_DATE
            if not dates
            else UKCommencementMetadataStatus.MULTIPLE_OR_TEXTUAL
        )
        if not dates and len(made_dates) == 1:
            status = UKCommencementMetadataStatus.DEFAULT_COMMENCEMENT_MADE_DATE_CANDIDATE
        return UKCommencementMetadata(
            effective_date="",
            source_locator=source_locator,
            commencement_status=status,
            dates=tuple(sorted(dates)),
            made_dates=tuple(sorted(made_dates)),
        )
    date = next(iter(dates))
    return UKCommencementMetadata(
        effective_date=date,
        source_locator=source_locator,
        commencement_status=UKCommencementMetadataStatus.SINGLE_DATE,
        dates=(date,),
        made_dates=tuple(sorted(made_dates)),
    )


def _load_affecting_instrument_xml(act_id: str, archive: Any) -> UKAffectingInstrumentXML:
    """Load one affecting-instrument XML blob at the archive seam.

    The production UK path supplies an ``ArchiveLike`` reader, but a number of
    parser-only callers intentionally use a non-archive sentinel because their
    fixtures do not exercise source-chain acquisition.  Keep that boundary
    explicit: a reader without a callable ``get`` is a typed source-unavailable
    condition, not an exception or an implicit metadata fallback.  The caller
    then emits the normal source-unavailable/missing witness for the relevant
    temporal or extent lane.
    """
    get_blob = getattr(archive, "get", None)
    if not callable(get_blob):
        return UKAffectingInstrumentXML(xml_bytes=b"", source_locator="")
    for suffix in ("data.xml", "enacted/data.xml"):
        locator = f"{_LEG_BASE}/{act_id}/{suffix}"
        data = get_blob(locator)
        if data:
            return UKAffectingInstrumentXML(xml_bytes=data, source_locator=locator)
    return UKAffectingInstrumentXML(xml_bytes=b"", source_locator="")


def _effect_allows_instrument_commencement_fallback(effect: UKEffectRecord) -> bool:
    if effect.effective_date:
        return False
    if not (effect.applied or effect.metadata_only):
        return False
    return effect.affecting_class == "UnitedKingdomStatutoryInstrument"


def _effect_detail(effect: UKEffectRecord) -> dict[str, Any]:
    return {
        "effect_id": effect.effect_id,
        "affecting_act_id": effect.affecting_act_id,
        "affected_provisions": effect.affected_provisions,
        "affecting_provisions": effect.affecting_provisions,
        "effect_type": effect.effect_type,
    }


def _commencement_override_temporal_evidence(
    *,
    effect: UKEffectRecord,
    metadata: UKCommencementMetadata,
) -> TemporalResolutionEvidence:
    """Build SI commencement override evidence as the typed carrier.

    Projection to diagnostic detail is the caller's job at the nest.
    """

    return TemporalResolutionEvidence(
        rule_id=UK_UNDATED_APPLIED_SI_COMMENCEMENT_DATE_RULE_ID,
        family=TEMPORAL_RECOVERY_FAMILY,
        phase="lowering",
        reason=(
            "UK effect feed marked this statutory-instrument effect as applied "
            "but omitted an effect-level in-force date; LawVM used the single "
            "official instrument commencement date from affecting-act metadata."
        ),
        temporal_evidence_status=TEMPORAL_SOURCE_BACKED_OVERRIDE,
        blocking=False,
        effective_date=metadata.effective_date,
        source_locator=metadata.source_locator,
        authority_layer="AFFECTING_ACT_METADATA",
        detail=_effect_detail(effect),
    )


def _append_commencement_override_observation(
    diagnostics_out: list[dict[str, Any]],
    *,
    effect: UKEffectRecord,
    metadata: UKCommencementMetadata,
) -> None:
    typed = _commencement_override_temporal_evidence(effect=effect, metadata=metadata)
    diagnostics_out.append(typed.to_diagnostic_detail())


def _commencement_unresolved_temporal_evidence(
    *,
    effect: UKEffectRecord,
    metadata: UKCommencementMetadata,
) -> TemporalResolutionEvidence:
    detail: dict[str, Any] = {
        **_effect_detail(effect),
        "commencement_metadata_status": metadata.commencement_status.value,
        "commencement_metadata_dates": metadata.dates,
        "commencement_metadata_made_dates": metadata.made_dates,
        "commencement_default_candidate": (
            metadata.commencement_status
            is UKCommencementMetadataStatus.DEFAULT_COMMENCEMENT_MADE_DATE_CANDIDATE
        ),
    }
    if metadata.parse_error:
        detail["parse_error"] = metadata.parse_error
    return TemporalResolutionEvidence(
        rule_id=UK_UNDATED_APPLIED_SI_COMMENCEMENT_UNRESOLVED_RULE_ID,
        family=TEMPORAL_RECOVERY_FAMILY,
        phase="lowering",
        reason=(
            "UK effect feed marked this statutory-instrument effect as applied "
            "but omitted an effect-level in-force date; LawVM did not use an SI "
            "commencement fallback because the affecting instrument metadata "
            "does not expose exactly one commencement date."
        ),
        temporal_evidence_status=TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
        blocking=False,
        source_locator=metadata.source_locator,
        authority_layer="AFFECTING_ACT_METADATA" if metadata.source_locator else "",
        detail=detail,
    )


def _append_commencement_unresolved_observation(
    diagnostics_out: list[dict[str, Any]],
    *,
    effect: UKEffectRecord,
    metadata: UKCommencementMetadata,
) -> None:
    typed = _commencement_unresolved_temporal_evidence(effect=effect, metadata=metadata)
    diagnostics_out.append(typed.to_diagnostic_detail())


def resolve_uk_effective_date_overrides_for_replay(
    effects: Sequence[UKEffectRecord],
    archive: Any,
    *,
    diagnostics_out: list[dict[str, Any]] | None = None,
) -> dict[str, str]:
    """Return source-backed replay dates for applied undated SI effects.

    The UK effect feed sometimes marks an effect as applied while omitting an
    effect-level ``InForce`` date. For statutory instruments with exactly one
    official instrument commencement date in metadata, that date is a source
    fact rather than an editorial modified timestamp. This resolver only
    supplies such dates; it does not use made dates or infer commencement from
    the instrument year.
    """
    by_act: dict[str, UKCommencementMetadata] = {}
    overrides: dict[str, str] = {}
    for effect in effects:
        if not _effect_allows_instrument_commencement_fallback(effect):
            continue
        act_id = effect.affecting_act_id
        if act_id not in by_act:
            source = _load_affecting_instrument_xml(act_id, archive)
            by_act[act_id] = _instrument_commencement_metadata(
                source.xml_bytes,
                source_locator=source.source_locator,
            )
        metadata = by_act[act_id]
        if not metadata.effective_date:
            if diagnostics_out is not None:
                _append_commencement_unresolved_observation(
                    diagnostics_out,
                    effect=effect,
                    metadata=metadata,
                )
            continue
        overrides[effect.effect_id] = metadata.effective_date
        if diagnostics_out is not None:
            _append_commencement_override_observation(
                diagnostics_out,
                effect=effect,
                metadata=metadata,
            )
    return overrides


def _prospective_provision_date_temporal_evidence(
    *,
    effect: UKEffectRecord,
    source_locator: str,
    unique_dates: tuple[str, ...],
) -> TemporalResolutionEvidence:
    """Build exact affecting-provision date evidence as the typed carrier."""

    return TemporalResolutionEvidence(
        rule_id=UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_RULE_ID,
        family=TEMPORAL_RECOVERY_FAMILY,
        phase="lowering",
        reason=(
            "The UK effects feed marked this row prospective without an "
            "effect-level date; the cited affecting provision carries one "
            "exact RestrictStartDate in the archived affecting-act XML. "
            "This is a source-chain witness only and does not change replay."
        ),
        temporal_evidence_status=TEMPORAL_SOURCE_BACKED_OVERRIDE,
        blocking=False,
        effective_date=unique_dates[0],
        source_locator=source_locator,
        authority_layer="AFFECTING_PROVISION_RESTRICT_START_DATE",
        detail={
            **_effect_detail(effect),
            "source_date_kind": "exact_affecting_provision_start_date",
            "source_dates": unique_dates,
            "replay_authorized": False,
        },
    )


def _append_prospective_provision_date_observation(
    diagnostics_out: list[dict[str, Any]],
    *,
    effect: UKEffectRecord,
    source_locator: str,
    start_dates: tuple[str, ...],
) -> None:
    """Record an exact affecting-provision date without granting replay authority."""

    unique_dates = tuple(sorted(set(start_dates)))
    if len(unique_dates) != 1:
        return
    typed = _prospective_provision_date_temporal_evidence(
        effect=effect,
        source_locator=source_locator,
        unique_dates=unique_dates,
    )
    diagnostics_out.append(typed.to_diagnostic_detail())


def _prospective_provision_inherited_date_temporal_evidence(
    *,
    effect: UKEffectRecord,
    source_locator: str,
    unique_dates: tuple[str, ...],
    source_tags: tuple[str, ...],
) -> TemporalResolutionEvidence:
    """Build inherited affecting-provision date evidence as the typed carrier."""

    return TemporalResolutionEvidence(
        rule_id=UK_PROSPECTIVE_AFFECTING_PROVISION_INHERITED_START_DATE_RULE_ID,
        family=TEMPORAL_RECOVERY_FAMILY,
        phase="lowering",
        reason=(
            "The UK effects feed marked this row prospective without an "
            "effect-level date; the cited provision has no leaf-level "
            "RestrictStartDate, but its nearest versioned source container "
            "carries one unique date.  LawVM records that inherited source "
            "witness without promoting it to replay authority."
        ),
        temporal_evidence_status=TEMPORAL_SOURCE_BACKED_OVERRIDE,
        blocking=False,
        effective_date=unique_dates[0],
        source_locator=source_locator,
        authority_layer="AFFECTING_PROVISION_INHERITED_RESTRICT_START_DATE",
        detail={
            **_effect_detail(effect),
            "source_date_kind": "inherited_affecting_provision_start_date",
            "source_date_provenance": START_DATE_PROVENANCE_INHERITED,
            "source_container_tags": source_tags,
            "source_dates": unique_dates,
            "replay_authorized": False,
        },
    )


def _append_prospective_provision_inherited_date_observation(
    diagnostics_out: list[dict[str, Any]],
    *,
    effect: UKEffectRecord,
    source_locator: str,
    start_dates: tuple[str, ...],
    source_tags: tuple[str, ...],
) -> None:
    """Record a unique date exposed on a versioned source container.

    A wrapper date is a real source witness, but it is intentionally kept on
    the evidence plane.  It does not authorize replay or silently replace the
    feed's applicability date until a future PIT resolver proves the container
    inheritance semantics for that lane.
    """
    unique_dates = tuple(sorted(set(start_dates)))
    if len(unique_dates) != 1:
        return
    typed = _prospective_provision_inherited_date_temporal_evidence(
        effect=effect,
        source_locator=source_locator,
        unique_dates=unique_dates,
        source_tags=source_tags,
    )
    diagnostics_out.append(typed.to_diagnostic_detail())


def _prospective_provision_date_ambiguity_temporal_evidence(
    *,
    effect: UKEffectRecord,
    source_locator: str,
    unique_dates: tuple[str, ...],
) -> TemporalResolutionEvidence:
    """Build multi-date ambiguity evidence as the typed carrier."""

    return TemporalResolutionEvidence(
        rule_id=UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_AMBIGUOUS_RULE_ID,
        family=TEMPORAL_RECOVERY_FAMILY,
        phase="lowering",
        reason=(
            "The UK effects feed marked this row prospective and its cited "
            "affecting provisions expose multiple exact RestrictStartDates; "
            "LawVM preserves the date set rather than selecting by order."
        ),
        temporal_evidence_status=TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
        blocking=False,
        source_locator=source_locator,
        authority_layer="AFFECTING_PROVISION_RESTRICT_START_DATE",
        detail={
            **_effect_detail(effect),
            "source_date_kind": "multiple_exact_affecting_provision_start_dates",
            "source_dates": unique_dates,
            "replay_authorized": False,
        },
    )


def _append_prospective_provision_date_ambiguity(
    diagnostics_out: list[dict[str, Any]],
    *,
    effect: UKEffectRecord,
    source_locator: str,
    start_dates: tuple[str, ...],
) -> None:
    """Keep conflicting exact source dates visible instead of choosing one."""

    unique_dates = tuple(sorted(set(start_dates)))
    if len(unique_dates) <= 1:
        return
    typed = _prospective_provision_date_ambiguity_temporal_evidence(
        effect=effect,
        source_locator=source_locator,
        unique_dates=unique_dates,
    )
    diagnostics_out.append(typed.to_diagnostic_detail())


def _prospective_provision_date_missing_temporal_evidence(
    *,
    effect: UKEffectRecord,
    source_locator: str,
    source_date_status: str,
) -> TemporalResolutionEvidence:
    """Build missing/unavailable source-date evidence as the typed carrier."""

    rule_id = (
        UK_PROSPECTIVE_AFFECTING_PROVISION_SOURCE_UNAVAILABLE_RULE_ID
        if source_date_status == "source_xml_unavailable"
        else UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_MISSING_RULE_ID
    )
    return TemporalResolutionEvidence(
        rule_id=rule_id,
        family=TEMPORAL_RECOVERY_FAMILY,
        phase="lowering",
        reason=(
            "The UK effects feed marked this row prospective without an "
            "effect-level date. LawVM searched the archived affecting-act "
            "source chain for an exact RestrictStartDate but found none; "
            "the residual is retained and no date is inferred."
        ),
        temporal_evidence_status=TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
        blocking=False,
        source_locator=source_locator,
        authority_layer="AFFECTING_PROVISION_RESTRICT_START_DATE",
        detail={
            **_effect_detail(effect),
            "source_date_kind": "exact_affecting_provision_start_date",
            "source_date_status": source_date_status,
            "source_dates": (),
            "source_xml_present": source_date_status != "source_xml_unavailable",
            "replay_authorized": False,
        },
    )


def _append_prospective_provision_date_missing(
    diagnostics_out: list[dict[str, Any]],
    *,
    effect: UKEffectRecord,
    source_locator: str,
    source_date_status: str,
) -> None:
    """Record that the dated source-chain search completed without a date.

    This is deliberately a residual, not a default date.  The distinction
    between an unavailable affecting-act XML and an available XML with no
    exact cited ``RestrictStartDate`` lets temporal accounting prove that the
    source chain was attempted without granting replay authority.
    """
    typed = _prospective_provision_date_missing_temporal_evidence(
        effect=effect,
        source_locator=source_locator,
        source_date_status=source_date_status,
    )
    diagnostics_out.append(typed.to_diagnostic_detail())


def _never_in_force_source_note(comments: str) -> str:
    """Recognize only explicit effects-feed notes, never infer from dates."""

    normalized = " ".join(str(comments or "").lower().split())
    if "repealed without ever being in force" in normalized:
        return "repealed_without_ever_being_in_force"
    if "wholly repealed by " in normalized and "before coming into force" in normalized:
        return "wholly_repealed_before_coming_into_force"
    return ""


def _never_in_force_source_note_temporal_evidence(
    *,
    effect: UKEffectRecord,
    note_status: str,
) -> TemporalResolutionEvidence:
    """Build never-in-force source-note evidence as the typed carrier."""

    return TemporalResolutionEvidence(
        rule_id=UK_PROSPECTIVE_NEVER_IN_FORCE_SOURCE_NOTE_RULE_ID,
        family=TEMPORAL_RECOVERY_FAMILY,
        phase="lowering",
        reason=(
            "The effects-feed source note explicitly records that the "
            "prospective instrument was repealed before it came into force. "
            "The note is retained as evidence only; LawVM does not derive a "
            "date or authorize a repeal from this surface text."
        ),
        temporal_evidence_status=TEMPORAL_UNKNOWN_EFFECTIVE_DATE,
        blocking=False,
        authority_layer="EFFECT_FEED_SOURCE_NOTE",
        detail={
            **_effect_detail(effect),
            "source_note_status": note_status,
            "source_note": " ".join(str(effect.comments or "").split())[:400],
            "replay_authorized": False,
        },
    )


def _append_never_in_force_source_note(
    diagnostics_out: list[dict[str, Any]],
    *,
    effect: UKEffectRecord,
    note_status: str,
) -> None:
    typed = _never_in_force_source_note_temporal_evidence(
        effect=effect,
        note_status=note_status,
    )
    diagnostics_out.append(typed.to_diagnostic_detail())


def resolve_uk_prospective_affecting_provision_dates(
    effects: Sequence[UKEffectRecord],
    archive: Any,
    *,
    diagnostics_out: list[dict[str, Any]] | None = None,
) -> dict[str, tuple[str, ...]]:
    """Build a dated source chain for prospective rows from archived XML.

    The existing SI-level resolver can supply a replay date for an *applied*
    undated instrument only when one instrument commencement date is proven.  A
    different, common UK shape is a not-yet-applied effect whose cited
    affecting provision already carries an exact ``RestrictStartDate`` in the
    affecting act's XML.  This helper records that chain for temporal accounting
    (and returns it to callers that want an audit index); it intentionally does
    not feed the date back into replay or turn a non-applied row into an op.
    """

    by_act: dict[str, UKAffectingInstrumentXML] = {}
    dated: dict[str, tuple[str, ...]] = {}
    for effect in effects:
        if not effect.is_prospective_only:
            continue
        # Applied SIs already have a dedicated, stricter instrument-level lane
        # above.  Keeping the lanes disjoint avoids duplicate date authorities.
        if _effect_allows_instrument_commencement_fallback(effect):
            continue
        note_status = _never_in_force_source_note(effect.comments)
        if diagnostics_out is not None and note_status:
            _append_never_in_force_source_note(
                diagnostics_out,
                effect=effect,
                note_status=note_status,
            )
        act_id = effect.affecting_act_id
        if act_id not in by_act:
            by_act[act_id] = _load_affecting_instrument_xml(act_id, archive)
        source = by_act[act_id]
        if not source.xml_bytes:
            if diagnostics_out is not None:
                _append_prospective_provision_date_missing(
                    diagnostics_out,
                    effect=effect,
                    source_locator=source.source_locator,
                    source_date_status="source_xml_unavailable",
                )
            continue
        date_witnesses = affecting_provision_start_date_witnesses(
            effect.affecting_provisions, source.xml_bytes
        )
        start_dates = tuple(witness.date for witness in date_witnesses)
        unique_dates = tuple(sorted(set(start_dates)))
        if unique_dates:
            dated[effect.effect_id] = unique_dates
        if diagnostics_out is None:
            continue
        exact_witnesses = tuple(
            witness
            for witness in date_witnesses
            if witness.provenance == START_DATE_PROVENANCE_EXACT
        )
        inherited_witnesses = tuple(
            witness
            for witness in date_witnesses
            if witness.provenance == START_DATE_PROVENANCE_INHERITED
        )
        if len(unique_dates) == 1 and not exact_witnesses and inherited_witnesses:
            _append_prospective_provision_inherited_date_observation(
                diagnostics_out,
                effect=effect,
                source_locator=source.source_locator,
                start_dates=unique_dates,
                source_tags=tuple(
                    sorted({witness.source_tag for witness in inherited_witnesses})
                ),
            )
        elif len(unique_dates) == 1:
            _append_prospective_provision_date_observation(
                diagnostics_out,
                effect=effect,
                source_locator=source.source_locator,
                start_dates=unique_dates,
            )
        elif len(unique_dates) > 1:
            _append_prospective_provision_date_ambiguity(
                diagnostics_out,
                effect=effect,
                source_locator=source.source_locator,
                start_dates=unique_dates,
            )
        else:
            _append_prospective_provision_date_missing(
                diagnostics_out,
                effect=effect,
                source_locator=source.source_locator,
                source_date_status="no_exact_restrict_start_date",
            )
    return dated


def _instrument_root_extent(xml_bytes: bytes) -> str:
    if not xml_bytes:
        return ""
    try:
        root = parse_corpus_xml(xml_bytes)
    except ET.ParseError:
        return ""
    return " ".join(str(root.get("RestrictExtent") or "").split()).strip()


def resolve_uk_affecting_source_extent_witnesses(
    effects: Sequence[UKEffectRecord],
    archive: Any,
    *,
    diagnostics_out: list[dict[str, Any]] | None = None,
) -> dict[str, str]:
    """Record archived instrument extent as a non-authoritative source witness.

    ``AffectingEffectsExtent`` is an effect-level field.  The source XML's root
    ``RestrictExtent`` belongs to the affecting instrument and therefore cannot
    silently fill that field or widen a replay target.  This lane only records
    the dated source-chain witness so an extent compiler can later prove an
    exact relationship.
    """

    by_act: dict[str, UKAffectingInstrumentXML] = {}
    witnesses: dict[str, str] = {}
    for effect in effects:
        if str(effect.affecting_effects_extent or "").strip():
            continue
        act_id = effect.affecting_act_id
        if act_id not in by_act:
            by_act[act_id] = _load_affecting_instrument_xml(act_id, archive)
        source = by_act[act_id]
        extent = _instrument_root_extent(source.xml_bytes)
        if not extent:
            continue
        witnesses[effect.effect_id] = extent
        if diagnostics_out is None:
            continue
        diagnostics_out.append(
            diagnostic_detail(
                rule_id=UK_AFFECTING_SOURCE_EXTENT_WITNESS_RULE_ID,
                family="extent_recovery",
                phase="lowering",
                blocking=False,
                reason=(
                    "The affecting instrument's archived XML carries a root "
                    "RestrictExtent while the effect row omits "
                    "AffectingEffectsExtent. The witness is instrument-level "
                    "only and does not authorize effect scope or replay."
                ),
                effect_id=effect.effect_id,
                affecting_act_id=act_id,
                affecting_provisions=effect.affecting_provisions,
                source_extent_witness=extent,
                source_extent_scope="affecting_instrument_root",
                source_locator=source.source_locator,
                replay_authorized=False,
            )
        )
    return witnesses
