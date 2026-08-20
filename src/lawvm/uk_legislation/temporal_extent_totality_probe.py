"""UK source-effect temporal/extent totality accounting (observation-only).

The effects feed is a typed source waist, but it historically exposed only the
effect verb and in-force rows.  That made two important questions invisible:
whether a date was actually usable for a timeline, and whether the effect's
territorial scope was carried from the source at all.  This module projects the
feed's own typed fields into one disposition per effect.  It never chooses a
date, slices a territory, or authorizes replay.

The probe is deliberately conservative.  An explicit feed extent is accepted
only as a source witness (recognized tokens or the typed "same as affected"
marker); malformed or absent values remain residuals.  Existing lowering
findings are matched by exact effect_id and can refine the disposition when the
lowering owner already proved a manual extent frontier.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal
from collections.abc import Mapping, Sequence

from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.effect_temporal import (
    UK_AFFECTING_SOURCE_EXTENT_WITNESS_RULE_ID,
    UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_RULE_ID,
    UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_AMBIGUOUS_RULE_ID,
    UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_MISSING_RULE_ID,
    UK_PROSPECTIVE_AFFECTING_PROVISION_SOURCE_UNAVAILABLE_RULE_ID,
    UK_PROSPECTIVE_NEVER_IN_FORCE_SOURCE_NOTE_RULE_ID,
)
from lawvm.uk_legislation.lowering_actions import (
    is_uk_territorial_extent_with_modifications_effect_type,
)
from lawvm.uk_legislation.probe_base import (
    ProbeSpec,
    make_probe_observed_adjudication,
    probe_env_enabled,
)


UK_TEMPORAL_EXTENT_TOTALITY_KIND = (
    "uk_replay_temporal_extent_totality_observed"
)

TemporalStatus = Literal[
    "effective_date_owned",
    "prospective_date_owned",
    "prospective_without_date",
    "never_in_force_source_witness",
    "source_date_ambiguous",
    "source_date_missing",
    "source_date_unparseable",
]
ExtentStatus = Literal[
    "effect_extent_owned",
    "extent_witness_same_as_affected",
    "territorial_application_owned",
    "extent_variant_manual_frontier",
    "devolved_whole_act_extent_limited",
    "extent_witness_only_on_affected_act",
    "extent_witness_unparsed",
    "extent_witness_missing",
]

_TEMPORAL_STATUS_VALUES = frozenset(
    {
        "effective_date_owned",
        "prospective_date_owned",
        "prospective_without_date",
        "never_in_force_source_witness",
        "source_date_ambiguous",
        "source_date_missing",
        "source_date_unparseable",
    }
)
_EXTENT_STATUS_VALUES = frozenset(
    {
        "effect_extent_owned",
        "extent_witness_same_as_affected",
        "territorial_application_owned",
        "extent_variant_manual_frontier",
        "devolved_whole_act_extent_limited",
        "extent_witness_only_on_affected_act",
        "extent_witness_unparsed",
        "extent_witness_missing",
    }
)

_PROBE_SPEC = ProbeSpec(
    env_flag="LAWVM_UK_TEMPORAL_EXTENT_TOTALITY_PROBE",
    kind=UK_TEMPORAL_EXTENT_TOTALITY_KIND,
    skipped_kind="uk_replay_temporal_extent_totality_probe_skipped",
    family="temporal_extent_totality",
    audit_module_path=(
        "lawvm.uk_legislation.temporal_extent_totality_probe."
        "derive_uk_temporal_extent_dispositions"
    ),
    witness_prior_art="uk_effect_feed_in_force_and_effects_extent_fields",
    core_registry_finding_kind="",
)

_EXTENT_TOKENS = frozenset(
    {
        "E",
        "W",
        "S",
        "N.I.",
        "N.I",
        "GB",
        "UK",
        "C.I.",
        "I.O.M.",
    }
)
_EXTENT_FRONTIER_RULES = frozenset(
    {
        "uk_effect_territorial_extent_with_modifications_rejected",
        "uk_manual_frontier_territorial_extent_with_modifications_out_of_scope",
    }
)
_DEVOLVED_EXTENT_RULES = frozenset(
    {
        "uk_effect_devolved_whole_act_repeal_extent_limited_rejected",
        "uk_manual_frontier_devolved_extent_limited_repeal_out_of_scope",
    }
)


@dataclass(frozen=True, slots=True)
class _UKDateDisposition:
    """Typed result of the feed/source date ownership check.

    The old helper returned a six-field positional tuple and selected the
    first parseable row, even when that row was prospective while a later row
    carried the real effective date.  Keep the internal result named and carry
    every date witness so an ambiguous feed row cannot be mistaken for a
    selected date by a projection consumer.
    """

    temporal_status: TemporalStatus
    effective_date: str
    date_witness_count: int
    source_date_status: str = ""
    source_date_witnesses: tuple[str, ...] = ()
    source_date_locator: str = ""
    in_force_date_witnesses: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.temporal_status) is not str:
            raise TypeError("temporal disposition status must be text")
        if self.temporal_status not in _TEMPORAL_STATUS_VALUES:
            raise ValueError(
                f"unknown temporal disposition status: {self.temporal_status!r}"
            )
        for field_name, value in (
            ("effective_date", self.effective_date),
            ("source_date_status", self.source_date_status),
            ("source_date_locator", self.source_date_locator),
        ):
            if type(value) is not str:
                raise TypeError(f"temporal disposition {field_name} must be text")
        if type(self.date_witness_count) is not int:
            raise TypeError("temporal disposition date_witness_count must be an integer")
        if self.date_witness_count < 0:
            raise ValueError("temporal disposition date_witness_count must be non-negative")
        for field_name, values in (
            ("source_date_witnesses", self.source_date_witnesses),
            ("in_force_date_witnesses", self.in_force_date_witnesses),
        ):
            if type(values) is not tuple:
                raise TypeError(f"temporal disposition {field_name} must be a tuple")
            if any(type(value) is not str or not value.strip() for value in values):
                raise ValueError(
                    f"temporal disposition {field_name} must contain non-empty text"
                )
        if self.temporal_status in {"effective_date_owned", "prospective_date_owned"}:
            if not self.effective_date.strip():
                raise ValueError(
                    "date-owned temporal dispositions require effective_date"
                )


@dataclass(frozen=True, slots=True)
class UKTemporalExtentDisposition:
    """One totality disposition for one source effect row."""

    effect_id: str
    temporal_status: TemporalStatus
    extent_status: ExtentStatus
    effective_date: str
    date_witness_count: int
    effect_type: str
    affected_provisions: str
    affected_extent: str
    affecting_effects_extent: str
    affecting_territorial_application: str
    source_witness: str
    refinement_rule_id: str = ""
    source_date_status: str = ""
    source_date_witnesses: tuple[str, ...] = ()
    source_date_locator: str = ""
    in_force_date_witnesses: tuple[str, ...] = ()
    source_extent_witness: str = ""
    source_extent_locator: str = ""

    def __post_init__(self) -> None:
        if type(self.effect_id) is not str:
            raise TypeError("temporal/extent disposition effect_id must be text")
        for field_name, value in (
            ("effective_date", self.effective_date),
            ("effect_type", self.effect_type),
            ("affected_provisions", self.affected_provisions),
            ("affected_extent", self.affected_extent),
            ("affecting_effects_extent", self.affecting_effects_extent),
            ("affecting_territorial_application", self.affecting_territorial_application),
            ("source_witness", self.source_witness),
            ("refinement_rule_id", self.refinement_rule_id),
            ("source_date_status", self.source_date_status),
            ("source_date_locator", self.source_date_locator),
            ("source_extent_witness", self.source_extent_witness),
            ("source_extent_locator", self.source_extent_locator),
        ):
            if type(value) is not str:
                raise TypeError(f"temporal/extent disposition {field_name} must be text")
        if type(self.temporal_status) is not str:
            raise TypeError("temporal/extent temporal_status must be text")
        if self.temporal_status not in _TEMPORAL_STATUS_VALUES:
            raise ValueError(
                f"unknown temporal/extent temporal_status: {self.temporal_status!r}"
            )
        if type(self.extent_status) is not str:
            raise TypeError("temporal/extent extent_status must be text")
        if self.extent_status not in _EXTENT_STATUS_VALUES:
            raise ValueError(
                f"unknown temporal/extent extent_status: {self.extent_status!r}"
            )
        if type(self.date_witness_count) is not int:
            raise TypeError("temporal/extent date_witness_count must be an integer")
        if self.date_witness_count < 0:
            raise ValueError(
                "temporal/extent date_witness_count must be non-negative"
            )
        for field_name, values in (
            ("source_date_witnesses", self.source_date_witnesses),
            ("in_force_date_witnesses", self.in_force_date_witnesses),
        ):
            if type(values) is not tuple:
                raise TypeError(f"temporal/extent {field_name} must be a tuple")
            if any(type(value) is not str or not value.strip() for value in values):
                raise ValueError(
                    f"temporal/extent {field_name} must contain non-empty text"
                )
        if self.temporal_status in {"effective_date_owned", "prospective_date_owned"}:
            if not self.effective_date.strip():
                raise ValueError(
                    "date-owned temporal/extent dispositions require effective_date"
                )

    @property
    def requires_manual_resolution(self) -> bool:
        return self.temporal_status in {
            "prospective_without_date",
            "source_date_ambiguous",
            "source_date_missing",
            "source_date_unparseable",
        } or self.extent_status in {
            "extent_variant_manual_frontier",
            "devolved_whole_act_extent_limited",
            "extent_witness_only_on_affected_act",
            "extent_witness_unparsed",
            "extent_witness_missing",
        }


def _source_date_witness(
    effect: UKEffectRecord,
    diagnostics: Sequence[Mapping[str, Any]],
) -> tuple[tuple[str, ...], str]:
    """Return an exact source-chain date witness already owned by lowering."""

    for row in diagnostics:
        if str(row.get("effect_id") or "") != str(effect.effect_id or ""):
            continue
        if str(row.get("rule_id") or "") != (
            UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_RULE_ID
        ):
            continue
        value = str(row.get("effective_date") or "").strip()
        if not value:
            continue
        return (value,), str(row.get("source_locator") or "")
    return (), ""


def _source_date_ambiguity_witness(
    effect: UKEffectRecord,
    diagnostics: Sequence[Mapping[str, Any]],
) -> tuple[tuple[str, ...], str]:
    """Return the existing source-chain ambiguity witness without choosing a date."""

    for row in diagnostics:
        if str(row.get("effect_id") or "") != str(effect.effect_id or ""):
            continue
        if str(row.get("rule_id") or "") != (
            UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_AMBIGUOUS_RULE_ID
        ):
            continue
        raw_dates = row.get("source_dates")
        if not isinstance(raw_dates, (list, tuple, set, frozenset)):
            continue
        dates = tuple(sorted({str(value).strip() for value in raw_dates if str(value).strip()}))
        if dates:
            return dates, str(row.get("source_locator") or "")
    return (), ""


def _source_date_missing_witness(
    effect: UKEffectRecord,
    diagnostics: Sequence[Mapping[str, Any]],
) -> tuple[str, str]:
    """Return a typed source-chain miss (without inventing a date)."""
    for row in diagnostics:
        if str(row.get("effect_id") or "") != str(effect.effect_id or ""):
            continue
        rule_id = str(row.get("rule_id") or "")
        if rule_id not in {
            UK_PROSPECTIVE_AFFECTING_PROVISION_START_DATE_MISSING_RULE_ID,
            UK_PROSPECTIVE_AFFECTING_PROVISION_SOURCE_UNAVAILABLE_RULE_ID,
        }:
            continue
        status = str(row.get("source_date_status") or "").strip()
        if status:
            return status, str(row.get("source_locator") or "")
    return "", ""


def _never_in_force_witness(
    effect: UKEffectRecord,
    diagnostics: Sequence[Mapping[str, Any]],
) -> bool:
    return any(
        str(row.get("effect_id") or "") == str(effect.effect_id or "")
        and str(row.get("rule_id") or "")
        == UK_PROSPECTIVE_NEVER_IN_FORCE_SOURCE_NOTE_RULE_ID
        for row in diagnostics
    )


def _source_extent_witness(
    effect: UKEffectRecord,
    diagnostics: Sequence[Mapping[str, Any]],
) -> tuple[str, str]:
    for row in diagnostics:
        if str(row.get("effect_id") or "") != str(effect.effect_id or ""):
            continue
        if str(row.get("rule_id") or "") != UK_AFFECTING_SOURCE_EXTENT_WITNESS_RULE_ID:
            continue
        extent = " ".join(str(row.get("source_extent_witness") or "").split()).strip()
        if extent:
            return extent, str(row.get("source_locator") or "")
    return "", ""


def _date_status(
    effect: UKEffectRecord,
    diagnostics: Sequence[Mapping[str, Any]] = (),
) -> _UKDateDisposition:
    rows = tuple(effect.in_force_dates or ())
    values = tuple(str(row.get("date") or "").strip() for row in rows)
    non_empty = tuple(value for value in values if value)
    parseable: list[str] = []
    real_parseable: list[str] = []
    prospective_parseable: list[str] = []
    unparseable: list[str] = []
    for index, value in enumerate(values):
        if not value:
            continue
        try:
            normalized = date.fromisoformat(value).isoformat()
        except ValueError:
            unparseable.append(value)
            continue
        parseable.append(normalized)
        if str(rows[index].get("prospective") or "").strip().lower() == "true":
            prospective_parseable.append(normalized)
        else:
            real_parseable.append(normalized)
    prospective = tuple(
        str(row.get("prospective") or "").strip().lower() == "true"
        for row in rows
    )
    # Date candidates are evidence, not an ordering authority.  Canonicalize
    # the witness projection so input permutation cannot change the account;
    # select a date only when one polarity has one unique parseable candidate.
    date_witnesses = tuple(sorted(set(non_empty)))
    real_dates = tuple(sorted(set(real_parseable)))
    prospective_dates = tuple(sorted(set(prospective_parseable)))
    if _never_in_force_witness(effect, diagnostics):
        return _UKDateDisposition(
            temporal_status="never_in_force_source_witness",
            effective_date="",
            date_witness_count=0,
            source_date_status="source_note_never_in_force",
            in_force_date_witnesses=date_witnesses,
        )
    if len(real_dates) > 1:
        return _UKDateDisposition(
            temporal_status="source_date_ambiguous",
            effective_date="",
            date_witness_count=len(non_empty),
            source_date_status="multiple_nonprospective_dates",
            in_force_date_witnesses=date_witnesses,
        )
    if len(real_dates) == 1:
        # A prospective row may precede the real row in a feed.  The effective
        # date is owned by the non-prospective candidate, never by list order.
        if unparseable:
            return _UKDateDisposition(
                temporal_status="source_date_unparseable",
                effective_date="",
                date_witness_count=len(non_empty),
                source_date_status="additional_unparseable_in_force_date",
                in_force_date_witnesses=date_witnesses,
            )
        return _UKDateDisposition(
            temporal_status="effective_date_owned",
            effective_date=real_dates[0],
            date_witness_count=len(non_empty),
            in_force_date_witnesses=date_witnesses,
        )
    if len(prospective_dates) > 1:
        return _UKDateDisposition(
            temporal_status="source_date_ambiguous",
            effective_date="",
            date_witness_count=len(non_empty),
            source_date_status="multiple_prospective_dates",
            in_force_date_witnesses=date_witnesses,
        )
    if len(prospective_dates) == 1:
        if unparseable:
            return _UKDateDisposition(
                temporal_status="source_date_unparseable",
                effective_date="",
                date_witness_count=len(non_empty),
                source_date_status="additional_unparseable_in_force_date",
                in_force_date_witnesses=date_witnesses,
            )
        return _UKDateDisposition(
            temporal_status="prospective_date_owned",
            effective_date=prospective_dates[0],
            date_witness_count=len(non_empty),
            in_force_date_witnesses=date_witnesses,
        )
    source_ambiguous_dates, source_ambiguous_locator = _source_date_ambiguity_witness(
        effect, diagnostics
    )
    if source_ambiguous_dates:
        return _UKDateDisposition(
            temporal_status="source_date_ambiguous",
            effective_date="",
            date_witness_count=len(non_empty),
            source_date_status="multiple_exact_affecting_provision_start_dates",
            source_date_witnesses=source_ambiguous_dates,
            source_date_locator=source_ambiguous_locator,
            in_force_date_witnesses=date_witnesses,
        )
    source_dates, source_locator = _source_date_witness(effect, diagnostics)
    if len(source_dates) == 1:
        return _UKDateDisposition(
            temporal_status="prospective_date_owned",
            effective_date=source_dates[0],
            date_witness_count=1,
            source_date_status="exact_affecting_provision_start_date",
            source_date_witnesses=source_dates,
            source_date_locator=source_locator,
            in_force_date_witnesses=date_witnesses,
        )
    source_date_status, source_date_miss_locator = _source_date_missing_witness(
        effect, diagnostics
    )
    if source_date_status:
        return _UKDateDisposition(
            temporal_status="source_date_missing",
            effective_date="",
            date_witness_count=len(non_empty),
            source_date_status=source_date_status,
            source_date_locator=source_date_miss_locator,
            in_force_date_witnesses=date_witnesses,
        )
    if any(prospective) and non_empty and not parseable:
        return _UKDateDisposition(
            temporal_status="source_date_unparseable",
            effective_date="",
            date_witness_count=len(non_empty),
            in_force_date_witnesses=date_witnesses,
        )
    if any(prospective):
        return _UKDateDisposition(
            temporal_status="prospective_without_date",
            effective_date="",
            date_witness_count=len(non_empty),
            source_date_witnesses=source_dates,
            source_date_locator=source_locator,
            in_force_date_witnesses=date_witnesses,
        )
    if non_empty:
        return _UKDateDisposition(
            temporal_status="source_date_unparseable",
            effective_date="",
            date_witness_count=len(non_empty),
            in_force_date_witnesses=date_witnesses,
        )
    return _UKDateDisposition(
        temporal_status="source_date_missing",
        effective_date="",
        date_witness_count=0,
        in_force_date_witnesses=date_witnesses,
    )


def _extent_value_status(effect: UKEffectRecord) -> ExtentStatus:
    value = " ".join(str(effect.affecting_effects_extent or "").split()).strip()
    if value:
        normalized = value.upper()
        compact = normalized.replace("+", "").replace(" ", "")
        if compact == "SAMEASAFFECTED":
            return "extent_witness_same_as_affected"
        tokens = tuple(
            token.strip() for token in normalized.split("+") if token.strip()
        )
        if tokens and all(token in _EXTENT_TOKENS for token in tokens):
            return "effect_extent_owned"
        return "extent_witness_unparsed"
    if str(effect.affecting_territorial_application or "").strip():
        return "territorial_application_owned"
    if str(effect.affected_extent or "").strip():
        return "extent_witness_only_on_affected_act"
    return "extent_witness_missing"


def _extent_status(
    effect: UKEffectRecord,
    diagnostics: Sequence[Mapping[str, Any]],
) -> tuple[ExtentStatus, str]:
    rules = {
        str(row.get("rule_id") or "")
        for row in diagnostics
        if str(row.get("effect_id") or "") == str(effect.effect_id or "")
    }
    frontier_rule = next(
        (rule for rule in sorted(rules) if rule in _EXTENT_FRONTIER_RULES),
        "",
    )
    if frontier_rule or is_uk_territorial_extent_with_modifications_effect_type(
        effect.effect_type
    ):
        return "extent_variant_manual_frontier", frontier_rule or (
            "uk_effect_territorial_extent_with_modifications_rejected"
        )
    devolved_rule = next(
        (rule for rule in sorted(rules) if rule in _DEVOLVED_EXTENT_RULES),
        "",
    )
    if devolved_rule:
        return "devolved_whole_act_extent_limited", devolved_rule
    return _extent_value_status(effect), ""


def _source_witness(effect: UKEffectRecord) -> str:
    comment = " ".join(str(effect.comments or "").split())[:240]
    parts = [
        f"effect_type={str(effect.effect_type or '')[:160]}",
        f"affected_provisions={str(effect.affected_provisions or '')[:160]}",
    ]
    if comment:
        parts.append(f"comments={comment}")
    return "; ".join(parts)


def derive_uk_temporal_extent_dispositions(
    effects: Sequence[UKEffectRecord],
    diagnostics: Sequence[Mapping[str, Any]] = (),
) -> tuple[UKTemporalExtentDisposition, ...]:
    """Return exactly one typed temporal/extent disposition per effect row."""

    dispositions: list[UKTemporalExtentDisposition] = []
    for effect in effects:
        date_disposition = _date_status(effect, diagnostics)
        source_extent_witness, source_extent_locator = _source_extent_witness(
            effect, diagnostics
        )
        extent_status, refinement_rule_id = _extent_status(effect, diagnostics)
        dispositions.append(
            UKTemporalExtentDisposition(
                effect_id=str(effect.effect_id or ""),
                temporal_status=date_disposition.temporal_status,
                extent_status=extent_status,
                effective_date=date_disposition.effective_date,
                date_witness_count=date_disposition.date_witness_count,
                effect_type=str(effect.effect_type or ""),
                affected_provisions=str(effect.affected_provisions or ""),
                affected_extent=str(effect.affected_extent or ""),
                affecting_effects_extent=str(effect.affecting_effects_extent or ""),
                affecting_territorial_application=str(
                    effect.affecting_territorial_application or ""
                ),
                source_witness=_source_witness(effect),
                refinement_rule_id=refinement_rule_id,
                source_date_status=date_disposition.source_date_status,
                source_date_witnesses=date_disposition.source_date_witnesses,
                source_date_locator=date_disposition.source_date_locator,
                in_force_date_witnesses=date_disposition.in_force_date_witnesses,
                source_extent_witness=source_extent_witness,
                source_extent_locator=source_extent_locator,
            )
        )
    return tuple(dispositions)


def probe_uk_temporal_extent_totality(
    effects: Sequence[UKEffectRecord] | None,
    diagnostics: Sequence[Mapping[str, Any]] = (),
    *,
    adjudications_out: list[CompileAdjudication] | None = None,
    source_statute: str = "",
) -> tuple[UKTemporalExtentDisposition, ...]:
    """Project source-effect temporal/extent residuals without replay authority."""

    if not probe_env_enabled(_PROBE_SPEC.env_flag) or effects is None:
        return ()
    dispositions = derive_uk_temporal_extent_dispositions(effects, diagnostics)
    residuals = tuple(item for item in dispositions if item.requires_manual_resolution)
    if adjudications_out is None:
        return dispositions
    counts = Counter(
        f"{item.temporal_status}:{item.extent_status}" for item in dispositions
    )
    adjudications_out.append(
        make_probe_observed_adjudication(
            _PROBE_SPEC,
            statute_id=str(source_statute or ""),
            message=(
                "UK source-effect temporal/extent accounting ran over every "
                "effect row. The disposition ledger is evidence only: it does "
                "not choose a date, slice an extent, or authorize replay."
            ),
            extra_detail={
                "reason_code": "temporal_extent_effect_accounting",
                "accounting_scope": "source_effect_rows",
                "effect_count": len(dispositions),
                "residual_count": len(residuals),
                "clean_count": len(dispositions) - len(residuals),
                "status_counts": dict(counts),
                "authority": "observation_only",
            },
        )
    )
    for item in residuals:
        adjudications_out.append(
            make_probe_observed_adjudication(
                _PROBE_SPEC,
                statute_id=str(source_statute or ""),
                op_id=item.effect_id,
                message=(
                    "UK source-effect row retains a typed temporal or extent "
                    "residual; no fallback date or territorial scope was "
                    "invented."
                ),
                extra_detail={
                    "reason_code": "temporal_extent_residual",
                    "temporal_status": item.temporal_status,
                    "extent_status": item.extent_status,
                    "effective_date": item.effective_date,
                    "date_witness_count": item.date_witness_count,
                    "in_force_date_witnesses": item.in_force_date_witnesses,
                    "source_date_status": item.source_date_status,
                    "source_date_witnesses": item.source_date_witnesses,
                    "source_date_locator": item.source_date_locator,
                    "source_extent_witness": item.source_extent_witness,
                    "source_extent_locator": item.source_extent_locator,
                    "effect_type": item.effect_type,
                    "affected_provisions": item.affected_provisions,
                    "affected_extent": item.affected_extent,
                    "affecting_effects_extent": item.affecting_effects_extent,
                    "affecting_territorial_application": item.affecting_territorial_application,
                    "refinement_rule_id": item.refinement_rule_id,
                    "source_witness": item.source_witness,
                    "authority": "observation_only",
                },
            )
        )
    return dispositions


__all__ = [
    "ExtentStatus",
    "TemporalStatus",
    "UKTemporalExtentDisposition",
    "UK_TEMPORAL_EXTENT_TOTALITY_KIND",
    "derive_uk_temporal_extent_dispositions",
    "probe_uk_temporal_extent_totality",
]
