"""Late temporal and kumotaan replay-product postprocessing for Finland.

This module owns process-level rewrites that happen after normal amendment
compilation but before the process result is materialized: commencement/expiry
metadata rewrites, law-level text patch collection, and pure kumotaan repeal
operation injection. It mutates caller-owned report/op streams deliberately; it
does not apply tree mutations itself.
"""

import datetime as dt
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING
from collections.abc import Callable

from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
from lawvm.core.ir import LegalAddress, OperationSource
from lawvm.core.provenance import SourceAnchor
from lawvm.core.ir import LegalOperation as _LegalOperation
from lawvm.core.compile_result import StrictProfile
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.tree_ops import normalized_label_key
from lawvm.finland.johtolause import extract_law_level_text_patch_los as _extract_law_level_patch_los
from lawvm.finland.johtolause.grammar.sections import NumericSectionInterval
from lawvm.finland.kumotaan import (
    _extract_kumotaan_chapter_section_map,
    _extract_kumotaan_item_refs,
    _extract_kumotaan_numeric_section_ranges,
    _extract_kumotaan_subsection_targets,
    kumotaan_recycle_guard_result,
)
from lawvm.finland.kumotaan_replay import (
    AuthorizedPureKumotaanSectionTarget,
    PureKumotaanInjectedRepeal,
    _inject_authorized_pure_kumotaan_repeal_ops,
    _inject_pure_kumotaan_item_repeal_ops,
    _inject_pure_kumotaan_subsection_repeal_ops,
    _primary_repeal_owns_candidate,
)
from lawvm.finland.ops import OpType
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.apply_loop_state import (
    AmendmentOpIdPopulationAccount,
    PrimaryTimelineOwnership,
)
from lawvm.finland.scoped_section_resolver import section_paths_for_label
from lawvm.finland.effect_lifecycle_signals import (
    EffectLifecycleOverride,
    EffectLifecycleOverrideScope,
)
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.temporal_rewrites import (
    _bind_scoped_commencement,
    _rewrite_compiled_op_activation_rule_effective,
    _rewrite_compiled_op_activation_rule_effective_for_chapters,
    _rewrite_compiled_op_activation_rule_effective_for_addresses,
    _rewrite_compiled_op_activation_rule_effective_for_address_suffixes,
    _rewrite_later_effective_lo_groups,
    _rewrite_lo_op_source_effective_for_chapters,
    _rewrite_lo_op_source_effective_for_address_suffixes,
    _rewrite_lo_op_source_expiry,
    _rebind_base_temporal_events_to_scoped_operations,
    _scoped_commencement_group_id,
    _rewrite_temporal_event_expiry_for_addresses,
)

if TYPE_CHECKING:
    from lawvm.finland.metadata import ScopedCommencementOverrides, TemporarySectionExpiryOverride
    from lawvm.finland.statute import ReplayState

RecordProcessFinding = Callable[..., Finding]
ReplayPrint = Callable[[str], None]

FI_KUMOTAAN_NUMERIC_RANGE_SUFFIX_MEMBERSHIP_RULE_ID = (
    "fi.kumotaan.numeric_range_suffix_membership"
)


@dataclass(slots=True)
class ProcessTemporalPostprocessContext:
    amendment_id: str
    parent_id: str
    ctx_id: str
    source_title: str
    johto: str
    source_model: AmendmentSourceModel
    scoped_commencement: "ScopedCommencementOverrides"
    state: "ReplayState"
    replay_mode: str
    amendment_issue_date: dt.date | None
    amendment_effective_date: dt.date | None
    lo_ops_out: list[_LegalOperation] | None
    compiled_ops_out: list[dict[str, object]] | None
    amendment_temporal_events: list[TemporalEvent]
    commencement_expiry_override_notes: list[EffectLifecycleOverride]
    process_findings: list[Finding]
    record_finding: RecordProcessFinding
    replay_print: ReplayPrint
    section_expiry_overrides: "tuple[TemporarySectionExpiryOverride, ...]" = ()
    primary_timeline_ownership: tuple[PrimaryTimelineOwnership, ...] = ()
    amendment_op_id_account: AmendmentOpIdPopulationAccount = (
        AmendmentOpIdPopulationAccount()
    )
    strict_profile: StrictProfile | None = None
    # Historical operation/event streams are already owned by the replay
    # pipeline.  A later amendment that changes an earlier instrument's
    # commencement clause must rewrite those streams at this phase, before
    # timeline products are assembled; the current-amendment list alone cannot
    # reach an earlier source operation.
    replay_history_ops: list[_LegalOperation] | None = None
    replay_history_temporal_events: list[TemporalEvent] | None = None
    source_anchor: SourceAnchor | None = None

    def run(self) -> None:
        self.collect_law_level_text_patches()
        self.apply_commencement_expiry_overrides()
        self.apply_chapter_commencement_overrides()
        self.apply_section_commencement_overrides()
        self.apply_later_effective_group_rewrites()
        self.apply_kumotaan_replay_product_rewrites()
        self.reconcile_temporal_occupancy_observations()

    def reconcile_temporal_occupancy_observations(self) -> None:
        """Add bounded-window evidence after source expiry rewrites are known."""
        self.process_findings.extend(
            _temporal_occupancy_reconciliation_findings(
                self.lo_ops_out,
                self.process_findings,
                amendment_id=self.amendment_id,
            )
        )

    def collect_law_level_text_patches(self) -> None:
        if self.lo_ops_out is None:
            return
        effective_iso = self.amendment_effective_date.isoformat() if self.amendment_effective_date else ""
        patches = _extract_law_level_patch_los(
            self.johto,
            amendment_id=self.amendment_id,
            effective=effective_iso,
            source_anchor=self.source_anchor,
        )
        if not patches:
            return
        self.replay_print(f"  [{self.amendment_id}] {len(patches)} law-level text patch(es) collected")
        self.lo_ops_out.extend(patches)

    def apply_commencement_expiry_overrides(self) -> None:
        # Accepted voimaantulosäännös-only amendments may extend or expire prior
        # ops even when this amendment emitted no section-level replacement ops.
        #
        # Legal-state authority is the typed commencement/expiry surface
        # ``commencement_expiry_override`` (it owns the voimaantulosäännös parse
        # and the foreign-scoped section-expiry decision), never a raw-text
        # substring predicate (AGENTS §1.11/§1.12, leak-ledger rank 15). The
        # former raw-text prefilter on the commencement-clause keyword could not
        # change the result — the typed parser's own ``voimaantulosäänn`` match
        # already implies that keyword, and the foreign-scoped branch is carried
        # by ``section_expiry_overrides`` — so it is dropped and the typed
        # surface is consulted unconditionally.
        accepted = self.source_model.commencement_expiry_override(
            self.amendment_id,
            section_expiry_overrides=self.section_expiry_overrides,
        )
        if accepted is not None:
            target_mid = accepted.target_mid
            labels = accepted.labels
            expiry = accepted.expiry
            fallback_effective = accepted.fallback_effective
            chapter_section_map: dict[str | None, set[str]] | None = (
                {
                    _norm_num_token(accepted.chapter): {
                        _norm_num_token(label) for label in (labels or ())
                    }
                }
                if accepted.chapter and labels
                else None
            )
            if target_mid != self.amendment_id:
                self.commencement_expiry_override_notes.append(
                    EffectLifecycleOverride(
                        source_statute=self.amendment_id,
                        target_statute=target_mid,
                        scope=(
                            _chapter_section_override_scope(chapter_section_map)
                            if chapter_section_map is not None
                            else _section_override_scope(labels)
                        ),
                        expiry=expiry.isoformat(),
                        context="accepted_amendment",
                    )
                )
            touched_addresses: list[LegalAddress] = []
            operation_streams: list[list[_LegalOperation]] = []
            for stream in (self.replay_history_ops, self.lo_ops_out):
                if stream is not None and all(stream is not existing for existing in operation_streams):
                    operation_streams.append(stream)
            rewritten = False
            if target_mid != self.amendment_id:
                for stream in operation_streams:
                    rewritten = (
                        _rewrite_lo_op_source_expiry(
                            stream,
                            target_mid,
                            labels,
                            expiry,
                            parent_statute_id=self.parent_id,
                            replay_mode=self.replay_mode,
                            fallback_effective=fallback_effective,
                            chapter_section_map=chapter_section_map,
                            expiry_convention="inclusive_prose",
                            touched_addresses_out=touched_addresses,
                        )
                        or rewritten
                    )
                event_streams: list[list[TemporalEvent]] = []
                for stream in (
                    self.replay_history_temporal_events,
                    self.amendment_temporal_events,
                ):
                    if stream is not None and all(stream is not existing for existing in event_streams):
                        event_streams.append(stream)
                for stream in event_streams:
                    _rewrite_temporal_event_expiry_for_addresses(
                        stream,
                        self.parent_id,
                        target_mid,
                        tuple(touched_addresses),
                        expiry,
                        replay_mode=self.replay_mode,
                        expiry_convention="inclusive_prose",
                    )
            if rewritten:
                scope = sorted(labels) if labels else ["*"]
                self.replay_print(
                    f"  [{self.amendment_id}] voimaantulo_expiry_override (accepted): "
                    f"{target_mid} {scope} -> {expiry.isoformat()}"
                )

        for override in self.section_expiry_overrides:
            target_mid = override.target_mid
            labels = override.labels
            expiry = override.expiry
            chapter_section_map: dict[str | None, set[str]] | None = (
                {
                    _norm_num_token(override.chapter): {
                        _norm_num_token(label) for label in labels
                    }
                }
                if override.chapter
                else None
            )
            if target_mid == self.amendment_id:
                self.commencement_expiry_override_notes.append(
                    EffectLifecycleOverride(
                        source_statute=self.amendment_id,
                        target_statute=target_mid,
                        scope=(
                            _chapter_section_override_scope(chapter_section_map)
                            if chapter_section_map is not None
                            else _section_override_scope(labels)
                        ),
                        expiry=expiry.isoformat(),
                        context="accepted_section_temporary",
                    )
                )
            touched_addresses = []
            if target_mid == self.amendment_id and _rewrite_lo_op_source_expiry(
                self.lo_ops_out,
                target_mid,
                labels,
                expiry,
                parent_statute_id=self.parent_id,
                replay_mode=self.replay_mode,
                chapter_section_map=chapter_section_map,
                expiry_convention="inclusive_prose",
                touched_addresses_out=touched_addresses,
            ):
                _rewrite_temporal_event_expiry_for_addresses(
                    self.amendment_temporal_events,
                    self.parent_id,
                    self.amendment_id,
                    tuple(touched_addresses),
                    expiry,
                    replay_mode=self.replay_mode,
                    expiry_convention="inclusive_prose",
                )
                scope = sorted(labels) if labels else ["*"]
                self.replay_print(
                    f"  [{self.amendment_id}] temporary_section_expiry_override (accepted): "
                    f"{target_mid} {scope} -> {expiry.isoformat()}"
                )

    def apply_chapter_commencement_overrides(self) -> None:
        if self.scoped_commencement.refusals:
            return
        for index, override in enumerate(self.scoped_commencement.chapters, start=1):
            target_mid = override.target_statute
            chapter_labels = override.chapter_labels
            effective = override.effective_date
            scoped_group_id = (
                f"finland-johto:{self.amendment_id}:chapter_commencement:{index}"
            )
            scoped_addresses = _rewrite_lo_op_source_effective_for_chapters(
                self.lo_ops_out,
                target_mid,
                effective,
                chapter_labels=chapter_labels,
                new_group_id=scoped_group_id,
            )
            compiled_updated = _rewrite_compiled_op_activation_rule_effective_for_chapters(
                self.compiled_ops_out,
                target_mid,
                effective,
                chapter_labels=chapter_labels,
            )
            if scoped_addresses:
                self._append_scoped_commencement(
                    event_group_id=scoped_group_id,
                    exact_addresses=scoped_addresses,
                    effective=effective,
                )
            if scoped_addresses or compiled_updated:
                scope = sorted(chapter_labels)
                self.replay_print(
                    f"  [{self.amendment_id}] chapter_commencement_effective_override "
                    f"(accepted): {target_mid} {scope} -> {effective.isoformat()}"
                )
            if scoped_addresses:
                self.commencement_expiry_override_notes.append(
                    EffectLifecycleOverride(
                        source_statute=self.amendment_id,
                        target_statute=target_mid,
                        scope=EffectLifecycleOverrideScope.exact_addresses(scoped_addresses),
                        effective=effective.isoformat(),
                        context="accepted_chapter_commencement",
                    )
                )

    def apply_section_commencement_overrides(self) -> None:
        readings = self.scoped_commencement
        grouped_addresses: dict[str, dict[LegalAddress, None]] = {}
        if self.lo_ops_out is not None and (readings.sections or readings.exact_addresses):
            for index, operation in enumerate(self.lo_ops_out):
                bound = _bind_scoped_commencement(operation, readings)
                if bound is not operation:
                    self.lo_ops_out[index] = bound
                if bound.group_id:
                    grouped_addresses.setdefault(bound.group_id, {})[bound.target] = None
        for index, section_override in enumerate(readings.sections, start=1):
            target_mid = section_override.target_statute
            effective = section_override.effective_date
            chapter_section_map = section_override.chapter_section_map()
            scoped_group_id = _scoped_commencement_group_id(target_mid, index, "section")
            matched_addresses = grouped_addresses.get(scoped_group_id)
            scoped_addresses = tuple(matched_addresses) if matched_addresses is not None else ()
            compiled_updated = _rewrite_compiled_op_activation_rule_effective(
                self.compiled_ops_out,
                target_mid,
                effective,
                chapter_section_map=chapter_section_map,
            )
            if scoped_addresses:
                self._append_scoped_commencement(
                    event_group_id=scoped_group_id,
                    exact_addresses=scoped_addresses,
                    effective=effective,
                )
            if scoped_addresses or compiled_updated:
                scope = sorted(
                    f"{chap + '/' if chap else ''}{sec}"
                    for chap, sections in chapter_section_map.items()
                    for sec in sections
                )
                self.replay_print(
                    f"  [{self.amendment_id}] section_commencement_effective_override (accepted): "
                    f"{target_mid} {scope} -> {effective.isoformat()}"
                )
                self.commencement_expiry_override_notes.append(
                    EffectLifecycleOverride(
                        source_statute=self.amendment_id,
                        target_statute=target_mid,
                        scope=_chapter_section_override_scope(chapter_section_map),
                        effective=effective.isoformat(),
                        context="accepted_section_commencement",
                    )
                )

        for index, exact_override in enumerate(readings.exact_addresses, start=1):
            target_mid = exact_override.target_statute
            address_suffixes = exact_override.addresses
            effective = exact_override.effective_date
            scoped_group_id = _scoped_commencement_group_id(target_mid, index, "subsection")
            matched_addresses = grouped_addresses.get(scoped_group_id)
            scoped_addresses = tuple(matched_addresses) if matched_addresses is not None else ()
            compiled_updated = _rewrite_compiled_op_activation_rule_effective_for_address_suffixes(
                self.compiled_ops_out,
                target_mid,
                effective,
                address_suffixes=address_suffixes,
            )
            if scoped_addresses:
                self._append_scoped_commencement(
                    event_group_id=scoped_group_id,
                    exact_addresses=scoped_addresses,
                    effective=effective,
                )
            if scoped_addresses or compiled_updated:
                scope = sorted(str(address) for address in scoped_addresses)
                self.replay_print(
                    f"  [{self.amendment_id}] subsection_commencement_effective_override (accepted): "
                    f"{target_mid} {scope} -> {effective.isoformat()}"
                )
                self.commencement_expiry_override_notes.append(
                    EffectLifecycleOverride(
                        source_statute=self.amendment_id,
                        target_statute=target_mid,
                        scope=EffectLifecycleOverrideScope.exact_addresses(scoped_addresses),
                        effective=effective.isoformat(),
                        context="accepted_subsection_commencement",
                    )
                )

        application_override = (
            self.source_model.section_subsection_application_commencement_effective_override(
                self.amendment_id
            )
        )
        if application_override is None:
            return
        target_mid, address_suffixes, effective = application_override
        scoped_group_id = f"finland-johto:{self.amendment_id}:subsection_application_commencement"
        scoped_addresses = _rewrite_lo_op_source_effective_for_address_suffixes(
            self.lo_ops_out,
            target_mid,
            effective,
            address_suffixes=address_suffixes,
            new_group_id=scoped_group_id,
            include_payload_carriers=True,
        )
        compiled_updated = _rewrite_compiled_op_activation_rule_effective_for_address_suffixes(
            self.compiled_ops_out,
            target_mid,
            effective,
            address_suffixes=address_suffixes,
        )
        if scoped_addresses:
            self._append_scoped_commencement(
                event_group_id=scoped_group_id,
                exact_addresses=scoped_addresses,
                effective=effective,
            )
        if scoped_addresses or compiled_updated:
            scope = sorted(str(address) for address in scoped_addresses)
            self.replay_print(
                f"  [{self.amendment_id}] subsection_application_commencement_effective_override "
                f"(accepted): {target_mid} {scope} -> {effective.isoformat()}"
            )
            self.commencement_expiry_override_notes.append(
                EffectLifecycleOverride(
                    source_statute=self.amendment_id,
                    target_statute=target_mid,
                    scope=EffectLifecycleOverrideScope.exact_addresses(scoped_addresses),
                    effective=effective.isoformat(),
                    context="accepted_subsection_application_commencement",
                )
            )

    def apply_later_effective_group_rewrites(self) -> None:
        if self.lo_ops_out is None or self.amendment_effective_date is None:
            return
        later_effective_groups = _rewrite_later_effective_lo_groups(
            self.lo_ops_out,
            target_source_statute=self.amendment_id,
            amendment_effective_date=self.amendment_effective_date,
        )
        for effective_iso, exact_addresses in sorted(later_effective_groups.items()):
            effective_date = dt.date.fromisoformat(effective_iso)
            _rewrite_compiled_op_activation_rule_effective_for_addresses(
                self.compiled_ops_out,
                target_source_statute=self.amendment_id,
                effective_date=effective_date,
                exact_addresses=exact_addresses,
            )
            self._append_scoped_commencement(
                event_group_id=(
                    f"finland-johto:{self.amendment_id}:effective:"
                    f"{effective_iso}"
                ),
                exact_addresses=exact_addresses,
                effective=effective_date,
            )

    def apply_kumotaan_replay_product_rewrites(self) -> None:
        if self.lo_ops_out is None or self.amendment_effective_date is None:
            return
        primary_repeal_targets = tuple(
            ownership.target
            for ownership in self.primary_timeline_ownership
            if ownership.action is OpType.REPEAL
            and ownership.target is not None
        )

        recycle_guard = kumotaan_recycle_guard_result(self.johto)
        kumotaan_labels = list(recycle_guard.filtered_labels)
        kumotaan_chap_map = _extract_kumotaan_chapter_section_map(self.johto)
        kumotaan_numeric_ranges = (
            _extract_kumotaan_numeric_section_ranges(self.johto)
        )
        typed_subsection_targets = (
            _extract_kumotaan_subsection_targets(self.johto)
        )
        typed_item_targets = _extract_kumotaan_item_refs(self.johto)
        descendant_scopes = {
            (
                (
                    normalized_label_key(target.chapter_label)
                    if target.chapter_label is not None
                    else None
                ),
                normalized_label_key(target.section_label),
            )
            for target in (*typed_subsection_targets, *typed_item_targets)
        }
        if descendant_scopes:
            kumotaan_chap_map = {
                chapter: [
                    section
                    for section in sections
                    if (
                        (
                            normalized_label_key(chapter)
                            if chapter is not None
                            else None
                        ),
                        normalized_label_key(section),
                    )
                    not in descendant_scopes
                ]
                for chapter, sections in kumotaan_chap_map.items()
            }
            remaining_whole_labels = {
                normalized_label_key(section)
                for sections in kumotaan_chap_map.values()
                for section in sections
            }
            descendant_labels = {
                section for _chapter, section in descendant_scopes
            }
            kumotaan_labels = [
                label
                for label in kumotaan_labels
                if normalized_label_key(label)
                not in descendant_labels - remaining_whole_labels
            ]
        if recycle_guard.fired:
            self.replay_print(
                f"  [{self.amendment_id}] kumotaan_muutetaan_recycle_guard: "
                f"excluding {list(recycle_guard.recycled_labels)} "
                "(appear in both kumotaan+muutetaan)"
            )
            self.record_finding(
                kind="PARSE.REPEAL_RECYCLE_GUARD",
                message=(
                    "Kumotaan repeal candidates were excluded because the "
                    "same source also replaces those targets."
                ),
                source_statute=self.amendment_id,
                detail=recycle_guard.finding_detail(),
                role="observation",
                blocking=False,
            )

        chap_map_sets: dict[str | None, set[str]] | None = None
        if kumotaan_chap_map and any(k is not None for k in kumotaan_chap_map):
            chap_map_sets = {k: {s.lower() for s in sections} for k, sections in kumotaan_chap_map.items()}

        target_account = _build_kumotaan_target_candidate_account(
            labels=kumotaan_labels,
            chapter_section_map=chap_map_sets,
            state=self.state,
            amendment_id=self.amendment_id,
            default_effective_date=self.amendment_effective_date,
            primary_ownership=self.primary_timeline_ownership,
            amendment_op_id_account=self.amendment_op_id_account,
            numeric_ranges=kumotaan_numeric_ranges,
        )
        for interval in target_account.withheld_numeric_ranges:
            self.record_finding(
                kind="APPLY.UNCOVERED_BODY_RECOVERY_SKIPPED",
                message=(
                    "Kumotaan numeric-range suffix elaboration requires "
                    "an explicit source chapter."
                ),
                source_statute=self.amendment_id,
                detail={
                    "rule_id": (
                        FI_KUMOTAAN_NUMERIC_RANGE_SUFFIX_MEMBERSHIP_RULE_ID
                    ),
                    "message": (
                        "Kumotaan numeric-range suffix elaboration requires "
                        "an explicit source chapter."
                    ),
                    "reason": (
                        "kumotaan_numeric_range_suffix_membership_"
                        "requires_explicit_chapter"
                    ),
                    "chapter": interval.chapter_label,
                    "start_number": interval.start_number,
                    "end_number": interval.end_number,
                    "clause_text": self.johto[:400],
                },
                role="observation",
                blocking=False,
            )
        for candidate in target_account.candidates:
            if (
                candidate.target_status is KumotaanTargetStatus.UNIQUE
                and candidate.scope_confidence
                is KumotaanScopeConfidence.INFERRED_FROM_LIVE_UNIQUE
            ):
                self.record_finding(
                    kind=(
                        "APPLY.KUMOTAAN_LIVE_UNIQUE_SCOPE_STRICT_REJECTED"
                        if self.strict_profile is not None
                        else "APPLY.KUMOTAAN_LIVE_UNIQUE_SCOPE"
                    ),
                    message=(
                        "An unscoped kumotaan section selector resolved "
                        "through one live section-label match."
                    ),
                    source_statute=self.amendment_id,
                    detail={
                        "rule_id": (
                            "fi.kumotaan.scope.inferred_from_live_unique"
                        ),
                        "message": (
                            "An unscoped kumotaan section selector resolved "
                            "through one live section-label match."
                        ),
                        "scope_confidence": (
                            candidate.scope_confidence.value
                        ),
                        "target_section": candidate.label,
                        "candidate_paths": tuple(
                            str(address)
                            for address in candidate.candidate_addresses
                        ),
                    },
                    role=(
                        "obligation"
                        if self.strict_profile is not None
                        else "observation"
                    ),
                    blocking=self.strict_profile is not None,
                )
            if candidate.target_status in {
                KumotaanTargetStatus.UNIQUE,
                KumotaanTargetStatus.OWNED,
            }:
                continue
            identity_unresolved = (
                candidate.target_status
                is KumotaanTargetStatus.OWNERSHIP_IDENTITY_UNRESOLVED
            )
            self.record_finding(
                kind="APPLY.UNCOVERED_BODY_RECOVERY_SKIPPED",
                message=(
                    "Kumotaan section postprocessing withheld an "
                    "unresolved exact target."
                ),
                source_statute=self.amendment_id,
                detail={
                    "message": (
                        "Kumotaan section postprocessing withheld an "
                        "unresolved exact target."
                    ),
                    "reason": (
                        f"kumotaan_target_{candidate.target_status.value}"
                    ),
                    "target_section": candidate.label,
                    "target_chapter": candidate.chapter,
                    "candidate_paths": tuple(
                        str(address)
                        for address in candidate.candidate_addresses
                    ),
                    "owner_op_ids": candidate.owner_op_ids,
                    "identity_reason_codes": (
                        candidate.identity_reason_codes
                    ),
                    "numeric_range_witnesses": tuple(
                        {
                            "chapter": witness.chapter_label,
                            "start_number": witness.start_number,
                            "end_number": witness.end_number,
                        }
                        for witness in candidate.numeric_range_witnesses
                    ),
                    "amendment_op_id_blank_positions": (
                        candidate.amendment_op_id_account.blank_positions
                        if candidate.amendment_op_id_account is not None
                        else ()
                    ),
                    "amendment_op_id_duplicate_ids": (
                        candidate.amendment_op_id_account.duplicate_ids
                        if candidate.amendment_op_id_account is not None
                        else ()
                    ),
                },
                role=(
                    "obligation"
                    if identity_unresolved
                    else "observation"
                ),
                blocking=identity_unresolved,
            )
        accepted_targets = tuple(
            candidate
            for candidate in target_account.accepted
            if not (
                self.strict_profile is not None
                and candidate.scope_confidence
                is KumotaanScopeConfidence.INFERRED_FROM_LIVE_UNIQUE
            )
        )
        accepted_addresses = tuple(
            candidate.accepted_address
            for candidate in accepted_targets
            if candidate.accepted_address is not None
        )
        chap_map_sets = _chapter_section_map_for_addresses(
            accepted_addresses
        )
        kumotaan_labels = list(
            dict.fromkeys(candidate.label for candidate in accepted_targets)
        )
        kumotaan_expiry_groups: dict[
            dt.date, tuple[LegalAddress, ...]
        ] = {}
        for candidate in accepted_targets:
            if (
                candidate.accepted_address is None
                or candidate.effective_date is None
            ):
                raise RuntimeError(
                    "FI_KUMOTAAN_ACCEPTED_TARGET_VALIDATION_LOST"
                )
            kumotaan_expiry_groups.setdefault(
                candidate.effective_date,
                (),
            )
            kumotaan_expiry_groups[candidate.effective_date] += (
                candidate.accepted_address,
            )
        for expiry_date, addresses in sorted(
            kumotaan_expiry_groups.items()
        ):
            scoped_map = _chapter_section_map_for_addresses(addresses)
            labels = [
                label
                for sections in scoped_map.values()
                for label in sections
            ]
            label_set = set(labels)
            if not _rewrite_lo_op_source_expiry(
                self.lo_ops_out,
                self.amendment_id,
                label_set,
                expiry_date,
                parent_statute_id=self.parent_id,
                replay_mode=self.replay_mode,
                chapter_section_map=scoped_map,
                expiry_convention="exclusive_cutoff",
                exact_addresses=addresses,
            ):
                continue
            self.commencement_expiry_override_notes.append(
                EffectLifecycleOverride(
                    source_statute=self.amendment_id,
                    target_statute=self.amendment_id,
                    scope=EffectLifecycleOverrideScope.exact_addresses(
                        addresses,
                    ),
                    expiry=expiry_date.isoformat(),
                    context="repeal_clause",
                )
            )
            scope = sorted(label_set)
            self.replay_print(
                f"  [{self.amendment_id}] kumotaan_section_expiry_override: "
                f"{self.amendment_id} {scope} -> {expiry_date.isoformat()}"
            )
        if kumotaan_labels:
            exact_pure_targets = tuple(
                AuthorizedPureKumotaanSectionTarget(
                    address=candidate.accepted_address,
                    label=candidate.label,
                    effective_date=candidate.effective_date,
                )
                for candidate in accepted_targets
                if candidate.accepted_address is not None
                and candidate.effective_date is not None
            )
            pure_result = _inject_authorized_pure_kumotaan_repeal_ops(
                self.lo_ops_out,
                amendment_id=self.amendment_id,
                source_title=self.source_title,
                amendment_issue_date=self.amendment_issue_date,
                targets=exact_pure_targets,
                source_raw_text=self.johto,
            )
            for skipped in pure_result.skipped_targets:
                self.record_finding(
                    kind="APPLY.UNCOVERED_BODY_RECOVERY_SKIPPED",
                    message=(
                        "Pure kumotaan section injection skipped an "
                        "unresolved target."
                    ),
                    source_statute=self.amendment_id,
                    detail={
                        "message": (
                            "Pure kumotaan section injection skipped an "
                            "unresolved target."
                        ),
                        **skipped.finding_detail(),
                    },
                    role="observation",
                    blocking=False,
                )
            self._emit_pure_kumotaan_injection_findings(
                pure_result.injected,
                target_candidates=accepted_targets,
            )
            pure_count = pure_result.injected_count
            if pure_count:
                self.replay_print(f"  [{self.amendment_id}] pure_kumotaan_repeal_injected: {pure_count} section(s)")

        if typed_subsection_targets:
            pure_subsection_result = _inject_pure_kumotaan_subsection_repeal_ops(
                self.lo_ops_out,
                amendment_id=self.amendment_id,
                source_title=self.source_title,
                kumotaan_subsection_targets=typed_subsection_targets,
                amendment_effective_date=self.amendment_effective_date,
                amendment_issue_date=self.amendment_issue_date,
                state=self.state,
                source_raw_text=self.johto,
                primary_accounted_repeal_targets=primary_repeal_targets,
            )
            for skipped in pure_subsection_result.skipped_targets:
                self.record_finding(
                    kind="APPLY.UNCOVERED_BODY_RECOVERY_SKIPPED",
                    message="Pure kumotaan subsection injection skipped an unresolved target.",
                    source_statute=self.amendment_id,
                    detail={
                        "message": "Pure kumotaan subsection injection skipped an unresolved target.",
                        **skipped.finding_detail(),
                    },
                    role="observation",
                    blocking=False,
                )
            self._emit_pure_kumotaan_injection_findings(pure_subsection_result.injected)
            pure_subsection_count = pure_subsection_result.injected_count
            if pure_subsection_count:
                self.replay_print(
                    f"  [{self.amendment_id}] pure_kumotaan_subsection_repeal_injected: "
                    f"{pure_subsection_count} subsection(s)"
                )

        if typed_item_targets:
            pure_item_result = _inject_pure_kumotaan_item_repeal_ops(
                self.lo_ops_out,
                amendment_id=self.amendment_id,
                source_title=self.source_title,
                kumotaan_item_targets=typed_item_targets,
                amendment_effective_date=self.amendment_effective_date,
                amendment_issue_date=self.amendment_issue_date,
                state=self.state,
                source_raw_text=self.johto,
                primary_accounted_repeal_targets=primary_repeal_targets,
            )
            for skipped in pure_item_result.skipped_targets:
                self.record_finding(
                    kind="APPLY.UNCOVERED_BODY_RECOVERY_SKIPPED",
                    message="Pure kumotaan item injection skipped an unresolved target.",
                    source_statute=self.amendment_id,
                    detail={
                        "message": "Pure kumotaan item injection skipped an unresolved target.",
                        **skipped.finding_detail(),
                    },
                    role="observation",
                    blocking=False,
                )
            self._emit_pure_kumotaan_injection_findings(pure_item_result.injected)
            pure_item_count = pure_item_result.injected_count
            if pure_item_count:
                self.replay_print(
                    f"  [{self.amendment_id}] pure_kumotaan_item_repeal_injected: "
                    f"{pure_item_count} item(s)"
                )

    def _emit_pure_kumotaan_injection_findings(
        self,
        injected: tuple[PureKumotaanInjectedRepeal, ...],
        *,
        target_candidates: tuple[KumotaanTargetCandidate, ...] = (),
    ) -> None:
        """Record one witnessed finding per repeal reconstructed from raw johtolause.

        The repeal op was minted from raw kumotaan source text because the typed
        pipeline produced no op for the target. Each injected op carries a
        witness_rule_id; this surfaces the matching evidence record so the mint
        is never a silent legal-state move. When the exact target came from
        numeric-range membership elaboration, that elaboration rule owns the
        finding and the op's recovery rule remains separately recorded as
        ``operation_witness_rule_id``.
        """
        for record in injected:
            record_chapter = (
                normalized_label_key(record.target_chapter)
                if record.target_chapter
                else None
            )
            range_candidate = next(
                (
                    candidate
                    for candidate in target_candidates
                    if candidate.numeric_range_witnesses
                    and normalized_label_key(candidate.label)
                    == normalized_label_key(record.target_norm)
                    and (
                        normalized_label_key(candidate.chapter)
                        if candidate.chapter
                        else None
                    )
                    == record_chapter
                ),
                None,
            )
            detail = dict(record.finding_detail())
            if range_candidate is not None:
                operation_witness_rule_id = detail["rule_id"]
                detail.update(
                    {
                        "rule_id": (
                            FI_KUMOTAAN_NUMERIC_RANGE_SUFFIX_MEMBERSHIP_RULE_ID
                        ),
                        "operation_witness_rule_id": (
                            operation_witness_rule_id
                        ),
                        "scope_confidence": (
                            range_candidate.scope_confidence.value
                        ),
                        "numeric_range_witnesses": tuple(
                            {
                                "chapter": witness.chapter_label,
                                "start_number": witness.start_number,
                                "end_number": witness.end_number,
                            }
                            for witness in (
                                range_candidate.numeric_range_witnesses
                            )
                        ),
                    }
                )
            self.record_finding(
                kind="PARSE.PURE_REPEAL_CLAUSE_RECONSTRUCTED",
                message=(
                    "Repeal reconstructed from raw kumotaan johtolause; the typed "
                    "pipeline produced no op for this target."
                ),
                source_statute=self.amendment_id,
                detail={
                    "message": (
                        "Repeal reconstructed from raw kumotaan johtolause; the "
                        "typed pipeline produced no op for this target."
                    ),
                    **detail,
                },
                role="observation",
                blocking=False,
            )

    def _append_scoped_commencement(
        self,
        *,
        event_group_id: str,
        exact_addresses: tuple[LegalAddress, ...],
        effective: dt.date,
    ) -> None:
        migrations = _rebind_base_temporal_events_to_scoped_operations(
            self.amendment_temporal_events,
            self.lo_ops_out,
            source_statute=self.amendment_id,
            new_group_id=event_group_id,
            exact_addresses=exact_addresses,
        )
        for migration in migrations:
            self.record_finding(
                kind="TIME.SCOPED_TEMPORAL_EVENT_GROUP_MIGRATION",
                message=(
                    "A frontend temporal event was rebound from its base "
                    "group to the unique operation selected by a typed scoped "
                    "commencement rewrite."
                ),
                source_statute=self.amendment_id,
                detail=migration.finding_detail(),
                role="observation",
                blocking=False,
            )
        self.amendment_temporal_events.append(
            self._commence_event(
                event_group_id=event_group_id,
                exact_addresses=exact_addresses,
                effective=effective,
            )
        )

    def _commence_event(
        self,
        *,
        event_group_id: str,
        exact_addresses: tuple[LegalAddress, ...],
        effective: dt.date,
    ) -> TemporalEvent:
        effective_iso = effective.isoformat()
        return TemporalEvent(
            event_id=f"fi-temporal:{event_group_id}",
            kind="commence",
            scope=TemporalScope(
                target_statute=self.parent_id or self.ctx_id,
                exact_addresses=exact_addresses,
            ),
            effective=effective_iso,
            source=OperationSource(
                statute_id=self.amendment_id,
                title=self.source_title,
                enacted=self.amendment_issue_date.isoformat() if self.amendment_issue_date else "",
                effective=effective_iso,
            ),
            activation_rule=ActivationRule(
                kind="fixed_date",
                effective_date=effective_iso,
            ),
            group_id=event_group_id,
        )


def _section_override_scope(labels: AbstractSet[str] | None) -> EffectLifecycleOverrideScope:
    return EffectLifecycleOverrideScope.sections(sorted(labels or ()))


def _chapter_section_override_scope(
    chapter_section_map: dict[str | None, set[str]]
) -> EffectLifecycleOverrideScope:
    addresses: list[LegalAddress] = []
    for chapter, sections in sorted(
        chapter_section_map.items(), key=lambda item: str(item[0] or "")
    ):
        for section in sorted(sections):
            path: list[tuple[str, str]] = []
            if chapter:
                path.append(("chapter", str(chapter)))
            path.append(("section", str(section)))
            addresses.append(LegalAddress(path=tuple(path)))
    return EffectLifecycleOverrideScope.exact_addresses(addresses)


def _kumotaan_override_scope(
    labels: list[str],
    chapter_section_map: dict[str | None, set[str]] | None,
) -> EffectLifecycleOverrideScope:
    if not chapter_section_map:
        return EffectLifecycleOverrideScope.sections(sorted(set(labels)))

    addresses: list[LegalAddress] = []
    uncovered_labels: list[str] = []
    covered: set[str] = set()
    for chapter, sections in sorted(
        chapter_section_map.items(), key=lambda item: str(item[0] or "")
    ):
        for section in sorted(sections):
            label = str(section)
            covered.add(label.lower())
            if chapter is None:
                uncovered_labels.append(label)
                continue
            path: list[tuple[str, str]] = []
            path.append(("chapter", str(chapter)))
            path.append(("section", label))
            addresses.append(LegalAddress(path=tuple(path)))
    for label in sorted(set(labels)):
        if label.lower() in covered:
            continue
        uncovered_labels.append(str(label))
    return EffectLifecycleOverrideScope.mixed(labels=uncovered_labels, addresses=addresses)


def _section_label(address: LegalAddress) -> str:
    return next((label for kind, label in reversed(address.path) if kind == "section"), "")


def _chapter_label(address: LegalAddress) -> str:
    return next((label for kind, label in reversed(address.path) if kind == "chapter"), "")


def _temporary_occupant_for_prior_history(
    lo_ops: list[_LegalOperation],
    *,
    before_index: int,
    target: LegalAddress,
) -> tuple[str, str] | None:
    for prior in reversed(lo_ops[:before_index]):
        if prior.target is None or prior.source is None:
            continue
        if prior.action not in {StructuralAction.INSERT, StructuralAction.REPLACE}:
            continue
        if prior.target != target:
            continue
        if not prior.source.effective:
            return None
        return prior.source.effective, prior.source.statute_id
    return None


@dataclass(frozen=True, slots=True)
class _OccupancyViolationSeed:
    section_norm: str
    chapter_norm: str
    target_label: str
    target_chapter: str
    ctx_label: str
    legacy_action: str
    op_id: str


def _occupancy_violation_seeds(
    findings: list[Finding],
    *,
    amendment_id: str,
) -> tuple[_OccupancyViolationSeed, ...]:
    seeds: list[_OccupancyViolationSeed] = []
    for finding in findings:
        if finding.kind != "APPLY.OCCUPANCY_POLICY_VIOLATION":
            continue
        if finding.source_statute != amendment_id:
            continue
        detail = finding.detail
        if detail.get("allowed_non_primary"):
            continue
        target_label = str(detail.get("target_label") or "")
        op_id = str(detail.get("op_id") or "")
        if not target_label or not op_id or "target_chapter" not in detail or detail.get("unrepresented_section_scope"):
            continue
        target_chapter = str(detail.get("target_chapter") or "")
        seeds.append(
            _OccupancyViolationSeed(
                section_norm=normalized_label_key(target_label),
                chapter_norm=normalized_label_key(target_chapter),
                target_label=target_label,
                target_chapter=target_chapter,
                ctx_label=str(detail.get("ctx_label") or ""),
                legacy_action=str(detail.get("legacy_action") or ""),
                op_id=op_id,
            )
        )
    return tuple(seeds)


def _matching_occupancy_violation_seed(
    seeds: tuple[_OccupancyViolationSeed, ...],
    *,
    op_id: str,
    target_label: str,
    target_chapter: str,
) -> _OccupancyViolationSeed | None:
    target_norm = normalized_label_key(target_label)
    chapter_norm = normalized_label_key(target_chapter)
    for seed in seeds:
        if seed.op_id != op_id or seed.section_norm != target_norm:
            continue
        if seed.chapter_norm != chapter_norm:
            continue
        return seed
    return None


def _temporal_occupancy_reconciliation_findings(
    lo_ops_out: list[_LegalOperation] | None,
    process_findings: list[Finding],
    *,
    amendment_id: str,
) -> tuple[Finding, ...]:
    """Reconcile early occupancy observations after per-section expiry rewrites.

    Apply-time occupancy runs before Finland commencement/expiry postprocessing
    stamps section-specific temporary windows onto LegalOperation sources. When
    a same-slot insert was recorded as an occupancy concern and the final
    operation stream proves a finite temporary window with a prior occupant,
    emit the same typed temporal-window observation the apply lane would have
    emitted had those bounds already been available.
    """
    if not lo_ops_out:
        return ()
    violation_seeds = _occupancy_violation_seeds(
        process_findings,
        amendment_id=amendment_id,
    )
    if not violation_seeds:
        return ()

    already_recorded: set[tuple[str, str, str, str, str, str]] = set()
    for finding in process_findings:
        if finding.kind != "APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT":
            continue
        detail = finding.detail
        already_recorded.add(
            (
                finding.source_statute,
                str(detail.get("op_id") or ""),
                normalized_label_key(str(detail.get("target_label") or "")),
                normalized_label_key(str(detail.get("target_chapter") or "")),
                str(detail.get("incoming_effective") or ""),
                str(detail.get("incoming_expires") or ""),
            )
        )

    notes: list[Finding] = []
    for index, lo in enumerate(lo_ops_out):
        source = lo.source
        if source is None or source.statute_id != amendment_id:
            continue
        if lo.target is None or lo.target.special is not None:
            continue
        if lo.action not in {StructuralAction.INSERT, StructuralAction.REPLACE}:
            continue
        target_label = _section_label(lo.target)
        target_chapter = _chapter_label(lo.target)
        section_path = (("section", target_label),)
        if target_chapter:
            section_path = (("chapter", target_chapter), *section_path)
        if lo.target != LegalAddress(path=section_path):
            continue
        violation_seed = _matching_occupancy_violation_seed(
            violation_seeds,
            op_id=lo.op_id,
            target_label=target_label,
            target_chapter=target_chapter,
        )
        if violation_seed is None:
            continue
        if not source.effective or not source.expires or source.expires <= source.effective:
            continue
        occupant = _temporary_occupant_for_prior_history(
            lo_ops_out,
            before_index=index,
            target=lo.target,
        )
        if occupant is None:
            continue
        occupant_effective, occupant_statute = occupant
        if not (
            (source.effective < occupant_effective and source.expires <= occupant_effective)
            or source.effective == occupant_effective
        ):
            continue
        key = (
            amendment_id, lo.op_id, violation_seed.section_norm, violation_seed.chapter_norm,
            source.effective, source.expires,
        )
        if key in already_recorded:
            continue
        already_recorded.add(key)
        rule_id = (
            "temporally_bounded_overlay_insert"
            if source.effective == occupant_effective
            else "temporally_disjoint_twin_insert"
        )
        notes.append(
            Finding(
                kind="APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT",
                role="observation",
                stage="process_muutoslaki",
                source_statute=amendment_id,
                detail={
                    "message": (
                        "Post-temporal expiry rewrite proved a bounded same-slot "
                        "temporary window for an earlier occupancy observation."
                    ),
                    "ctx_label": violation_seed.ctx_label,
                    "op_id": violation_seed.op_id,
                    "legacy_action": violation_seed.legacy_action,
                    "target_label": violation_seed.target_label,
                    "target_chapter": violation_seed.target_chapter,
                    "incoming_effective": source.effective,
                    "incoming_expires": source.expires,
                    "occupant_effective": occupant_effective,
                    "occupant_source_statute": occupant_statute,
                    "rule_id": rule_id,
                    "reconciles_finding": "APPLY.OCCUPANCY_POLICY_VIOLATION",
                },
                blocking=False,
            )
        )
    return tuple(notes)


@dataclass(frozen=True, slots=True)
class KumotaanTargetCandidate:
    """One parsed whole-section repeal selector resolved before mutation."""

    chapter: str | None
    label: str
    candidate_addresses: tuple[LegalAddress, ...]
    target_status: KumotaanTargetStatus
    scope_confidence: KumotaanScopeConfidence
    accepted_address: LegalAddress | None = None
    effective_date: dt.date | None = None
    owner_op_ids: tuple[str | None, ...] = ()
    identity_reason_codes: tuple[str, ...] = ()
    amendment_op_id_account: (
        AmendmentOpIdPopulationAccount | None
    ) = None
    numeric_range_witnesses: tuple[NumericSectionInterval, ...] = ()

    def __post_init__(self) -> None:
        if self.numeric_range_witnesses and (
            self.chapter is None
            or self.scope_confidence
            is not KumotaanScopeConfidence.EXPLICIT_SOURCE_WITH_CONTEXT
            or any(
                witness.chapter_label is None
                or normalized_label_key(witness.chapter_label)
                != normalized_label_key(self.chapter)
                for witness in self.numeric_range_witnesses
            )
        ):
            raise ValueError(
                "numeric-range kumotaan target requires exact chapter context"
            )
        if self.target_status is KumotaanTargetStatus.UNIQUE and (
            self.accepted_address is None or self.effective_date is None
        ):
            raise ValueError(
                "unique kumotaan target requires exact address and date"
            )
        if self.target_status is KumotaanTargetStatus.OWNED and (
            self.accepted_address is None
            or not self.owner_op_ids
            or self.identity_reason_codes
            or any(
                not isinstance(op_id, str) or not op_id.strip()
                for op_id in self.owner_op_ids
            )
            or len(set(self.owner_op_ids)) != len(self.owner_op_ids)
        ):
            raise ValueError(
                "owned kumotaan target requires exact, unique owner identity"
            )
        if (
            self.target_status
            is KumotaanTargetStatus.OWNERSHIP_IDENTITY_UNRESOLVED
            and (
                self.accepted_address is None
                or not self.owner_op_ids
                or not self.identity_reason_codes
                or self.amendment_op_id_account is None
            )
        ):
            raise ValueError(
                "unresolved kumotaan ownership requires address, raw owner "
                "identity evidence, and reason codes"
            )


class KumotaanTargetStatus(Enum):
    UNIQUE = "unique"
    AMBIGUOUS = "ambiguous"
    MISSING = "missing"
    OWNED = "owned"
    OWNERSHIP_IDENTITY_UNRESOLVED = (
        "ownership_identity_unresolved"
    )
    TEMPORAL_CONFLICT = "temporal_conflict"


class KumotaanScopeConfidence(Enum):
    EXPLICIT_SOURCE = "explicit_source"
    EXPLICIT_SOURCE_WITH_CONTEXT = "explicit_source_with_context"
    INFERRED_FROM_LIVE_UNIQUE = "inferred_from_live_unique"


@dataclass(frozen=True, slots=True)
class KumotaanTargetCandidateAccount:
    """Total exact-address account consumed by every section postprocess."""

    candidates: tuple[KumotaanTargetCandidate, ...]
    numeric_ranges: tuple[NumericSectionInterval, ...] = ()

    @property
    def accepted(self) -> tuple[KumotaanTargetCandidate, ...]:
        return tuple(
            candidate
            for candidate in self.candidates
            if candidate.target_status is KumotaanTargetStatus.UNIQUE
            and candidate.accepted_address is not None
            and candidate.effective_date is not None
        )

    @property
    def withheld_numeric_ranges(self) -> tuple[NumericSectionInterval, ...]:
        return tuple(
            interval
            for interval in self.numeric_ranges
            if interval.chapter_label is None
        )


def _single_letter_suffix_section_base(label: str) -> int | None:
    """Return the numeric base of a canonical ``N<letter>`` section label."""

    normalized = normalized_label_key(label)
    digit_count = 0
    for character in normalized:
        if not character.isdigit():
            break
        digit_count += 1
    suffix = normalized[digit_count:]
    if (
        digit_count == 0
        or len(suffix) != 1
        or suffix < "a"
        or suffix > "z"
    ):
        return None
    return int(normalized[:digit_count])


def _section_root_address(
    address: LegalAddress,
) -> LegalAddress | None:
    path: list[tuple[str, str]] = []
    for kind, label in address.path:
        if not label:
            continue
        path.append((kind, normalized_label_key(label)))
        if kind == "section":
            return LegalAddress(path=tuple(path))
    return None


def _build_kumotaan_target_candidate_account(
    *,
    labels: list[str],
    chapter_section_map: dict[str | None, set[str]] | None,
    state: "ReplayState",
    amendment_id: str,
    default_effective_date: dt.date,
    primary_ownership: tuple[PrimaryTimelineOwnership, ...],
    amendment_op_id_account: AmendmentOpIdPopulationAccount | None = None,
    numeric_ranges: tuple[NumericSectionInterval, ...] = (),
) -> KumotaanTargetCandidateAccount:
    identity_account = (
        amendment_op_id_account
        if amendment_op_id_account is not None
        else AmendmentOpIdPopulationAccount()
    )
    selectors: list[tuple[str | None, str]] = []
    mapped_labels: set[str] = set()
    exact_selector_keys: set[tuple[str | None, str]] = set()
    if chapter_section_map:
        for chapter, sections in chapter_section_map.items():
            for label in sorted(sections):
                normalized = normalized_label_key(label)
                selectors.append((chapter, normalized))
                mapped_labels.add(normalized)
                exact_selector_keys.add(
                    (
                        normalized_label_key(chapter)
                        if chapter is not None
                        else None,
                        normalized,
                    )
                )
    for label in labels:
        normalized = normalized_label_key(label)
        if normalized not in mapped_labels:
            selectors.append((None, normalized))
            exact_selector_keys.add((None, normalized))

    range_witnesses_by_selector: dict[
        tuple[str | None, str],
        list[NumericSectionInterval],
    ] = {}
    for interval in numeric_ranges:
        if interval.chapter_label is None:
            continue
        chapter_key = normalized_label_key(interval.chapter_label)
        for (kind, label), paths in sorted(
            state.provision_index.items(),
            key=lambda item: item[0],
        ):
            if kind != "section":
                continue
            suffix_base = _single_letter_suffix_section_base(label)
            # In legal label order ``27 < 27a < 28`` while ``39 < 39a``.
            # Therefore a bare inclusive source interval ``27–39`` owns
            # suffixed live labels whose numeric base is in ``[27, 39)``;
            # suffixes of the terminal label lie after the stated endpoint.
            if suffix_base is None or not (
                interval.start_number
                <= suffix_base
                < interval.end_number
            ):
                continue
            if not any(
                state.resolve(path) is not None
                and any(
                    path_kind == "chapter"
                    and normalized_label_key(path_label) == chapter_key
                    for path_kind, path_label in path
                )
                for path in paths
            ):
                continue
            selector_key = (chapter_key, normalized_label_key(label))
            if selector_key in exact_selector_keys:
                continue
            witnesses = range_witnesses_by_selector.setdefault(
                selector_key,
                [],
            )
            if interval not in witnesses:
                witnesses.append(interval)
            if (interval.chapter_label, normalized_label_key(label)) not in (
                selectors
            ):
                selectors.append(
                    (
                        interval.chapter_label,
                        normalized_label_key(label),
                    )
                )

    rows: list[KumotaanTargetCandidate] = []
    seen: set[tuple[str | None, str]] = set()
    for chapter, label in selectors:
        key = (
            normalized_label_key(chapter) if chapter else None,
            label,
        )
        range_witnesses = tuple(
            range_witnesses_by_selector[key] if key in range_witnesses_by_selector else ()
        )
        scope_confidence = (
            KumotaanScopeConfidence.EXPLICIT_SOURCE_WITH_CONTEXT
            if range_witnesses
            else (
                KumotaanScopeConfidence.EXPLICIT_SOURCE
                if chapter is not None
                else KumotaanScopeConfidence.INFERRED_FROM_LIVE_UNIQUE
            )
        )
        if key in seen:
            continue
        seen.add(key)
        live_addresses = tuple(
            dict.fromkeys(
                LegalAddress(
                    path=tuple(
                        (kind, value)
                        for kind, value in path
                        if value
                    )
                )
                for path in section_paths_for_label(
                    state.provision_index,
                    label,
                )
                if state.resolve(path) is not None
                and (
                    chapter is None
                    or any(
                        kind == "chapter"
                        and normalized_label_key(value)
                        == normalized_label_key(chapter)
                        for kind, value in path
                    )
                )
            )
        )
        if len(live_addresses) != 1:
            rows.append(
                KumotaanTargetCandidate(
                    chapter=chapter,
                    label=label,
                    candidate_addresses=live_addresses,
                    scope_confidence=scope_confidence,
                    target_status=(
                        KumotaanTargetStatus.AMBIGUOUS
                        if live_addresses
                        else KumotaanTargetStatus.MISSING
                    ),
                    numeric_range_witnesses=range_witnesses,
                )
            )
            continue
        accepted = live_addresses[0]
        owner_op_ids = tuple(
            owner.op_id
            for owner in primary_ownership
            if owner.action is OpType.REPEAL
            and owner.target is not None
            and _primary_repeal_owns_candidate(
                accepted,
                (owner.target,),
            )
        )
        if owner_op_ids:
            identity_reasons: list[str] = []
            if identity_account.blank_positions:
                identity_reasons.append(
                    "amendment_op_id_population_contains_blank"
                )
            if identity_account.duplicate_ids:
                identity_reasons.append(
                    "amendment_op_id_population_contains_duplicate"
                )
            if any(
                not isinstance(op_id, str) or not op_id.strip()
                for op_id in owner_op_ids
            ):
                identity_reasons.append("owner_op_id_blank")
            nonblank_owner_ids = tuple(
                op_id
                for op_id in owner_op_ids
                if isinstance(op_id, str) and op_id.strip()
            )
            if len(set(nonblank_owner_ids)) != len(
                nonblank_owner_ids
            ):
                identity_reasons.append("owner_op_id_duplicate")
            rows.append(
                KumotaanTargetCandidate(
                    chapter=chapter,
                    label=label,
                    candidate_addresses=live_addresses,
                    scope_confidence=scope_confidence,
                    target_status=(
                        KumotaanTargetStatus
                        .OWNERSHIP_IDENTITY_UNRESOLVED
                        if identity_reasons
                        else KumotaanTargetStatus.OWNED
                    ),
                    accepted_address=accepted,
                    owner_op_ids=owner_op_ids,
                    identity_reason_codes=tuple(identity_reasons),
                    amendment_op_id_account=(
                        identity_account
                        if identity_reasons
                        else None
                    ),
                    numeric_range_witnesses=range_witnesses,
                )
            )
            continue
        rows.append(
            KumotaanTargetCandidate(
                chapter=chapter,
                label=label,
                candidate_addresses=live_addresses,
                scope_confidence=scope_confidence,
                target_status=KumotaanTargetStatus.UNIQUE,
                accepted_address=accepted,
                effective_date=default_effective_date,
                numeric_range_witnesses=range_witnesses,
            )
        )
    return KumotaanTargetCandidateAccount(
        candidates=tuple(rows),
        numeric_ranges=numeric_ranges,
    )


def _chapter_section_map_for_addresses(
    addresses: tuple[LegalAddress, ...],
) -> dict[str | None, set[str]]:
    scoped: dict[str | None, set[str]] = {}
    for address in addresses:
        chapter = next(
            (label for kind, label in address.path if kind == "chapter"),
            None,
        )
        section = next(
            (label for kind, label in address.path if kind == "section"),
            None,
        )
        if section is not None:
            scoped.setdefault(chapter, set()).add(section)
    return scoped
