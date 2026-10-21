"""Typed state + audit for the Finland resolved-op apply fold.

``apply_ops_to_tree`` folds a list of resolved ops over a ``ReplayState``,
accumulating ops into *groups* (same target) and accounting for each group at
its boundary. The fold's mutable bookkeeping — the current group key, the ops
accumulated so far, and the live path hint — used to live as bare locals
mutated inline.

Reconstruction note (hostile-source / missing-spec compilation): without a source
spec, the apply loop's group-boundary semantics are part of what we must keep
auditable. Consolidating the bookkeeping into one typed object with explicit
transition methods (``advance_to``, ``record_apply_failed``, ``record_applied``)
makes the group lifecycle a named state machine rather than scattered
assignments, and the per-op :class:`ApplyOpAudit` gives the fold a per-decision
trail. The actual tree mutation (``apply_op``) and snapshot emission stay in the
caller — they close over the live ``state`` and many sinks — so this object owns
*only* the group bookkeeping, which is the part that is pure and self-contained.
"""
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, is_dataclass
from enum import Enum
from typing import ClassVar, cast, final

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.observed_write_audit import (
    ObservedCompleteSectionReplaceAuditRefinement,
    ObservedWriteAudit,
)
from lawvm.finland.subsection_context_account import (
    SubsectionReplaceContextAccount,
)
from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    EffectRef,
    EffectRelation,
)
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.provenance import MigrationEvent, OperationSource
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    build_legal_operation_without_scope_confidence,
)
from lawvm.core.operation_calculus import project_operation_identity
from lawvm.core.phase_result import Finding
from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_legal_operation_projection,
)
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.core.timeline_temporal_events import TemporalEventSelectionAccount
from lawvm.finland.ops import (
    OpType,
    ResolvedGroupKeyView,
    ResolvedOp,
    ScopeConfidence,
)
from lawvm.finland.execution_subject_adapter import fi_composite_operation_projection
from lawvm.finland.source_normalize import project_source_semantic_resolved_op
from lawvm.finland.effect_lifecycle_signals import (
    EffectLifecycleOverride,
    EffectRelationSignal,
)
from lawvm.finland.promotion_apply_occurrence import (
    FiExpiredTemporarySectionInsertProof,
    FiLandedPathState,
    FiMutationBoundaryAccount,
)
from lawvm.substrate.canonical_json import canonical_json_bytes

PathHint = tuple[tuple[str, str], ...]

@dataclass(frozen=True, slots=True)
class AmendmentOpIdPopulationAccount:
    """Amendment-wide proof that timeline operation IDs are usable identities."""

    op_ids: tuple[str, ...] = ()
    blank_positions: tuple[int, ...] = ()
    duplicate_ids: tuple[tuple[str, tuple[int, ...]], ...] = ()

    def __post_init__(self) -> None:
        if (
            type(self.op_ids) is not tuple
            or any(type(op_id) is not str for op_id in self.op_ids)
        ):
            raise TypeError(
                "amendment operation-ID account op_ids must be an exact string tuple"
            )
        if (
            type(self.blank_positions) is not tuple
            or any(
                type(position) is not int or position < 0
                for position in self.blank_positions
            )
        ):
            raise TypeError(
                "amendment operation-ID blank positions must be an exact "
                "nonnegative-int tuple"
            )
        if (
            type(self.duplicate_ids) is not tuple
            or any(
                type(row) is not tuple
                or len(row) != 2
                or type(row[0]) is not str
                or type(row[1]) is not tuple
                or any(
                    type(position) is not int or position < 0
                    for position in row[1]
                )
                for row in self.duplicate_ids
            )
        ):
            raise TypeError(
                "amendment operation-ID duplicates must be exact "
                "(string, positions) tuples"
            )
        expected_blank_positions = tuple(
            index
            for index, op_id in enumerate(self.op_ids)
            if not op_id.strip()
        )
        positions_by_id: dict[str, list[int]] = {}
        for index, op_id in enumerate(self.op_ids):
            if op_id.strip():
                positions_by_id.setdefault(op_id, []).append(index)
        expected_duplicate_ids = tuple(
            (op_id, tuple(positions))
            for op_id, positions in sorted(positions_by_id.items())
            if len(positions) > 1
        )
        if self.blank_positions != expected_blank_positions:
            raise ValueError(
                "amendment operation-ID blank-position account is not derived "
                "from op_ids"
            )
        if self.duplicate_ids != expected_duplicate_ids:
            raise ValueError(
                "amendment operation-ID duplicate account is not derived from op_ids"
            )

    @property
    def valid(self) -> bool:
        return not self.blank_positions and not self.duplicate_ids

    @classmethod
    def from_resolved(
        cls,
        resolved: list[ResolvedOp],
    ) -> "AmendmentOpIdPopulationAccount":
        return cls.from_operation_ids(
            tuple(rop.op_id or "" for rop in resolved)
        )

    @classmethod
    def from_operation_ids(
        cls,
        op_ids: tuple[str, ...],
    ) -> "AmendmentOpIdPopulationAccount":
        """Account any complete amendment operation-ID population."""

        blank_positions = tuple(
            index for index, op_id in enumerate(op_ids) if not op_id.strip()
        )
        positions_by_id: dict[str, list[int]] = {}
        for index, op_id in enumerate(op_ids):
            if op_id.strip():
                positions_by_id.setdefault(op_id, []).append(index)
        duplicate_ids = tuple(
            (op_id, tuple(positions))
            for op_id, positions in sorted(positions_by_id.items())
            if len(positions) > 1
        )
        return cls(
            op_ids=op_ids,
            blank_positions=blank_positions,
            duplicate_ids=duplicate_ids,
        )


FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_RULE_ID = (
    "fi.timeline_history.recognizer_effect_coalescence.v1"
)
FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_FINDING_KIND = (
    "TIME.FI_RECOGNIZER_EFFECT_HISTORY_COALESCED"
)
FI_TIMELINE_HISTORY_SNAPSHOT_OWNERSHIP_ASYMMETRY_RULE_ID = (
    "fi.timeline_history.snapshot_ownership_asymmetry_merge.v1"
)
FI_TIMELINE_HISTORY_SNAPSHOT_OWNERSHIP_ASYMMETRY_FINDING_KIND = (
    "TIME.FI_SNAPSHOT_OWNERSHIP_ASYMMETRY_MERGED"
)
FI_TIMELINE_HISTORY_SOURCE_COMPLETE_SCAFFOLD_MERGE_RULE_ID = (
    "fi.timeline_history.source_complete_scaffold_redundancy_merge.v1"
)
FI_TIMELINE_HISTORY_SOURCE_COMPLETE_SCAFFOLD_MERGE_FINDING_KIND = (
    "TIME.FI_SOURCE_COMPLETE_SCAFFOLD_HISTORY_MERGED"
)

_FI_VTS_REPEAL_RECOGNIZER_RULE_ID = "fi.repeal_vts_voimaantulo"
_FI_SECTION_RECOGNIZER_RULE_ID = "fi.section_ref"
_FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID = (
    "fi.recovery.uncovered_kumotaan"
)
_FI_CHAPTER_MERGE_RECOGNIZER_RULE_ID = (
    "section_insert_chapter_merge_absorb"
)
_FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID = (
    "fi.recovery.uncovered_chapter_migrated_section_snapshot"
)
_FI_SOURCE_COMPLETE_OCCUPIED_INSERT_RECOGNIZER_RULE_ID = (
    "fi.timeline.source_complete_chapter_insert_occupied_replacement.v1"
)
_FI_SOURCE_COMPLETE_BASE_MERGE_RECOGNIZER_RULE_ID = (
    "fi.timeline.source_complete_chapter_insert_base_merge.v1"
)
_FI_UNCOVERED_CHAPTER_SCAFFOLD_RECOGNIZER_RULE_ID = (
    "fi.recovery.uncovered_chapter_scaffold"
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandTimelineHistoryMigrationSubject:
    """Exact statute/amendment/target subject authorized by this migration."""

    parent_statute_id: str
    amendment_id: str
    action: StructuralAction
    target: LegalAddress
    retained_recognizer_rule_id: str
    coalesced_recognizer_rule_id: str

    def __post_init__(self) -> None:
        if (
            type(self.parent_statute_id) is not str
            or not self.parent_statute_id
            or type(self.amendment_id) is not str
            or not self.amendment_id
        ):
            raise ValueError(
                "FinlandTimelineHistoryMigrationSubject statute identities "
                "must be non-empty"
            )
        if type(self.action) is not StructuralAction:
            raise TypeError(
                "FinlandTimelineHistoryMigrationSubject.action must be exact"
            )
        if type(self.target) is not LegalAddress:
            raise TypeError(
                "FinlandTimelineHistoryMigrationSubject.target must be exact"
            )
        if (
            type(self.retained_recognizer_rule_id) is not str
            or not self.retained_recognizer_rule_id
            or type(self.coalesced_recognizer_rule_id) is not str
            or not self.coalesced_recognizer_rule_id
            or self.retained_recognizer_rule_id
            == self.coalesced_recognizer_rule_id
        ):
            raise ValueError(
                "FinlandTimelineHistoryMigrationSubject must name two distinct "
                "recognizer rules"
            )


_FI_REPEAL_HISTORY_MIGRATION_SUBJECTS = frozenset(
    {
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1982/710",
            amendment_id="2005/937",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(("chapter", "3"), ("section", section_label))
            ),
            retained_recognizer_rule_id=_FI_VTS_REPEAL_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        )
        for section_label in ("27a", "27b", "27c")
    }
    | {
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1982/710",
            amendment_id="2015/263",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(("chapter", "3"), ("section", "26a"))
            ),
            retained_recognizer_rule_id=_FI_VTS_REPEAL_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        )
    }
    | {
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1959/266",
            amendment_id="1990/697",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("part", "1"),
                    ("chapter", "3"),
                    ("section", "19a"),
                )
            ),
            retained_recognizer_rule_id=_FI_SECTION_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1963/473",
            amendment_id="2002/696",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(("chapter", "3"), ("section", "13a"))
            ),
            retained_recognizer_rule_id=_FI_VTS_REPEAL_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1973/131",
            amendment_id="2010/1053",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(("chapter", "1"), ("section", "2a"))
            ),
            retained_recognizer_rule_id=_FI_VTS_REPEAL_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1973/131",
            amendment_id="2010/1053",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(("chapter", "4"), ("section", "20a"))
            ),
            retained_recognizer_rule_id=_FI_VTS_REPEAL_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1992/1535",
            amendment_id="2024/702",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("part", "3"),
                    ("chapter", "5"),
                    ("section", "105a"),
                )
            ),
            retained_recognizer_rule_id=_FI_SECTION_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1992/1535",
            amendment_id="2025/377",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("part", "2"),
                    ("chapter", "3"),
                    ("section", "54d"),
                )
            ),
            retained_recognizer_rule_id=_FI_SECTION_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1993/1501",
            amendment_id="2009/886",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("part", "1"),
                    ("chapter", "5"),
                    ("section", "68a"),
                )
            ),
            retained_recognizer_rule_id=_FI_SECTION_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1993/1501",
            amendment_id="2016/773",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("part", "2"),
                    ("chapter", "15"),
                    ("section", "156j"),
                )
            ),
            retained_recognizer_rule_id=_FI_SECTION_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1995/1558",
            amendment_id="1999/1346",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(("chapter", "11"), ("section", "93a"))
            ),
            retained_recognizer_rule_id=_FI_VTS_REPEAL_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1995/398",
            amendment_id="2008/525",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("part", "3"),
                    ("chapter", "4"),
                    ("section", "20a"),
                )
            ),
            retained_recognizer_rule_id=_FI_SECTION_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1996/247",
            amendment_id="2010/238",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(("chapter", "2"), ("section", "26a"))
            ),
            retained_recognizer_rule_id=_FI_VTS_REPEAL_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="2000/812",
            amendment_id="2023/739",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(("chapter", "5"), ("section", "24a"))
            ),
            retained_recognizer_rule_id=_FI_VTS_REPEAL_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="2013/588",
            amendment_id="2025/133",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("part", "2"),
                    ("chapter", "4"),
                    ("section", "29a"),
                )
            ),
            retained_recognizer_rule_id=_FI_SECTION_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="2014/917",
            amendment_id="2025/126",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("part", "9"),
                    ("chapter", "29"),
                    ("section", "247a"),
                )
            ),
            retained_recognizer_rule_id=_FI_SECTION_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="2015/410",
            amendment_id="2021/419",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("part", "6"),
                    ("chapter", "14"),
                    ("section", "121a"),
                )
            ),
            retained_recognizer_rule_id=_FI_SECTION_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        ),
    }
    | {
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1990/1116",
            amendment_id="2023/741",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(("chapter", "5"), ("section", section_label))
            ),
            retained_recognizer_rule_id=_FI_VTS_REPEAL_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        )
        for section_label in ("33a", "33b", "33c")
    }
    | {
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1993/1501",
            amendment_id="2016/773",
            action=StructuralAction.REPEAL,
            target=LegalAddress(
                path=(
                    ("part", "2"),
                    ("chapter", "17"),
                    ("section", section_label),
                )
            ),
            retained_recognizer_rule_id=_FI_SECTION_RECOGNIZER_RULE_ID,
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ),
        )
        for section_label in ("162a", "162b", "162c", "162d", "162e")
    }
)
_FI_SNAPSHOT_HISTORY_MIGRATION_SUBJECTS = frozenset(
    {
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="2009/617",
            amendment_id="2016/533",
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("chapter", "4a"), ("section", section_label))
            ),
            retained_recognizer_rule_id=(
                _FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID
            ),
            coalesced_recognizer_rule_id=(
                _FI_CHAPTER_MERGE_RECOGNIZER_RULE_ID
            ),
        )
        for section_label in ("39", "40", "41")
    }
    | {
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1868/31-000",
            amendment_id="1991/759",
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("chapter", "4"), ("section", "46"))
            ),
            retained_recognizer_rule_id=(
                _FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID
            ),
            coalesced_recognizer_rule_id=_FI_SECTION_RECOGNIZER_RULE_ID,
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="2007/556",
            amendment_id="2019/868",
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("chapter", "4a"), ("section", "20"))
            ),
            retained_recognizer_rule_id=(
                _FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID
            ),
            coalesced_recognizer_rule_id=(
                _FI_CHAPTER_MERGE_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="2014/1174",
            amendment_id="2015/539",
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("chapter", "2a"), ("section", "10"))
            ),
            retained_recognizer_rule_id=(
                _FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID
            ),
            coalesced_recognizer_rule_id=(
                _FI_CHAPTER_MERGE_RECOGNIZER_RULE_ID
            ),
        ),
    }
    | {
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1996/247",
            amendment_id="2013/584",
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("chapter", "2a"), ("section", section_label))
            ),
            retained_recognizer_rule_id=(
                _FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID
            ),
            coalesced_recognizer_rule_id=(
                _FI_CHAPTER_MERGE_RECOGNIZER_RULE_ID
            ),
        )
        for section_label in ("32", "33")
    }
    | {
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="2011/304",
            amendment_id="2015/1394",
            action=StructuralAction.REPLACE,
            target=LegalAddress(
                path=(("chapter", "5a"), ("section", section_label))
            ),
            retained_recognizer_rule_id=(
                _FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID
            ),
            coalesced_recognizer_rule_id=(
                _FI_CHAPTER_MERGE_RECOGNIZER_RULE_ID
            ),
        )
        for section_label in ("37", "38")
    }
)
_FI_SOURCE_COMPLETE_SCAFFOLD_HISTORY_MIGRATION_SUBJECTS = frozenset(
    {
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1965/219",
            amendment_id="1992/321",
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "3a"),)),
            retained_recognizer_rule_id=(
                _FI_SOURCE_COMPLETE_OCCUPIED_INSERT_RECOGNIZER_RULE_ID
            ),
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_CHAPTER_SCAFFOLD_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="1992/1257",
            amendment_id="1997/670",
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "4a"),)),
            retained_recognizer_rule_id=(
                _FI_SOURCE_COMPLETE_OCCUPIED_INSERT_RECOGNIZER_RULE_ID
            ),
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_CHAPTER_SCAFFOLD_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="2007/159",
            amendment_id="2014/250",
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "5c"),)),
            retained_recognizer_rule_id=(
                _FI_SOURCE_COMPLETE_OCCUPIED_INSERT_RECOGNIZER_RULE_ID
            ),
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_CHAPTER_SCAFFOLD_RECOGNIZER_RULE_ID
            ),
        ),
        FinlandTimelineHistoryMigrationSubject(
            parent_statute_id="2013/588",
            amendment_id="2019/108",
            action=StructuralAction.INSERT,
            target=LegalAddress(
                path=(("part", "4"), ("chapter", "11a"))
            ),
            retained_recognizer_rule_id=(
                _FI_SOURCE_COMPLETE_BASE_MERGE_RECOGNIZER_RULE_ID
            ),
            coalesced_recognizer_rule_id=(
                _FI_UNCOVERED_CHAPTER_SCAFFOLD_RECOGNIZER_RULE_ID
            ),
        ),
    }
)

FI_TIMELINE_HISTORY_MIGRATION_MANIFEST_ROOT = (
    "sha256:6679b3fa5450de78b0f8fac61559062ac47398ce17c926189a80030380eb9f38"
)


def _timeline_history_migration_subject_projection(
    subject: FinlandTimelineHistoryMigrationSubject,
) -> dict[str, JsonValue]:
    target = subject.target
    return {
        "parent_statute_id": subject.parent_statute_id,
        "amendment_id": subject.amendment_id,
        "action": subject.action.value,
        "target": {
            "path": [[kind, label] for kind, label in target.path],
            "special": target.special.value if target.special is not None else None,
            "ordinals": [[index, ordinal] for index, ordinal in target.ordinals],
            "root": target.root,
        },
        "retained_recognizer_rule_id": subject.retained_recognizer_rule_id,
        "coalesced_recognizer_rule_id": subject.coalesced_recognizer_rule_id,
    }


def _sorted_timeline_history_migration_subjects(
    subjects: frozenset[FinlandTimelineHistoryMigrationSubject],
) -> list[dict[str, JsonValue]]:
    return sorted(
        (
            _timeline_history_migration_subject_projection(subject)
            for subject in subjects
        ),
        key=canonical_json_bytes,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandTimelineHistoryMigrationManifest:
    """Closed, content-hash-pinned owner of all 41 admitted subjects."""

    repeal_subjects: frozenset[FinlandTimelineHistoryMigrationSubject]
    snapshot_subjects: frozenset[FinlandTimelineHistoryMigrationSubject]
    source_complete_scaffold_subjects: frozenset[
        FinlandTimelineHistoryMigrationSubject
    ]
    manifest_root: str = field(init=False)

    def __post_init__(self) -> None:
        for name, subjects, expected_count in (
            ("repeal_subjects", self.repeal_subjects, 27),
            ("snapshot_subjects", self.snapshot_subjects, 10),
            (
                "source_complete_scaffold_subjects",
                self.source_complete_scaffold_subjects,
                4,
            ),
        ):
            if type(subjects) is not frozenset or any(
                type(subject) is not FinlandTimelineHistoryMigrationSubject
                for subject in subjects
            ):
                raise TypeError(f"{name} must contain exact migration subjects")
            if len(subjects) != expected_count:
                raise ValueError(
                    f"{name} must contain exactly {expected_count} subjects"
                )
        populations = (
            self.repeal_subjects,
            self.snapshot_subjects,
            self.source_complete_scaffold_subjects,
        )
        if len(frozenset().union(*populations)) != sum(
            len(population) for population in populations
        ):
            raise ValueError("history migration manifest families must be disjoint")
        manifest_root = project_finland_timeline_history_migration_manifest_root(
            self
        )
        if manifest_root != FI_TIMELINE_HISTORY_MIGRATION_MANIFEST_ROOT:
            raise ValueError(
                "Finland timeline history migration manifest content hash changed"
            )
        object.__setattr__(self, "manifest_root", manifest_root)

    @property
    def subject_count(self) -> int:
        return (
            len(self.repeal_subjects)
            + len(self.snapshot_subjects)
            + len(self.source_complete_scaffold_subjects)
        )


def project_finland_timeline_history_migration_manifest_root(
    manifest: FinlandTimelineHistoryMigrationManifest,
) -> str:
    if type(manifest) is not FinlandTimelineHistoryMigrationManifest:
        raise TypeError("manifest must be exact")
    from lawvm.substrate.canonical_json import semantic_hash

    return semantic_hash(
        {
            "schema": "lawvm.fi.timeline_history_migration_manifest.v1",
            "repeal": _sorted_timeline_history_migration_subjects(
                manifest.repeal_subjects
            ),
            "snapshot": _sorted_timeline_history_migration_subjects(
                manifest.snapshot_subjects
            ),
            "source_complete_scaffold": (
                _sorted_timeline_history_migration_subjects(
                    manifest.source_complete_scaffold_subjects
                )
            ),
        }
    )


def _build_closed_timeline_history_migration_owner() -> tuple[
    Callable[[], FinlandTimelineHistoryMigrationManifest],
    Callable[[FinlandTimelineHistoryMigrationSubject], bool],
    Callable[[FinlandTimelineHistoryMigrationSubject], bool],
    Callable[[FinlandTimelineHistoryMigrationSubject], bool],
]:
    # Copy the literal populations into a function-local owner.  The three
    # compatibility globals remain inspectable, but rebinding any of them
    # cannot change these captured populations or any validator below.
    manifest = FinlandTimelineHistoryMigrationManifest(
        repeal_subjects=frozenset(_FI_REPEAL_HISTORY_MIGRATION_SUBJECTS),
        snapshot_subjects=frozenset(_FI_SNAPSHOT_HISTORY_MIGRATION_SUBJECTS),
        source_complete_scaffold_subjects=frozenset(
            _FI_SOURCE_COMPLETE_SCAFFOLD_HISTORY_MIGRATION_SUBJECTS
        ),
    )

    def owner() -> FinlandTimelineHistoryMigrationManifest:
        return manifest

    def admits_repeal(subject: FinlandTimelineHistoryMigrationSubject) -> bool:
        return subject in manifest.repeal_subjects

    def admits_snapshot(subject: FinlandTimelineHistoryMigrationSubject) -> bool:
        return subject in manifest.snapshot_subjects

    def admits_source_complete_scaffold(
        subject: FinlandTimelineHistoryMigrationSubject,
    ) -> bool:
        return subject in manifest.source_complete_scaffold_subjects

    return owner, admits_repeal, admits_snapshot, admits_source_complete_scaffold


(
    finland_timeline_history_migration_manifest,
    _closed_manifest_admits_repeal,
    _closed_manifest_admits_snapshot,
    _closed_manifest_admits_source_complete_scaffold,
) = _build_closed_timeline_history_migration_owner()


def _timeline_history_operation_without_recognizer_evidence(
    operation: LegalOperation,
    *,
    normalize_snapshot_ownership: bool,
) -> LegalOperation:
    """Project the exact non-compatibility operation fields for comparison."""

    return LegalOperation(
        op_id="fi-timeline-history-compatibility-row",
        sequence=0,
        action=operation.action,
        target=operation.target,
        payload=operation.payload,
        anchor=operation.anchor,
        destination=operation.destination,
        source=operation.source,
        applicability=operation.applicability,
        provenance_tags=(),
        text_patch=operation.text_patch,
        group_id=operation.group_id,
        witness_rule_id=None,
        parse_witness=None,
        scope_confidence=None,
        move_destination=operation.move_destination,
        raw_text="",
        execution_authorization=operation.execution_authorization,
        target_version_dependency=operation.target_version_dependency,
        producer_occurrence_derivation=(
            operation.producer_occurrence_derivation
        ),
        text_split=operation.text_split,
        parameter_update=operation.parameter_update,
        insert_order=operation.insert_order,
        range_migration=operation.range_migration,
        snapshot_ownership=(
            "unresolved"
            if normalize_snapshot_ownership
            else operation.snapshot_ownership
        ),
    )


def _timeline_history_operations_differ_only_as_declared(
    left: LegalOperation,
    right: LegalOperation,
    *,
    normalize_snapshot_ownership: bool,
) -> bool:
    """Check the closed field comparison behind either authorized merge."""

    return (
        _timeline_history_operation_without_recognizer_evidence(
            left,
            normalize_snapshot_ownership=normalize_snapshot_ownership,
        )
        == _timeline_history_operation_without_recognizer_evidence(
            right,
            normalize_snapshot_ownership=normalize_snapshot_ownership,
        )
        and left.producer_occurrence_derivation
        == right.producer_occurrence_derivation
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandTimelineHistoryEmission:
    """One exact compatibility-history emission and its intrinsic effect."""

    operation: LegalOperation
    effect_id: str
    recognizer_rule_id: str

    def __post_init__(self) -> None:
        if type(self.operation) is not LegalOperation:
            raise TypeError(
                "FinlandTimelineHistoryEmission.operation must be exactly "
                "LegalOperation"
            )
        if (
            type(self.effect_id) is not str
            or not self.effect_id
            or self.effect_id
            != project_operation_identity(self.operation).effect_id
        ):
            raise ValueError(
                "FinlandTimelineHistoryEmission.effect_id must be the exact "
                "projected effect identity"
            )
        if (
            type(self.recognizer_rule_id) is not str
            or not self.recognizer_rule_id
            or self.recognizer_rule_id != self.operation.witness_rule_id
        ):
            raise ValueError(
                "FinlandTimelineHistoryEmission.recognizer_rule_id must be the "
                "operation's exact witness rule"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandTimelineHistoryEffectFact:
    """Intrinsic effect plus the retained snapshot-ownership semantics."""

    effect_id: str
    action: StructuralAction
    target: LegalAddress
    retained_snapshot_ownership: str

    def __post_init__(self) -> None:
        if type(self.effect_id) is not str or not self.effect_id:
            raise ValueError(
                "FinlandTimelineHistoryEffectFact.effect_id must be non-empty"
            )
        if type(self.action) is not StructuralAction:
            raise TypeError(
                "FinlandTimelineHistoryEffectFact.action must be exactly "
                "StructuralAction"
            )
        if type(self.target) is not LegalAddress:
            raise TypeError(
                "FinlandTimelineHistoryEffectFact.target must be exactly "
                "LegalAddress"
            )
        if self.retained_snapshot_ownership not in {
            "unresolved",
            "complete_subtree",
            "sparse_overlay",
        }:
            raise ValueError(
                "FinlandTimelineHistoryEffectFact retained snapshot ownership "
                "is not named"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandTimelineHistoryRecognizerCoalescenceAccount:
    """Conserve two exact repeal emissions merged into one intrinsic row."""

    subject: FinlandTimelineHistoryMigrationSubject
    fact: FinlandTimelineHistoryEffectFact
    retained_emission: FinlandTimelineHistoryEmission
    coalesced_emissions: tuple[FinlandTimelineHistoryEmission, ...]

    rule_id: ClassVar[str] = (
        FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_RULE_ID
    )
    rule_family: ClassVar[str] = "ontology_normalization"
    reason_code: ClassVar[str] = (
        "same_effect_emitted_by_admitted_repeal_recognizer_pair"
    )
    strict_mode_disposition: ClassVar[str] = (
        "accepted_adjudicated_exact_equivalence_with_complete_account"
    )

    def __post_init__(
        self,
        _admits_subject: Callable[
            [FinlandTimelineHistoryMigrationSubject], bool
        ] = _closed_manifest_admits_repeal,
    ) -> None:
        if (
            type(self.subject) is not FinlandTimelineHistoryMigrationSubject
            or not _admits_subject(self.subject)
        ):
            raise ValueError(
                "FinlandTimelineHistoryRecognizerCoalescenceAccount subject "
                "is not an exactly migrated repeal fact"
            )
        if type(self.fact) is not FinlandTimelineHistoryEffectFact:
            raise TypeError(
                "FinlandTimelineHistoryRecognizerCoalescenceAccount.fact must "
                "be exact"
            )
        if type(self.retained_emission) is not FinlandTimelineHistoryEmission:
            raise TypeError(
                "FinlandTimelineHistoryRecognizerCoalescenceAccount retained "
                "emission must be exact"
            )
        if (
            type(self.coalesced_emissions) is not tuple
            or len(self.coalesced_emissions) != 1
            or type(self.coalesced_emissions[0])
            is not FinlandTimelineHistoryEmission
        ):
            raise TypeError(
                "FinlandTimelineHistoryRecognizerCoalescenceAccount must "
                "conserve exactly one coalesced emission"
        )
        emissions = (self.retained_emission, *self.coalesced_emissions)
        coalesced = self.coalesced_emissions[0]
        recognizer_pair = (
            self.retained_emission.recognizer_rule_id,
            coalesced.recognizer_rule_id,
        )
        if (
            recognizer_pair
            not in {
                (
                    _FI_VTS_REPEAL_RECOGNIZER_RULE_ID,
                    _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID,
                ),
                (
                    _FI_SECTION_RECOGNIZER_RULE_ID,
                    _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID,
                ),
            }
            or recognizer_pair
            != (
                self.subject.retained_recognizer_rule_id,
                self.subject.coalesced_recognizer_rule_id,
            )
            or any(
                emission.effect_id != self.fact.effect_id
                or emission.operation.action is not StructuralAction.REPEAL
                or emission.operation.target != self.fact.target
                or emission.operation.source is None
                or emission.operation.source.statute_id
                != self.subject.amendment_id
                or emission.operation.snapshot_ownership
                != self.fact.retained_snapshot_ownership
                for emission in emissions
            )
            or self.fact.action is not self.subject.action
            or self.fact.target != self.subject.target
            or not _timeline_history_operations_differ_only_as_declared(
                emissions[0].operation,
                emissions[1].operation,
                normalize_snapshot_ownership=False,
            )
        ):
            raise ValueError(
                "FinlandTimelineHistoryRecognizerCoalescenceAccount does not "
                "prove an exact admitted recognizer/uncovered repeal pair"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandTimelineHistorySnapshotOwnershipMergeAccount:
    """Conserve one unresolved row behind complete-subtree semantics."""

    subject: FinlandTimelineHistoryMigrationSubject
    fact: FinlandTimelineHistoryEffectFact
    retained_emission: FinlandTimelineHistoryEmission
    coalesced_emissions: tuple[FinlandTimelineHistoryEmission, ...]
    ownership_asymmetry: tuple[str, str]

    rule_id: ClassVar[str] = (
        FI_TIMELINE_HISTORY_SNAPSHOT_OWNERSHIP_ASYMMETRY_RULE_ID
    )
    rule_family: ClassVar[str] = "ontology_normalization"
    reason_code: ClassVar[str] = (
        "same_effect_unresolved_vs_complete_subtree_snapshot_ownership"
    )
    strict_mode_disposition: ClassVar[str] = (
        "accepted_adjudicated_complete_subtree_precedence_with_complete_account"
    )

    def __post_init__(
        self,
        _admits_subject: Callable[
            [FinlandTimelineHistoryMigrationSubject], bool
        ] = _closed_manifest_admits_snapshot,
    ) -> None:
        if (
            type(self.subject) is not FinlandTimelineHistoryMigrationSubject
            or not _admits_subject(self.subject)
        ):
            raise ValueError(
                "FinlandTimelineHistorySnapshotOwnershipMergeAccount subject "
                "is not an exactly migrated snapshot fact"
            )
        if type(self.fact) is not FinlandTimelineHistoryEffectFact:
            raise TypeError(
                "FinlandTimelineHistorySnapshotOwnershipMergeAccount.fact "
                "must be exact"
            )
        if type(self.retained_emission) is not FinlandTimelineHistoryEmission:
            raise TypeError(
                "FinlandTimelineHistorySnapshotOwnershipMergeAccount retained "
                "emission must be exact"
            )
        if (
            type(self.coalesced_emissions) is not tuple
            or len(self.coalesced_emissions) != 1
            or type(self.coalesced_emissions[0])
            is not FinlandTimelineHistoryEmission
        ):
            raise TypeError(
                "FinlandTimelineHistorySnapshotOwnershipMergeAccount must "
                "conserve exactly one coalesced emission"
            )
        if self.ownership_asymmetry != (
            "unresolved",
            "complete_subtree",
        ):
            raise ValueError(
                "FinlandTimelineHistorySnapshotOwnershipMergeAccount must name "
                "the unresolved-to-complete_subtree asymmetry"
            )
        unresolved = self.coalesced_emissions[0]
        emissions = (self.retained_emission, unresolved)
        recognizer_pair = (
            self.retained_emission.recognizer_rule_id,
            unresolved.recognizer_rule_id,
        )
        if (
            recognizer_pair
            not in {
                (
                    _FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID,
                    _FI_CHAPTER_MERGE_RECOGNIZER_RULE_ID,
                ),
                (
                    _FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID,
                    _FI_SECTION_RECOGNIZER_RULE_ID,
                ),
            }
            or recognizer_pair
            != (
                self.subject.retained_recognizer_rule_id,
                self.subject.coalesced_recognizer_rule_id,
            )
            or self.retained_emission.operation.snapshot_ownership
            != "complete_subtree"
            or unresolved.operation.snapshot_ownership != "unresolved"
            or self.fact.retained_snapshot_ownership != "complete_subtree"
            or any(
                emission.effect_id != self.fact.effect_id
                or emission.operation.action is not StructuralAction.REPLACE
                or emission.operation.target != self.fact.target
                or emission.operation.source is None
                or emission.operation.source.statute_id
                != self.subject.amendment_id
                for emission in emissions
            )
            or self.fact.action is not self.subject.action
            or self.fact.target != self.subject.target
            or not _timeline_history_operations_differ_only_as_declared(
                emissions[0].operation,
                emissions[1].operation,
                normalize_snapshot_ownership=True,
            )
        ):
            raise ValueError(
                "FinlandTimelineHistorySnapshotOwnershipMergeAccount does not "
                "prove the exact asymmetric snapshot pair"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandTimelineHistorySourceCompleteScaffoldMergeAccount:
    """Conserve a redundant scaffold behind its source-complete insert row."""

    subject: FinlandTimelineHistoryMigrationSubject
    fact: FinlandTimelineHistoryEffectFact
    retained_emission: FinlandTimelineHistoryEmission
    coalesced_emissions: tuple[FinlandTimelineHistoryEmission, ...]
    ownership_relation: tuple[str, str]

    rule_id: ClassVar[str] = (
        FI_TIMELINE_HISTORY_SOURCE_COMPLETE_SCAFFOLD_MERGE_RULE_ID
    )
    rule_family: ClassVar[str] = "ontology_normalization"
    reason_code: ClassVar[str] = (
        "same_effect_source_complete_insert_supersedes_redundant_scaffold"
    )
    strict_mode_disposition: ClassVar[str] = (
        "accepted_adjudicated_source_complete_precedence_with_complete_account"
    )

    def __post_init__(
        self,
        _admits_subject: Callable[
            [FinlandTimelineHistoryMigrationSubject], bool
        ] = _closed_manifest_admits_source_complete_scaffold,
    ) -> None:
        if (
            type(self.subject) is not FinlandTimelineHistoryMigrationSubject
            or not _admits_subject(self.subject)
        ):
            raise ValueError(
                "FinlandTimelineHistorySourceCompleteScaffoldMergeAccount "
                "subject is not an exactly migrated insert/scaffold fact"
            )
        if type(self.fact) is not FinlandTimelineHistoryEffectFact:
            raise TypeError(
                "FinlandTimelineHistorySourceCompleteScaffoldMergeAccount.fact "
                "must be exact"
            )
        if type(self.retained_emission) is not FinlandTimelineHistoryEmission:
            raise TypeError(
                "FinlandTimelineHistorySourceCompleteScaffoldMergeAccount "
                "retained emission must be exact"
            )
        if (
            type(self.coalesced_emissions) is not tuple
            or len(self.coalesced_emissions) != 1
            or type(self.coalesced_emissions[0])
            is not FinlandTimelineHistoryEmission
        ):
            raise TypeError(
                "FinlandTimelineHistorySourceCompleteScaffoldMergeAccount must "
                "conserve exactly one coalesced emission"
            )
        scaffold = self.coalesced_emissions[0]
        emissions = (self.retained_emission, scaffold)
        recognizer_pair = (
            self.retained_emission.recognizer_rule_id,
            scaffold.recognizer_rule_id,
        )
        expected_ownership_relation = (
            scaffold.operation.snapshot_ownership,
            self.retained_emission.operation.snapshot_ownership,
        )
        normalize_snapshot_ownership = (
            self.retained_emission.recognizer_rule_id
            == _FI_SOURCE_COMPLETE_BASE_MERGE_RECOGNIZER_RULE_ID
        )
        if (
            recognizer_pair
            not in {
                (
                    _FI_SOURCE_COMPLETE_OCCUPIED_INSERT_RECOGNIZER_RULE_ID,
                    _FI_UNCOVERED_CHAPTER_SCAFFOLD_RECOGNIZER_RULE_ID,
                ),
                (
                    _FI_SOURCE_COMPLETE_BASE_MERGE_RECOGNIZER_RULE_ID,
                    _FI_UNCOVERED_CHAPTER_SCAFFOLD_RECOGNIZER_RULE_ID,
                ),
            }
            or recognizer_pair
            != (
                self.subject.retained_recognizer_rule_id,
                self.subject.coalesced_recognizer_rule_id,
            )
            or self.ownership_relation != expected_ownership_relation
            or scaffold.operation.snapshot_ownership != "unresolved"
            or (
                normalize_snapshot_ownership
                and self.retained_emission.operation.snapshot_ownership
                != "complete_subtree"
            )
            or (
                not normalize_snapshot_ownership
                and self.retained_emission.operation.snapshot_ownership
                != "unresolved"
            )
            or self.fact.retained_snapshot_ownership
            != self.retained_emission.operation.snapshot_ownership
            or any(
                emission.effect_id != self.fact.effect_id
                or emission.operation.action is not StructuralAction.INSERT
                or emission.operation.target != self.fact.target
                or emission.operation.source is None
                or emission.operation.source.statute_id
                != self.subject.amendment_id
                for emission in emissions
            )
            or self.fact.action is not self.subject.action
            or self.fact.target != self.subject.target
            or not _timeline_history_operations_differ_only_as_declared(
                emissions[0].operation,
                emissions[1].operation,
                normalize_snapshot_ownership=normalize_snapshot_ownership,
            )
        ):
            raise ValueError(
                "FinlandTimelineHistorySourceCompleteScaffoldMergeAccount does "
                "not prove the exact source-complete/scaffold pair"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandTimelineHistoryCoalescenceResult:
    """Total final-candidate output plus all typed conservation accounts."""

    input_items: tuple[LegalOperation, ...]
    candidates: tuple[LegalOperation, ...]
    recognizer_accounts: tuple[
        FinlandTimelineHistoryRecognizerCoalescenceAccount,
        ...,
    ]
    snapshot_ownership_accounts: tuple[
        FinlandTimelineHistorySnapshotOwnershipMergeAccount,
        ...,
    ]
    source_complete_scaffold_accounts: tuple[
        FinlandTimelineHistorySourceCompleteScaffoldMergeAccount,
        ...,
    ]

    def __post_init__(self) -> None:
        if (
            type(self.input_items) is not tuple
            or any(type(item) is not LegalOperation for item in self.input_items)
            or type(self.candidates) is not tuple
            or any(type(item) is not LegalOperation for item in self.candidates)
            or type(self.recognizer_accounts) is not tuple
            or any(
                type(account)
                is not FinlandTimelineHistoryRecognizerCoalescenceAccount
                for account in self.recognizer_accounts
            )
            or type(self.snapshot_ownership_accounts) is not tuple
            or any(
                type(account)
                is not FinlandTimelineHistorySnapshotOwnershipMergeAccount
                for account in self.snapshot_ownership_accounts
            )
            or type(self.source_complete_scaffold_accounts) is not tuple
            or any(
                type(account)
                is not FinlandTimelineHistorySourceCompleteScaffoldMergeAccount
                for account in self.source_complete_scaffold_accounts
            )
        ):
            raise TypeError(
                "FinlandTimelineHistoryCoalescenceResult requires exact typed "
                "tuple populations"
            )
        accounts = (
            *self.recognizer_accounts,
            *self.snapshot_ownership_accounts,
            *self.source_complete_scaffold_accounts,
        )
        coalesced_operations = tuple(
            emission.operation
            for account in accounts
            for emission in account.coalesced_emissions
        )
        if sorted(map(id, self.input_items)) != sorted(
            map(id, (*self.candidates, *coalesced_operations))
        ):
            raise ValueError(
                "FinlandTimelineHistoryCoalescenceResult did not conserve the "
                "exact input population"
            )
        retained_ids = {
            id(account.retained_emission.operation) for account in accounts
        }
        if any(
            sum(
                candidate is account.retained_emission.operation
                for candidate in self.candidates
            )
            != 1
            for account in accounts
        ) or len(retained_ids) != len(accounts):
            raise ValueError(
                "FinlandTimelineHistoryCoalescenceResult did not retain each "
                "accounted fact exactly once"
            )


def _timeline_history_emission(
    operation: LegalOperation,
) -> FinlandTimelineHistoryEmission | None:
    identity = project_operation_identity(operation)
    recognizer_rule_id = operation.witness_rule_id
    if not identity.effect_id or not recognizer_rule_id:
        return None
    return FinlandTimelineHistoryEmission(
        operation=operation,
        effect_id=identity.effect_id,
        recognizer_rule_id=recognizer_rule_id,
    )


def _coalesce_final_timeline_history_candidates_with_admission(
    candidates: tuple[LegalOperation, ...],
    *,
    parent_statute_id: str,
    amendment_id: str,
    admits_repeal: Callable[[FinlandTimelineHistoryMigrationSubject], bool],
    admits_snapshot: Callable[[FinlandTimelineHistoryMigrationSubject], bool],
    admits_source_complete_scaffold: Callable[
        [FinlandTimelineHistoryMigrationSubject], bool
    ],
) -> FinlandTimelineHistoryCoalescenceResult:
    """Apply only exact-manifest Finland compatibility-history merges."""

    if (
        type(parent_statute_id) is not str
        or not parent_statute_id
        or type(amendment_id) is not str
        or not amendment_id
    ):
        raise ValueError(
            "final timeline history coalescence requires exact statute identities"
        )
    indexed_by_effect: dict[
        str,
        list[tuple[int, FinlandTimelineHistoryEmission]],
    ] = {}
    for index, operation in enumerate(candidates):
        if type(operation) is not LegalOperation:
            raise TypeError(
                "final timeline history coalescence requires exact "
                "LegalOperation candidates"
            )
        emission = _timeline_history_emission(operation)
        if emission is not None:
            indexed_by_effect.setdefault(emission.effect_id, []).append(
                (index, emission)
            )

    replacements: dict[int, LegalOperation] = {}
    removed_positions: set[int] = set()
    recognizer_accounts: list[
        FinlandTimelineHistoryRecognizerCoalescenceAccount
    ] = []
    snapshot_accounts: list[
        FinlandTimelineHistorySnapshotOwnershipMergeAccount
    ] = []
    scaffold_accounts: list[
        FinlandTimelineHistorySourceCompleteScaffoldMergeAccount
    ] = []
    for indexed_emissions in indexed_by_effect.values():
        if len(indexed_emissions) != 2:
            continue
        by_recognizer = {
            emission.recognizer_rule_id: (index, emission)
            for index, emission in indexed_emissions
        }
        if len(by_recognizer) != 2:
            continue
        effect_id = indexed_emissions[0][1].effect_id
        replacement_position = min(
            index for index, _emission in indexed_emissions
        )
        recognizer_population = frozenset(by_recognizer)
        if recognizer_population in {
            frozenset(
                (
                    _FI_VTS_REPEAL_RECOGNIZER_RULE_ID,
                    _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID,
                )
            ),
            frozenset(
                (
                    _FI_SECTION_RECOGNIZER_RULE_ID,
                    _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID,
                )
            ),
        }:
            retained_recognizer_rule_id = (
                _FI_VTS_REPEAL_RECOGNIZER_RULE_ID
                if _FI_VTS_REPEAL_RECOGNIZER_RULE_ID in by_recognizer
                else _FI_SECTION_RECOGNIZER_RULE_ID
            )
            _retained_index, retained = by_recognizer[
                retained_recognizer_rule_id
            ]
            _coalesced_index, coalesced = by_recognizer[
                _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
            ]
            subject = FinlandTimelineHistoryMigrationSubject(
                parent_statute_id=parent_statute_id,
                amendment_id=amendment_id,
                action=retained.operation.action,
                target=retained.operation.target,
                retained_recognizer_rule_id=retained_recognizer_rule_id,
                coalesced_recognizer_rule_id=(
                    _FI_UNCOVERED_REPEAL_RECOGNIZER_RULE_ID
                ),
            )
            if (
                not admits_repeal(subject)
                or retained.operation.action is not StructuralAction.REPEAL
                or coalesced.operation.action is not StructuralAction.REPEAL
                or not _timeline_history_operations_differ_only_as_declared(
                    retained.operation,
                    coalesced.operation,
                    normalize_snapshot_ownership=False,
                )
            ):
                continue
            account = FinlandTimelineHistoryRecognizerCoalescenceAccount(
                subject=subject,
                fact=FinlandTimelineHistoryEffectFact(
                    effect_id=effect_id,
                    action=retained.operation.action,
                    target=retained.operation.target,
                    retained_snapshot_ownership=(
                        retained.operation.snapshot_ownership
                    ),
                ),
                retained_emission=retained,
                coalesced_emissions=(coalesced,),
            )
            recognizer_accounts.append(account)
            replacements[replacement_position] = retained.operation
            removed_positions.update(
                index for index, _emission in indexed_emissions
            )
            continue

        if recognizer_population in {
            frozenset(
                (
                    _FI_CHAPTER_MERGE_RECOGNIZER_RULE_ID,
                    _FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID,
                )
            ),
            frozenset(
                (
                    _FI_SECTION_RECOGNIZER_RULE_ID,
                    _FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID,
                )
            ),
        }:
            _retained_index, retained = by_recognizer[
                _FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID
            ]
            coalesced_recognizer_rule_id = (
                _FI_CHAPTER_MERGE_RECOGNIZER_RULE_ID
                if _FI_CHAPTER_MERGE_RECOGNIZER_RULE_ID in by_recognizer
                else _FI_SECTION_RECOGNIZER_RULE_ID
            )
            _coalesced_index, coalesced = by_recognizer[
                coalesced_recognizer_rule_id
            ]
            subject = FinlandTimelineHistoryMigrationSubject(
                parent_statute_id=parent_statute_id,
                amendment_id=amendment_id,
                action=retained.operation.action,
                target=retained.operation.target,
                retained_recognizer_rule_id=(
                    _FI_UNCOVERED_COMPLETE_SNAPSHOT_RECOGNIZER_RULE_ID
                ),
                coalesced_recognizer_rule_id=coalesced_recognizer_rule_id,
            )
            if (
                not admits_snapshot(subject)
                or retained.operation.action is not StructuralAction.REPLACE
                or coalesced.operation.action is not StructuralAction.REPLACE
                or retained.operation.snapshot_ownership != "complete_subtree"
                or coalesced.operation.snapshot_ownership != "unresolved"
                or not _timeline_history_operations_differ_only_as_declared(
                    retained.operation,
                    coalesced.operation,
                    normalize_snapshot_ownership=True,
                )
            ):
                continue
            account = FinlandTimelineHistorySnapshotOwnershipMergeAccount(
                subject=subject,
                fact=FinlandTimelineHistoryEffectFact(
                    effect_id=effect_id,
                    action=retained.operation.action,
                    target=retained.operation.target,
                    retained_snapshot_ownership="complete_subtree",
                ),
                retained_emission=retained,
                coalesced_emissions=(coalesced,),
                ownership_asymmetry=("unresolved", "complete_subtree"),
            )
            snapshot_accounts.append(account)
            replacements[replacement_position] = retained.operation
            removed_positions.update(
                index for index, _emission in indexed_emissions
            )
            continue

        if recognizer_population in {
            frozenset(
                (
                    _FI_SOURCE_COMPLETE_OCCUPIED_INSERT_RECOGNIZER_RULE_ID,
                    _FI_UNCOVERED_CHAPTER_SCAFFOLD_RECOGNIZER_RULE_ID,
                )
            ),
            frozenset(
                (
                    _FI_SOURCE_COMPLETE_BASE_MERGE_RECOGNIZER_RULE_ID,
                    _FI_UNCOVERED_CHAPTER_SCAFFOLD_RECOGNIZER_RULE_ID,
                )
            ),
        }:
            retained_recognizer_rule_id = (
                _FI_SOURCE_COMPLETE_BASE_MERGE_RECOGNIZER_RULE_ID
                if _FI_SOURCE_COMPLETE_BASE_MERGE_RECOGNIZER_RULE_ID
                in by_recognizer
                else _FI_SOURCE_COMPLETE_OCCUPIED_INSERT_RECOGNIZER_RULE_ID
            )
            _retained_index, retained = by_recognizer[
                retained_recognizer_rule_id
            ]
            _coalesced_index, coalesced = by_recognizer[
                _FI_UNCOVERED_CHAPTER_SCAFFOLD_RECOGNIZER_RULE_ID
            ]
            subject = FinlandTimelineHistoryMigrationSubject(
                parent_statute_id=parent_statute_id,
                amendment_id=amendment_id,
                action=retained.operation.action,
                target=retained.operation.target,
                retained_recognizer_rule_id=retained_recognizer_rule_id,
                coalesced_recognizer_rule_id=(
                    _FI_UNCOVERED_CHAPTER_SCAFFOLD_RECOGNIZER_RULE_ID
                ),
            )
            normalize_snapshot_ownership = (
                retained_recognizer_rule_id
                == _FI_SOURCE_COMPLETE_BASE_MERGE_RECOGNIZER_RULE_ID
            )
            if (
                not admits_source_complete_scaffold(subject)
                or retained.operation.action is not StructuralAction.INSERT
                or coalesced.operation.action is not StructuralAction.INSERT
                or coalesced.operation.snapshot_ownership != "unresolved"
                or (
                    normalize_snapshot_ownership
                    and retained.operation.snapshot_ownership
                    != "complete_subtree"
                )
                or (
                    not normalize_snapshot_ownership
                    and retained.operation.snapshot_ownership != "unresolved"
                )
                or not _timeline_history_operations_differ_only_as_declared(
                    retained.operation,
                    coalesced.operation,
                    normalize_snapshot_ownership=normalize_snapshot_ownership,
                )
            ):
                continue
            account = FinlandTimelineHistorySourceCompleteScaffoldMergeAccount(
                subject=subject,
                fact=FinlandTimelineHistoryEffectFact(
                    effect_id=effect_id,
                    action=retained.operation.action,
                    target=retained.operation.target,
                    retained_snapshot_ownership=(
                        retained.operation.snapshot_ownership
                    ),
                ),
                retained_emission=retained,
                coalesced_emissions=(coalesced,),
                ownership_relation=(
                    coalesced.operation.snapshot_ownership,
                    retained.operation.snapshot_ownership,
                ),
            )
            scaffold_accounts.append(account)
            replacements[replacement_position] = retained.operation
            removed_positions.update(
                index for index, _emission in indexed_emissions
            )

    output = tuple(
        replacements[index] if index in replacements else operation
        for index, operation in enumerate(candidates)
        if index not in removed_positions or index in replacements
    )
    return FinlandTimelineHistoryCoalescenceResult(
        input_items=candidates,
        candidates=output,
        recognizer_accounts=tuple(recognizer_accounts),
        snapshot_ownership_accounts=tuple(snapshot_accounts),
        source_complete_scaffold_accounts=tuple(scaffold_accounts),
    )


def _build_closed_timeline_history_coalescer() -> Callable[..., FinlandTimelineHistoryCoalescenceResult]:
    admits_repeal = _closed_manifest_admits_repeal
    admits_snapshot = _closed_manifest_admits_snapshot
    admits_source_complete_scaffold = (
        _closed_manifest_admits_source_complete_scaffold
    )

    def coalesce(
        candidates: tuple[LegalOperation, ...],
        *,
        parent_statute_id: str,
        amendment_id: str,
    ) -> FinlandTimelineHistoryCoalescenceResult:
        return _coalesce_final_timeline_history_candidates_with_admission(
            candidates,
            parent_statute_id=parent_statute_id,
            amendment_id=amendment_id,
            admits_repeal=admits_repeal,
            admits_snapshot=admits_snapshot,
            admits_source_complete_scaffold=admits_source_complete_scaffold,
        )

    return coalesce


coalesce_final_timeline_history_candidates = (
    _build_closed_timeline_history_coalescer()
)


def _timeline_history_emission_finding_projection(
    emission: FinlandTimelineHistoryEmission,
    *,
    disposition: str,
) -> dict[str, JsonValue]:
    if disposition not in {"retained", "coalesced"}:
        raise ValueError(
            "timeline history emission disposition must be retained or "
            "coalesced"
        )
    operation = emission.operation
    scope = operation.scope_confidence
    if scope is not None and type(scope) is not ScopeConfidence:
        raise TypeError(
            "timeline history finding requires exact Finland scope evidence"
        )
    scope_projection: JsonValue = (
        None
        if scope is None
        else {
            "tag": scope.tag,
            "source": scope.source.value,
            "scope_resolution_confidence": scope.confidence.value,
            "resolved_chapter": scope.resolved_chapter,
            "fallback_reason": (
                None
                if scope.fallback_reason is None
                else scope.fallback_reason.value
            ),
            "rung_id": scope.rung_id,
        }
    )
    operation_projection = closed_legal_operation_projection(
        build_legal_operation_without_scope_confidence(operation)
    )
    operation_projection["scope_confidence"] = scope_projection
    return {
        "disposition": disposition,
        "effect_id": emission.effect_id,
        "recognizer_rule_id": emission.recognizer_rule_id,
        "snapshot_ownership": operation.snapshot_ownership,
        "operation": operation_projection,
    }


def timeline_history_coalescence_findings(
    result: FinlandTimelineHistoryCoalescenceResult,
    *,
    amendment_id: str,
) -> tuple[Finding, ...]:
    """Project every typed history account into the governed finding ledger."""

    accounts = (
        *result.recognizer_accounts,
        *result.snapshot_ownership_accounts,
        *result.source_complete_scaffold_accounts,
    )
    if any(account.subject.amendment_id != amendment_id for account in accounts):
        raise ValueError(
            "timeline history finding amendment does not match its migration subject"
        )
    findings: list[Finding] = []
    for account in result.recognizer_accounts:
        findings.append(
            Finding(
                kind=(
                    FI_TIMELINE_HISTORY_RECOGNIZER_EFFECT_COALESCENCE_FINDING_KIND
                ),
                role="observation",
                stage="temporal_postprocessing",
                source_statute=amendment_id,
                blocking=False,
                detail={
                    "message": (
                        "An exactly admitted primary and uncovered-repeal "
                        "recognizer pair emitted one legal effect; the primary "
                        "row is retained and both emissions remain conserved "
                        "in this account."
                    ),
                    "rule_id": account.rule_id,
                    "rule_family": account.rule_family,
                    "reason_code": account.reason_code,
                    "strict_mode_disposition": account.strict_mode_disposition,
                    "contract_status": (
                        "process_local_pending_owner_freeze_ratification"
                    ),
                    "input_emission_count": 2,
                    "retained_version_count": 1,
                    "coalesced_duplicate_count": 1,
                    "effect_id": account.fact.effect_id,
                    "parent_statute_id": account.subject.parent_statute_id,
                    "target": legal_address_identity_token(account.fact.target),
                    "retained_recognizer_rule_id": (
                        account.subject.retained_recognizer_rule_id
                    ),
                    "coalesced_recognizer_rule_id": (
                        account.subject.coalesced_recognizer_rule_id
                    ),
                    "emissions": (
                        _timeline_history_emission_finding_projection(
                            account.retained_emission,
                            disposition="retained",
                        ),
                        *(
                            _timeline_history_emission_finding_projection(
                                emission,
                                disposition="coalesced",
                            )
                            for emission in account.coalesced_emissions
                        ),
                    ),
                    "replay_authorized": False,
                },
            )
        )
    for account in result.snapshot_ownership_accounts:
        findings.append(
            Finding(
                kind=(
                    FI_TIMELINE_HISTORY_SNAPSHOT_OWNERSHIP_ASYMMETRY_FINDING_KIND
                ),
                role="observation",
                stage="temporal_postprocessing",
                source_statute=amendment_id,
                blocking=False,
                detail={
                    "message": (
                        "Two recognizers emitted one replacement effect with "
                        "unresolved versus complete-subtree snapshot ownership; "
                        "the complete-subtree row is retained and both emissions "
                        "remain conserved in this account."
                    ),
                    "rule_id": account.rule_id,
                    "rule_family": account.rule_family,
                    "reason_code": account.reason_code,
                    "strict_mode_disposition": account.strict_mode_disposition,
                    "contract_status": (
                        "process_local_pending_owner_freeze_ratification"
                    ),
                    "input_emission_count": 2,
                    "retained_version_count": 1,
                    "coalesced_duplicate_count": 1,
                    "effect_id": account.fact.effect_id,
                    "parent_statute_id": account.subject.parent_statute_id,
                    "target": legal_address_identity_token(account.fact.target),
                    "retained_recognizer_rule_id": (
                        account.subject.retained_recognizer_rule_id
                    ),
                    "coalesced_recognizer_rule_id": (
                        account.subject.coalesced_recognizer_rule_id
                    ),
                    "snapshot_ownership_asymmetry": account.ownership_asymmetry,
                    "retained_snapshot_ownership": (
                        account.fact.retained_snapshot_ownership
                    ),
                    "emissions": (
                        _timeline_history_emission_finding_projection(
                            account.retained_emission,
                            disposition="retained",
                        ),
                        *(
                            _timeline_history_emission_finding_projection(
                                emission,
                                disposition="coalesced",
                            )
                            for emission in account.coalesced_emissions
                        ),
                    ),
                    "replay_authorized": False,
                },
            )
        )
    for account in result.source_complete_scaffold_accounts:
        findings.append(
            Finding(
                kind=(
                    FI_TIMELINE_HISTORY_SOURCE_COMPLETE_SCAFFOLD_MERGE_FINDING_KIND
                ),
                role="observation",
                stage="temporal_postprocessing",
                source_statute=amendment_id,
                blocking=False,
                detail={
                    "message": (
                        "A source-complete chapter insert and an uncovered "
                        "chapter scaffold emitted one legal effect; the "
                        "source-complete row is retained, its ownership "
                        "semantics are preserved, and both emissions remain "
                        "conserved in this account."
                    ),
                    "rule_id": account.rule_id,
                    "rule_family": account.rule_family,
                    "reason_code": account.reason_code,
                    "strict_mode_disposition": account.strict_mode_disposition,
                    "contract_status": (
                        "process_local_pending_owner_freeze_ratification"
                    ),
                    "input_emission_count": 2,
                    "retained_version_count": 1,
                    "coalesced_duplicate_count": 1,
                    "effect_id": account.fact.effect_id,
                    "parent_statute_id": account.subject.parent_statute_id,
                    "target": legal_address_identity_token(account.fact.target),
                    "retained_recognizer_rule_id": (
                        account.subject.retained_recognizer_rule_id
                    ),
                    "coalesced_recognizer_rule_id": (
                        account.subject.coalesced_recognizer_rule_id
                    ),
                    "snapshot_ownership_relation": account.ownership_relation,
                    "retained_snapshot_ownership": (
                        account.fact.retained_snapshot_ownership
                    ),
                    "emissions": (
                        _timeline_history_emission_finding_projection(
                            account.retained_emission,
                            disposition="retained",
                        ),
                        *(
                            _timeline_history_emission_finding_projection(
                                emission,
                                disposition="coalesced",
                            )
                            for emission in account.coalesced_emissions
                        ),
                    ),
                    "replay_authorized": False,
                },
            )
        )
    return tuple(findings)


@dataclass(frozen=True, slots=True)
class TimelineCandidateIdentityRejection:
    """One final timeline candidate withheld by the identity gate."""

    item: LegalOperation
    candidate_position: int
    reason_code: str = "timeline_candidate_identity_population_unresolved"

    def __post_init__(self) -> None:
        if type(self.item) is not LegalOperation:
            raise TypeError(
                "timeline candidate identity rejection item must be LegalOperation"
            )
        if (
            type(self.candidate_position) is not int
            or self.candidate_position < 0
        ):
            raise ValueError(
                "timeline candidate identity rejection position is invalid"
            )
        if type(self.reason_code) is not str or (
            self.reason_code
            != "timeline_candidate_identity_population_unresolved"
        ):
            raise ValueError(
                "timeline candidate identity rejection reason is not canonical"
            )


def _mutation_event_projection(event: MutationEvent) -> dict[str, JsonValue]:
    parse_witness: JsonValue = None
    if event.operation_parse_witness is not None:
        resolution: JsonValue = None
        if event.operation_parse_witness.resolution is not None:
            resolution = {
                "resolver_rule_id": (
                    event.operation_parse_witness.resolution.resolver_rule_id
                ),
                "antecedent_span": (
                    event.operation_parse_witness.resolution.antecedent_span
                ),
                "context": event.operation_parse_witness.resolution.context,
            }
        parse_witness = {
            "rule_id": event.operation_parse_witness.rule_id,
            "source_span": event.operation_parse_witness.source_span,
            "resolution": resolution,
        }
    return {
        "op_id": event.op_id,
        "source_statute": event.source_statute,
        "action": event.action,
        "helper": event.helper,
        "outcome": event.outcome,
        "intrinsic_operation_id": event.intrinsic_operation_id,
        "operation_parse_witness": parse_witness,
        "resolved_target_path": event.resolved_target_path,
        "parent_path": event.parent_path,
        "declared_allowances": tuple(
            {
                "kind": allowance.kind,
                "paths": allowance.paths,
                "rule_id": allowance.rule_id,
                "note": allowance.note,
            }
            for allowance in event.declared_allowances
        ),
        "consumed_paths": event.consumed_paths,
        "created_paths": event.created_paths,
        "removed_paths": event.removed_paths,
        "replaced_paths": event.replaced_paths,
        "renumbered_paths": event.renumbered_paths,
        "placeholder_created_paths": event.placeholder_created_paths,
        "placeholder_consumed_paths": event.placeholder_consumed_paths,
        "used_fallback_tags": event.used_fallback_tags,
        "failure_reason": event.failure_reason,
        "reason_code": event.reason_code,
    }


def _write_audit_projection(audit: ObservedWriteAudit) -> dict[str, JsonValue]:
    return {
        "op_id": audit.op_id,
        "observed_changed_paths": audit.observed_changed_paths,
        "receipt_declared_paths": audit.receipt_declared_paths,
        "undeclared_paths": audit.undeclared_paths,
        "unobserved_declared_paths": audit.unobserved_declared_paths,
        "audit_status": audit.audit_status,
        "matched_rule_ids": audit.matched_rule_ids,
    }


def _write_receipt_projection(receipt: WriteReceipt) -> dict[str, JsonValue]:
    return {
        "op_id": receipt.op_id,
        "helper": receipt.helper,
        "action": receipt.action,
        "bound_target_path": receipt.bound_target_path,
        "landed_primary_path": receipt.landed_primary_path,
        "created_paths": receipt.created_paths,
        "replaced_paths": receipt.replaced_paths,
        "removed_paths": receipt.removed_paths,
        "consumed_paths": receipt.consumed_paths,
        "renumbered_paths": receipt.renumbered_paths,
        "placeholder_created_paths": receipt.placeholder_created_paths,
        "placeholder_consumed_paths": receipt.placeholder_consumed_paths,
        "recovery_rule_ids": receipt.recovery_rule_ids,
        "migration_rule_ids": receipt.migration_rule_ids,
        "fallback_rule_ids": receipt.fallback_rule_ids,
        "pre_hashes": dict(receipt.pre_hashes),
        "post_hashes": dict(receipt.post_hashes),
        "divergence_kind": (
            None
            if receipt.divergence_kind is None
            else receipt.divergence_kind.value
        ),
        "source_anchor": (
            None
            if receipt.source_anchor is None
            else receipt.source_anchor.as_jsonable()
        ),
    }


def _qualified_type_name(value: object) -> str:
    return f"{type(value).__module__}.{type(value).__qualname__}"


_ROLLBACK_EVIDENCE_DATACLASS_FIELD_NAMES: dict[type[object], tuple[str, ...]] = {
    ActivationRule: ("kind", "effective_date", "condition_ref", "raw_text"),
    OperationSource: (
        "statute_id",
        "title",
        "enacted",
        "effective",
        "expires",
        "expires_original",
        "expiry_chain",
        "raw_text",
        "source_anchor",
        "corrected_by",
        "commencement_source",
        "commencement_title",
        "authority_layer",
        "legal_status",
        "branch_id",
        "scenario_id",
        "expected_apply_count",
    ),
    TemporalEvent: (
        "event_id",
        "kind",
        "scope",
        "effective",
        "expires",
        "source",
        "activation_rule",
        "group_id",
        "derived_from_effect_intent",
        "target_operation",
        "binding_mode",
    ),
    TemporalScope: (
        "target_statute",
        "exact_addresses",
        "address_prefixes",
        "predicates",
        "include_future_descendants",
    ),
}


def _rollback_evidence_dataclass_field_names(value: object, *, path: str) -> tuple[str, ...]:
    cls = type(value)
    registered = _ROLLBACK_EVIDENCE_DATACLASS_FIELD_NAMES.get(cls)
    if registered is not None:
        return registered
    slots = getattr(cls, "__slots__", None)
    if isinstance(slots, tuple) and slots:
        return slots
    raise TypeError(
        "FI_ROLLBACK_EVIDENCE_UNREPRESENTABLE: "
        f"{path} dataclass {_qualified_type_name(value)} has no registered field list"
    )


def _rollback_evidence_projection(value: object, *, path: str) -> JsonValue:
    """Detach the complete typed witness as canonical evidence-only JSON.

    This is local projection plumbing, not a semantic interpreter: field names,
    enum values, container order, and exact runtime type tags are retained.
    Unsupported shapes fail loud rather than degrading to a type-name residual.
    """

    if value is None:
        return None
    if type(value) is str:
        return value
    if type(value) is int:
        return value
    if type(value) is bool:
        return value
    if isinstance(value, Enum):
        enum_value = value.value
        if type(enum_value) not in {str, int, bool}:
            raise TypeError(
                f"rollback evidence enum at {path} has non-scalar value"
            )
        return {
            "projection_kind": "enum",
            "runtime_type": _qualified_type_name(value),
            "value": enum_value,
        }
    if isinstance(value, Mapping):
        raw_keys = tuple(value.keys())
        if any(type(key) is not str for key in raw_keys):
            raise TypeError(
                f"rollback evidence mapping at {path} has non-string key"
            )
        string_keys = cast(tuple[str, ...], raw_keys)
        string_mapping = cast("Mapping[str, object]", value)
        projected_entries: list[JsonValue] = []
        for key in sorted(string_keys):
            projected_entries.append(
                {
                    "key": key,
                    "value": _rollback_evidence_projection(
                        string_mapping[key],
                        path=f"{path}.{key}",
                    ),
                }
            )
        return {
            "projection_kind": "mapping",
            "runtime_type": _qualified_type_name(value),
            "entries": projected_entries,
        }
    if type(value) is tuple:
        sequence = cast(tuple[object, ...], value)
        return {
            "projection_kind": "tuple",
            "items": [
                _rollback_evidence_projection(
                    item,
                    path=f"{path}[{index}]",
                )
                for index, item in enumerate(sequence)
            ],
        }
    if type(value) is list:
        sequence = cast(list[object], value)
        return {
            "projection_kind": "list",
            "items": [
                _rollback_evidence_projection(
                    item,
                    path=f"{path}[{index}]",
                )
                for index, item in enumerate(sequence)
            ],
        }
    if type(value) is set:
        unordered = cast(set[object], value)
        projected_items = [
            _rollback_evidence_projection(item, path=f"{path}{{item}}")
            for item in unordered
        ]
        projected_items.sort(key=canonical_json_bytes)
        return {
            "projection_kind": "set",
            "items": projected_items,
        }
    if type(value) is frozenset:
        unordered = cast(frozenset[object], value)
        projected_items = [
            _rollback_evidence_projection(item, path=f"{path}{{item}}")
            for item in unordered
        ]
        projected_items.sort(key=canonical_json_bytes)
        return {
            "projection_kind": "frozenset",
            "items": projected_items,
        }
    if is_dataclass(value) and not isinstance(value, type):
        return {
            "projection_kind": "dataclass",
            "runtime_type": _qualified_type_name(value),
            "fields": [
                {
                    "name": field_name,
                    "value": _rollback_evidence_projection(
                        getattr(value, field_name),
                        path=f"{path}.{field_name}",
                    ),
                }
                for field_name in _rollback_evidence_dataclass_field_names(
                    value,
                    path=path,
                )
            ],
        }
    raise TypeError(
        "FI_ROLLBACK_EVIDENCE_UNREPRESENTABLE: "
        f"{path} carries {_qualified_type_name(value)}"
    )


@dataclass(frozen=True, slots=True)
class AmendmentTransactionRollback:
    """Typed evidence moved out of authoritative sinks on amendment rollback."""

    mutation_events: tuple[MutationEvent, ...]
    write_audits: tuple[ObservedWriteAudit, ...]
    write_receipts: tuple[WriteReceipt, ...]
    migration_events: tuple[MigrationEvent, ...]
    temporal_events: tuple[TemporalEvent, ...] = ()
    legal_operations: tuple[LegalOperation, ...] = ()
    source_effects: tuple[EffectRef, ...] = ()
    effect_relations: tuple[EffectRelation, ...] = ()
    effect_lifecycle_events: tuple[EffectLifecycleEvent, ...] = ()
    effect_relation_signals: tuple[EffectRelationSignal, ...] = ()
    effect_lifecycle_overrides: tuple[EffectLifecycleOverride, ...] = ()

    def as_detail(self) -> dict[str, JsonValue]:
        return {
            "mutation_events": tuple(
                _mutation_event_projection(event)
                for event in self.mutation_events
            ),
            "write_audits": tuple(
                _write_audit_projection(audit) for audit in self.write_audits
            ),
            "write_receipts": tuple(
                _write_receipt_projection(receipt)
                for receipt in self.write_receipts
            ),
            "temporal_events": tuple(
                {
                    "event_id": event.event_id,
                    "kind": event.kind,
                    "evidence": _rollback_evidence_projection(
                        event,
                        path=f"temporal_event[{event.event_id}]",
                    ),
                }
                for event in self.temporal_events
            ),
            "legal_operations": tuple(
                _rejected_candidate_projection(operation)
                for operation in self.legal_operations
            ),
            "source_effects": tuple(
                {
                    "effect_id": effect.effect_id,
                    "evidence": _rollback_evidence_projection(
                        effect,
                        path=f"source_effect[{effect.effect_id}]",
                    ),
                }
                for effect in self.source_effects
            ),
            "effect_relations": tuple(
                {
                    "relation_id": relation.relation_id,
                    "evidence": _rollback_evidence_projection(
                        relation,
                        path=f"effect_relation[{relation.relation_id}]",
                    ),
                }
                for relation in self.effect_relations
            ),
            "effect_lifecycle_events": tuple(
                {
                    "lifecycle_event_id": event.lifecycle_event_id,
                    "evidence": _rollback_evidence_projection(
                        event,
                        path=(
                            "effect_lifecycle_event"
                            f"[{event.lifecycle_event_id}]"
                        ),
                    ),
                }
                for event in self.effect_lifecycle_events
            ),
            "effect_relation_signals": tuple(
                _rollback_evidence_projection(
                    signal,
                    path=f"effect_relation_signal[{index}]",
                )
                for index, signal in enumerate(self.effect_relation_signals)
            ),
            "effect_lifecycle_overrides": tuple(
                _rollback_evidence_projection(
                    override,
                    path=f"effect_lifecycle_override[{index}]",
                )
                for index, override in enumerate(
                    self.effect_lifecycle_overrides
                )
            ),
            "migration_events": tuple(
                {
                    "event_id": event.event_id,
                    "kind": event.kind,
                    "from_address": {
                        "path": event.from_address.path,
                        "special": (
                            None
                            if event.from_address.special is None
                            else event.from_address.special.value
                        ),
                        "ordinals": event.from_address.ordinals,
                        "root": event.from_address.root,
                    },
                    "to_address": {
                        "path": event.to_address.path,
                        "special": (
                            None
                            if event.to_address.special is None
                            else event.to_address.special.value
                        ),
                        "ordinals": event.to_address.ordinals,
                        "root": event.to_address.root,
                    },
                    "effective": event.effective,
                    "source_statute": event.source_statute,
                    "witness": _rollback_evidence_projection(
                        event.witness,
                        path=f"migration_event[{event.event_id}].witness",
                    ),
                }
                for event in self.migration_events
            ),
        }


@dataclass(frozen=True, slots=True)
class TimelineCandidateIdentityAdmission:
    """Total final-candidate partition at the timeline publication boundary."""

    input_items: tuple[LegalOperation, ...]
    accepted_items: tuple[LegalOperation, ...]
    rejected_items: tuple[TimelineCandidateIdentityRejection, ...]
    identity_account: AmendmentOpIdPopulationAccount
    findings: tuple[Finding, ...]
    amendment_id: str
    input_count: int

    def __post_init__(self) -> None:
        if (
            type(self.input_items) is not tuple
            or any(type(item) is not LegalOperation for item in self.input_items)
            or type(self.accepted_items) is not tuple
            or any(
                type(item) is not LegalOperation
                for item in self.accepted_items
            )
            or type(self.rejected_items) is not tuple
            or any(
                type(item) is not TimelineCandidateIdentityRejection
                for item in self.rejected_items
            )
            or type(self.identity_account)
            is not AmendmentOpIdPopulationAccount
            or type(self.findings) is not tuple
            or any(type(finding) is not Finding for finding in self.findings)
        ):
            raise TypeError(
                "timeline candidate identity admission requires exact typed "
                "tuple carriers"
            )
        if type(self.input_count) is not int or self.input_count < 0:
            raise TypeError(
                "timeline candidate identity admission input_count must be "
                "an exact nonnegative int"
            )
        if (
            type(self.amendment_id) is not str
            or not self.amendment_id.strip()
            or self.amendment_id != self.amendment_id.strip()
        ):
            raise ValueError(
                "timeline candidate identity admission requires amendment_id"
            )
        if self.input_count != len(self.input_items):
            raise ValueError(
                "timeline candidate identity admission input count is not exact"
            )
        if len(self.accepted_items) + len(self.rejected_items) != self.input_count:
            raise ValueError(
                "timeline candidate identity admission lost an input candidate"
            )
        if self.identity_account.valid:
            if (
                self.accepted_items != self.input_items
                or self.rejected_items
                or self.findings
            ):
                raise ValueError(
                    "valid timeline candidate identity population was rejected"
                )
        else:
            if self.accepted_items or len(self.findings) != 1:
                raise ValueError(
                    "invalid timeline candidate identity population was admitted"
                )
            if tuple(row.item for row in self.rejected_items) != self.input_items:
                raise ValueError(
                    "invalid timeline candidate identity rejection changed item order"
                )
            if tuple(
                row.candidate_position for row in self.rejected_items
            ) != tuple(range(self.input_count)):
                raise ValueError(
                    "invalid timeline candidate identity rejection changed positions"
                )
            expected_finding = _candidate_identity_finding(
                account=self.identity_account,
                rejected=self.rejected_items,
                amendment_id=self.amendment_id,
            )
            if self.findings != (expected_finding,):
                raise ValueError(
                    "invalid timeline candidate identity finding is not canonical"
                )
        if self.identity_account.op_ids != tuple(
            operation.op_id for operation in self.input_items
        ):
            raise ValueError(
                "timeline candidate identity account does not cover input items"
            )


def _rejected_candidate_projection(operation: LegalOperation) -> dict[str, JsonValue]:
    """Project a rejected FI candidate completely without granting it authority."""
    return fi_composite_operation_projection(operation).selected_projection


def _candidate_identity_finding(
    *,
    account: AmendmentOpIdPopulationAccount,
    rejected: tuple[TimelineCandidateIdentityRejection, ...],
    amendment_id: str,
) -> Finding:
    return Finding(
        kind="TIME.CANDIDATE_IDENTITY_UNRESOLVED",
        role="obligation",
        stage="temporal_postprocessing",
        source_statute=amendment_id,
        blocking=True,
        detail={
            "rule_id": (
                "fi.timeline.final_candidate_identity_population_required"
            ),
            "message": (
                "The complete post-elaboration amendment candidate ledger "
                "has blank or duplicate operation identities and was withheld."
            ),
            "op_ids": account.op_ids,
            "blank_positions": account.blank_positions,
            "duplicate_ids": account.duplicate_ids,
            "rejected_candidate_positions": tuple(
                row.candidate_position for row in rejected
            ),
            "rejected_reason_code": rejected[0].reason_code if rejected else "",
            "rejected_candidates": tuple(
                {
                    "candidate_position": row.candidate_position,
                    "reason_code": row.reason_code,
                    "operation": _rejected_candidate_projection(row.item),
                }
                for row in rejected
            ),
        },
    )


def admit_final_timeline_candidates(
    candidates: tuple[LegalOperation, ...],
    *,
    amendment_id: str,
) -> TimelineCandidateIdentityAdmission:
    """Admit all candidates only when their complete identity population closes."""

    account = AmendmentOpIdPopulationAccount.from_operation_ids(
        tuple(operation.op_id for operation in candidates)
    )
    if account.valid:
        return TimelineCandidateIdentityAdmission(
            input_items=candidates,
            accepted_items=candidates,
            rejected_items=(),
            identity_account=account,
            findings=(),
            amendment_id=amendment_id,
            input_count=len(candidates),
        )
    rejected = tuple(
        TimelineCandidateIdentityRejection(
            item=operation,
            candidate_position=position,
        )
        for position, operation in enumerate(candidates)
    )
    finding = _candidate_identity_finding(
        account=account,
        rejected=rejected,
        amendment_id=amendment_id,
    )
    return TimelineCandidateIdentityAdmission(
        input_items=candidates,
        accepted_items=(),
        rejected_items=rejected,
        identity_account=account,
        findings=(finding,),
        amendment_id=amendment_id,
        input_count=len(candidates),
    )


@dataclass(frozen=True, slots=True)
class PrimaryTimelineOwnership:
    """Monotone main-fold ownership that blocks later semantic reach-back."""

    op_id: str | None
    action: OpType
    target: LegalAddress | None

    def __post_init__(self) -> None:
        if type(self.action) is not OpType:
            raise TypeError("action must be exactly OpType")

    @classmethod
    def from_resolved(
        cls,
        resolved: list[ResolvedOp],
    ) -> tuple["PrimaryTimelineOwnership", ...]:
        """Close ownership over the complete resolved amendment population."""

        return tuple(
            cls(
                op_id=rop.op_id,
                action=rop.resolved_action_type,
                target=rop.resolved_target_address,
            )
            for rop in resolved
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ApplyOpAudit:
    """One typed audit record per resolved op processed by the apply fold.

    The observable trail of the apply loop: every op that the fold considers
    produces exactly one of these, naming whether it was applied, whether the
    apply failed, or whether it was skipped (no apply pass required). Pure data,
    reconstructable from the op alone.
    """

    op_id: str
    description: str
    disposition: str  # "APPLIED | APPLY_FAILED" | "NO_APPLY_PASS"

    def __post_init__(self) -> None:
        if self.disposition not in ("APPLIED", "APPLY_FAILED", "NO_APPLY_PASS"):
            raise ValueError(f"unknown apply disposition {self.disposition!r}")


AppliedPathState = FiLandedPathState


@dataclass(frozen=True, slots=True)
class AppliedGroupMemberEvidence:
    """Process-local pairing of one resolved op with its landed-write proof."""

    rop: ResolvedOp
    disposition: str
    write_receipt: WriteReceipt | None
    write_audit: ObservedWriteAudit | None
    boundary_account: FiMutationBoundaryAccount
    path_states: tuple[AppliedPathState, ...] = ()
    exact_target_state: AppliedPathState | None = None
    migration_events: tuple[MigrationEvent, ...] = ()
    # Per-member mutation slice from the fold cursor. None means the sink was
    # absent so empty-tuple must not be read as checked absence.
    mutation_events: tuple[MutationEvent, ...] | None = None
    apply_sequence: int = 0
    # ``rop`` is normalized for the existing group/history consumers.  The
    # original typed subject is retained beside it so composition receiving
    # can check that owner-provided projection instead of treating a projected
    # ResolvedOp as source identity.
    source_rop: ResolvedOp | None = None
    process_before_revision: int | None = None
    process_after_revision: int | None = None
    full_tree_before: IRNode | None = None
    full_tree_after: IRNode | None = None
    expired_temporary_section_insert_proof: (
        FiExpiredTemporarySectionInsertProof | None
    ) = None
    expired_temporary_section_history_frame: (
        tuple[LegalOperation, ...] | None
    ) = None
    expired_temporary_section_base_frame: IRNode | None = None
    expired_temporary_section_migration_frame: (
        tuple[MigrationEvent, ...] | None
    ) = None
    expired_temporary_section_temporal_events_frame: (
        tuple[TemporalEvent, ...] | None
    ) = None
    expired_temporary_section_temporal_selection_account: (
        TemporalEventSelectionAccount | None
    ) = None
    complete_section_replace_audit_refinement: (
        ObservedCompleteSectionReplaceAuditRefinement | None
    ) = None
    # Process-local Approach A account of carried subsection context. Non-
    # granting; absent outside the bounded domain or when evidence is missing.
    subsection_replace_context_account: (
        SubsectionReplaceContextAccount | None
    ) = None

    # Opaque process-local identity witness copied from the executor request,
    # independently of the proposed context account; never a replay capability.
    subsection_replace_process_call_token: object | None = field(
        default=None, compare=False, repr=False
    )

    def __post_init__(self) -> None:
        if self.disposition not in ("APPLIED", "APPLY_FAILED", "NO_APPLY_PASS"):
            raise ValueError(f"unknown apply disposition {self.disposition!r}")
        if (self.write_receipt is None) != (self.write_audit is None):
            raise ValueError(
                "FI_APPLY_GROUP_MEMBER_EVIDENCE_INCOMPLETE: "
                "receipt and observed-write audit must travel together"
            )
        if type(self.boundary_account) is not FiMutationBoundaryAccount:
            raise TypeError(
                "boundary_account must be exactly FiMutationBoundaryAccount"
            )
        if (
            self.subsection_replace_context_account is not None
            and type(self.subsection_replace_context_account)
            is not SubsectionReplaceContextAccount
        ):
            raise TypeError(
                "subsection_replace_context_account must use its exact carrier"
            )
        if (
            self.expired_temporary_section_insert_proof is not None
            and type(self.expired_temporary_section_insert_proof)
            is not FiExpiredTemporarySectionInsertProof
        ):
            raise TypeError(
                "expired temporary section proof must use its exact carrier"
            )
        proof_frames = (
            self.expired_temporary_section_history_frame,
            self.expired_temporary_section_base_frame,
            self.expired_temporary_section_migration_frame,
            self.expired_temporary_section_temporal_events_frame,
            self.expired_temporary_section_temporal_selection_account,
        )
        if self.expired_temporary_section_insert_proof is None:
            if any(frame is not None for frame in proof_frames):
                raise ValueError(
                    "expired temporary section frames require their proof"
                )
        elif any(frame is None for frame in proof_frames):
            raise ValueError(
                "expired temporary section proof requires all live frames"
            )
        if self.apply_sequence < 0:
            raise ValueError(
                "AppliedGroupMemberEvidence.apply_sequence must be non-negative"
            )
        if self.source_rop is not None and type(self.source_rop) is not ResolvedOp:
            raise TypeError("source_rop must be exact ResolvedOp when retained")
        if (self.process_before_revision is None) != (
            self.process_after_revision is None
        ):
            raise ValueError(
                "process revision evidence must retain both endpoints or neither"
            )
        if self.process_before_revision is not None:
            if type(self.process_before_revision) is not int or type(
                self.process_after_revision
            ) is not int:
                raise TypeError("process revision endpoints must be exact integers")
            if self.process_before_revision < 0 or self.process_after_revision < (
                self.process_before_revision
            ):
                raise ValueError("process revision endpoints must be monotone")
        if (
            self.complete_section_replace_audit_refinement is not None
            and type(self.complete_section_replace_audit_refinement)
            is not ObservedCompleteSectionReplaceAuditRefinement
        ):
            raise TypeError(
                "complete-section audit refinement must use its exact carrier"
            )


@dataclass(slots=True)
class ApplyGroupState:
    """Group-boundary bookkeeping for the resolved-op apply fold.

    Threads the mutable group values the fold carried as bare locals:

    - ``prev_group_key`` — the group key of the previous op, so a change marks a
      group boundary (at which the caller emits the previous group's snapshot).
    - ``group_rops`` — the ops accumulated in the current group.
    - ``group_path_hint`` — the live resolved path of the current group, refreshed
      after each apply so later ops in the group resolve against the moved tree.
    Mutation is confined to the explicit transition methods so the group
    lifecycle is one auditable state machine.
    """

    prev_group_key: ResolvedGroupKeyView | None = None
    group_rops: list[ResolvedOp] = field(default_factory=list)
    group_path_hint: PathHint | None = None
    audits: list[ApplyOpAudit] = field(default_factory=list)
    member_evidence: list[AppliedGroupMemberEvidence] = field(default_factory=list)
    next_apply_sequence: int = 1
    amendment_op_id_account: AmendmentOpIdPopulationAccount = field(
        default_factory=AmendmentOpIdPopulationAccount
    )

    def is_group_boundary(self, group_key: ResolvedGroupKeyView) -> bool:
        """Whether ``group_key`` opens a new group versus the current one."""
        return group_key != self.prev_group_key

    def start_group(self, group_key: ResolvedGroupKeyView) -> None:
        """Reset per-group accumulators for a freshly opened group."""
        self.group_rops = []
        self.prev_group_key = group_key
        self.group_path_hint = None
        self.member_evidence = []

    def set_path_hint(self, path_hint: PathHint | None) -> None:
        """Update the current group's live resolved-path hint."""
        self.group_path_hint = path_hint

    def append_rop(
        self,
        rop: ResolvedOp,
        *,
        disposition: str,
        boundary_account: FiMutationBoundaryAccount,
        write_receipt: WriteReceipt | None = None,
        write_audit: ObservedWriteAudit | None = None,
        path_states: tuple[AppliedPathState, ...] = (),
        exact_target_state: AppliedPathState | None = None,
        migration_events: tuple[MigrationEvent, ...] = (),
        mutation_events: tuple[MutationEvent, ...] | None = None,
        process_before_revision: int | None = None,
        process_after_revision: int | None = None,
        full_tree_before: IRNode | None = None,
        full_tree_after: IRNode | None = None,
        expired_temporary_section_insert_proof: (
            FiExpiredTemporarySectionInsertProof | None
        ) = None,
        expired_temporary_section_history_frame: (
            tuple[LegalOperation, ...] | None
        ) = None,
        expired_temporary_section_base_frame: IRNode | None = None,
        expired_temporary_section_migration_frame: (
            tuple[MigrationEvent, ...] | None
        ) = None,
        expired_temporary_section_temporal_events_frame: (
            tuple[TemporalEvent, ...] | None
        ) = None,
        expired_temporary_section_temporal_selection_account: (
            TemporalEventSelectionAccount | None
        ) = None,
        complete_section_replace_audit_refinement: (
            ObservedCompleteSectionReplaceAuditRefinement | None
        ) = None,
        subsection_replace_context_account: (
            SubsectionReplaceContextAccount | None
        ) = None,
        subsection_replace_process_call_token: object | None = None,
    ) -> None:
        """Append a processed op to the current group and record its audit."""
        # Native XML parser-order labels are source evidence, not legal-state
        # identity.  The source-normalization owner projects them out before a
        # group enters timeline emission, while apply occurrences retain their
        # original resolved-op witness separately.
        source_rop = rop
        rop = project_source_semantic_resolved_op(source_rop)
        self.group_rops.append(rop)
        self.member_evidence.append(
            AppliedGroupMemberEvidence(
                rop=rop,
                disposition=disposition,
                write_receipt=write_receipt,
                write_audit=write_audit,
                boundary_account=boundary_account,
                path_states=path_states,
                exact_target_state=exact_target_state,
                migration_events=migration_events,
                mutation_events=mutation_events,
                full_tree_before=full_tree_before,
                full_tree_after=full_tree_after,
                source_rop=source_rop,
                process_before_revision=process_before_revision,
                process_after_revision=process_after_revision,
                expired_temporary_section_insert_proof=(
                    expired_temporary_section_insert_proof
                ),
                expired_temporary_section_history_frame=(
                    expired_temporary_section_history_frame
                ),
                expired_temporary_section_base_frame=(
                    expired_temporary_section_base_frame
                ),
                expired_temporary_section_migration_frame=(
                    expired_temporary_section_migration_frame
                ),
                expired_temporary_section_temporal_events_frame=(
                    expired_temporary_section_temporal_events_frame
                ),
                expired_temporary_section_temporal_selection_account=(
                    expired_temporary_section_temporal_selection_account
                ),
                complete_section_replace_audit_refinement=(
                    complete_section_replace_audit_refinement
                ),
                subsection_replace_context_account=(
                    subsection_replace_context_account
                ),
                subsection_replace_process_call_token=subsection_replace_process_call_token,
                apply_sequence=self.next_apply_sequence,
            )
        )
        self.next_apply_sequence += 1
        self.audits.append(
            ApplyOpAudit(
                op_id=rop.op_id or "",
                description=rop.description(),
                disposition=disposition,
            )
        )
