"""Failed-operation governance for ``process_muutoslaki``.

These checks do not change replay semantics. They move late apply-fold failures
behind stronger same-phase evidence when another surface already owns the
condition, preserving the signal as a non-blocking finding instead of exporting
it as an unresolved failed operation.
"""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Callable

from lawvm.core.compile_result import SourcePathology
from lawvm.core.ir import LegalAddress
from lawvm.core.phase_result import Finding
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.ops import FailedOp
from lawvm.finland.statute import ReplayState


@dataclass(frozen=True, slots=True)
class _SameWaveMigrationGovernedFailure:
    failed: FailedOp
    source_address: LegalAddress
    migrated_address: LegalAddress


@dataclass(frozen=True, slots=True)
class _RestructureDeferredTargetGovernedFailure:
    failed: FailedOp
    deferred_path: tuple[tuple[str, str], ...]


RecordProcessFinding = Callable[..., Finding]


@dataclass(slots=True)
class ProcessFailedOpGovernance:
    amendment_id: str
    failed_ops: list[FailedOp]
    process_findings: list[Finding]
    source_pathologies: list[SourcePathology]
    migration_ledger: MigrationLedger
    migration_ledger_initial_len: int
    record_finding: RecordProcessFinding

    def govern_all(self, output_state: ReplayState) -> None:
        self.govern_by_recodification_source_chain_gap()
        self.govern_by_same_wave_migration(output_state)
        self.govern_by_restructure_deferred_target()

    def govern_by_recodification_source_chain_gap(self) -> None:
        """Move apply failures already owned by recodification source gaps out of failed_ops."""
        if not self.failed_ops:
            return

        governed_targets: set[str] = set()
        governed_parts: set[str] = set()
        governed_chapters: set[str] = set()
        pathology_details: list[dict[str, object]] = [
            dict(pathology.as_detail())
            for pathology in self.source_pathologies
            if pathology.source_statute == self.amendment_id
        ]
        for finding in self.process_findings:
            if finding.kind != "ELAB.SOURCE_PATHOLOGY" or str(finding.source_statute or "") != self.amendment_id:
                continue
            pathology_details.append(dict(finding.detail))
        for detail in pathology_details:
            if detail.get("code") != "RECODIFICATION_SOURCE_CHAIN_GAP":
                continue
            target_label = str(detail.get("target_label") or "").strip()
            if target_label:
                governed_targets.add(target_label)
                normalized_target = _norm_num_token(target_label)
                if normalized_target.endswith("osa"):
                    governed_parts.add(normalized_target.removesuffix("osa"))
                if normalized_target.endswith("luku"):
                    governed_chapters.add(normalized_target.removesuffix("luku"))
        if not governed_targets and not governed_parts and not governed_chapters:
            return

        kept: list[FailedOp] = []
        governed: list[FailedOp] = []
        for failed in self.failed_ops:
            if failed.reason_code != "section_not_found":
                kept.append(failed)
                continue
            target_label = (
                f"{failed.target_chapter} luku {failed.target_section} §".strip()
                if failed.target_chapter
                else f"{failed.target_section} §"
            )
            if target_label in governed_targets:
                governed.append(failed)
            elif failed.target_part and _norm_num_token(failed.target_part) in governed_parts:
                governed.append(failed)
            elif (
                not failed.target_part
                and failed.target_chapter
                and _norm_num_token(failed.target_chapter) in governed_chapters
            ):
                governed.append(failed)
            else:
                kept.append(failed)

        if not governed:
            return
        self.failed_ops[:] = kept
        for failed in governed:
            self.record_finding(
                kind="APPLY.FAILED_OPERATION_GOVERNED_BY_SOURCE_CHAIN_GAP",
                message=(
                    "Apply failure is governed by a recodification source-chain gap "
                    "for the same target."
                ),
                source_statute=self.amendment_id,
                detail={
                    "failed_description": failed.description,
                    "target_unit_kind": failed.target_unit_kind,
                    "target_part": failed.target_part,
                    "target_chapter": failed.target_chapter,
                    "target_section": failed.target_section,
                    "failed_reason_code": failed.reason_code,
                    "source_pathology_code": "RECODIFICATION_SOURCE_CHAIN_GAP",
                },
                role="observation",
                blocking=False,
            )

    def govern_by_same_wave_migration(self, output_state: ReplayState) -> None:
        """Move transient old-frame failures behind exact same-wave lineage evidence."""
        if not self.failed_ops or len(self.migration_ledger) <= self.migration_ledger_initial_len:
            return

        kept: list[FailedOp] = []
        governed: list[_SameWaveMigrationGovernedFailure] = []
        for failed in self.failed_ops:
            if failed.reason_code != "section_not_found" or not failed.target_section:
                kept.append(failed)
                continue
            source_path: list[tuple[str, str]] = []
            if failed.target_part:
                source_path.append(("part", failed.target_part))
            if failed.target_chapter:
                source_path.append(("chapter", failed.target_chapter))
            source_path.append(("section", failed.target_section))
            source_address = LegalAddress(path=tuple(source_path))
            migrated = self.migration_ledger.current_address_with_prefix_migrations(source_address)
            if migrated == source_address:
                kept.append(failed)
                continue
            migrated_labels = {kind: label for kind, label in migrated.path}
            migrated_section = migrated_labels.get("section")
            if not migrated_section:
                kept.append(failed)
                continue
            migrated_path = output_state.find_section_path(
                migrated_section,
                migrated_labels.get("chapter"),
                migrated_labels.get("part"),
            )
            if migrated_path is None:
                kept.append(failed)
                continue
            governed.append(
                _SameWaveMigrationGovernedFailure(
                    failed=failed,
                    source_address=source_address,
                    migrated_address=migrated,
                )
            )

        if not governed:
            return
        self.failed_ops[:] = kept
        for governed_failure in governed:
            failed = governed_failure.failed
            self.record_finding(
                kind="APPLY.FAILED_OPERATION_GOVERNED_BY_SAME_WAVE_MIGRATION",
                message=(
                    "Apply failure is governed by an exact same-wave migration "
                    "from the old target frame to a live final target."
                ),
                source_statute=self.amendment_id,
                detail={
                    "failed_description": failed.description,
                    "target_unit_kind": failed.target_unit_kind,
                    "target_part": failed.target_part,
                    "target_chapter": failed.target_chapter,
                    "target_section": failed.target_section,
                    "failed_reason_code": failed.reason_code,
                    "source_address": str(governed_failure.source_address),
                    "migrated_address": str(governed_failure.migrated_address),
                },
                role="observation",
                blocking=False,
            )

    def govern_by_restructure_deferred_target(self) -> None:
        """Move old-frame misses behind exact deferred-restructure target findings."""
        if not self.failed_ops:
            return

        deferred_targets: set[tuple[tuple[str, str], ...]] = set()
        for finding in self.process_findings:
            if finding.kind != "APPLY.RESTRUCTURE_PLAN_OP_DEFERRED":
                continue
            detail = finding.detail
            if detail.get("reason_code") != "non_executable_deferred_to_leaf_replay":
                continue
            raw_target = str(detail.get("target") or "").strip()
            if not raw_target:
                continue
            target_path: list[tuple[str, str]] = []
            for part in raw_target.split("/"):
                if ":" not in part:
                    continue
                kind, label = part.split(":", 1)
                if kind and label:
                    target_path.append((kind, label))
            if target_path:
                deferred_targets.add(tuple(target_path))

        if not deferred_targets:
            return

        kept: list[FailedOp] = []
        governed: list[_RestructureDeferredTargetGovernedFailure] = []
        for failed in self.failed_ops:
            if failed.reason_code != "section_not_found" or not failed.target_section:
                kept.append(failed)
                continue
            failed_path: list[tuple[str, str]] = []
            if failed.target_part:
                failed_path.append(("part", failed.target_part))
            if failed.target_chapter:
                failed_path.append(("chapter", failed.target_chapter))
            failed_path.append(("section", failed.target_section))
            failed_path_tuple = tuple(failed_path)
            if failed_path_tuple not in deferred_targets:
                kept.append(failed)
                continue
            governed.append(
                _RestructureDeferredTargetGovernedFailure(
                    failed=failed,
                    deferred_path=failed_path_tuple,
                )
            )

        if not governed:
            return
        self.failed_ops[:] = kept
        for governed_failure in governed:
            failed = governed_failure.failed
            self.record_finding(
                kind="APPLY.FAILED_OPERATION_GOVERNED_BY_RESTRUCTURE_DEFERRED_TARGET",
                message=(
                    "Apply failure is governed by an exact restructure-plan deferred target "
                    "for the same old-frame address."
                ),
                source_statute=self.amendment_id,
                detail={
                    "failed_description": failed.description,
                    "target_unit_kind": failed.target_unit_kind,
                    "target_part": failed.target_part,
                    "target_chapter": failed.target_chapter,
                    "target_section": failed.target_section,
                    "failed_reason_code": failed.reason_code,
                    "deferred_target": "/".join(
                        f"{kind}:{label}" for kind, label in governed_failure.deferred_path
                    ),
                    "governance_basis": "exact_restructure_plan_deferred_target",
                },
                role="observation",
                blocking=False,
            )
