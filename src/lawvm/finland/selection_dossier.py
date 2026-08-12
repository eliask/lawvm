"""FI R4b adapter for population-relative finite timeline selection.

This module is deliberately a small observation seam.  It projects the
already-owned replay timelines and the already-owned typed commencement event
onto :mod:`lawvm.substrate.timeline_selection_account`.  It does not call the
core selector, infer a source head, claim archive completeness, mint durable
entity identity, or authorize replay.

The registered profile is intentionally narrow: the two sections changed by
Finland 2026/87 in 2023/127, immediately before and on the typed fixed
commencement date.  A foreign replay, missing timeline, conflicting temporal
event, or missing temporal finding remains a blocked account with a typed
residual; no caller-supplied population can turn it into a positive claim.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, timedelta
from typing import TYPE_CHECKING

from lawvm.core.ir import LegalAddress, ProvisionTimeline
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent, SourceAnchor
from lawvm.core.temporal import (
    FIXED_DATE_KIND,
    TemporalEvent,
    TemporalEventBindingMode,
)
from lawvm.finland.effective_date_authority import FI_FIXED_ENTRY_INTO_FORCE_RULE_ID
from lawvm.finland.process_compile_signals import (
    FI_TYPED_AMENDMENT_COMMENCEMENT_EVENT_RULE_ID,
)
from lawvm.finland.source_history_qualification import (
    FI_2026_87_AFFECTED_WORK_ID,
    FI_2026_87_AFFECTING_WORK_ID,
    FI_2026_87_SOURCE_POLICY_ID,
)
from lawvm.finland.statute_id import engine_statute_id
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.timeline_selection_account import (
    TimelineSelectionAccount,
    TimelineSelectionBoundaryOwner,
    TimelineSelectionBoundaryWitness,
    TimelineSelectionFinding,
    TimelineSelectionPopulation,
    TimelineSelectionProfile,
    TimelineSelectionTimelineInput,
    build_timeline_selection_account,
)

if TYPE_CHECKING:
    from lawvm.finland.statute import ReplayResult


FI_R4B_SELECTION_PROFILE_ID = "fi.selection.relative.2026_87_2023_127.e1"
FI_R4B_SELECTION_BRANCH_ID = "actual"
FI_R4B_SELECTION_LANGUAGE_ID = "fi"
FI_R4B_SELECTION_EFFECTIVE_DATE = "2026-01-26"
FI_R4B_SELECTION_PRECEDING_DATE = (
    date.fromisoformat(FI_R4B_SELECTION_EFFECTIVE_DATE) - timedelta(days=1)
).isoformat()
FI_R4B_SELECTION_ADDRESSES = (
    LegalAddress(path=(("section", "3"),)),
    LegalAddress(path=(("section", "4"),)),
)
FI_R4B_SELECTION_DATES = (
    FI_R4B_SELECTION_PRECEDING_DATE,
    FI_R4B_SELECTION_EFFECTIVE_DATE,
)

_BOUNDARY_GUARD_FINDING = "fi_r4b.temporal_boundary_owner_not_qualified"


def build_fi_2026_87_relative_selection_account(
    replay: "ReplayResult",
) -> TimelineSelectionAccount:
    """Build the fixed FI R4b account from one replay-owned result.

    The function accepts only a :class:`ReplayResult`, not a caller-provided
    population or source hash.  The replay's actual statute id is retained in
    the population; the fixed profile comparison therefore blocks a foreign
    replay instead of relabelling it as ``2023/127``.
    """

    from lawvm.finland.statute import ReplayResult

    if type(replay) is not ReplayResult:
        raise TypeError("FI R4b selection requires an exact ReplayResult")

    profile = TimelineSelectionProfile(
        profile_id=FI_R4B_SELECTION_PROFILE_ID,
        work_id=FI_2026_87_AFFECTED_WORK_ID,
        query_type="governing",
        branch_id=FI_R4B_SELECTION_BRANCH_ID,
        language_id=FI_R4B_SELECTION_LANGUAGE_ID,
        addresses=FI_R4B_SELECTION_ADDRESSES,
        as_of_dates=FI_R4B_SELECTION_DATES,
        source_policy_id=FI_2026_87_SOURCE_POLICY_ID,
    )

    events = replay.temporal_events
    if type(events) is not tuple or any(type(event) is not TemporalEvent for event in events):
        raise TypeError("ReplayResult.temporal_events must be an exact TemporalEvent tuple")
    migrations = replay.migration_events
    if type(migrations) is not tuple or any(
        type(event) is not MigrationEvent for event in migrations
    ):
        raise TypeError("ReplayResult.migration_events must be an exact MigrationEvent tuple")

    timelines = replay.timelines
    if timelines is None:
        all_timeline_items: tuple[tuple[LegalAddress, ProvisionTimeline], ...] = ()
    else:
        if not isinstance(timelines, Mapping):
            raise TypeError("ReplayResult.timelines must be a mapping when present")
        raw_items: list[tuple[LegalAddress, ProvisionTimeline]] = []
        for address, timeline in timelines.items():
            if type(address) is not LegalAddress or type(timeline) is not ProvisionTimeline:
                raise TypeError("ReplayResult.timelines contains an untyped entry")
            raw_items.append((address, timeline))
        all_timeline_items = tuple(raw_items)

    timeline_context_root = leaf_hash(
        "fi_r4b_selection_timeline_context",
        {
            "profile_id": FI_R4B_SELECTION_PROFILE_ID,
            "replay_id": replay.id,
            "replay_timeline_addresses": [
                _address_projection(address)
                for address, _timeline in sorted(
                    all_timeline_items,
                    key=lambda item: _address_sort_key(item[0]),
                )
            ],
            "events": [_temporal_event_projection(event) for event in events],
            "migrations": [_migration_projection(event) for event in migrations],
        },
    )
    migration_context_root = leaf_hash(
        "fi_r4b_selection_migration_context",
        {"migrations": [_migration_projection(event) for event in migrations]},
    )
    target_addresses = frozenset(FI_R4B_SELECTION_ADDRESSES)
    timeline_items = tuple(
        (address, timeline)
        for address, timeline in all_timeline_items
        if address in target_addresses
    )

    timeline_inputs = tuple(
        TimelineSelectionTimelineInput(
            address=address,
            timeline=timeline,
            branch_id=FI_R4B_SELECTION_BRANCH_ID,
            language_id=FI_R4B_SELECTION_LANGUAGE_ID,
            timeline_context_root=timeline_context_root,
        )
        for address, timeline in timeline_items
    )
    actual_work_id = engine_statute_id(replay.id)
    population = TimelineSelectionPopulation(
        work_id=actual_work_id,
        timelines=timeline_inputs,
        population_root=leaf_hash(
            "fi_r4b_selection_population_bootstrap",
            {"work_id": actual_work_id, "profile_id": profile.profile_id},
        ),
        timeline_context_root=timeline_context_root,
        migration_context_root=migration_context_root,
        source_policy_id=FI_2026_87_SOURCE_POLICY_ID,
    )
    population = replace(
        population,
        population_root=population.recomputed_population_root,
    )

    boundary_event, boundary_reason = _qualified_boundary_event(replay, events)
    witnesses: tuple[TimelineSelectionBoundaryWitness, ...] = ()
    if boundary_event is not None:
        witnesses = tuple(
            TimelineSelectionBoundaryWitness(
                as_of=as_of,
                owners=tuple(
                    TimelineSelectionBoundaryOwner(
                        owner_ref=leaf_hash(
                            "fi_r4b_selection_boundary_owner",
                            {
                                "event_id": boundary_event.event_id,
                                "address": _address_projection(address),
                            },
                        ),
                        target_address=address,
                        effective_date=as_of,
                    )
                    for address in FI_R4B_SELECTION_ADDRESSES
                ),
                timeline_context_root=timeline_context_root,
                rule_id=FI_FIXED_ENTRY_INTO_FORCE_RULE_ID,
                typed_fixed_date=True,
            )
            for as_of in FI_R4B_SELECTION_DATES
        )

    account = build_timeline_selection_account(population, profile, witnesses)
    scope_finding = TimelineSelectionFinding(
        "fi_r4b.population_scope_precommitted",
        "selection population is restricted to the two registered target addresses; "
        f"{len(all_timeline_items)} replay timelines were observed before projection",
    )
    extra_findings = [scope_finding]
    if boundary_reason:
        extra_findings.append(
            TimelineSelectionFinding(_BOUNDARY_GUARD_FINDING, boundary_reason)
        )
    if extra_findings:
        account = replace(account, findings=(*account.findings, *extra_findings))
    return account


def _qualified_boundary_event(
    replay: "ReplayResult",
    events: tuple[TemporalEvent, ...],
) -> tuple[TemporalEvent | None, str]:
    relevant = tuple(
        event
        for event in events
        if event.kind == "commence"
        and event.scope.target_statute == FI_2026_87_AFFECTED_WORK_ID
    )
    if len(relevant) != 1:
        return None, (
            "expected exactly one target-scoped commencement event; "
            f"observed {len(relevant)}"
        )
    event = relevant[0]
    if (
        event.event_id != "fi-temporal:finland-johto:2026/87:commence"
        or event.effective != FI_R4B_SELECTION_EFFECTIVE_DATE
        or event.expires
        or event.group_id != "finland-johto:2026/87"
        or event.binding_mode is not TemporalEventBindingMode.OPERATION_GROUP
        or event.activation_rule is None
        or event.activation_rule.kind != FIXED_DATE_KIND
        or event.activation_rule.effective_date != FI_R4B_SELECTION_EFFECTIVE_DATE
        or event.scope.exact_addresses
        or event.scope.address_prefixes
        or event.scope.predicates
        or event.scope.include_future_descendants
    ):
        return None, "the commencement event is not the registered fixed-date group owner"
    source = event.source
    anchor = None if source is None else source.source_anchor
    if (
        source is None
        or source.statute_id != FI_2026_87_AFFECTING_WORK_ID
        or anchor is None
        or anchor.source_artifact_id != FI_2026_87_AFFECTING_WORK_ID
        or not anchor.quote_hash
    ):
        return None, "the commencement event lacks the registered source artifact anchor"

    effective_findings = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "TIME.TYPED_EFFECTIVE_DATE_AUTHORITY"
    )
    promotion_findings = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "TIME.TYPED_COMMENCEMENT_EVENT_PROMOTED"
    )
    expected_anchor = _anchor_projection(anchor)
    if expected_anchor is None:
        return None, "the commencement source anchor projection is unavailable"
    if len(effective_findings) != 1 or not _effective_finding_matches(
        effective_findings[0], expected_anchor
    ):
        return None, "the fixed-date authority finding is absent or mismatched"
    if len(promotion_findings) != 1 or not _promotion_finding_matches(
        promotion_findings[0], event, expected_anchor
    ):
        return None, "the commencement-promotion finding is absent or mismatched"
    return event, ""


def _effective_finding_matches(
    finding: Finding,
    expected_anchor: dict[str, JsonValue],
) -> bool:
    detail = finding.detail
    if not isinstance(detail, Mapping):
        return False
    return (
        finding.source_statute == FI_2026_87_AFFECTING_WORK_ID
        and detail.get("rule_id") == FI_FIXED_ENTRY_INTO_FORCE_RULE_ID
        and detail.get("effective_date") == FI_R4B_SELECTION_EFFECTIVE_DATE
        and detail.get("source_anchor") == expected_anchor
    )


def _promotion_finding_matches(
    finding: Finding,
    event: TemporalEvent,
    expected_anchor: dict[str, JsonValue],
) -> bool:
    detail = finding.detail
    if not isinstance(detail, Mapping):
        return False
    return (
        finding.source_statute == FI_2026_87_AFFECTING_WORK_ID
        and detail.get("rule_id") == FI_TYPED_AMENDMENT_COMMENCEMENT_EVENT_RULE_ID
        and detail.get("event_id") == event.event_id
        and detail.get("group_id") == event.group_id
        and detail.get("target_statute") == FI_2026_87_AFFECTED_WORK_ID
        and detail.get("effective_date") == FI_R4B_SELECTION_EFFECTIVE_DATE
        and detail.get("source_anchor") == expected_anchor
    )


def _temporal_event_projection(event: TemporalEvent) -> dict[str, JsonValue]:
    activation = event.activation_rule
    source = event.source
    return {
        "event_id": event.event_id,
        "kind": event.kind,
        "scope": {
            "target_statute": event.scope.target_statute,
            "exact_addresses": [_address_projection(item) for item in event.scope.exact_addresses],
            "address_prefixes": [_address_projection(item) for item in event.scope.address_prefixes],
            "predicate_count": len(event.scope.predicates),
            "include_future_descendants": event.scope.include_future_descendants,
        },
        "effective": event.effective,
        "expires": event.expires,
        "group_id": event.group_id,
        "binding_mode": None if event.binding_mode is None else event.binding_mode.value,
        "activation": None
        if activation is None
        else {
            "kind": activation.kind,
            "effective_date": activation.effective_date,
            "condition_ref": activation.condition_ref,
        },
        "source": None
        if source is None
        else {
            "statute_id": source.statute_id,
            "effective": source.effective,
            "source_anchor": _anchor_projection(source.source_anchor),
        },
    }


def _migration_projection(event: MigrationEvent) -> dict[str, JsonValue]:
    if event.witness is not None:
        raise TypeError("FI R4b refuses an opaque migration witness")
    return {
        "event_id": event.event_id,
        "kind": event.kind,
        "from_address": _address_projection(event.from_address),
        "to_address": _address_projection(event.to_address),
        "effective": event.effective,
        "source_statute": event.source_statute,
    }


def _anchor_projection(anchor: SourceAnchor | None) -> dict[str, JsonValue] | None:
    if anchor is None:
        return None
    return {
        "source_artifact_id": anchor.source_artifact_id,
        "span_unit": "byte",
        "byte_offset": anchor.byte_offset,
        "byte_len": anchor.byte_len,
        "quote_hash": anchor.quote_hash,
    }


def _address_projection(address: LegalAddress) -> dict[str, JsonValue]:
    return {
        "root": address.root,
        "special": address.special.value if address.special else None,
        "path": [[kind, label] for kind, label in address.path],
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
    }


def _address_sort_key(address: LegalAddress) -> tuple[object, ...]:
    return (
        address.root or "",
        address.path,
        address.special.value if address.special else "",
        address.ordinals,
    )


__all__ = [
    "FI_R4B_SELECTION_ADDRESSES",
    "FI_R4B_SELECTION_BRANCH_ID",
    "FI_R4B_SELECTION_DATES",
    "FI_R4B_SELECTION_EFFECTIVE_DATE",
    "FI_R4B_SELECTION_LANGUAGE_ID",
    "FI_R4B_SELECTION_PRECEDING_DATE",
    "FI_R4B_SELECTION_PROFILE_ID",
    "build_fi_2026_87_relative_selection_account",
]
